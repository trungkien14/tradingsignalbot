"""Các slash command Discord: /status, /report, /news, /export, /entry."""
import time
from datetime import datetime
from typing import Optional

import discord
from discord import app_commands

from trading_bot.bot import storage
from trading_bot.bot.reports import build_report_embed
from trading_bot.config import VN, asset_cfg


def register_commands(bot, run_io):
    @bot.tree.command(name="status", description="Xem trạng thái bot, giá hiện tại và số lượt API")
    async def cmd_status(interaction: discord.Interaction):
        await interaction.response.defer()  # Discord chỉ chờ 3 giây, lấy giá có thể lâu hơn
        now = datetime.now(VN)
        today = now.date().isoformat()
        enabled_assets = [
            (name, asset_cfg(bot.cfg, name))
            for name in bot.cfg["assets"]
            if bot.cfg["assets"][name].get("enabled", True)
        ]
        await bot.prefetch_ticks(enabled_assets)

        opened, watching, done_today, weekend = [], [], [], []
        total_open_pnl, has_open_pnl = 0.0, False
        for name, acfg in enabled_assets:
            st = bot.asset_state(name)
            prov = bot.provider(acfg)
            t = None
            try:
                t = await run_io(prov.tick, acfg)
                if acfg.get("data_source", bot.cfg.get("data_source", "mt5")) == "mt5":
                    age = await run_io(prov.tick_age, acfg)
                else:
                    age = None if t is None else time.time() - t.time
                price_txt = f"`{t.bid}`" if t else "`không có`"
                if t and age is not None:
                    price_txt += f" *({max(0, age) / 60:.0f}p trước)*"
            except Exception:
                price_txt = "`lỗi giá`"
            open_trade = st.get("open")
            if open_trade and open_trade.get("followed") != "no":
                o = open_trade
                dir_txt = "▲ BUY" if o["direction"] == "BUY" else "▼ SELL"
                money, r_val = bot.calc_open_pnl(name, acfg, o, t, now=now)
                pnl_txt = ""
                if money is not None:
                    total_open_pnl += money
                    has_open_pnl = True
                    r_part = f" (`{r_val:+.2f}R`)" if r_val is not None else ""
                    pnl_txt = f" · `{money:+.2f} $`{r_part}"
                opened.append(
                    f"**{dir_txt} {name}** · Giá: {price_txt}{pnl_txt}\n"
                    f"└ Entry `{o['entry']}` · SL `{o['sl']}` · TP `{o['tp']}`"
                )
            elif not acfg.get("trade_weekends", False) and now.weekday() >= 5:
                weekend.append(f"**{name}**")
            elif st.get("day") == today:
                done_today.append(f"• **{name}**: {price_txt}")
            else:
                watching.append(f"• **{name}**: {price_txt}")

        color = 0x2ECC71 if opened else (0x3498DB if watching else 0x95A5A6)
        embed = discord.Embed(title="Trạng thái Bot", color=color)
        if opened:
            open_title = f"▸ Đang mở lệnh ({len(opened)})"
            if has_open_pnl:
                open_title += f" — Tạm tính: {total_open_pnl:+.2f} $"
            embed.add_field(name=open_title, value="\n".join(opened), inline=False)
        if watching:
            embed.add_field(name=f"▸ Đang canh tín hiệu ({len(watching)})", value="\n".join(watching), inline=False)
        if done_today:
            embed.add_field(name=f"▸ Đã xử lý hôm nay ({len(done_today)})", value="\n".join(done_today), inline=False)
        if weekend:
            embed.add_field(name=f"▸ Nghỉ cuối tuần ({len(weekend)})", value=", ".join(weekend), inline=False)

        footer_parts = [f"Cập nhật: {now:%H:%M %d/%m} VN"]
        if hasattr(bot.data, "daily_api_calls"):
            calls = bot.data.daily_api_calls()
            footer_parts.append(f"Twelve Data: {calls}/800 lượt ({calls / 800 * 100:.0f}%)")
        embed.set_footer(text="  •  ".join(footer_parts))
        await interaction.followup.send(embed=embed)

    @bot.tree.command(name="report", description="Tổng kết kết quả lý thuyết từ signals.csv")
    async def cmd_report(interaction: discord.Interaction):
        await interaction.response.send_message(
            embed=build_report_embed(storage.read_csv_rows()), ephemeral=True)

    @bot.tree.command(name="news", description="Xem lịch tin mạnh USD sắp tới")
    async def cmd_news(interaction: discord.Interaction):
        now_str = f"{datetime.now(VN):%Y-%m-%d %H:%M}"
        # chỉ lọc phần hiển thị; bộ chặn tín hiệu vẫn cần cả tin đã qua trong ngày
        manual = [x for x in bot.cfg.get("news", []) if x >= now_str[:len(x)]]
        auto = []
        for e in bot.auto_news:
            if e["time"] < now_str:
                continue
            title = e["title"]
            for short, full in (
                ("m/m", "(so với tháng trước)"),
                ("q/q", "(so với quý trước)"),
                ("y/y", "(so với cùng kỳ năm trước)"),
            ):
                title = title.replace(short, full)
            auto.append(f"`{e['time']}` {title}")
        parts = []
        if auto:
            parts.append("**Tin USD mạnh sắp tới (giờ VN):**\n" + "\n".join(auto[:15]))
        elif bot.news_fetched_day:
            parts.append("Không còn tin USD mạnh nào sắp tới trong tuần này.")
        else:
            parts.append("⚠️ Chưa tải được lịch tin USD tự động.")
        if manual:
            parts.append("**Tin thủ công (config.json):**\n" + ", ".join(f"`{x}`" for x in manual))
        await interaction.response.send_message("\n\n".join(parts))

    @bot.tree.command(name="export", description="Tải file signals.csv về máy")
    async def cmd_export(interaction: discord.Interaction):
        if not storage.CSV_FILE.exists():
            return await interaction.response.send_message("Chưa có file `signals.csv`.", ephemeral=True)
        await interaction.response.send_message(
            "📎 File `signals.csv` của bạn:", file=discord.File(storage.CSV_FILE), ephemeral=True)

    @bot.tree.command(name="entry", description="Cập nhật giá vào và lot thực tế cho lệnh đang mở")
    @app_commands.describe(
        symbol="Tên mã trong config (vd: GOLDmicro, BTCUSD, XRPUSD...)",
        price="Giá vào thực tế trên sàn (bỏ trống nếu giữ nguyên)",
        lot="Số lot thực tế đã vào (bỏ trống nếu giữ nguyên)",
    )
    async def cmd_entry(
        interaction: discord.Interaction,
        symbol: str,
        price: Optional[float] = None,
        lot: Optional[float] = None,
    ):
        ok, msg = bot.update_open_entry(symbol, price, lot)
        await interaction.response.send_message(msg, ephemeral=not ok)
        if ok:
            await bot.backup()

    @cmd_entry.autocomplete("symbol")
    async def cmd_entry_symbol_autocomplete(interaction: discord.Interaction, current: str):
        query = (current or "").strip().upper()
        opened, others = [], []
        for name, cfg in bot.cfg.get("assets", {}).items():
            if not cfg.get("enabled", True):
                continue
            if query and query not in name.upper():
                continue
            open_trade = bot.asset_state(name).get("open")
            if open_trade:
                label = f"{name} (đang mở {open_trade['direction']} @ {open_trade['entry']})"
                opened.append(app_commands.Choice(name=label[:100], value=name))
            else:
                others.append(app_commands.Choice(name=name, value=name))
        return (opened + others)[:25]
