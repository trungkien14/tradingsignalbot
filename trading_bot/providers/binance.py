"""Nguồn dữ liệu Crypto từ Binance Public Market Data API (miễn phí, không cần API key)."""
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests

from trading_bot.config import HOUR, VN

BASE_URL = "https://data-api.binance.vision/api/v3"
H1, H4, M1 = "1h", "4h", "1m"
TF_DELTA = {H1: HOUR, H4: timedelta(hours=4)}
_TIMEOUT = 15
_tick_cache = {}
wait_on_limit = False
_ORIG_GET = requests.get
_session = requests.Session()


def _http_get(url, **kwargs):
    """Dùng Session Keep-Alive để tái sử dụng TCP/TLS, vẫn tôn trọng mock requests.get trong test."""
    getter = _session.get if requests.get is _ORIG_GET else requests.get
    return getter(url, **kwargs)


@dataclass
class Tick:
    bid: float
    ask: float
    time: int


def _symbol(cfg):
    if cfg.get("binance_symbol"):
        return cfg["binance_symbol"]
    sym = cfg.get("api_symbol", cfg.get("symbol", "BTC/USD"))
    return (sym[:-4] + "USDT") if sym.endswith("/USD") else sym.replace("/", "")


def _get(endpoint, params=None):
    retries = 3 if wait_on_limit else 0
    while True:
        resp = _http_get(f"{BASE_URL}/{endpoint}", params=params, timeout=_TIMEOUT)
        if not (retries and resp.status_code in (418, 429)):
            break
        retries -= 1
        time.sleep(10)
    resp.raise_for_status()
    return resp.json()


def _make_tick(bid, ask, cfg, ts):
    """Mô phỏng Bid/Ask sàn CFD đối xứng quanh giá giữa của Binance: Mid ± min_spread/2."""
    min_spread = float(cfg.get("min_spread", 0) or 0)
    if min_spread > 0 and (ask - bid) < min_spread:
        mid = (bid + ask) / 2.0
        half = min_spread / 2.0
        bid, ask = mid - half, mid + half
    digits = cfg.get("digits")
    if digits is not None:
        d = int(digits)
        bid, ask = round(bid, d), round(ask, d)
    return Tick(bid=bid, ask=ask, time=ts)


def connected():
    try:
        return _http_get(f"{BASE_URL}/ping", timeout=_TIMEOUT).status_code == 200
    except Exception:
        return False


def verify(cfg):
    """Kiểm tra symbol trên Binance, dùng thông số tài khoản trong config.json."""
    errors = []
    symbol = _symbol(cfg)
    try:
        if tick(cfg, force=True) is None:
            errors.append(f"Không đọc được giá {symbol} từ Binance")
    except Exception as exc:
        errors.append(str(exc))
    contract = cfg.get("contract_size", 1)
    info = {
        "contract_size": float(contract),
        "volume_min": cfg["lot"],
        "volume_step": 0.01,
        "spread": cfg["min_spread"],
        "currency": "USD",
        "leverage": cfg.get("leverage", 66),
    }
    if contract != 1:
        errors.append(f"Contract size = {contract}, bot yêu cầu 1")
    return info, errors


def bars(cfg, timeframe, start, end):
    """Nến mở trong [start, end), đã đổi sang giờ VN (tự phân trang mỗi 1000 nến)."""
    symbol = _symbol(cfg)
    out, seen = [], set()
    cur_ms = int(start.astimezone(timezone.utc).timestamp() * 1000)
    end_ms = int(end.astimezone(timezone.utc).timestamp() * 1000) - 1
    while cur_ms <= end_ms:
        rows = _get("klines", {
            "symbol": symbol,
            "interval": timeframe,
            "startTime": cur_ms,
            "endTime": end_ms,
            "limit": 1000,
        })
        if not rows:
            break
        last_ms = cur_ms
        for r in rows:
            open_ms = int(r[0])
            last_ms = max(last_ms, open_ms)
            t = datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc).astimezone(VN)
            if start <= t < end and t not in seen:
                seen.add(t)
                out.append({
                    "t": t,
                    "o": float(r[1]),
                    "h": float(r[2]),
                    "l": float(r[3]),
                    "c": float(r[4]),
                    "spread": float(cfg["min_spread"]),
                })
        if len(rows) < 1000 or last_ms < cur_ms:
            break
        cur_ms = last_ms + 1
    out.sort(key=lambda b: b["t"])
    return out


def closed_bars(cfg, timeframe, start, now):
    done = now - timedelta(seconds=10)
    delta = TF_DELTA[timeframe]
    return [b for b in bars(cfg, timeframe, start, now) if b["t"] + delta <= done]


def closed_h1(cfg, start, now):
    return closed_bars(cfg, H1, start, now)


def tick(cfg, force=False):
    symbol = _symbol(cfg)
    cached = _tick_cache.get(symbol)
    if not force and cached is not None and (time.time() - cached[1]) < 30:
        return cached[0]
    data = _get("ticker/bookTicker", {"symbol": symbol})
    bid, ask = float(data["bidPrice"]), float(data["askPrice"])
    if bid <= 0 or ask <= 0:
        return None
    t = _make_tick(bid, ask, cfg, int(time.time()))
    _tick_cache[symbol] = (t, time.time())
    return t


def prefetch_ticks(cfgs):
    """Nạp cache giá hàng loạt cho nhiều mã Binance chỉ bằng 1 HTTP request."""
    cfg_by_sym = {_symbol(c): c for c in cfgs}
    symbols = list(cfg_by_sym)
    if not symbols:
        return
    now = time.time()
    if all((c := _tick_cache.get(s)) is not None and (now - c[1]) < 30 for s in symbols):
        return
    try:
        rows = _get("ticker/bookTicker", {"symbols": json.dumps(symbols, separators=(",", ":"))})
        ts = int(time.time())
        for row in rows:
            bid, ask = float(row["bidPrice"]), float(row["askPrice"])
            if bid > 0 and ask > 0:
                cfg = cfg_by_sym.get(row["symbol"], {})
                _tick_cache[row["symbol"]] = (_make_tick(bid, ask, cfg, ts), time.time())
    except Exception:
        pass


def tick_age(cfg):
    t = tick(cfg)
    return None if t is None else time.time() - t.time


def margin(cfg, direction, price):
    return round(price * cfg["lot"] * cfg.get("contract_size", 1) / cfg.get("leverage", 66), 2)
