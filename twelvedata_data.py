"""Lớp đọc giá vàng từ Twelve Data API (chạy được 24/7 trên Linux/Windows, không cần MT5)."""
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests

from strategy import HOUR, VN

BASE_URL = "https://api.twelvedata.com"
H1, M1 = "1h", "1min"
_TIMEOUT = 15
_tick_cache = {}
_daily_calls = {"date": None, "count": 0}
wait_on_limit = False  # chỉ backtest bật: gặp 429 thì chờ rồi gọi lại (live không được chặn)
_ORIG_GET = requests.get
_session = requests.Session()


def _http_get(url, **kwargs):
    getter = _session.get if requests.get is _ORIG_GET else requests.get
    return getter(url, **kwargs)


def daily_api_calls():
    today = datetime.now(VN).date().isoformat()
    if _daily_calls["date"] != today:
        _daily_calls["date"] = today
        _daily_calls["count"] = 0
    return _daily_calls["count"]


@dataclass
class Tick:
    bid: float
    ask: float
    time: int


def _api_key():
    return os.getenv("TWELVEDATA_API_KEY", "").strip()


def _get(endpoint, params):
    key = _api_key()
    if not key:
        raise RuntimeError("Thiếu TWELVEDATA_API_KEY trong file .env")
    # key đi qua header, không nằm trong URL: lỗi HTTP và log không làm lộ key
    retries = 3 if wait_on_limit else 0
    while True:
        resp = _http_get(f"{BASE_URL}/{endpoint}", params=params,
                         headers={"Authorization": f"apikey {key}"}, timeout=_TIMEOUT)
        today = datetime.now(VN).date().isoformat()
        if _daily_calls["date"] != today:
            _daily_calls.update(date=today, count=0)
        _daily_calls["count"] += 1
        if not (retries and (resp.status_code == 429 or resp.json().get("code") == 429)):
            break
        retries -= 1
        print("Twelve Data giới hạn lượt/phút, chờ 61 giây...")
        time.sleep(61)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict) and data.get("status") == "error":
        msg = data.get("message", "Lỗi Twelve Data API")
        if data.get("code") == 400 and "No data is available" in msg:
            return {"values": []}
        raise RuntimeError(f"Twelve Data lỗi ({data.get('code')}): {msg}")
    return data


def connected():
    return bool(_api_key())


def verify(cfg):
    """Kiểm tra API key và symbol từ Twelve Data, dùng thông số tài khoản trong config.json."""
    errors = []
    if not _api_key():
        return None, ["Thiếu TWELVEDATA_API_KEY trong file .env"]
    symbol = cfg.get("api_symbol", "XAU/USD")
    try:
        t = tick(cfg, force=True)
        if t is None:
            errors.append(f"Không đọc được giá {symbol} từ Twelve Data")
    except Exception as exc:
        errors.append(str(exc))
    contract = cfg.get("contract_size", 1)
    leverage = cfg.get("leverage", 66)
    info = {
        "contract_size": float(contract),
        "volume_min": cfg["lot"],
        "volume_step": 0.01,
        "spread": cfg["min_spread"],
        "currency": "USD",
        "leverage": leverage,
    }
    if contract != 1:
        errors.append(f"Contract size = {contract}, bot yêu cầu 1 oz")
    return info, errors


def _parse_utc(dt_str):
    return datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(VN)


def bars(cfg, timeframe, start, end):
    """Nến mở trong [start, end), đã đổi sang giờ VN (tự phân trang nếu > 5000 nến)."""
    symbol = cfg.get("api_symbol", "XAU/USD")
    out, seen = [], set()
    upper = end  # API trả 5000 nến MỚI NHẤT trong khoảng nên phải phân trang lùi
    while start < upper:
        data = _get("time_series", {
            "symbol": symbol,
            "interval": timeframe,
            "timezone": "UTC",
            "order": "ASC",
            "start_date": start.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "end_date": upper.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "outputsize": 5000,
        })
        values = data.get("values", [])
        if not values:
            break
        first_t = None
        for r in values:
            t = _parse_utc(r["datetime"])
            first_t = t if first_t is None else min(first_t, t)
            if start <= t < end and t not in seen:
                seen.add(t)
                out.append({
                    "t": t,
                    "o": float(r["open"]),
                    "h": float(r["high"]),
                    "l": float(r["low"]),
                    "c": float(r["close"]),
                    "spread": float(cfg["min_spread"]),
                })
        if len(values) < 5000 or first_t >= upper:
            break
        upper = first_t - timedelta(seconds=1)
    out.sort(key=lambda b: b["t"])
    return out


def closed_h1(cfg, start, now):
    done = now - timedelta(seconds=10)
    return [b for b in bars(cfg, H1, start, now) if b["t"] + HOUR <= done]


def tick(cfg, force=False):
    symbol = cfg.get("api_symbol", "XAU/USD")
    cached = _tick_cache.get(symbol)
    if not force and cached is not None and (time.time() - cached[1]) < 30:
        return cached[0]
    data = _get("quote", {"symbol": symbol})
    price_str = data.get("close") or data.get("price")
    # "timestamp" là giờ mở nến ngày; "last_quote_at" mới là giờ của giá mới nhất
    ts = data.get("last_quote_at") or data.get("timestamp")
    if price_str is None or ts is None:
        return None
    bid = float(price_str)
    ask = round(bid + float(cfg["min_spread"]), 3)
    t = Tick(bid=bid, ask=ask, time=int(ts))
    _tick_cache[symbol] = (t, time.time())
    return t


def tick_age(cfg):
    try:
        t = tick(cfg)
    except Exception:
        return None
    return None if t is None else time.time() - t.time


def margin(cfg, direction, price):
    ounces = cfg["lot"] * cfg.get("contract_size", 1)
    leverage = cfg.get("leverage", 66)
    return round((price * ounces) / leverage, 2)
