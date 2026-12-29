"""Logic thuần (không MT5, không Discord), dùng chung cho bot và backtest."""
import json
import math
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
VN = ZoneInfo("Asia/Ho_Chi_Minh")
HOUR = timedelta(hours=1)


def load_config():
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def asset_cfg(cfg, name):
    merged = {**cfg, **cfg["assets"][name], "symbol": name}
    merged.pop("assets", None)
    return merged


def to_vn(server_epoch, mode):
    """MT5 trả giờ server dưới dạng epoch. mode: EU (GMT+2/+3 theo EU) hoặc US (New York + 7)."""
    naive = datetime.fromtimestamp(server_epoch, timezone.utc).replace(tzinfo=None)
    if mode == "US":
        aware = (naive - timedelta(hours=7)).replace(tzinfo=ZoneInfo("America/New_York"))
    else:
        aware = naive.replace(tzinfo=ZoneInfo("Europe/Athens"))
    return aware.astimezone(VN)


def at(day, hhmm):
    return datetime.combine(day, time.fromisoformat(hhmm), VN)


def exit_time(day, cfg):
    normal = at(day, "23:00")
    early = cfg["early_close"].get(day.isoformat())  # giờ VN thị trường đóng sớm
    return min(normal, at(day, early) - timedelta(minutes=15)) if early else normal


def news_day(day, cfg):
    return day.isoformat() in cfg["news"]  # mục chỉ có ngày: bỏ cả ngày


def news_time(t, cfg):
    window = timedelta(minutes=cfg["news_block_minutes"])
    return any(len(n) > 10 and abs(t - datetime.fromisoformat(n).replace(tzinfo=VN)) <= window
               for n in cfg["news"])


def get_range(bars):
    morning = [b for b in bars if 8 <= b["t"].hour < 12]
    if len(morning) < 4:
        return None
    return max(b["h"] for b in morning), min(b["l"] for b in morning)


def find_breakout(bars, high, low, cfg):
    for b in bars:
        day = b["t"].date()
        last_close = min(at(day, "22:00"), exit_time(day, cfg))
        if b["t"] >= at(day, "12:00") and b["t"] + HOUR <= last_close:
            if b["c"] > high:
                return b, "BUY"
            if b["c"] < low:
                return b, "SELL"
    return None


def make_trade(direction, entry, high, low, cfg):
    """Trả về (lệnh, None) hoặc (None, lý do bỏ qua)."""
    digits = cfg.get("digits", 2)
    sign = 1 if direction == "BUY" else -1
    sl = low if direction == "BUY" else high
    dist = round((entry - sl) * sign, digits)
    if dist <= 0:
        return None, "giá đã quay qua mức SL trước khi vào lệnh"
    max_sl = cfg.get("max_sl_distance")
    if max_sl is not None and dist > max_sl:
        return None, f"SL cách {dist:.{digits}f} $, vượt giới hạn {max_sl} $"
    rr = cfg.get("rr", 1.5)
    return {"direction": direction, "entry": round(entry, digits), "sl": round(sl, digits),
            "tp": round(entry + sign * rr * dist, digits)}, None


def simulate(trade, bars):
    """bars = nến từ lúc vào lệnh đến giờ thoát. Trả về (kết quả, giá thoát, giờ) hoặc None.
    Giá nến là Bid; lệnh SELL đóng theo Ask = Bid + spread. TP và SL cùng một nến => SL."""
    buy = trade["direction"] == "BUY"
    for b in bars:
        add = 0 if buy else b["spread"]
        o, h, l = b["o"] + add, b["h"] + add, b["l"] + add
        if (l <= trade["sl"]) if buy else (h >= trade["sl"]):
            # nhảy giá qua SL thì khớp ở giá mở nến (xấu hơn SL)
            price = min(o, trade["sl"]) if buy else max(o, trade["sl"])
            return "SL", price, b["t"]
        if (h >= trade["tp"]) if buy else (l <= trade["tp"]):
            return "TP", trade["tp"], b["t"]
    if not bars:
        return None
    last = bars[-1]
    return "TIME", last["c"] + (0 if buy else last["spread"]), last["t"]


def pnl(trade, price, ounces):
    sign = 1 if trade["direction"] == "BUY" else -1
    return round((price - trade["entry"]) * sign * ounces, 2)


def server_date(t, mode="EU"):
    """Ngày theo giờ server (ngược của to_vn): mỗi lần sang ngày là một đêm tính phí."""
    if mode == "US":
        return (t.astimezone(ZoneInfo("America/New_York")) + timedelta(hours=7)).date()
    return t.astimezone(ZoneInfo("Europe/Athens")).date()


def trade_swap(trade, cfg, exit_dt, ounces):
    """Phí qua đêm (âm = mất tiền) dựa trên số đêm theo giờ server."""
    entry_raw = trade.get("entry_time") or trade.get("sent")
    if not entry_raw or exit_dt is None:
        return 0.0
    entry_dt = datetime.fromisoformat(entry_raw) if isinstance(entry_raw, str) else entry_raw
    mode = cfg.get("server_time", "EU")
    nights = max(0, (server_date(exit_dt, mode) - server_date(entry_dt, mode)).days)
    rate = cfg.get("swap_per_night", {}).get(trade["direction"], 0)
    return round(nights * rate * ounces, 2)


def ema_series(values, period):
    if len(values) < period:
        return [None] * len(values)
    k = 2 / (period + 1)
    out = [None] * (period - 1)
    cur = sum(values[:period]) / period
    out.append(cur)
    for v in values[period:]:
        cur = (v - cur) * k + cur
        out.append(cur)
    return out


def atr_series(bars, period=14):
    if len(bars) < period + 1:
        return [None] * len(bars)
    trs = [bars[0]["h"] - bars[0]["l"]]
    for prev, cur in zip(bars, bars[1:]):
        trs.append(max(cur["h"] - cur["l"], abs(cur["h"] - prev["c"]), abs(cur["l"] - prev["c"])))
    out = [None] * (period - 1)
    cur_atr = sum(trs[:period]) / period
    out.append(cur_atr)
    for tr in trs[period:]:
        cur_atr = (cur_atr * (period - 1) + tr) / period
        out.append(cur_atr)
    return out


def make_rr_trade(direction, entry, sl, cfg):
    digits = cfg.get("digits", 2)
    sign = 1 if direction == "BUY" else -1
    dist = round((entry - sl) * sign, digits)
    if dist <= 0:
        return None, "giá đã quay qua mức SL trước khi vào lệnh"
    max_sl = cfg.get("max_sl_distance")
    if max_sl is not None and dist > max_sl:
        return None, f"SL cách {dist:.{digits}f} $, vượt giới hạn {max_sl} $"
    rr = cfg.get("rr", 1.5)
    return {"direction": direction, "entry": round(entry, digits), "sl": round(sl, digits),
            "tp": round(entry + sign * rr * dist, digits)}, None


def valid_entry_limit(trade, min_rr=1.0, digits=2):
    """Mức giá giới hạn còn giữ được R:R >= min_rr nếu vào lệnh trễ (trượt giá)."""
    return round((trade["tp"] + min_rr * trade["sl"]) / (1.0 + min_rr), digits)


def rsi_series(values, period=6):
    out = [None] * len(values)
    if len(values) <= period:
        return out
    gains, losses = [], []
    for i in range(1, period + 1):
        d = values[i] - values[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag, al = sum(gains) / period, sum(losses) / period
    out[period] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(period + 1, len(values)):
        d = values[i] - values[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def adx_series(bars, period=14):
    """Chỉ số sức mạnh xu hướng ADX (Wilder)."""
    n = len(bars)
    out = [None] * n
    if n < period * 2 + 1:
        return out
    trs, pdms, mdms = [0.0], [0.0], [0.0]
    for i in range(1, n):
        h, l = bars[i]["h"], bars[i]["l"]
        ph, pl, pc = bars[i - 1]["h"], bars[i - 1]["l"], bars[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, dn = h - ph, pl - l
        pdms.append(up if up > dn and up > 0 else 0.0)
        mdms.append(dn if dn > up and dn > 0 else 0.0)
    atr = sum(trs[1:period + 1])
    pdm = sum(pdms[1:period + 1])
    mdm = sum(mdms[1:period + 1])
    dxs = []
    for i in range(period, n):
        if i > period:
            atr = atr - atr / period + trs[i]
            pdm = pdm - pdm / period + pdms[i]
            mdm = mdm - mdm / period + mdms[i]
        pdi = 100.0 * pdm / atr if atr > 0 else 0.0
        mdi = 100.0 * mdm / atr if atr > 0 else 0.0
        dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > 0 else 0.0
        dxs.append((i, dx))
    if len(dxs) >= period:
        adx = sum(x[1] for x in dxs[:period]) / period
        out[dxs[period - 1][0]] = adx
        for i, dx in dxs[period:]:
            adx = (adx * (period - 1) + dx) / period
            out[i] = adx
    return out


def bollinger_series(values, period=20, num_std=2.0):
    """Dải Bollinger (upper, lower, relative_width)."""
    n = len(values)
    hi, lo, width = [None] * n, [None] * n, [None] * n
    for i in range(period - 1, n):
        w = values[i - period + 1:i + 1]
        m = sum(w) / period
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / period)
        hi[i] = m + num_std * sd
        lo[i] = m - num_std * sd
        width[i] = (2.0 * num_std * sd) / m if m > 0 else 0.0
    return hi, lo, width


def supertrend_series(bars, period=10, mult=3.0):
    """Chỉ báo Supertrend trả về hướng (1 = tăng, -1 = giảm, 0 = chưa đủ nến)."""
    n = len(bars)
    atr = atr_series(bars, period)
    dirs = [0] * n
    upper, lower = [None] * n, [None] * n
    for i in range(period, n):
        if atr[i] is None:
            continue
        hl2 = (bars[i]["h"] + bars[i]["l"]) / 2.0
        bu = hl2 + mult * atr[i]
        bl = hl2 - mult * atr[i]
        if upper[i - 1] is None:
            upper[i], lower[i], dirs[i] = bu, bl, 1
            continue
        upper[i] = bu if (bu < upper[i - 1] or bars[i - 1]["c"] > upper[i - 1]) else upper[i - 1]
        lower[i] = bl if (bl > lower[i - 1] or bars[i - 1]["c"] < lower[i - 1]) else lower[i - 1]
        if dirs[i - 1] == 1:
            dirs[i] = -1 if bars[i]["c"] < lower[i] else 1
        else:
            dirs[i] = 1 if bars[i]["c"] > upper[i] else -1
    return dirs


def compute_indicators(bars):
    closes = [b["c"] for b in bars]
    bb_hi, bb_lo, bb_w = bollinger_series(closes, 20, 2.0)
    return {
        "ema50": ema_series(closes, 50),
        "ema200": ema_series(closes, 200),
        "atr14": atr_series(bars, 14),
        "rsi6": rsi_series(closes, 6),
        "adx14": adx_series(bars, 14),
        "bb_hi": bb_hi,
        "bb_lo": bb_lo,
        "bb_w": bb_w,
        "supertrend": supertrend_series(bars, 10, 3.0),
    }


def trend_ok(direction, bars, idx, ind, mode):
    """Lọc hướng lệnh theo xu hướng chính: 'ema50_200' hoặc 'ema200'."""
    if not mode:
        return True
    e50, e200 = ind["ema50"][idx], ind["ema200"][idx]
    if mode == "ema50_200":
        if e50 is None or e200 is None:
            return False
        return e50 > e200 if direction == "BUY" else e50 < e200
    if mode == "ema200":
        if e200 is None:
            return False
        c = bars[idx]["c"]
        return c > e200 if direction == "BUY" else c < e200
    return True


def trade_exit_time(trade, cfg):
    mode = str(cfg.get("exit_mode", ""))
    if mode.endswith("h") and mode[:-1].isdigit():
        return datetime.fromisoformat(trade["sent"]) + timedelta(hours=int(mode[:-1]))
    return exit_time(date.fromisoformat(trade["date"]), cfg)


def check_signal_at(bars, idx, ind, cfg):
    """Kiểm tra tín hiệu tại nến đóng bars[idx] cho rsi_pullback, donchian_trend72, bb_squeeze, supertrend.
    Trả về (direction, sl_atr_mult, atr_val) hoặc None."""
    strat = cfg.get("strategy", "asian_range")
    b = bars[idx]
    ema50, ema200, atr = ind["ema50"][idx], ind["ema200"][idx], ind["atr14"][idx]
    if None in (ema50, ema200, atr) or atr <= 0:
        return None
    min_adx = cfg.get("min_adx", 0)
    if min_adx > 0 and (ind["adx14"][idx] is None or ind["adx14"][idx] < min_adx):
        return None

    if strat == "rsi_pullback":
        rsi, prev_rsi = ind["rsi6"][idx], ind["rsi6"][idx - 1] if idx > 0 else None
        if rsi is None or prev_rsi is None:
            return None
        if ema50 > ema200 and prev_rsi <= 20 and rsi > 20 and b["c"] > b["o"]:
            return "BUY", 3.0, atr
        if ema50 < ema200 and prev_rsi >= 80 and rsi < 80 and b["c"] < b["o"]:
            return "SELL", 3.0, atr
        return None

    if strat == "donchian_trend72":
        lookback = cfg.get("donchian_lookback", 72)
        if idx < lookback:
            return None
        hi = max(x["h"] for x in bars[idx - lookback:idx])
        lo = min(x["l"] for x in bars[idx - lookback:idx])
        sl_mult = cfg.get("sl_atr_mult", 2.5)
        if b["c"] > hi and ema50 > ema200 and b["c"] > ema50:
            return "BUY", sl_mult, atr
        if b["c"] < lo and ema50 < ema200 and b["c"] < ema50:
            return "SELL", sl_mult, atr
        return None

    if strat == "bb_squeeze":
        win = cfg.get("bb_squeeze_window", 50)
        bb_hi, bb_lo, bb_w = ind["bb_hi"], ind["bb_lo"], ind["bb_w"]
        if idx < win + 20 or bb_w[idx] is None or bb_w[idx - 1] is None:
            return None
        recent_w = [x for x in bb_w[idx - win:idx] if x is not None]
        if not recent_w or bb_w[idx - 1] > sorted(recent_w)[len(recent_w) // 2]:
            return None
        sl_mult = cfg.get("sl_atr_mult", 3.0)
        if b["c"] > bb_hi[idx] and bars[idx - 1]["c"] <= bb_hi[idx - 1] and ema50 > ema200:
            return "BUY", sl_mult, atr
        if b["c"] < bb_lo[idx] and bars[idx - 1]["c"] >= bb_lo[idx - 1] and ema50 < ema200:
            return "SELL", sl_mult, atr
        return None

    if strat == "supertrend":
        if idx < 1:
            return None
        st = ind["supertrend"]
        sl_mult = cfg.get("sl_atr_mult", 3.5)
        if st[idx] == 1 and st[idx - 1] == -1 and b["c"] > ema200:
            return "BUY", sl_mult, atr
        if st[idx] == -1 and st[idx - 1] == 1 and b["c"] < ema200:
            return "SELL", sl_mult, atr
    return None


def pre_alert_reason(bars, price, acfg, rng=None):
    """Kiểm tra trước khi đóng nến H1 (phút >= 50) xem giá có đang sát điểm vào lệnh không."""
    strat = acfg.get("strategy", "asian_range")
    if strat == "asian_range":
        if not rng:
            return None
        hi, lo = rng
        mode = acfg.get("trend_filter")
        ind = compute_indicators(bars) if mode and len(bars) >= 200 else None
        idx = len(bars) - 1
        if price >= hi - 1.5 and (not ind or trend_ok("BUY", bars, idx, ind, mode)):
            return f"giá ({price:.2f}) đang sát/vượt đỉnh range {hi:.2f} (BUY)"
        if price <= lo + 1.5 and (not ind or trend_ok("SELL", bars, idx, ind, mode)):
            return f"giá ({price:.2f}) đang sát/thủng đáy range {lo:.2f} (SELL)"
        return None
    if len(bars) < 201:
        return None
    ind = compute_indicators(bars)
    idx = len(bars) - 1
    ema50, ema200, atr = ind["ema50"][idx], ind["ema200"][idx], ind["atr14"][idx]
    if None in (ema50, ema200, atr) or atr <= 0:
        return None
    if strat == "rsi_pullback":
        rsi = ind["rsi6"][idx]
        if rsi is None:
            return None
        if ema50 > ema200 and rsi <= 25:
            return f"RSI(6)={rsi:.1f} trong xu hướng tăng, canh nến đóng xác nhận BUY"
        if ema50 < ema200 and rsi >= 75:
            return f"RSI(6)={rsi:.1f} trong xu hướng giảm, canh nến đóng xác nhận SELL"
    elif strat == "donchian_trend72":
        lookback = acfg.get("donchian_lookback", 72)
        if len(bars) <= lookback:
            return None
        min_adx = acfg.get("min_adx", 0)
        if min_adx > 0 and (ind["adx14"][idx] is None or ind["adx14"][idx] < min_adx):
            return None
        hi = max(x["h"] for x in bars[-lookback:])
        lo = min(x["l"] for x in bars[-lookback:])
        d = acfg.get("digits", 2)
        tf_label = "H4" if acfg.get("timeframe") == "4h" else "H1"
        if ema50 > ema200 and price > ema50 and price >= hi - 0.3 * atr:
            return f"giá ({price:.{d}f}) đang sát đỉnh {lookback}{tf_label[1:].lower()} {hi:.{d}f} (BUY)"
        if ema50 < ema200 and price < ema50 and price <= lo + 0.3 * atr:
            return f"giá ({price:.{d}f}) đang sát đáy {lookback}{tf_label[1:].lower()} {lo:.{d}f} (SELL)"
    elif strat == "bb_squeeze":
        win = acfg.get("bb_squeeze_window", 50)
        if len(bars) <= win + 20:
            return None
        bb_hi, bb_lo, bb_w = ind["bb_hi"][idx], ind["bb_lo"][idx], ind["bb_w"]
        recent_w = [x for x in bb_w[idx - win:idx] if x is not None]
        if bb_hi is None or bb_lo is None or not recent_w or bb_w[idx] is None:
            return None
        if bb_w[idx] <= sorted(recent_w)[len(recent_w) // 2]:
            d = acfg.get("digits", 2)
            if ema50 > ema200 and price >= bb_hi - 0.3 * atr:
                return f"BB đang nén, giá ({price:.{d}f}) sát dải trên {bb_hi:.{d}f} (BUY)"
            if ema50 < ema200 and price <= bb_lo + 0.3 * atr:
                return f"BB đang nén, giá ({price:.{d}f}) sát dải dưới {bb_lo:.{d}f} (SELL)"
    elif strat == "supertrend":
        st_dir = ind["supertrend"][idx]
        d = acfg.get("digits", 2)
        if st_dir == -1 and price > ema200:
            return f"giá ({price:.{d}f}) trên EMA200, canh Supertrend đảo chiều tăng (BUY)"
        if st_dir == 1 and price < ema200:
            return f"giá ({price:.{d}f}) dưới EMA200, canh Supertrend đảo chiều giảm (SELL)"
    return None
