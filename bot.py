"""Bot Discord CHỈ gửi tín hiệu (vàng, crypto). Chạy: python bot.py  |  Kiểm tra: python bot.py --check"""
import asyncio
import csv
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

import news_feed
from strategy import (HOUR, ROOT, VN, asset_cfg, at, check_signal_at, compute_indicators,
                      exit_time, find_breakout, get_range, load_config, make_rr_trade,
                      make_trade, news_day, news_time, pnl, pre_alert_reason, simulate,
                      trade_exit_time, trade_swap, trend_ok, valid_entry_limit)

STATE, CSV_FILE = ROOT / "state.json", ROOT / "signals.csv"
EMOJI_FOLLOW, EMOJI_SKIP = "✅", "❌"
FIELDS = ["date", "time", "symbol", "direction", "entry", "sl", "tp", "lot", "risk", "reward",
          "margin", "spread", "result", "exit_price", "exit_time", "pnl", "followed"]
log = logging.getLogger("bot")
# đúng 1 luồng: thư viện MT5 và cache/bộ đếm Twelve Data không bị gọi song song
_IO = ThreadPoolExecutor(max_workers=1)


async def run_io(fn, *args):
    """Chạy lời gọi chặn (HTTP, MT5) ngoài event loop để Discord vẫn được phục vụ."""
    return await asyncio.get_running_loop().run_in_executor(_IO, fn, *args)


def get_provider(cfg):
    source = cfg.get("data_source", "mt5")
    if source == "twelvedata":
        import twelvedata_data
        return twelvedata_data
    if source == "binance":
        import binance_data
        return binance_data
    import mt5_data
    return mt5_data


def load_state():
    if STATE.exists():
        raw = json.loads(STATE.read_text(encoding="utf-8"))
        if "assets" in raw:
            return raw
    return {"assets": {}}


def save_state(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, STATE)  # ghi nguyên tử: mất điện không làm hỏng file


def read_csv_rows():
    if not CSV_FILE.exists():
        return []
    with CSV_FILE.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _calc_stats(items):
    pnls = [float(x.get("pnl") or 0) for x in items]
    r_vals = [float(x["pnl"]) / float(x["risk"]) for x in items if float(x.get("risk") or 0) > 0]
    wins = sum(p > 0 for p in pnls)
    gross_win = sum(p for p in pnls if p > 0)
    gross_loss = abs(sum(p for p in pnls if p < 0))
    pf = f"{gross_win / gross_loss:.2f}" if gross_loss > 0 else ("∞" if gross_win > 0 else "0.00")
    equity = peak = max_dd = 0.0
    for p in pnls:
        equity += p
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    counts = Counter(x["result"] for x in items)
    ordered_keys = [k for k in ("TP", "SL", "TIME") if counts.get(k)]
    ordered_keys.extend(k for k in counts if k not in ("TP", "SL", "TIME"))
    return {
        "count": len(items),
        "win_rate": wins / len(items) * 100,
        "net_pnl": sum(pnls),
        "has_r": bool(r_vals),
        "r_sum": sum(r_vals),
        "pf": pf,
        "max_dd": max_dd,
        "counts_ordered": [(k, counts[k]) for k in ordered_keys],
    }


def _format_stats(label, items):
    s = _calc_stats(items)
    r_txt = f" (`{s['r_sum']:+.1f}R`)" if s["has_r"] else ""
    res_txt = " · ".join(f"{k} `{v}`" for k, v in s["counts_ordered"])
    return (
        f"**{label}** — {s['count']} lệnh | Thắng `{s['win_rate']:.1f}%` ({res_txt})\n"
        f"└ Lãi ròng `{s['net_pnl']:+.2f} $`{r_txt} · PF `{s['pf']}` · Max DD `{s['max_dd']:.2f} $`"
    )


def _group_closed_rows(rows):
    closed = [r for r in rows if r.get("result") in ("TP", "SL", "TIME")]
    if not closed:
        return [], []
    by_sym = {}
    for r in closed:
        by_sym.setdefault(r.get("symbol", "?"), []).append(r)
    groups = list(by_sym.items())
    if len(by_sym) > 1:
        groups.append(("TỔNG GỘP", closed))
    followed = [r for r in closed if r.get("followed") == "yes"]
    if followed:
        groups.append((f"ĐÃ THEO ({EMOJI_FOLLOW})", followed))
    return closed, groups


def summarize_rows(rows):
    closed, groups = _group_closed_rows(rows)
    if not closed:
        return "Chưa có lệnh nào đã kết thúc trong signals.csv."
    return "\n".join(_format_stats(label, items) for label, items in groups)


def build_report_embed(rows, title="Tổng kết tín hiệu"):
    closed, groups = _group_closed_rows(rows)
    if not closed:
        return discord.Embed(
            title=title,
            description="Chưa có lệnh nào đã kết thúc trong `signals.csv`.",
            color=0x95A5A6,
        )
    total_pnl = sum(float(x.get("pnl") or 0) for x in closed)
    color = 0x2ECC71 if total_pnl >= 0 else 0xE74C3C
    embed = discord.Embed(title=title, color=color)
    for label, items in groups:
        s = _calc_stats(items)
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


class Bot(discord.Client):
    def __init__(self, cfg, channel_id, data):
        super().__init__(intents=discord.Intents.default())
        self.cfg, self.channel_id, self.data = cfg, channel_id, data
        self.tree = app_commands.CommandTree(self)
        self.state = load_state()
        self.infos = {}
        self.problems = {}  # cảnh báo đang hiệu lực theo từng mã, tránh gửi lặp
        self.h1_hour = {}
        self.h1_cache = {}
        self.pre_alerted = {}
        self.tp_sl_checked = {}
        self.backup_id = os.getenv("DISCORD_BACKUP_CHANNEL_ID")  # trống = không sao lưu
        self.backup_ready = False  # chỉ bật sau khi khôi phục xong, tránh đè bản cũ
        self.backed_up = None
        self.auto_news = []
        self.news_fetched_day = None
        self.news_retry_at = None
        self.news_failures = 0
        self.api_warned_day = None
        default_poll = 300 if cfg.get("data_source", "mt5") == "twelvedata" else 15
        self.loop_step.change_interval(seconds=cfg.get("poll_seconds", default_poll))
        self._register_commands()

    def _register_commands(self):
        @self.tree.command(name="status", description="Xem trạng thái bot, giá hiện tại và số lượt API")
        async def cmd_status(interaction: discord.Interaction):
            await interaction.response.defer()  # Discord chỉ chờ 3 giây, lấy giá có thể lâu hơn
            now = datetime.now(VN)
            today = now.date().isoformat()
            enabled_assets = [
                (name, asset_cfg(self.cfg, name))
                for name in self.cfg["assets"]
                if self.cfg["assets"][name].get("enabled", True)
            ]
            await self._prefetch_ticks(enabled_assets)

            opened, watching, done_today, weekend = [], [], [], []
            total_open_pnl, has_open_pnl = 0.0, False
            for name, acfg in enabled_assets:
                st = self.asset_state(name)
                prov = self.provider(acfg)
                t = None
                try:
                    t = await run_io(prov.tick, acfg)
                    if acfg.get("data_source", self.cfg.get("data_source", "mt5")) == "mt5":
                        age = await run_io(prov.tick_age, acfg)
                    else:
                        age = None if t is None else time.time() - t.time
                    price_txt = f"`{t.bid}`" if t else "`không có`"
                    if t and age is not None:
                        price_txt += f" *({max(0, age) / 60:.0f}p trước)*"
                except Exception:
                    price_txt = "`lỗi giá`"
                if st.get("open"):
                    o = st["open"]
                    dir_txt = "▲ BUY" if o["direction"] == "BUY" else "▼ SELL"
                    money, r_val = self._open_trade_pnl(name, acfg, o, t, now=now)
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
            if hasattr(self.data, "daily_api_calls"):
                calls = self.data.daily_api_calls()
                footer_parts.append(f"Twelve Data: {calls}/800 lượt ({calls / 800 * 100:.0f}%)")
            embed.set_footer(text="  •  ".join(footer_parts))
            await interaction.followup.send(embed=embed)

        @self.tree.command(name="report", description="Tổng kết kết quả lý thuyết từ signals.csv")
        async def cmd_report(interaction: discord.Interaction):
            await interaction.response.send_message(
                embed=build_report_embed(read_csv_rows()), ephemeral=True)

        @self.tree.command(name="news", description="Xem lịch tin mạnh USD sắp tới")
        async def cmd_news(interaction: discord.Interaction):
            now = f"{datetime.now(VN):%Y-%m-%d %H:%M}"
            # chỉ lọc phần hiển thị; bộ chặn tín hiệu vẫn cần cả tin đã qua trong ngày
            manual = [x for x in self.cfg.get("news", []) if x >= now[:len(x)]]  # mục chỉ có ngày: giữ hết ngày đó
            auto = []
            for e in self.auto_news:
                if e["time"] < now:
                    continue
                title = e["title"]
                for short, full in (("m/m", "(so với tháng trước)"), ("q/q", "(so với quý trước)"),
                                    ("y/y", "(so với cùng kỳ năm trước)")):
                    title = title.replace(short, full)
                auto.append(f"`{e['time']}` {title}")
            parts = []
            if auto:
                parts.append("**Tin USD mạnh sắp tới (giờ VN):**\n" + "\n".join(auto[:15]))
            elif self.news_fetched_day:
                parts.append("Không còn tin USD mạnh nào sắp tới trong tuần này.")
            else:
                parts.append("⚠️ Chưa tải được lịch tin USD tự động.")
            if manual:
                parts.append("**Tin thủ công (config.json):**\n" + ", ".join(f"`{x}`" for x in manual))
            await interaction.response.send_message("\n\n".join(parts))

        @self.tree.command(name="export", description="Tải file signals.csv về máy")
        async def cmd_export(interaction: discord.Interaction):
            if not CSV_FILE.exists():
                return await interaction.response.send_message("Chưa có file `signals.csv`.", ephemeral=True)
            await interaction.response.send_message(
                "📎 File `signals.csv` của bạn:", file=discord.File(CSV_FILE), ephemeral=True)

    def asset_state(self, name):
        return self.state["assets"].setdefault(name, {"day": None, "open": None})

    async def _prefetch_ticks(self, assets):
        by_prov = {}
        for _, acfg in assets:
            prov = self.provider(acfg)
            if hasattr(prov, "prefetch_ticks"):
                by_prov.setdefault(prov, []).append(acfg)
        for prov, cfgs in by_prov.items():
            await run_io(prov.prefetch_ticks, cfgs)

    def _open_trade_pnl(self, name, acfg, trade, tick, now=None):
        if tick is None:
            return None, None
        exit_p = tick.bid if trade["direction"] == "BUY" else getattr(tick, "ask", tick.bid)
        if name in self.infos:
            ounces = acfg["lot"] * self.infos[name]["contract_size"]
        else:
            sl_dist = abs(trade["entry"] - trade["sl"])
            if not trade.get("risk") or sl_dist <= 0:
                return None, None
            ounces = float(trade["risk"]) / sl_dist
        swap = trade_swap(trade, acfg, now or datetime.now(VN), ounces)
        money = round(pnl(trade, exit_p, ounces) + swap, 2)
        risk = float(trade.get("risk") or 0)
        return money, (money / risk if risk > 0 else None)

    def provider(self, acfg):
        if acfg.get("data_source") == self.cfg.get("data_source"):
            return self.data
        return get_provider(acfg)

    def effective_cfg(self, acfg):
        extra = [e["time"] for e in self.auto_news]
        return {**acfg, "news": list(dict.fromkeys(acfg.get("news", []) + extra))}

    async def setup_hook(self):
        await self.tree.sync()
        self.loop_step.start()

    async def say(self, text=None, file_path=None, embed=None):
        channel = self.get_channel(self.channel_id) or await self.fetch_channel(self.channel_id)
        kw = {}
        if file_path and file_path.exists():
            kw["file"] = discord.File(file_path)
        if embed is not None:
            kw["embed"] = embed
        msg = await channel.send(text, **kw)
        log.info(text or (embed.title if embed else ""))
        return msg

    @tasks.loop(seconds=300)
    async def loop_step(self):
        try:
            await self.step(datetime.now(VN))
        except Exception:
            log.exception("Lỗi trong vòng lặp, thử lại ở chu kỳ sau")

    async def backup_channel(self):
        cid = int(self.backup_id)
        return self.get_channel(cid) or await self.fetch_channel(cid)

    async def restore(self):
        """Tải state.json, signals.csv mới nhất từ kênh sao lưu nếu máy chưa có (Render vừa restart)."""
        if not self.backup_id:
            return
        try:
            channel = await self.backup_channel()
            missing = {p.name: p for p in (STATE, CSV_FILE) if not p.exists()}
            async for msg in channel.history(limit=50):  # mới nhất trước
                if msg.author.id != self.user.id:
                    continue
                for att in msg.attachments:
                    path = missing.pop(att.filename, None)
                    if path:
                        tmp = path.with_suffix(".tmp")
                        tmp.write_bytes(await att.read())
                        os.replace(tmp, path)
            self.state = load_state()
            self.backup_ready = True
        except Exception:
            log.exception("Không khôi phục được bản sao lưu")
            await self.say("⚠️ Không khôi phục được bản sao lưu; tạm ngừng sao lưu để không đè bản cũ. "
                           "Kiểm tra quyền kênh rồi restart.")

    async def backup(self):
        """Gửi state.json, signals.csv lên kênh sao lưu khi nội dung thay đổi."""
        if not self.backup_ready:
            return
        try:
            files = [p for p in (STATE, CSV_FILE) if p.exists()]
            data = [p.read_bytes() for p in files]
            if not files or data == self.backed_up:
                return
            channel = await self.backup_channel()
            await channel.send("💾 Sao lưu", files=[discord.File(p) for p in files], silent=True)
            self.backed_up = data
            self.problems.pop("BACKUP", None)
        except Exception:
            log.warning("Sao lưu thất bại, thử lại ở chu kỳ sau", exc_info=True)
            await self.alert("BACKUP", "Sao lưu lên Discord thất bại. Kiểm tra quyền kênh sao lưu.")

    async def recover_today_state(self):
        """Nếu Render vừa restart mất state.json, đọc lại lịch sử kênh hôm nay để tránh gửi trùng."""
        today = datetime.now(VN).date()
        if any(self.asset_state(n).get("day") == today.isoformat() for n in self.cfg["assets"]):
            return
        try:
            channel = self.get_channel(self.channel_id) or await self.fetch_channel(self.channel_id)
            async for msg in channel.history(limit=40):
                if msg.author.id != self.user.id:
                    continue
                if msg.created_at.astimezone(VN).date() != today:
                    break
                for name in self.cfg["assets"]:
                    if re.search(rf"\b{re.escape(name)}\b", msg.content) and (
                        "🔔" in msg.content or "⏭️" in msg.content
                    ):
                        self.asset_state(name)["day"] = today.isoformat()
            save_state(self.state)
        except discord.Forbidden:
            log.warning("Bot chưa có quyền Read Message History để khôi phục trạng thái sau restart.")
        except Exception:
            log.exception("Không khôi phục được trạng thái từ lịch sử Discord")

    async def refresh_news(self, now):
        today = now.date().isoformat()
        if self.news_fetched_day == today or (self.news_retry_at and now < self.news_retry_at):
            return
        try:
            self.auto_news = await run_io(news_feed.fetch_usd_high_impact)
            self.news_fetched_day = today
            self.news_failures = 0
            await self.alert("NEWS", None)
            log.info("Đã tải %d tin USD mạnh tuần này", len(self.auto_news))
        except Exception:
            # không thử lại mỗi chu kỳ để feed khỏi chặn; tin đã tải trước đó vẫn giữ
            self.news_failures = getattr(self, "news_failures", 0) + 1
            self.news_retry_at = now + timedelta(minutes=30)
            log.warning("Không tải được lịch tin tự động, thử lại sau 30 phút", exc_info=True)
            if self.news_failures >= 3:
                await self.alert("NEWS", f"Tải lịch tin USD thất bại {self.news_failures} lần liên tiếp. Đang giữ lịch tin cũ.")

    @loop_step.before_loop
    async def wait_login(self):
        await self.wait_until_ready()
        await self.restore()
        await self.recover_today_state()
        await self.refresh_news(datetime.now(VN))
        names = ", ".join(n for n, c in self.cfg["assets"].items() if c.get("enabled", True))
        news_note = f" Đã tải {len(self.auto_news)} tin USD tuần này." if self.auto_news else ""
        await self.say(f"🤖 Bot tín hiệu đã chạy ({names}; không tự đặt lệnh).{news_note} Dùng `/status`, `/report`, `/news`, `/export`.")

    async def alert(self, key, problem):
        if problem != self.problems.get(key):
            await self.say(f"⚠️ [{key}] {problem}" if problem else f"✅ [{key}] Dữ liệu giá đã bình thường trở lại.")
            self.problems[key] = problem

    async def skip(self, name, day, reason):
        await self.say(f"⏭️ [{name}] {day:%d/%m/%Y}: bỏ qua, không có tín hiệu. Lý do: {reason}.")
        self.asset_state(name)["day"] = day.isoformat()
        save_state(self.state)

    def update_followed_csv(self, symbol, day_iso, followed):
        if not CSV_FILE.exists():
            return
        try:
            rows = read_csv_rows()
            changed = False
            for r in rows:
                if r.get("symbol") == symbol and r.get("date") == day_iso:
                    r["followed"] = followed
                    changed = True
            if not changed:
                return
            tmp = CSV_FILE.with_suffix(".tmp")
            with tmp.open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, FIELDS, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
            os.replace(tmp, CSV_FILE)
        except OSError:
            log.exception("Không cập nhật được followed trong signals.csv")

    async def on_raw_reaction_add(self, payload):
        if self.user and payload.user_id == self.user.id:
            return
        if payload.channel_id != self.channel_id:
            return
        emoji = str(payload.emoji)
        if emoji not in (EMOJI_FOLLOW, EMOJI_SKIP):
            return
        sig_msgs = self.state.get("signal_msgs", {})
        info = sig_msgs.get(str(payload.message_id))
        if not info:
            return
        followed = "yes" if emoji == EMOJI_FOLLOW else "no"
        if info.get("followed") == followed:
            return
        info["followed"] = followed
        sym = info["symbol"]
        open_trade = self.asset_state(sym).get("open")
        if open_trade and open_trade.get("sent") == info.get("sent"):
            open_trade["followed"] = followed
        save_state(self.state)
        self.update_followed_csv(sym, info["date"], followed)
        await self.say(f"{emoji} [{sym}] Đã ghi nhận: **{'Có theo' if followed == 'yes' else 'Bỏ qua'}** lệnh {info['date']}.")
        await self.backup()

    def write_row(self, row):
        try:
            new = not CSV_FILE.exists()
            if not new:
                with CSV_FILE.open("r", newline="", encoding="utf-8-sig") as f:
                    header = next(csv.reader(f), [])
                if header != FIELDS:
                    rows = read_csv_rows()
                    tmp = CSV_FILE.with_suffix(".tmp")
                    with tmp.open("w", newline="", encoding="utf-8-sig") as f:
                        writer = csv.DictWriter(f, FIELDS, extrasaction="ignore")
                        writer.writeheader()
                        writer.writerows(rows)
                    os.replace(tmp, CSV_FILE)
            with CSV_FILE.open("a", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, FIELDS, extrasaction="ignore")
                if new:
                    writer.writeheader()
                writer.writerow(row)
            return True
        except OSError:
            log.exception("Không ghi được signals.csv (đang mở bằng Excel?): %s", row)
            return False

    async def maybe_weekly_report(self, now):
        week_key = f"{now:%G-W%V}"
        if now.weekday() != 6 or now.hour < 21 or self.state.get("last_weekly_report") == week_key:
            return
        rows = read_csv_rows()
        cutoff = (now.date() - timedelta(days=7)).isoformat()
        recent = [r for r in rows if r.get("date", "") >= cutoff]
        embed = build_report_embed(recent, title=f"Tổng kết tuần ({week_key})")
        await self.say(embed=embed, file_path=CSV_FILE)
        self.state["last_weekly_report"] = week_key
        save_state(self.state)

    async def check_health(self, now):
        if hasattr(self.data, "daily_api_calls"):
            calls = self.data.daily_api_calls()
            limit = 800
            today = now.date().isoformat()
            if calls >= int(limit * 0.85) and self.api_warned_day != today:
                self.api_warned_day = today
                await self.say(f"⚠️ [API] Twelve Data đã dùng `{calls} / {limit}` lượt hôm nay (gần chạm giới hạn ngày).")

    async def step(self, now):
        await self.refresh_news(now)
        await self.maybe_weekly_report(now)
        await self.check_health(now)
        if not await run_io(self.data.connected):
            msg = ("Mất kết nối Twelve Data API (kiểm tra TWELVEDATA_API_KEY)."
                   if self.cfg.get("data_source", "mt5") == "twelvedata"
                   else "MT5 mất kết nối. Mở terminal và kiểm tra mạng.")
            return await self.alert("SYSTEM", msg)
        await self.alert("SYSTEM", None)
        enabled = [
            (name, self.effective_cfg(asset_cfg(self.cfg, name)))
            for name in self.cfg["assets"]
            if self.cfg["assets"][name].get("enabled", True)
        ]
        if isinstance(self, Bot):
            await self._prefetch_ticks(enabled)
        for name, acfg in enabled:
            problem = None
            try:
                await self.step_asset(name, acfg, now)
            except Exception as exc:
                log.exception("[%s] Lỗi khi xử lý, thử lại ở chu kỳ sau", name)
                # chỉ gửi tên lỗi: nội dung lỗi HTTP chứa URL kèm API key
                problem = f"Lỗi khi xử lý ({type(exc).__name__}), thử lại ở chu kỳ sau. Xem log."
            # khóa riêng để không đè cảnh báo giá cũ của cùng mã
            await self.alert(f"{name} API", problem)
            await self.backup()  # sau từng mã để thu hẹp khoảng mất dữ liệu

    async def maybe_pre_alert(self, name, acfg, now, rng=None):
        is_h4 = acfg.get("timeframe") == "4h"
        if now.minute < 50 or (is_h4 and now.hour % 4 != 3):
            return
        key = (now.date().isoformat(), now.hour)
        if self.pre_alerted.get(name) == key:
            return
        bars = self.h1_cache.get(name)
        t = await run_io(self.provider(acfg).tick, acfg)
        if not bars or t is None:
            return
        reason = pre_alert_reason(bars, t.bid, acfg, rng=rng)
        if reason:
            self.pre_alerted[name] = key
            tf_lbl = "H4" if is_h4 else "H1"
            await self.say(f"👀 [{name}] Chuẩn bị đóng nến {tf_lbl} ({(now.hour + 1) % 24:02d}:00): {reason}.")

    async def step_asset(self, name, acfg, now):
        st = self.asset_state(name)
        trade = st["open"]
        # 1) Nhắc đóng lệnh: làm trước
        if trade:
            end = trade_exit_time(trade, acfg)
            if now >= end and not trade.get("reminded"):
                await self.say(f"⏰ [{name}] Đến giờ đóng lệnh ({end:%H:%M %d/%m}). Nếu bạn còn giữ lệnh "
                               f"{trade['direction']}, hãy tự đóng ngay.")
                trade["reminded"] = True
                save_state(self.state)
        prov = self.provider(acfg)
        # 2) Xác minh thông số mã
        if name not in self.infos:
            info, errors = await run_io(prov.verify, acfg)
            if errors:
                return await self.alert(name, "Không phát tín hiệu: " + "; ".join(errors))
            self.infos[name] = info
        # 3) Ghi kết quả (lý thuyết): chạm TP/SL hoặc đã hết giờ
        if trade:
            await self.resolve(name, acfg, trade, now)
        # ngoài giờ kiểm tra giá: xóa cảnh báo trong im lặng, không báo "đã bình thường"
        if not acfg.get("trade_weekends", False) and now.weekday() >= 5:
            self.problems.pop(name, None)
            return
        # 4) Dữ liệu cũ (chỉ kiểm tra trong giờ giao dịch)
        day = now.date()
        if at(day, "08:00") <= now < exit_time(day, acfg):
            age = await run_io(prov.tick_age, acfg)
            if age is None or age > acfg["max_tick_age_seconds"]:
                return await self.alert(name, "Dữ liệu giá bị cũ (hoặc thị trường nghỉ lễ). Không tin giá lúc này.")
            if age < -120:
                return await self.alert(name, "Giờ server lệch: kiểm tra server_time trong config.json và đồng hồ máy.")
            await self.alert(name, None)
        else:
            self.problems.pop(name, None)
        # 5) Tín hiệu
        strat = acfg.get("strategy", "asian_range")
        if st["day"] == day.isoformat() or st["open"] is not None:
            return
        if news_day(day, acfg):
            return await self.skip(name, day, "ngày có tin trong danh sách")
        tf = acfg.get("timeframe", "1h")
        tf_bucket = now.hour // 4 if tf == "4h" else now.hour
        if self.h1_hour.get(name) == tf_bucket and now.minute >= 10:
            rng = get_range(self.h1_cache.get(name, [])) if strat == "asian_range" else None
            await self.maybe_pre_alert(name, acfg, now, rng=rng)
            return

        if strat == "asian_range":
            if now < at(day, "13:00"):
                return
            trend_mode = acfg.get("trend_filter")
            fetch_start = now - timedelta(days=60) if trend_mode else at(day, "08:00")
            h1_all = await run_io(prov.closed_h1, acfg, fetch_start, now)
            self.h1_hour[name] = now.hour
            self.h1_cache[name] = h1_all
            h1 = [b for b in h1_all if b["t"] >= at(day, "08:00")] if trend_mode else h1_all
            rng = get_range(h1)
            found = find_breakout(h1, *rng, acfg) if rng else None
            trend_blocked = False
            if found and trend_mode:
                bar, direction = found
                idx = next((i for i, b in enumerate(h1_all) if b["t"] == bar["t"]), None)
                if idx is None or not trend_ok(direction, h1_all, idx, compute_indicators(h1_all), trend_mode):
                    found = None
                    trend_blocked = True
            if not found:
                last = min(at(day, "22:00"), exit_time(day, acfg))
                if now >= last + timedelta(minutes=2):
                    reason = ("ngược xu hướng chính" if trend_blocked
                              else "không có nến H1 đóng ngoài range" if rng
                              else "thiếu nến 08:00-12:00")
                    await self.skip(name, day, reason)
                else:
                    await self.maybe_pre_alert(name, acfg, now, rng=rng)
                return
            bar, direction = found
            closed_at = bar["t"] + HOUR
            if now - closed_at > timedelta(minutes=acfg["max_signal_delay_minutes"]):
                return await self.skip(name, day, f"nến phá range đóng lúc {closed_at:%H:%M}, bot đã lỡ tín hiệu")
            if news_time(closed_at, acfg):
                return await self.skip(name, day, "tín hiệu trùng khung giờ tin")
            tick = await run_io(prov.tick, acfg)
            if tick is None:
                return
            new, reason = make_trade(direction, tick.ask if direction == "BUY" else tick.bid, *rng, acfg)
        else:
            # EMA200 cần lịch sử dài để khớp backtest; H1 lấy 60 ngày, H4 lấy 240 ngày
            if tf == "4h":
                h1 = await run_io(prov.closed_bars, acfg, "4h", now - timedelta(days=240), now)
                bar_delta = timedelta(hours=4)
            else:
                h1 = await run_io(prov.closed_h1, acfg, now - timedelta(days=60), now)
                bar_delta = HOUR
            self.h1_hour[name] = tf_bucket
            self.h1_cache[name] = h1
            if len(h1) < 205:
                return
            bar = h1[-1]
            closed_at = bar["t"] + bar_delta
            if now - closed_at > timedelta(minutes=acfg["max_signal_delay_minutes"]):
                await self.maybe_pre_alert(name, acfg, now)
                return
            sig = check_signal_at(h1, len(h1) - 1, compute_indicators(h1), acfg)
            if not sig:
                await self.maybe_pre_alert(name, acfg, now)
                return
            if news_time(closed_at, acfg):
                return await self.skip(name, day, "tín hiệu trùng khung giờ tin")
            tick = await run_io(prov.tick, acfg)
            if tick is None:
                return
            direction, sl_mult, atr_val = sig
            entry = tick.ask if direction == "BUY" else tick.bid
            sl_price = entry - sl_mult * atr_val if direction == "BUY" else entry + sl_mult * atr_val
            new, reason = make_rr_trade(direction, entry, sl_price, acfg)

        if reason:
            return await self.skip(name, day, reason)
        ounces = acfg["lot"] * self.infos[name]["contract_size"]
        margin = await run_io(prov.margin, acfg, direction, new["entry"])
        digits = acfg.get("digits", 2)
        new.update(date=day.isoformat(), time=f"{now:%H:%M:%S}", symbol=name, lot=acfg["lot"],
                   risk=round(abs(new["entry"] - new["sl"]) * ounces, 2),
                   reward=round(abs(new["tp"] - new["entry"]) * ounces, 2),
                   margin=None if margin is None else round(margin, 2),
                   spread=round(tick.ask - tick.bid, digits), result="OPEN", sent=now.isoformat())
        min_rr = acfg.get("min_entry_rr", 1.0)
        limit_op = "<=" if direction == "BUY" else ">="
        limit_price = valid_entry_limit(new, min_rr, digits)
        msg = await self.say(
            f"🔔 **{direction} {name}**\nEntry: {new['entry']}\n"
            f"Vùng vào hợp lệ: {limit_op} {limit_price} (R:R >= {min_rr:.1f})\n"
            f"SL: {new['sl']}\n"
            f"TP: {new['tp']}\nLot tham khảo: {acfg['lot']}\nRủi ro: {new['risk']} $ | Lãi: {new['reward']} $\n"
            f"Lúc: {now:%H:%M %d/%m/%Y} (giờ VN)\nBạn tự quyết định có vào lệnh hay không.\n"
            f"React {EMOJI_FOLLOW} nếu theo lệnh, {EMOJI_SKIP} nếu bỏ qua.")
        if msg is not None:
            new["msg_id"] = msg.id
            sig_msgs = self.state.setdefault("signal_msgs", {})
            sig_msgs[str(msg.id)] = {"symbol": name, "date": day.isoformat(), "sent": new["sent"], "followed": None}
            if len(sig_msgs) > 50:
                for old_id in list(sig_msgs)[:-50]:
                    sig_msgs.pop(old_id, None)
            for emoji in (EMOJI_FOLLOW, EMOJI_SKIP):
                try:
                    await msg.add_reaction(emoji)
                except Exception:
                    log.warning("Không gắn được reaction %s cho %s", emoji, name)
        st["day"] = day.isoformat()
        st["open"] = new
        save_state(self.state)
        if not self.write_row(new):
            await self.say("⚠️ Không ghi được signals.csv. Hãy đóng Excel.")

    async def resolve(self, name, acfg, trade, now):
        """TP/SL/TIME tính từ nến M1; không phải kết quả lệnh thật của bạn."""
        end = trade_exit_time(trade, acfg)
        sent = datetime.fromisoformat(trade["sent"])
        hour = (now.date(), now.hour)
        if now < end and self.tp_sl_checked.get(name) == hour:
            return  # trước giờ thoát chỉ dò TP/SL mỗi giờ một lần để tiết kiệm lượt API
        prov = self.provider(acfg)
        m1 = await run_io(prov.bars, acfg, prov.M1, sent, min(now, end))
        result = simulate(trade, m1)
        self.tp_sl_checked[name] = hour
        if result is None or (result[0] == "TIME" and now < end):
            return  # chưa có nến M1 hoặc lệnh còn đang chạy
        kind, price, when = result
        ounces = acfg["lot"] * self.infos[name]["contract_size"]
        money = round(pnl(trade, price, ounces) + trade_swap(trade, acfg, when, ounces), 2)
        row = {**trade, "result": kind, "exit_price": round(price, acfg.get("digits", 2)),
               "exit_time": f"{when:%Y-%m-%d %H:%M}", "pnl": money}
        if self.write_row(row):
            self.asset_state(name)["open"] = None
            save_state(self.state)
            await self.say(f"📒 [{name}] Kết quả lý thuyết {trade['date']}: {kind}, {money:+.2f} $")


def check(cfg, data):
    ok = subprocess.run([sys.executable, "-m", "unittest", "-v"], cwd=ROOT).returncode == 0
    if not data.connected():
        sys.exit(f"LỖI: chưa kết nối được nguồn dữ liệu ({cfg.get('data_source', 'mt5')}).")
    all_errors = []
    checked_sources = {cfg.get("data_source", "mt5")}
    for name in cfg["assets"]:
        acfg = asset_cfg(cfg, name)
        if not acfg.get("enabled", True):
            print(f"[{name}] Đang tắt (enabled=false), bỏ qua.")
            continue
        prov = data if acfg.get("data_source") == cfg.get("data_source") else get_provider(acfg)
        src = acfg.get("data_source", "mt5")
        if src not in checked_sources:
            checked_sources.add(src)
            if not prov.connected():
                all_errors.append(f"{name}: chưa kết nối được nguồn dữ liệu ({src})")
                continue
        info, errors = prov.verify(acfg)
        age = prov.tick_age(acfg)
        print(f"[{name}] ({src}) Thông số:", info, "| Tuổi giá (giây):", None if age is None else round(age))
        all_errors.extend(f"{name}: {e}" for e in errors)
    sys.exit("LỖI: " + "; ".join(all_errors) if all_errors else 0 if ok else "LỖI: unit test hỏng")


def start_health_server():
    port = os.getenv("PORT")
    if not port:
        return

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    threading.Thread(target=HTTPServer(("0.0.0.0", int(port)), Handler).serve_forever, daemon=True).start()


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # console Windows
    load_dotenv(ROOT / ".env")
    cfg = load_config()
    data = get_provider(cfg)
    if "--check" in sys.argv:
        check(cfg, data)
    token, channel = os.getenv("DISCORD_TOKEN"), os.getenv("DISCORD_CHANNEL_ID")
    if not (token and channel):
        sys.exit("Thiếu DISCORD_TOKEN hoặc DISCORD_CHANNEL_ID trong file .env")
    start_health_server()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(ROOT / "bot.log", encoding="utf-8")])
    Bot(cfg, int(channel), data).run(token, log_handler=None)


if __name__ == "__main__":
    main()
