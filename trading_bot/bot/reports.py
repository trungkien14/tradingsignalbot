"""Tính toán thống kê và tạo báo cáo Discord Embed từ signals.csv."""
from collections import Counter

import discord

EMOJI_FOLLOW, EMOJI_SKIP = "✅", "❌"


def calc_stats(items):
    pnls = [float(x.get("pnl") or 0) for x in items]
    r_vals = [float(x["pnl"]) / float(x["risk"]) for x in items if float(x.get("risk") or 0) > 0]
    wins = sum(p > 0 for p in pnls)
    gross_win = sum(p for p in pnls if p > 0)
    gross_loss = abs(sum(p for p in pnls if p < 0))
    total, peak, max_dd = 0.0, 0.0, 0.0
    for p in pnls:
        total += p
        peak = max(peak, total)
        max_dd = max(max_dd, peak - total)
    pf = f"{gross_win / gross_loss:.2f}" if gross_loss > 0 else ("∞" if gross_win > 0 else "0.00")
    counts = Counter(x["result"] for x in items)
    ordered = [(k, counts[k]) for k in ("TP", "SL", "TIME") if counts.get(k)]
    return {
        "count": len(items),
        "win_rate": wins / len(items) * 100,
        "counts_ordered": ordered,
        "net_pnl": sum(pnls),
        "r_sum": sum(r_vals),
        "has_r": bool(r_vals),
        "pf": pf,
        "max_dd": max_dd,
    }


def group_closed_rows(rows):
    closed = [r for r in rows if r.get("result") not in ("", "OPEN", None)]
    if not closed:
        return closed, []
    by_sym = {}
    for r in closed:
        by_sym.setdefault(r["symbol"], []).append(r)
    groups = list(by_sym.items())
    if len(by_sym) > 1:
        groups.append(("TỔNG GỘP", closed))
    followed = [r for r in closed if r.get("followed") == "yes"]
    if followed:
        groups.append((f"ĐÃ THEO ({EMOJI_FOLLOW})", followed))
    return closed, groups


def summarize_rows(rows):
    closed, groups = group_closed_rows(rows)
    if not closed:
        return "Chưa có lệnh nào đã kết thúc trong signals.csv."
    lines = []
    for label, items in groups:
        s = calc_stats(items)
        r_txt = f" (`{s['r_sum']:+.1f}R`)" if s["has_r"] else ""
        res_txt = ", ".join(f"{k}: {v}" for k, v in s["counts_ordered"])
        lines.append(
            f"**{label}**: {s['count']} lệnh | Thắng {s['win_rate']:.1f}% ({res_txt})\n"
            f"└ Lãi ròng `{s['net_pnl']:+.2f} $`{r_txt} · PF `{s['pf']}` · Max DD `{s['max_dd']:.2f} $`"
        )
    return "\n".join(lines)


def build_report_embed(rows, title="Tổng kết tín hiệu"):
    closed, groups = group_closed_rows(rows)
    if not closed:
        return discord.Embed(
            title=title,
            description="Chưa có lệnh nào đã kết thúc trong `signals.csv`.",
            color=0x95A5A6,
        )
    total_pnl = sum(float(x.get("pnl") or 0) for x in closed)
    embed = discord.Embed(title=title, color=0x2ECC71 if total_pnl >= 0 else 0xE74C3C)
    for label, items in groups:
        s = calc_stats(items)
        display_label = "ĐÃ THEO" if label.startswith("ĐÃ THEO") else label
        r_txt = f" (`{s['r_sum']:+.1f}R`)" if s["has_r"] else ""
        res_txt = " · ".join(f"{k}: **{v}**" for k, v in s["counts_ordered"])
        embed.add_field(
            name=f"▸ {display_label} ({s['count']} lệnh)",
            value=(
                f"Thắng: **{s['win_rate']:.1f}%** · {res_txt}\n"
                f"Lãi ròng: `{s['net_pnl']:+.2f} $`{r_txt} · PF: `{s['pf']}` · Max DD: `{s['max_dd']:.2f} $`"
            ),
            inline=False,
        )
    embed.set_footer(text=f"Tổng số lệnh đã đóng: {len(closed)}")
    return embed
