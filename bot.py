"""Bot Discord CHỈ gửi tín hiệu (vàng, crypto). Chạy: python bot.py  |  Kiểm tra: python bot.py --check"""
import csv
import json
import logging
import os
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord.ext import tasks
from dotenv import load_dotenv

from strategy import (HOUR, ROOT, VN, asset_cfg, at, check_signal_at, compute_indicators,
                      exit_time, find_breakout, get_range, load_config, make_rr_trade,
                      make_trade, news_day, news_time, pnl, simulate, trade_exit_time)

STATE, CSV_FILE = ROOT / "state.json", ROOT / "signals.csv"
FIELDS = ["date", "time", "symbol", "direction", "entry", "sl", "tp", "lot", "risk", "reward",
          "margin", "spread", "result", "exit_price", "exit_time", "pnl"]
log = logging.getLogger("bot")


def get_provider(cfg):
    if cfg.get("data_source", "mt5") == "twelvedata":
        import twelvedata_data
        return twelvedata_data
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


class Bot(discord.Client):
    def __init__(self, cfg, channel_id, data):
        super().__init__(intents=discord.Intents.default())
        self.cfg, self.channel_id, self.data = cfg, channel_id, data
        self.state = load_state()
        self.infos = {}
        self.problems = {}  # cảnh báo đang hiệu lực theo từng mã, tránh gửi lặp
        self.h1_hour = {}
        default_poll = 300 if cfg.get("data_source", "mt5") == "twelvedata" else 15
        self.loop_step.change_interval(seconds=cfg.get("poll_seconds", default_poll))

    def asset_state(self, name):
        return self.state["assets"].setdefault(name, {"day": None, "open": None})

    async def setup_hook(self):
        self.loop_step.start()

    async def say(self, text):
        channel = self.get_channel(self.channel_id) or await self.fetch_channel(self.channel_id)
        await channel.send(text)
        log.info(text)

    @tasks.loop(seconds=300)
    async def loop_step(self):
        try:
            await self.step(datetime.now(VN))
        except Exception:
            log.exception("Lỗi trong vòng lặp, thử lại ở chu kỳ sau")

    @loop_step.before_loop
    async def wait_login(self):
        await self.wait_until_ready()
        names = ", ".join(self.cfg["assets"])
        note = "" if self.cfg["news"] else " CHƯA có ngày tin nào trong config.json."
        await self.say(f"🤖 Bot tín hiệu đã chạy ({names}; không tự đặt lệnh)." + note)

    async def alert(self, key, problem):
        if problem != self.problems.get(key):
            await self.say(f"⚠️ [{key}] {problem}" if problem else f"✅ [{key}] Dữ liệu giá đã bình thường trở lại.")
            self.problems[key] = problem

    async def skip(self, name, day, reason):
        await self.say(f"⏭️ [{name}] {day:%d/%m/%Y}: bỏ qua, không có tín hiệu. Lý do: {reason}.")
        self.asset_state(name)["day"] = day.isoformat()
        save_state(self.state)

    def write_row(self, row):
        try:
            new = not CSV_FILE.exists()
            with CSV_FILE.open("a", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, FIELDS, extrasaction="ignore")
                if new:
                    writer.writeheader()
                writer.writerow(row)
            return True
        except OSError:
            log.exception("Không ghi được signals.csv (đang mở bằng Excel?): %s", row)
            return False

    async def step(self, now):
        if not self.data.connected():
            msg = ("Mất kết nối Twelve Data API (kiểm tra TWELVEDATA_API_KEY)."
                   if self.cfg.get("data_source", "mt5") == "twelvedata"
                   else "MT5 mất kết nối. Mở terminal và kiểm tra mạng.")
            return await self.alert("SYSTEM", msg)
        await self.alert("SYSTEM", None)
        for name in self.cfg["assets"]:
            await self.step_asset(name, asset_cfg(self.cfg, name), now)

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
        # 2) Xác minh thông số mã
        if name not in self.infos:
            info, errors = self.data.verify(acfg)
            if errors:
                return await self.alert(name, "Không phát tín hiệu: " + "; ".join(errors))
            self.infos[name] = info
        # 3) Ghi kết quả (lý thuyết) của tín hiệu đã hết giờ
        if trade and trade.get("reminded"):
            await self.resolve(name, acfg, trade)
        if not acfg.get("trade_weekends", False) and now.weekday() >= 5:
            return await self.alert(name, None)
        # 4) Dữ liệu cũ (chỉ kiểm tra trong giờ giao dịch)
        day = now.date()
        if at(day, "08:00") <= now < exit_time(day, acfg):
            age = self.data.tick_age(acfg)
            if age is None or age > acfg["max_tick_age_seconds"]:
                return await self.alert(name, "Dữ liệu giá bị cũ (hoặc thị trường nghỉ lễ). Không tin giá lúc này.")
            if age < -120:
                return await self.alert(name, "Giờ server lệch: kiểm tra server_time trong config.json và đồng hồ máy.")
        await self.alert(name, None)
        # 5) Tín hiệu
        strat = acfg.get("strategy", "asian_range")
        if st["day"] == day.isoformat() or st["open"] is not None:
            return
        if news_day(day, acfg):
            return await self.skip(name, day, "ngày có tin trong danh sách")
        if self.h1_hour.get(name) == now.hour and now.minute >= 10:
            return

        if strat == "asian_range":
            if now < at(day, "13:00"):
                return
            h1 = self.data.closed_h1(acfg, at(day, "08:00"), now)
            self.h1_hour[name] = now.hour
            rng = get_range(h1)
            found = find_breakout(h1, *rng, acfg) if rng else None
            if not found:
                last = min(at(day, "22:00"), exit_time(day, acfg))
                if now >= last + timedelta(minutes=2):
                    reason = "không có nến H1 đóng ngoài range" if rng else "thiếu nến 08:00-12:00"
                    await self.skip(name, day, reason)
                return
            bar, direction = found
            closed_at = bar["t"] + HOUR
            if now - closed_at > timedelta(minutes=acfg["max_signal_delay_minutes"]):
                return await self.skip(name, day, f"nến phá range đóng lúc {closed_at:%H:%M}, bot đã lỡ tín hiệu")
            if news_time(closed_at, acfg):
                return await self.skip(name, day, "tín hiệu trùng khung giờ tin")
            tick = self.data.tick(acfg)
            if tick is None:
                return
            new, reason = make_trade(direction, tick.ask if direction == "BUY" else tick.bid, *rng, acfg)
        else:
            h1 = self.data.closed_h1(acfg, now - timedelta(days=14), now)
            self.h1_hour[name] = now.hour
            if len(h1) < 205:
                return
            bar = h1[-1]
            closed_at = bar["t"] + HOUR
            if now - closed_at > timedelta(minutes=acfg["max_signal_delay_minutes"]):
                return
            sig = check_signal_at(h1, len(h1) - 1, compute_indicators(h1), acfg)
            if not sig:
                return
            if news_time(closed_at, acfg):
                return await self.skip(name, day, "tín hiệu trùng khung giờ tin")
            tick = self.data.tick(acfg)
            if tick is None:
                return
            direction, sl_mult, atr_val = sig
            entry = tick.ask if direction == "BUY" else tick.bid
            sl_price = entry - sl_mult * atr_val if direction == "BUY" else entry + sl_mult * atr_val
            new, reason = make_rr_trade(direction, entry, sl_price, acfg)
        if reason:
            return await self.skip(name, day, reason)
        ounces = acfg["lot"] * self.infos[name]["contract_size"]
        margin = self.data.margin(acfg, direction, new["entry"])
        new.update(date=day.isoformat(), time=f"{now:%H:%M:%S}", symbol=name, lot=acfg["lot"],
                   risk=round(abs(new["entry"] - new["sl"]) * ounces, 2),
                   reward=round(abs(new["tp"] - new["entry"]) * ounces, 2),
                   margin=None if margin is None else round(margin, 2),
                   spread=round(tick.ask - tick.bid, 2), result="OPEN", sent=now.isoformat())
        margin_text = "không đọc được" if margin is None else f"{margin:.2f} $"
        await self.say(
            f"🔔 **{direction} {name}**\nEntry: {new['entry']}\nSL: {new['sl']}\n"
            f"TP: {new['tp']}\nLot tham khảo: {acfg['lot']}\nRủi ro: {new['risk']} $ | Lãi: {new['reward']} $\n"
            f"Ký quỹ tham khảo: {margin_text}\nSpread: {new['spread']} $\n"
            f"Lúc: {now:%H:%M %d/%m/%Y} (giờ VN)\nBạn tự quyết định có vào lệnh hay không.")
        st["day"] = day.isoformat()
        st["open"] = new
        save_state(self.state)
        if not self.write_row(new):
            await self.say("⚠️ Không ghi được signals.csv. Hãy đóng Excel.")

    async def resolve(self, name, acfg, trade):
        """TP/SL/TIME tính từ nến M1; không phải kết quả lệnh thật của bạn."""
        end = trade_exit_time(trade, acfg)
        sent = datetime.fromisoformat(trade["sent"])
        result = simulate(trade, self.data.bars(acfg, self.data.M1, sent, end))
        if result is None:
            return  # chưa có nến M1, thử lại vòng sau
        kind, price, when = result
        money = pnl(trade, price, acfg["lot"] * self.infos[name]["contract_size"])
        row = {**trade, "result": kind, "exit_price": round(price, 2),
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
    for name in cfg["assets"]:
        acfg = asset_cfg(cfg, name)
        info, errors = data.verify(acfg)
        age = data.tick_age(acfg)
        print(f"[{name}] Thông số:", info, "| Tuổi giá (giây):", None if age is None else round(age))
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
