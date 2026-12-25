"""Backtest nhiều mã trên H1: python backtest.py [--mt5 | --twelvedata]"""
import csv
import sys
from collections import Counter
from datetime import datetime, timedelta
from itertools import groupby

from dotenv import load_dotenv

from bot import get_provider
from strategy import (HOUR, ROOT, VN, asset_cfg, check_signal_at, compute_indicators,
                      exit_time, find_breakout, get_range, load_config, make_rr_trade,
                      make_trade, news_day, news_time, pnl, simulate)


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
    result, price, _ = simulate(trade, later)
    trade.update(date=day, result=result, exit_price=round(price, 2),
                 pnl=pnl(trade, price, ounces))
    return trade, None


def report(title, trades, skipped, balance):
    equity = peak = balance
    drawdown = streak = worst = 0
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
    print(f"Lãi ròng: {equity - balance:+.2f} $ | Max drawdown: {drawdown:.2f} $")
    print(f"Chuỗi thua dài nhất: {worst}")
    print(f"Ngày bỏ qua: {len(skipped)} | {dict(Counter(r for _, r in skipped))}")


def backtest_trend(data, acfg, ounces):
    ind = compute_indicators(data)
    trades, skipped = [], []
    last_exit_t = None
    seen_days = set()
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
        closed_at = b["t"] + HOUR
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
        end_t = nxt["t"] + timedelta(hours=72)
        later = [x for x in data[i + 1:] if x["t"] < end_t]
        res = simulate(trade, later)
        if res is None:
            continue
        result, price, exit_t = res
        trade.update(date=day, result=result, exit_price=round(price, 2),
                     pnl=pnl(trade, price, ounces))
        trades.append(trade)
        seen_days.add(day)
        last_exit_t = exit_t + HOUR
    return trades, skipped


def backtest_asset(name, acfg, data_api):
    info, errors = data_api.verify(acfg)
    if errors:
        print(f"\n[{name}] Bỏ qua: {'; '.join(errors)}")
        return []
    now = datetime.now(VN)
    start = now - timedelta(days=round(365 * acfg["backtest_years"]))
    data = data_api.bars(acfg, data_api.H1, start, now.replace(hour=0, minute=0, second=0, microsecond=0))
    if not data:
        print(f"\n[{name}] Không có dữ liệu H1.")
        return []
    first, last = data[0]["t"].date(), data[-1]["t"].date()
    strat = acfg.get("strategy", "asian_range")
    print(f"\n==================== {name} ({acfg.get('api_symbol', name)} | {strat}) ====================")
    print(f"Dữ liệu: {first} -> {last}, {len(data)} nến. Spread tối thiểu: {acfg['min_spread']} $")

    ounces = acfg["lot"] * info["contract_size"]
    if strat == "asian_range":
        trades, skipped = [], []
        for day, group in groupby(data, key=lambda b: b["t"].date()):
            if not acfg.get("trade_weekends", False) and day.weekday() >= 5:
                continue
            trade, reason = run_day(day, list(group), acfg, ounces)
            if trade:
                trades.append(trade)
            else:
                skipped.append((day, reason))
    else:
        trades, skipped = backtest_trend(data, acfg, ounces)

    for t in trades:
        t["symbol"] = name
    report(f"{name} - Toàn bộ", trades, skipped, acfg["balance"])
    cut = last - timedelta(days=365)
    report(f"{name} - 12 tháng gần nhất", [t for t in trades if t["date"] > cut],
           [s for s in skipped if s[0] > cut], acfg["balance"])
    return trades


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv(ROOT / ".env")
    cfg = load_config()
    if "--mt5" in sys.argv:
        cfg["data_source"] = "mt5"
    elif "--twelvedata" in sys.argv:
        cfg["data_source"] = "twelvedata"
    data_api = get_provider(cfg)
    if not data_api.connected():
        sys.exit(f"Chưa kết nối được nguồn dữ liệu ({cfg.get('data_source', 'mt5')}).")

    all_trades = []
    for name in cfg["assets"]:
        all_trades.extend(backtest_asset(name, asset_cfg(cfg, name), data_api))

    if all_trades:
        with (ROOT / "backtest_trades.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, list(all_trades[0]))
            writer.writeheader()
            writer.writerows(all_trades)


if __name__ == "__main__":
    main()
