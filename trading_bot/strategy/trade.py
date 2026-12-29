"""Tạo lệnh, lọc tin tức, mô phỏng TP/SL và tính lời/lỗ."""
from datetime import date, datetime, timedelta

from trading_bot.config import VN, exit_time, server_date


def news_day(day, cfg):
    return day.isoformat() in cfg["news"]  # mục chỉ có ngày: bỏ cả ngày


def news_time(t, cfg):
    window = timedelta(minutes=cfg["news_block_minutes"])
    return any(len(n) > 10 and abs(t - datetime.fromisoformat(n).replace(tzinfo=VN)) <= window
               for n in cfg["news"])


def trade_exit_time(trade, cfg):
    mode = str(cfg.get("exit_mode", ""))
    if mode.endswith("h") and mode[:-1].isdigit():
        return datetime.fromisoformat(trade["sent"]) + timedelta(hours=int(mode[:-1]))
    return exit_time(date.fromisoformat(trade["date"]), cfg)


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
    return {
        "direction": direction,
        "entry": round(entry, digits),
        "sl": round(sl, digits),
        "tp": round(entry + sign * rr * dist, digits),
    }, None


def make_trade(direction, entry, high, low, cfg):
    """Trả về (lệnh, None) hoặc (None, lý do bỏ qua)."""
    sl = low if direction == "BUY" else high
    return make_rr_trade(direction, entry, sl, cfg)


def valid_entry_limit(trade, min_rr=1.0, digits=2):
    """Mức giá giới hạn còn giữ được R:R >= min_rr nếu vào lệnh trễ (trượt giá)."""
    return round((trade["tp"] + min_rr * trade["sl"]) / (1.0 + min_rr), digits)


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
