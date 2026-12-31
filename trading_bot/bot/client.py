"""Vòng lặp Discord Bot, kiểm tra tín hiệu và chạy CLI."""
import asyncio
import logging
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from trading_bot.bot import storage
from trading_bot.bot.commands import register_commands
from trading_bot.bot.reports import EMOJI_FOLLOW, EMOJI_SKIP, build_report_embed
from trading_bot.config import HOUR, ROOT, VN, asset_cfg, at, exit_time, load_config
from trading_bot.providers import get_provider, news as news_feed
from trading_bot.strategy import (
    check_signal_at,
    compute_indicators,
    find_breakout,
    get_range,
    make_rr_trade,
    make_trade,
    news_day,
    news_time,
    pnl,
    pre_alert_reason,
    simulate,
    trade_exit_time,
    trade_swap,
    trend_ok,
    valid_entry_limit,
)

log = logging.getLogger("bot")
# đúng 1 luồng: thư viện MT5 và cache/bộ đếm Twelve Data không bị gọi song song
_IO = ThreadPoolExecutor(max_workers=1)


async def run_io(fn, *args):
    """Chạy lời gọi chặn (HTTP, MT5) ngoài event loop để Discord vẫn được phục vụ."""
    return await asyncio.get_running_loop().run_in_executor(_IO, fn, *args)


class SignalBot(discord.Client):
    def __init__(self, cfg, channel_id, data):
        super().__init__(intents=discord.Intents.default())
        self.cfg, self.channel_id, self.data = cfg, channel_id, data
        self.tree = app_commands.CommandTree(self)
        self.state = storage.load_state()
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
        self._commands_synced = False
        default_poll = 300 if cfg.get("data_source", "mt5") == "twelvedata" else 15
        self.loop_step.change_interval(seconds=cfg.get("poll_seconds", default_poll))
        register_commands(self, run_io)

    def asset_state(self, name):
        return self.state["assets"].setdefault(name, {"day": None, "open": None})

    async def prefetch_ticks(self, assets):
        by_prov = {}
        for _, acfg in assets:
            prov = self.provider(acfg)
            if hasattr(prov, "prefetch_ticks"):
                by_prov.setdefault(prov, []).append(acfg)
        for prov, cfgs in by_prov.items():
            await run_io(prov.prefetch_ticks, cfgs)

    def calc_open_pnl(self, name, acfg, trade, tick, now=None):
        if tick is None:
            return None, None
        exit_p = tick.bid if trade["direction"] == "BUY" else getattr(tick, "ask", tick.bid)
        if name in self.infos:
            ounces = float(trade.get("lot", acfg["lot"])) * self.infos[name]["contract_size"]
        else:
            sl_dist = abs(trade["entry"] - trade["sl"])
            if not trade.get("risk") or sl_dist <= 0:
                return None, None
            ounces = float(trade["risk"]) / sl_dist
        swap = trade_swap(trade, acfg, now or datetime.now(VN), ounces)
        money = round(pnl(trade, exit_p, ounces) + swap, 2)
        risk = float(trade.get("risk") or 0)
        return money, (money / risk if risk > 0 else None)

    def update_open_entry(self, symbol, new_entry=None, new_lot=None):
        """Cập nhật giá vào và/hoặc lot thực tế cho lệnh đang mở và tính lại risk/reward."""
        key = symbol.strip().upper()
        matched = next((k for k in self.cfg["assets"] if k.upper() == key), None)
        if matched is None:
            return False, f"Không tìm thấy mã `{symbol}` trong `config.json`."
        trade = self.asset_state(matched).get("open")
        if not trade:
            return False, f"Không có lệnh nào đang mở cho **{matched}**."
        if new_entry is None and new_lot is None:
            return False, "Cần nhập ít nhất giá vào (`price`) hoặc `lot` cần cập nhật."
        acfg = asset_cfg(self.cfg, matched)
        sl, tp = float(trade["sl"]), float(trade["tp"])
        old_entry = float(trade["entry"])
        entry = old_entry
        if new_entry is not None:
            if new_entry <= 0:
                return False, "Giá vào phải lớn hơn 0."
            digits = acfg.get("digits", 2)
            entry = round(float(new_entry), digits)
            if trade["direction"] == "BUY" and not (sl < entry < tp):
                return False, f"Lệnh BUY **{matched}** cần SL (`{sl}`) < Entry (`{entry}`) < TP (`{tp}`)."
            if trade["direction"] == "SELL" and not (tp < entry < sl):
                return False, f"Lệnh SELL **{matched}** cần TP (`{tp}`) < Entry (`{entry}`) < SL (`{sl}`)."

        old_lot = float(trade.get("lot", acfg["lot"]))
        lot = old_lot
        if new_lot is not None:
            if new_lot <= 0:
                return False, "Lot phải lớn hơn 0."
            lot = round(float(new_lot), 8)

        contract = self.infos[matched]["contract_size"] if matched in self.infos else acfg.get("contract_size", 1)
        ounces = lot * contract
        trade["entry"] = entry
        trade["lot"] = lot
        trade["risk"] = round(abs(entry - sl) * ounces, 2)
        trade["reward"] = round(abs(tp - entry) * ounces, 2)
        storage.save_state(self.state)
        storage.update_csv_rows(
            lambda r: r.get("symbol") == matched and r.get("date") == trade.get("date") and r.get("result") == "OPEN",
            {"entry": entry, "lot": lot, "risk": trade["risk"], "reward": trade["reward"]},
        )
        changes = []
        if new_entry is not None:
            changes.append(f"Entry: `{old_entry}` → `{entry}`")
        if new_lot is not None:
            changes.append(f"Lot: `{old_lot}` → `{lot}`")
        return True, (
            f"✅ [{matched}] Đã cập nhật " + " | ".join(changes) + "\n"
            f"Rủi ro: `{trade['risk']} $` | Lãi kỳ vọng: `{trade['reward']} $`"
        )

    def provider(self, acfg):
        if acfg.get("data_source") == self.cfg.get("data_source"):
            return self.data
        return get_provider(acfg)

    def effective_cfg(self, acfg):
        extra = [e["time"] for e in self.auto_news]
        return {**acfg, "news": list(dict.fromkeys(acfg.get("news", []) + extra))}

    async def setup_hook(self):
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
            missing = {p.name: p for p in (storage.STATE_FILE, storage.CSV_FILE) if not p.exists()}
            async for msg in channel.history(limit=50):  # mới nhất trước
                if msg.author.id != self.user.id:
                    continue
                for att in msg.attachments:
                    path = missing.pop(att.filename, None)
                    if path:
                        tmp = path.with_suffix(".tmp")
                        tmp.write_bytes(await att.read())
                        os.replace(tmp, path)
            self.state = storage.load_state()
            self.backup_ready = True
        except Exception:
            log.exception("Không khôi phục được bản sao lưu")
            await self.say(
                "⚠️ Không khôi phục được bản sao lưu; tạm ngừng sao lưu để không đè bản cũ. "
                "Kiểm tra quyền kênh rồi restart."
            )

    async def backup(self):
        """Gửi state.json, signals.csv lên kênh sao lưu khi nội dung thay đổi."""
        if not self.backup_ready:
            return
        try:
            files = [p for p in (storage.STATE_FILE, storage.CSV_FILE) if p.exists()]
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
            storage.save_state(self.state)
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
            self.news_failures = getattr(self, "news_failures", 0) + 1
            self.news_retry_at = now + timedelta(minutes=30)
            log.warning("Không tải được lịch tin tự động (lần %d), thử lại sau 30 phút", self.news_failures)
            if self.news_failures >= 3:
                await self.alert("NEWS", f"Không tải được lịch tin USD ({self.news_failures} lần liên tiếp). Thử lại sau 30 phút.")

    async def _sync_guild_commands(self):
        if self._commands_synced:
            return
        try:
            channel = self.get_channel(self.channel_id) or await self.fetch_channel(self.channel_id)
            guild = getattr(channel, "guild", None)
            if guild is not None:
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                self.tree.clear_commands(guild=None)
            await self.tree.sync()
            self._commands_synced = True
        except Exception:
            log.warning("Không đồng bộ được slash command", exc_info=True)

    async def on_ready(self):
        await self._sync_guild_commands()
        await self.restore()
        await self.recover_today_state()
        await self.refresh_news(datetime.now(VN))
        log.info("Bot đã bật: %s", self.user)
        await self.say(f"🤖 Bot đã bật ({datetime.now(VN):%H:%M %d/%m/%Y} giờ VN). Gõ `/status` để kiểm tra.")
        await self.backup()

    def update_followed_csv(self, symbol, day_iso, followed):
        storage.update_csv_rows(
            lambda r: r.get("symbol") == symbol and r.get("date") == day_iso,
            {"followed": followed},
        )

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
        storage.save_state(self.state)
        self.update_followed_csv(sym, info["date"], followed)
        await self.say(f"{emoji} [{sym}] Đã ghi nhận: **{'Có theo' if followed == 'yes' else 'Bỏ qua'}** lệnh {info['date']}.")
        await self.backup()

    async def maybe_weekly_report(self, now):
        week_key = f"{now:%G-W%V}"
        if now.weekday() != 6 or now.hour < 21 or self.state.get("last_weekly_report") == week_key:
            return
        rows = storage.read_csv_rows()
        cutoff = (now.date() - timedelta(days=7)).isoformat()
        recent = [r for r in rows if r.get("date", "") >= cutoff]
        embed = build_report_embed(recent, title=f"Tổng kết tuần ({week_key})")
        await self.say(embed=embed, file_path=storage.CSV_FILE)
        self.state["last_weekly_report"] = week_key
        storage.save_state(self.state)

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
            msg = (
                "Mất kết nối Twelve Data API (kiểm tra TWELVEDATA_API_KEY)."
                if self.cfg.get("data_source", "mt5") == "twelvedata"
                else "MT5 mất kết nối. Mở terminal và kiểm tra mạng."
            )
            return await self.alert("SYSTEM", msg)
        await self.alert("SYSTEM", None)
        enabled = [
            (name, self.effective_cfg(asset_cfg(self.cfg, name)))
            for name in self.cfg["assets"]
            if self.cfg["assets"][name].get("enabled", True)
        ]
        if isinstance(self, SignalBot):
            await self.prefetch_ticks(enabled)
        for name, acfg in enabled:
            problem = None
            try:
                await self.step_asset(name, acfg, now)
            except Exception as exc:
                log.exception("[%s] Lỗi khi xử lý, thử lại ở chu kỳ sau", name)
                problem = f"Lỗi khi xử lý ({type(exc).__name__}), thử lại ở chu kỳ sau. Xem log."
            await self.alert(f"{name} API", problem)
            await self.backup()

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
        if trade:
            end = trade_exit_time(trade, acfg)
            if now >= end and not trade.get("reminded"):
                await self.say(
                    f"⏰ [{name}] Đến giờ đóng lệnh ({end:%H:%M %d/%m}). Nếu bạn còn giữ lệnh "
                    f"{trade['direction']}, hãy tự đóng ngay."
                )
                trade["reminded"] = True
                storage.save_state(self.state)
        prov = self.provider(acfg)
        if name not in self.infos:
            info, errors = await run_io(prov.verify, acfg)
            if errors:
                return await self.alert(name, "Không phát tín hiệu: " + "; ".join(errors))
            self.infos[name] = info
        if trade:
            await self.resolve(name, acfg, trade, now)
        if not acfg.get("trade_weekends", False) and now.weekday() >= 5:
            self.problems.pop(name, None)
            return
        day = now.date()
        if at(day, "08:00") <= now < exit_time(day, acfg):
            age = await run_io(prov.tick_age, acfg)
            if age is None or age > acfg["max_tick_age_seconds"]:
                return await self.alert(name, f"Giá bị đứng (tuổi {age:.0f}s)." if age else "Không có giá từ sàn.")
            if age < -120:
                return await self.alert(name, f"Lệch giờ server ({age:.0f}s). Kiểm tra server_time trong config.json.")
            await self.alert(name, None)
        else:
            self.problems.pop(name, None)
        if st["day"] == day.isoformat() or st["open"] is not None:
            return
        if news_day(day, acfg):
            return await self.skip(name, day, "ngày có tin mạnh trong config")
        strat = acfg.get("strategy", "asian_range")
        if strat == "asian_range" and not (at(day, "13:00") <= now < min(at(day, "22:00"), exit_time(day, acfg))):
            return
        tf = acfg.get("timeframe", "1h")
        tf_bucket = (day, now.hour // 4) if tf == "4h" else (day, now.hour)
        if self.h1_hour.get(name) == tf_bucket:
            return await self.maybe_pre_alert(name, acfg, now)

        if strat == "asian_range":
            h1 = await run_io(prov.closed_h1, acfg, now - timedelta(days=60), now)
            self.h1_hour[name] = tf_bucket
            self.h1_cache[name] = h1
            today_h1 = [b for b in h1 if b["t"].date() == day]
            rng = get_range(today_h1)
            if not rng:
                return
            hit = find_breakout(today_h1, *rng, acfg)
            if not hit:
                return await self.maybe_pre_alert(name, acfg, now, rng=rng)
            bar, direction = hit
            mode = acfg.get("trend_filter")
            if mode:
                idx = h1.index(bar)
                if not trend_ok(direction, h1, idx, compute_indicators(h1), mode):
                    return await self.skip(name, day, f"tín hiệu {direction} ngược xu hướng {mode}")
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
        new.update(
            date=day.isoformat(),
            time=f"{now:%H:%M:%S}",
            symbol=name,
            lot=acfg["lot"],
            risk=round(abs(new["entry"] - new["sl"]) * ounces, 2),
            reward=round(abs(new["tp"] - new["entry"]) * ounces, 2),
            margin=None if margin is None else round(margin, 2),
            spread=round(tick.ask - tick.bid, digits),
            result="OPEN",
            sent=now.isoformat(),
        )
        min_rr = acfg.get("min_entry_rr", 1.0)
        limit_op = "<=" if direction == "BUY" else ">="
        limit_price = valid_entry_limit(new, min_rr, digits)
        msg = await self.say(
            f"🔔 **{direction} {name}**\nEntry: {new['entry']}\n"
            f"Vùng vào hợp lệ: {limit_op} {limit_price} (R:R >= {min_rr:.1f})\n"
            f"SL: {new['sl']}\n"
            f"TP: {new['tp']}\nLot tham khảo: {acfg['lot']}\nRủi ro: {new['risk']} $ | Lãi: {new['reward']} $\n"
            f"Lúc: {now:%H:%M %d/%m/%Y} (giờ VN)\nBạn tự quyết định có vào lệnh hay không.\n"
            f"React {EMOJI_FOLLOW} nếu theo lệnh, {EMOJI_SKIP} nếu bỏ qua."
        )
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
        storage.save_state(self.state)
        if not storage.append_csv_row(new):
            await self.say("⚠️ Không ghi được signals.csv. Hãy đóng Excel.")

    async def alert(self, key, text):
        if text:
            if self.problems.get(key) != text:
                self.problems[key] = text
                await self.say(f"⚠️ [{key}] {text}")
        elif self.problems.pop(key, None):
            await self.say(f"✅ [{key}] Đã bình thường trở lại.")

    async def skip(self, name, day, reason):
        self.asset_state(name)["day"] = day.isoformat()
        storage.save_state(self.state)
        await self.say(f"⏭️ [{name}] Bỏ qua hôm nay: {reason}.")

    async def resolve(self, name, acfg, trade, now):
        """TP/SL/TIME tính từ nến M1; không phải kết quả lệnh thật của bạn."""
        end = trade_exit_time(trade, acfg)
        sent = datetime.fromisoformat(trade["sent"])
        hour = (now.date(), now.hour)
        if now < end and self.tp_sl_checked.get(name) == hour:
            return
        prov = self.provider(acfg)
        m1 = await run_io(prov.bars, acfg, prov.M1, sent, min(now, end))
        result = simulate(trade, m1)
        self.tp_sl_checked[name] = hour
        if result is None or (result[0] == "TIME" and now < end):
            return
        kind, price, when = result
        ounces = float(trade.get("lot", acfg["lot"])) * self.infos[name]["contract_size"]
        money = round(pnl(trade, price, ounces) + trade_swap(trade, acfg, when, ounces), 2)
        row = {
            **trade,
            "result": kind,
            "exit_price": round(price, acfg.get("digits", 2)),
            "exit_time": f"{when:%Y-%m-%d %H:%M}",
            "pnl": money,
        }
        if storage.append_csv_row(row):
            self.asset_state(name)["open"] = None
            storage.save_state(self.state)
            await self.say(f"📒 [{name}] Kết quả lý thuyết {trade['date']}: {kind}, {money:+.2f} $")


Bot = SignalBot  # giữ tên ngắn để tương thích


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
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(ROOT / "bot.log", encoding="utf-8"),
        ],
    )
    SignalBot(cfg, int(channel), data).run(token, log_handler=None)
