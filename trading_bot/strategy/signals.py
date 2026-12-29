"""Lọc xu hướng, dò tín hiệu chiến lược và cảnh báo sớm trước giờ đóng nến."""
from trading_bot.config import HOUR, at, exit_time
from trading_bot.strategy.indicators import compute_indicators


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
    """Kiểm tra trước khi đóng nến (phút >= 50) xem giá có đang sát điểm vào lệnh không."""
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
    d = acfg.get("digits", 2)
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
        tf_unit = "h4" if acfg.get("timeframe") == "4h" else "h1"
        if ema50 > ema200 and price > ema50 and price >= hi - 0.3 * atr:
            return f"giá ({price:.{d}f}) đang sát đỉnh {lookback}{tf_unit} {hi:.{d}f} (BUY)"
        if ema50 < ema200 and price < ema50 and price <= lo + 0.3 * atr:
            return f"giá ({price:.{d}f}) đang sát đáy {lookback}{tf_unit} {lo:.{d}f} (SELL)"
    elif strat == "bb_squeeze":
        win = acfg.get("bb_squeeze_window", 50)
        if len(bars) <= win + 20:
            return None
        bb_hi, bb_lo, bb_w = ind["bb_hi"][idx], ind["bb_lo"][idx], ind["bb_w"]
        recent_w = [x for x in bb_w[idx - win:idx] if x is not None]
        if bb_hi is None or bb_lo is None or not recent_w or bb_w[idx] is None:
            return None
        if bb_w[idx] <= sorted(recent_w)[len(recent_w) // 2]:
            if ema50 > ema200 and price >= bb_hi - 0.3 * atr:
                return f"BB đang nén, giá ({price:.{d}f}) sát dải trên {bb_hi:.{d}f} (BUY)"
            if ema50 < ema200 and price <= bb_lo + 0.3 * atr:
                return f"BB đang nén, giá ({price:.{d}f}) sát dải dưới {bb_lo:.{d}f} (SELL)"
    elif strat == "supertrend":
        st_dir = ind["supertrend"][idx]
        if st_dir == -1 and price > ema200:
            return f"giá ({price:.{d}f}) trên EMA200, canh Supertrend đảo chiều tăng (BUY)"
        if st_dir == 1 and price < ema200:
            return f"giá ({price:.{d}f}) dưới EMA200, canh Supertrend đảo chiều giảm (SELL)"
    return None
