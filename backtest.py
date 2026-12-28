"""Backtest nhiều mã trên H1: python backtest.py [--mt5 | --twelvedata]"""
import csv
import sys
from collections import Counter
from datetime import datetime, timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from bot import get_provider
from strategy import (HOUR, ROOT, VN, asset_cfg, check_signal_at, compute_indicators,
                      exit_time, find_breakout, get_range, load_config, make_rr_trade,
                      make_trade, news_day, news_time, pnl, simulate, trend_ok)


def server_date(t, mode):
    """Ngày theo giờ server (ngược của to_vn): mỗi lần sang ngày là một đêm tính phí."""
    if mode == "US":
        return (t.astimezone(ZoneInfo("America/New_York")) + timedelta(hours=7)).date()
    return t.astimezone(ZoneInfo("Europe/Athens")).date()


def apply_costs(trade, cfg, ounces):
    """Trừ trượt giá do vào lệnh tay trễ, cộng phí qua đêm (âm = mất tiền). SL/TP giữ như tín hiệu."""
    mode = cfg.get("server_time", "EU")
    nights = (server_date(trade["exit_time"], mode) - server_date(trade["entry_time"], mode)).days
    slip = cfg.get("entry_slippage", 0) * ounces
    swap = nights * cfg.get("swap_per_night", {}).get(trade["direction"], 0) * ounces
    trade.update(nights=nights, slippage=round(slip, 2), swap=round(swap, 2),
                 pnl=round(trade["pnl"] - slip + swap, 2))
    # 1R = số tiền mất nếu chạm đúng SL, nên R không phụ thuộc lot
    trade["r"] = round(trade["pnl"] / (abs(trade["entry"] - trade["sl"]) * ounces), 3)


def r_stats(trades):
    total = peak = drawdown = 0
    for t in sorted(trades, key=lambda t: t["exit_time"]):
        total += t["r"]
        peak = max(peak, total)
        drawdown = max(drawdown, peak - total)
    avg = total / len(trades) if trades else 0
    return f"{len(trades):4d} lệnh | tổng {total:+7.1f}R | TB {avg:+.3f}R | sụt tối đa {drawdown:5.1f}R"


def report_r(trades):
    print(f"--- Theo R: {r_stats(trades)}")
    for year in sorted({t["date"].year for t in trades}):
        for side in ("BUY", "SELL"):
            part = [t for t in trades if t["date"].year == year and t["direction"] == side]
            print(f"{year} {side:4}: {r_stats(part)}")


def run_day(day, bars, cfg, ounces):
    """Trả về (lệnh, None) hoặc (None, lý do bỏ qua)."""
    if news_day(day, cfg):
        return None, "ngày tin"
    rng = get_range(bars)
    if not rng:
        return None, "thiếu nến 08-12"
    found = find_breakout(bars, *rng, cfg)
    if not found:
        return None, "không phá range"
    signal, direction = found
    closed_at = signal["t"] + HOUR
    if news_time(closed_at, cfg):
        return None, "giờ tin"
    # vào lệnh ở giá mở của nến kế tiếp
    later = [b for b in bars if closed_at <= b["t"] < exit_time(day, cfg)]
    if not later or later[0]["t"] != closed_at:
        return None, "không có nến kế tiếp"
    first = later[0]
    entry = first["o"] + (first["spread"] if direction == "BUY" else 0)
    trade, reason = make_trade(direction, entry, *rng, cfg)
    if reason:
        return None, "SL quá rộng" if "vượt" in reason else "giá quay qua SL"
    result, price, exit_t = simulate(trade, later)
    trade.update(date=day, result=result, exit_price=round(price, cfg.get("digits", 2)),
                 pnl=pnl(trade, price, ounces), entry_time=first["t"],
                 exit_time=exit_t + HOUR if result == "TIME" else exit_t)
    return trade, None


def report(title, trades, skipped):
    equity = peak = drawdown = streak = worst = 0
    for t in trades:
        equity += t["pnl"]
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        streak = streak + 1 if t["pnl"] < 0 else 0
        worst = max(worst, streak)
    wins = sum(t["pnl"] > 0 for t in trades)
    print(f"\n=== {title} ===")
    print(f"Số lệnh: {len(trades)} | {dict(Counter(t['result'] for t in trades))}")
    print(f"Tỉ lệ thắng: {wins / len(trades) * 100 if trades else 0:.1f}%")
    print(f"Lãi ròng: {equity:+.2f} $ | Max drawdown: {drawdown:.2f} $")
    print(f"Chuỗi thua dài nhất: {worst}")
    print(f"Ngày bỏ qua: {len(skipped)} | {dict(Counter(r for _, r in skipped))}")


def backtest_trend(data, acfg, ounces, step_h=1):
    ind = compute_indicators(data)
    trades, skipped = [], []
    last_exit_t = None
    seen_days = set()
    bar_delta = timedelta(hours=step_h)
    mode = str(acfg.get("exit_mode", "72h"))
    hold_h = int(mode[:-1]) if mode.endswith("h") and mode[:-1].isdigit() else 72
    for i in range(len(data) - 1):
        b = data[i]
        day = b["t"].date()
        if last_exit_t and b["t"] < last_exit_t:
            continue
        if day in seen_days:
            continue
        if news_day(day, acfg):
            seen_days.add(day)
            skipped.append((day, "ngày tin"))
            continue
        sig = check_signal_at(data, i, ind, acfg)
        if not sig:
            continue
        direction, sl_mult, atr_val = sig
        closed_at = b["t"] + bar_delta
        if news_time(closed_at, acfg):
            seen_days.add(day)
            skipped.append((day, "giờ tin"))
            continue
        nxt = data[i + 1]
        if nxt["t"] != closed_at:
            continue
        entry = nxt["o"] + (nxt["spread"] if direction == "BUY" else 0)
        sl_price = entry - sl_mult * atr_val if direction == "BUY" else entry + sl_mult * atr_val
        trade, reason = make_rr_trade(direction, entry, sl_price, acfg)
        if reason:
            seen_days.add(day)
            skipped.append((day, "SL không hợp lệ"))
            continue
        end_t = nxt["t"] + timedelta(hours=hold_h)
        later = [x for x in data[i + 1:] if x["t"] < end_t]
        res = simulate(trade, later)
        if res is None:
            continue
        result, price, exit_t = res
        trade.update(date=day, result=result, exit_price=round(price, acfg.get("digits", 2)),
                     pnl=pnl(trade, price, ounces), entry_time=nxt["t"],
                     exit_time=exit_t + bar_delta if result == "TIME" else exit_t)
        trades.append(trade)
        seen_days.add(day)
        last_exit_t = exit_t + bar_delta
    return trades, skipped


def backtest_asset(name, acfg, data_api):
    if not acfg.get("enabled", True):
        print(f"\n[{name}] Đang tắt (enabled=false), bỏ qua.")
        return []
    info, errors = data_api.verify(acfg)
    if errors:
        print(f"\n[{name}] Bỏ qua: {'; '.join(errors)}")
        return []
    tf = acfg.get("timeframe", "1h")
    step_h = 4 if tf == "4h" else 1
    now = datetime.now(VN)
    start = now - timedelta(days=round(365 * acfg["backtest_years"]))
    data = data_api.bars(acfg, tf, start, now.replace(hour=0, minute=0, second=0, microsecond=0))
    if not data:
        print(f"\n[{name}] Không có dữ liệu {tf}.")
        return []
    first, last = data[0]["t"].date(), data[-1]["t"].date()
    strat = acfg.get("strategy", "asian_range")
    print(f"\n==================== {name} ({acfg.get('api_symbol', name)} | {strat} | {tf}) ====================")
    print(f"Dữ liệu: {first} -> {last}, {len(data)} nến. Spread tối thiểu: {acfg['min_spread']} $")

    ounces = acfg["lot"] * info["contract_size"]
    if strat == "asian_range":
        trades, skipped = [], []
        trend_mode = acfg.get("trend_filter")
        ind = compute_indicators(data) if trend_mode else None
        idx_map = {b["t"]: i for i, b in enumerate(data)} if trend_mode else None
        for day, group in groupby(data, key=lambda b: b["t"].date()):
            if not acfg.get("trade_weekends", False) and day.weekday() >= 5:
                continue
            trade, reason = run_day(day, list(group), acfg, ounces)
            if trade:
                if trend_mode:
                    sig_idx = idx_map.get(trade["entry_time"] - HOUR)
                    if sig_idx is None or not trend_ok(trade["direction"], data, sig_idx, ind, trend_mode):
                        skipped.append((day, "ngược xu hướng chính"))
                        continue
                trades.append(trade)
            else:
                skipped.append((day, reason))
    else:
        trades, skipped = backtest_trend(data, acfg, ounces, step_h=step_h)

    for t in trades:
        t["symbol"] = name
        apply_costs(t, acfg, ounces)
    nights = sum(t["nights"] for t in trades)
    print(f"Chi phí: trượt giá -{sum(t['slippage'] for t in trades):.2f} $ | "
          f"qua đêm {sum(t['swap'] for t in trades):+.2f} $ ({nights} đêm)")
    if nights and not any(acfg.get("swap_per_night", {}).values()):
        print("CẢNH BÁO: swap_per_night đang bằng 0, phí qua đêm CHƯA được tính.")
    report(f"{name} - Toàn bộ", trades, skipped)
    report_r(trades)
    cut = last - timedelta(days=365)
    report(f"{name} - 12 tháng gần nhất", [t for t in trades if t["date"] > cut],
           [s for s in skipped if s[0] > cut])
    return trades


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv(ROOT / ".env")
    cfg = load_config()
    forced_source = None
    if "--mt5" in sys.argv:
        forced_source = "mt5"
    elif "--twelvedata" in sys.argv:
        forced_source = "twelvedata"
    elif "--binance" in sys.argv:
        forced_source = "binance"

    all_trades = []
    for name in cfg["assets"]:
        acfg = asset_cfg(cfg, name)
        if forced_source:
            acfg["data_source"] = forced_source
        data_api = get_provider(acfg)
        data_api.wait_on_limit = True  # nhiều trang H1 vượt giới hạn lượt/phút
        if not data_api.connected():
            sys.exit(f"Chưa kết nối được nguồn dữ liệu ({acfg.get('data_source', 'mt5')}).")
        all_trades.extend(backtest_asset(name, acfg, data_api))

    if all_trades:
        # sụt gộp tính theo thứ tự đóng lệnh (chỉ lãi/lỗ đã chốt, không gồm lỗ tạm thời)
        report("GỘP các mã trên cùng tài khoản", sorted(all_trades, key=lambda t: t["exit_time"]),
               [])
        report_r(all_trades)
        with (ROOT / "backtest_trades.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, list(all_trades[0]))
            writer.writeheader()
            writer.writerows(all_trades)


if __name__ == "__main__":
    main()
