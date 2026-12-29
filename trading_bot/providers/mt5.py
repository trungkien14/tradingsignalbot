"""Nguồn dữ liệu CHỈ ĐỌC trên terminal MT5 đang chạy. Không có hàm đặt/sửa/đóng lệnh."""
import time
from datetime import timedelta, timezone

import MetaTrader5 as mt5

from trading_bot.config import HOUR, to_vn

H1, M1 = mt5.TIMEFRAME_H1, mt5.TIMEFRAME_M1


def connected():
    info = mt5.terminal_info()
    if info is None:
        if not mt5.initialize(timeout=10000):
            return False
        info = mt5.terminal_info()
    return bool(info and info.connected)


def verify(cfg):
    """Đọc thông số symbol. Trả về (thông tin, danh sách lỗi chặn bot)."""
    name = cfg["symbol"]
    if not mt5.symbol_select(name, True):
        return None, [f"Không thấy symbol {name}: {mt5.last_error()}"]
    s, acc, t = mt5.symbol_info(name), mt5.account_info(), mt5.symbol_info_tick(name)
    if not (s and acc and t):
        return None, [f"Không đọc được thông tin MT5: {mt5.last_error()}"]
    info = {
        "contract_size": s.trade_contract_size,
        "volume_min": s.volume_min,
        "volume_step": s.volume_step,
        "spread": round(t.ask - t.bid, 3),
        "currency": acc.currency,
        "leverage": acc.leverage,
        "balance": acc.balance,
    }
    errors = []
    if s.trade_contract_size != 1:
        errors.append(f"Contract size = {s.trade_contract_size}, bot yêu cầu 1 oz (sai thì tính rủi ro sai)")
    steps = cfg["lot"] / s.volume_step
    if cfg["lot"] < s.volume_min or abs(steps - round(steps)) > 1e-6:
        errors.append(f"Lot {cfg['lot']} không hợp lệ (min {s.volume_min}, bước {s.volume_step})")
    if acc.currency != "USD":
        errors.append(f"Tài khoản dùng {acc.currency}, bot tính rủi ro theo USD")
    return info, errors


def bars(cfg, timeframe, start, end):
    """Nến mở trong [start, end), đã đổi sang giờ VN."""
    name = cfg["symbol"]
    # +4 giờ vì MT5 lọc theo giờ server (GMT+2/+3)
    rates = mt5.copy_rates_range(
        name,
        timeframe,
        start.astimezone(timezone.utc),
        (end + timedelta(hours=4)).astimezone(timezone.utc),
    )
    if rates is None:
        raise RuntimeError(f"MT5 không trả dữ liệu: {mt5.last_error()}")
    point = mt5.symbol_info(name).point
    out = []
    for r in rates:
        t = to_vn(int(r["time"]), cfg["server_time"])
        if start <= t < end:
            out.append({
                "t": t,
                "o": float(r["open"]),
                "h": float(r["high"]),
                "l": float(r["low"]),
                "c": float(r["close"]),
                "spread": max(int(r["spread"]) * point, cfg["min_spread"]),
            })
    return out


def closed_h1(cfg, start, now):
    # chờ thêm 10 giây phòng đồng hồ máy chạy nhanh hơn server
    done = now - timedelta(seconds=10)
    return [b for b in bars(cfg, H1, start, now) if b["t"] + HOUR <= done]


def tick(cfg):
    return mt5.symbol_info_tick(cfg["symbol"])


def tick_age(cfg):
    """Tuổi của giá mới nhất (giây). Số âm lớn = cấu hình server_time sai."""
    t = tick(cfg)
    return None if t is None else time.time() - to_vn(t.time, cfg["server_time"]).timestamp()


def margin(cfg, direction, price):
    kind = mt5.ORDER_TYPE_BUY if direction == "BUY" else mt5.ORDER_TYPE_SELL
    # chỉ là phép tính ký quỹ, không gửi gì lên sàn
    return mt5.order_calc_margin(kind, cfg["symbol"], cfg["lot"], price)
