import asyncio
import os
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from trading_bot.bot import client as bot
from trading_bot.bot import reports, storage
from trading_bot.config import ROOT, VN, asset_cfg, at, load_config, to_vn
from trading_bot.providers import binance as binance_data
from trading_bot.providers import news as news_feed
from trading_bot.providers import twelvedata as twelvedata_data
from trading_bot.strategy import (adx_series, check_signal_at,
                      compute_indicators, find_breakout, get_range,                       make_trade, pre_alert_reason, simulate, trend_ok,
                      valid_entry_limit)

DAY = date(2026, 3, 2)
CFG = {"max_sl_distance": 20, "early_close": {}, "rr": 1.5}


def bar(hour, o, h, l, c, spread=0.3):
    return {"t": at(DAY, f"{hour:02d}:00"), "o": o, "h": h, "l": l, "c": c, "spread": spread}


class StrategyTest(unittest.TestCase):
    def test_range_and_first_close_outside(self):
        bars = [bar(h, 100, 105, 95, 100) for h in range(8, 12)]
        bars += [bar(12, 100, 108, 100, 104), bar(13, 104, 108, 103, 107)]
        self.assertEqual(get_range(bars), (105, 95))
        self.assertEqual(find_breakout(bars, 105, 95, CFG), (bars[-1], "BUY"))

    def test_no_signal_after_22(self):
        self.assertIsNone(find_breakout([bar(22, 100, 110, 100, 109)], 105, 95, CFG))

    def test_sl_limit_and_tp(self):
        self.assertEqual(make_trade("BUY", 106, 105, 95, CFG)[0]["tp"], 122.5)
        self.assertIsNone(make_trade("BUY", 116, 105, 95, CFG)[0])
        no_limit = {**CFG, "max_sl_distance": None}
        self.assertEqual(make_trade("BUY", 116, 105, 95, no_limit)[0]["tp"], 147.5)

    def test_asset_cfg_merges_per_asset(self):
        cfg = load_config()
        for name in ("GOLDmicro", "BTCUSD", "ETHUSD"):
            acfg = asset_cfg(cfg, name)
            self.assertEqual(acfg["symbol"], name)
            self.assertIsNone(acfg["max_sl_distance"])

    def test_both_in_one_candle_is_sl(self):
        trade = {"direction": "BUY", "entry": 106, "sl": 95, "tp": 128}
        self.assertEqual(simulate(trade, [bar(14, 106, 130, 90, 120)])[:2], ("SL", 95))

    def test_sell_stop_uses_ask(self):
        trade = {"direction": "SELL", "entry": 94, "sl": 105, "tp": 72}
        self.assertEqual(simulate(trade, [bar(14, 100, 104.8, 99, 100)])[0], "SL")

    def test_server_time(self):
        for mode in ("EU", "US"):
            for month, hour in ((1, 15), (7, 14)):  # server 10:00 -> giờ VN
                epoch = int(datetime.fromisoformat(f"2026-{month:02d}-15T10:00+00:00").timestamp())
                self.assertEqual(to_vn(epoch, mode).hour, hour)

    def test_config_loads(self):
        self.assertIn(load_config()["server_time"], ("EU", "US"))

    def test_never_trades(self):
        for path in ROOT.glob("*.py"):
            if path.name != "test_strategy.py":
                source = path.read_text(encoding="utf-8")
                for banned in ("order_send", "order_check"):
                    self.assertNotIn(banned, source, path.name)

    def test_twelvedata_bars_and_margin(self):
        td_cfg = {"api_symbol": "XAU/USD", "lot": 0.1, "contract_size": 1,
                  "leverage": 66, "min_spread": 0.51}
        fake_resp = type("Resp", (), {
            "raise_for_status": lambda self: None,
            "json": lambda self: {"values": [
                {"datetime": "2026-03-02 01:00:00", "open": "2900", "high": "2905", "low": "2895", "close": "2902"}
            ]},
        })()
        with patch.dict(os.environ, {"TWELVEDATA_API_KEY": "test_key"}), \
             patch("trading_bot.providers.twelvedata.requests.get", return_value=fake_resp) as fake_get:
            out = twelvedata_data.bars(td_cfg, twelvedata_data.H1, at(DAY, "08:00"), at(DAY, "12:00"))
        sent = fake_get.call_args.kwargs
        self.assertNotIn("apikey", sent["params"])
        self.assertEqual(sent["headers"]["Authorization"], "apikey test_key")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["t"].hour, 8)  # 01:00 UTC == 08:00 VN
        self.assertEqual(out[0]["spread"], 0.51)
        self.assertEqual(twelvedata_data.margin(td_cfg, "BUY", 2900), round(2900 * 0.1 / 66, 2))

    def test_news_feed_and_pre_alert_and_summary(self):
        fake_news = type("Resp", (), {
            "raise_for_status": lambda self: None,
            "json": lambda self: [
                {"country": "USD", "impact": "High", "title": "CPI m/m", "date": "2026-12-28T13:30:00-05:00"},
                {"country": "EUR", "impact": "High", "title": "ECB", "date": "2026-12-28T14:00:00+00:00"},
            ],
        })()
        with patch("trading_bot.providers.news.requests.get", return_value=fake_news):
            evs = news_feed.fetch_usd_high_impact()
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["title"], "CPI m/m")
        self.assertIn("BUY", pre_alert_reason([], 104.5, {"strategy": "asian_range"}, rng=(105, 95)))
        summary = reports.summarize_rows([
            {"symbol": "GOLDmicro", "result": "TP", "pnl": "3.0"},
            {"symbol": "GOLDmicro", "result": "SL", "pnl": "-2.0"},
        ])
        self.assertIn("GOLDmicro", summary)
        self.assertIn("+1.00 $", summary)

    def test_one_asset_error_does_not_stop_others(self):
        fake = MagicMock()
        fake.cfg = {"assets": {"A": {}, "B": {}}}
        fake.maybe_weekly_report, fake.alert, fake.check_health = AsyncMock(), AsyncMock(), AsyncMock()
        fake.backup = AsyncMock()
        fake.refresh_news = AsyncMock()
        fake.step_asset = AsyncMock(side_effect=[RuntimeError("url?apikey=SECRET"), None])
        with self.assertLogs("bot", "ERROR"):
            asyncio.run(bot.SignalBot.step(fake, datetime.now(VN)))
        self.assertEqual(fake.step_asset.await_count, 2)
        self.assertIn("RuntimeError", str(fake.alert.await_args_list))
        self.assertNotIn("SECRET", str(fake.alert.await_args_list))

    def test_news_retry_after_failure(self):
        fake = MagicMock(auto_news=[], news_fetched_day=None, news_retry_at=None, news_failures=0, alert=AsyncMock())
        start = at(DAY, "09:00")
        with patch("trading_bot.bot.client.news_feed.fetch_usd_high_impact", side_effect=[OSError("down"), []]) as fetch:
            with self.assertLogs("bot", "WARNING"):
                asyncio.run(bot.SignalBot.refresh_news(fake, start))
            asyncio.run(bot.SignalBot.refresh_news(fake, start + timedelta(minutes=29)))
            self.assertEqual(fetch.call_count, 1)
            asyncio.run(bot.SignalBot.refresh_news(fake, start + timedelta(minutes=30)))
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fake.news_fetched_day, DAY.isoformat())

    def test_blocking_call_leaves_event_loop_free(self):
        async def run():
            release = threading.Event()
            task = asyncio.create_task(bot.run_io(release.wait, 5))
            await asyncio.sleep(0)
            release.set()  # nếu event loop bị chặn thì wait hết hạn và trả False
            return await task

        self.assertTrue(asyncio.run(run()))

    def test_no_recovery_message_when_price_not_checked(self):
        for now in (at(DAY, "05:00"), at(date(2026, 3, 7), "10:00")):  # ngoài giờ, thứ Bảy
            fake = MagicMock(infos={"A": {}}, problems={"A": "cũ"}, alert=AsyncMock())
            fake.asset_state.return_value = {"day": now.date().isoformat(), "open": None}
            asyncio.run(bot.SignalBot.step_asset(fake, "A", {"early_close": {}}, now))
            fake.alert.assert_not_awaited()
            self.assertNotIn("A", fake.problems)

    def test_resolve_before_exit_only_on_tp_or_sl(self):
        trade = {"direction": "BUY", "entry": 106, "sl": 95, "tp": 128, "date": DAY.isoformat(),
                 "sent": at(DAY, "14:00").isoformat()}
        fake = MagicMock()
        fake.provider.return_value = fake.data
        fake.tp_sl_checked, fake.infos = {}, {"A": {"contract_size": 1}}
        fake.say = AsyncMock()
        acfg = {"exit_mode": "72h", "lot": 0.1}
        with patch("trading_bot.bot.storage.save_state"), patch("trading_bot.bot.storage.append_csv_row") as append_row:  # không ghi đè state.json thật
            fake.data.bars.return_value = [bar(15, 106, 110, 100, 108)]
            asyncio.run(bot.SignalBot.resolve(fake, "A", acfg, trade, at(DAY, "16:00")))
            append_row.assert_not_called()
            fake.data.bars.return_value = [bar(16, 108, 130, 107, 129)]
            asyncio.run(bot.SignalBot.resolve(fake, "A", acfg, trade, at(DAY, "17:00")))
        self.assertEqual(append_row.call_args.args[0]["result"], "TP")

    def test_restore_takes_newest_backup(self):
        def msg(data):
            att = MagicMock(filename="state.json")
            att.read = AsyncMock(return_value=data)
            return MagicMock(author=MagicMock(id=1), attachments=[att])

        async def history(limit):
            for m in (msg(b'{"assets": {"A": {}}}'), msg(b'{"assets": {}}')):
                yield m

        fake = MagicMock(backup_id="1", backup_ready=False)
        fake.user.id = 1
        fake.backup_channel = AsyncMock(return_value=MagicMock(history=history))
        with tempfile.TemporaryDirectory() as tmp, \
             patch("trading_bot.bot.storage.STATE_FILE", Path(tmp) / "state.json"), patch("trading_bot.bot.storage.CSV_FILE", Path(tmp) / "signals.csv"):
            asyncio.run(bot.SignalBot.restore(fake))
        self.assertIn("A", fake.state["assets"])
        self.assertTrue(fake.backup_ready)

    def test_failed_restore_keeps_backup_off(self):
        fake = MagicMock(backup_id="1", backup_ready=False)
        fake.backup_channel = AsyncMock(side_effect=RuntimeError("no access"))
        fake.say = AsyncMock()
        with self.assertLogs("bot", "ERROR"):
            asyncio.run(bot.SignalBot.restore(fake))
        self.assertFalse(fake.backup_ready)
        fake.say.assert_awaited_once()

    def test_adx_and_trend_filter_and_donchian_config(self):
        # Xu hướng tăng đều -> ADX cao, EMA50 > EMA200
        bars = [{"t": at(DAY, "00:00") + timedelta(hours=i),
                 "o": 100 + i, "h": 102 + i, "l": 99 + i, "c": 101 + i, "spread": 0.5}
                for i in range(219)]
        bars.append({"t": at(DAY, "00:00") + timedelta(hours=219),
                     "o": 319, "h": 325, "l": 318, "c": 324, "spread": 0.5})
        ind = compute_indicators(bars)
        self.assertIsNotNone(ind["adx14"][-1])
        self.assertGreater(ind["adx14"][-1], 25)
        self.assertTrue(trend_ok("BUY", bars, len(bars) - 1, ind, "ema50_200"))
        self.assertFalse(trend_ok("SELL", bars, len(bars) - 1, ind, "ema50_200"))

        cfg_ok = {"strategy": "donchian_trend72", "donchian_lookback": 120, "min_adx": 25}
        sig_default = check_signal_at(bars, len(bars) - 1, ind, cfg_ok)
        self.assertEqual(sig_default[:2], ("BUY", 2.5))
        sig_custom = check_signal_at(bars, len(bars) - 1, ind, {**cfg_ok, "sl_atr_mult": 4.0})
        self.assertEqual(sig_custom[:2], ("BUY", 4.0))
        cfg_strict_adx = {"strategy": "donchian_trend72", "donchian_lookback": 120, "min_adx": 101}
        self.assertIsNone(check_signal_at(bars, len(bars) - 1, ind, cfg_strict_adx))

    def test_disabled_asset_skipped_in_bot_step(self):
        fake = MagicMock()
        fake.cfg = {"assets": {"A": {"enabled": False}, "B": {"enabled": True}}}
        fake.maybe_weekly_report, fake.alert, fake.backup, fake.refresh_news, fake.check_health = (
            AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock())
        fake.effective_cfg = lambda c: c
        fake.step_asset = AsyncMock()
        asyncio.run(bot.SignalBot.step(fake, datetime.now(VN)))
        self.assertEqual(fake.step_asset.await_count, 1)
        self.assertEqual(fake.step_asset.await_args.args[0], "B")

    def test_report_metrics_and_health_alerts(self):
        summary = reports.summarize_rows([
            {"symbol": "GOLDmicro", "result": "TP", "pnl": "6.0", "risk": "4.0"},
            {"symbol": "GOLDmicro", "result": "SL", "pnl": "-4.0", "risk": "4.0"},
            {"symbol": "ETHUSD", "result": "TP", "pnl": "3.0", "risk": "2.0"},
        ])
        self.assertIn("PF `1.50`", summary)
        self.assertIn("+2.0R", summary)
        self.assertIn("Max DD `4.00 $`", summary)
        self.assertIn("TỔNG GỘP", summary)

        fake = MagicMock(auto_news=[], news_fetched_day=None, news_retry_at=None, news_failures=0,
                         api_warned_day=None, alert=AsyncMock(), say=AsyncMock())
        fake.data.daily_api_calls.return_value = 700
        asyncio.run(bot.SignalBot.check_health(fake, at(DAY, "10:00")))
        asyncio.run(bot.SignalBot.check_health(fake, at(DAY, "11:00")))
        fake.say.assert_awaited_once()  # chỉ cảnh báo 1 lần/ngày

        with patch("trading_bot.bot.client.news_feed.fetch_usd_high_impact", side_effect=[OSError("1"), OSError("2"), OSError("3"), []]):
            with self.assertLogs("bot", "WARNING"):
                for i in range(3):
                    asyncio.run(bot.SignalBot.refresh_news(fake, at(DAY, "09:00") + timedelta(minutes=30 * i)))
            self.assertEqual(fake.alert.await_count, 1)
            self.assertEqual(fake.alert.await_args.args[0], "NEWS")
            asyncio.run(bot.SignalBot.refresh_news(fake, at(DAY, "11:00")))
        self.assertEqual(fake.news_failures, 0)
        self.assertEqual(fake.alert.await_args.args, ("NEWS", None))

    def test_valid_entry_limit(self):
        self.assertEqual(valid_entry_limit({"direction": "BUY", "entry": 4500.0, "sl": 4490.0, "tp": 4515.0}, 1.0), 4502.5)
        self.assertEqual(valid_entry_limit({"direction": "SELL", "entry": 4500.0, "sl": 4510.0, "tp": 4485.0}, 1.0), 4497.5)
        self.assertEqual(valid_entry_limit({"direction": "BUY", "entry": 0.78, "sl": 0.75, "tp": 0.855}, 1.0, 5), 0.8025)

    def test_reaction_follow_updates_state_csv_and_report(self):
        summary = reports.summarize_rows([
            {"symbol": "BTCUSD", "result": "TP", "pnl": "10.0", "risk": "5.0", "followed": "yes"},
            {"symbol": "ETHUSD", "result": "SL", "pnl": "-5.0", "risk": "5.0", "followed": "no"},
        ])
        self.assertIn("ĐÃ THEO (✅)", summary)
        self.assertIn("+10.00 $", summary)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_p, state_p = tmp_path / "signals.csv", tmp_path / "state.json"
            fake = MagicMock(channel_id=123, say=AsyncMock(), backup=AsyncMock())
            fake.user = MagicMock(id=999)
            fake.state = {
                "assets": {"BTCUSD": {"day": "2026-12-28", "open": {"sent": "2026-12-28T10:00:00+07:00"}}},
                "signal_msgs": {"777": {"symbol": "BTCUSD", "date": "2026-12-28", "sent": "2026-12-28T10:00:00+07:00", "followed": None}},
            }
            fake.asset_state = lambda sym: fake.state["assets"][sym]
            fake.update_followed_csv = lambda s, d, f: bot.SignalBot.update_followed_csv(fake, s, d, f)
            payload = MagicMock(user_id=111, channel_id=123, message_id=777, emoji=reports.EMOJI_FOLLOW)
            with patch.object(storage, "CSV_FILE", csv_p), patch.object(storage, "STATE_FILE", state_p):
                storage.append_csv_row({"date": "2026-12-28", "symbol": "BTCUSD", "result": "OPEN"})
                asyncio.run(bot.SignalBot.on_raw_reaction_add(fake, payload))
                rows = storage.read_csv_rows()
        self.assertEqual(fake.state["signal_msgs"]["777"]["followed"], "yes")
        self.assertEqual(fake.state["assets"]["BTCUSD"]["open"]["followed"], "yes")
        self.assertEqual(rows[0]["followed"], "yes")
        fake.say.assert_awaited_once()

    def test_binance_bars_and_per_asset_provider(self):
        t0 = int(at(DAY, "08:00").timestamp() * 1000)
        fake_resp = MagicMock()
        fake_resp.json.return_value = [[t0, "100.0", "105.0", "99.0", "104.0", "10", t0 + 3599999]]
        cfg = {"symbol": "BTCUSD", "api_symbol": "BTC/USD", "min_spread": 20.0, "lot": 0.01, "leverage": 66}
        with patch("trading_bot.providers.binance.requests.get", return_value=fake_resp):
            out = binance_data.bars(cfg, binance_data.H1, at(DAY, "08:00"), at(DAY, "12:00"))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["t"].hour, 8)
        self.assertEqual(out[0]["c"], 104.0)

        fake_bot = MagicMock(cfg={"data_source": "twelvedata"}, data=twelvedata_data)
        self.assertIs(bot.SignalBot.provider(fake_bot, {"data_source": "twelvedata"}), twelvedata_data)
        self.assertIs(bot.SignalBot.provider(fake_bot, {"data_source": "binance"}), binance_data)

    def test_bb_squeeze_and_supertrend_signals(self):
        # Tạo chuỗi nến tăng nhẹ rồi nén chặt, sau đó bùng nổ lên
        bars = []
        for i in range(250):
            c = 100.0 + i * 0.2 if i < 210 else 142.0 + (0.05 if i % 2 == 0 else -0.05)
            bars.append({"t": at(DAY, "00:00") + timedelta(hours=4 * i),
                         "o": c - 0.1, "h": c + 0.3, "l": c - 0.3, "c": c, "spread": 0.01})
        # Nến cuối phá vỡ dải trên Bollinger sau giai đoạn nén
        bars.append({"t": at(DAY, "00:00") + timedelta(hours=4 * 250),
                     "o": 142.0, "h": 148.0, "l": 141.9, "c": 147.5, "spread": 0.01})
        ind = compute_indicators(bars)
        sig_bb = check_signal_at(bars, len(bars) - 1, ind, {"strategy": "bb_squeeze", "sl_atr_mult": 3.0})
        self.assertEqual(sig_bb[:2], ("BUY", 3.0))

        # Kiểm tra supertrend đảo chiều từ giảm (-1) sang tăng (1) trên EMA200
        ind["supertrend"][-2] = -1
        ind["supertrend"][-1] = 1
        sig_st = check_signal_at(bars, len(bars) - 1, ind, {"strategy": "supertrend", "sl_atr_mult": 3.5})
        self.assertEqual(sig_st[:2], ("BUY", 3.5))

    def test_build_report_embed(self):
        empty_embed = reports.build_report_embed([])
        self.assertEqual(empty_embed.color.value, 0x95A5A6)
        self.assertEqual(len(empty_embed.fields), 0)

        embed = reports.build_report_embed([
            {"symbol": "GOLDmicro", "result": "TIME", "pnl": "-1.15", "risk": "5.75", "followed": "yes"},
        ])
        self.assertEqual(embed.color.value, 0xE74C3C)
        self.assertEqual(len(embed.fields), 2)
        self.assertIn("GOLDmicro", embed.fields[0].name)
        self.assertIn("TIME: **1**", embed.fields[0].value)
        self.assertNotIn("{'TIME': 1}", embed.fields[0].value)
        self.assertIn("ĐÃ THEO", embed.fields[1].name)

    def test_open_trade_pnl(self):
        fake_bot = MagicMock(infos={"GOLDmicro": {"contract_size": 100}})
        trade = {"direction": "SELL", "entry": 100.0, "sl": 105.0, "risk": 5.0}
        tick = MagicMock(bid=97.0, ask=98.0)
        money, r_val = bot.SignalBot.calc_open_pnl(fake_bot, "GOLDmicro", {"lot": 0.01}, trade, tick)
        self.assertEqual(money, 2.0)
        self.assertAlmostEqual(r_val, 0.4)

        # Fallback từ risk khi infos chưa nạp
        fake_bot.infos = {}
        money2, r_val2 = bot.SignalBot.calc_open_pnl(fake_bot, "GOLDmicro", {"lot": 0.01}, trade, tick)
        self.assertEqual(money2, 2.0)
        self.assertAlmostEqual(r_val2, 0.4)

    def test_binance_prefetch_ticks_single_request(self):
        binance_data._tick_cache.clear()
        fake_resp = MagicMock()
        fake_resp.json.return_value = [
            {"symbol": "BTCUSDT", "bidPrice": "50000.0", "askPrice": "50010.0"},
            {"symbol": "ETHUSDT", "bidPrice": "2000.0", "askPrice": "2001.0"},
        ]
        cfgs = [{"api_symbol": "BTC/USD"}, {"api_symbol": "ETH/USD"}]
        with patch("trading_bot.providers.binance.requests.get", return_value=fake_resp) as get_mock:
            binance_data.prefetch_ticks(cfgs)
            t1 = binance_data.tick(cfgs[0])
            t2 = binance_data.tick(cfgs[1])
        self.assertEqual(get_mock.call_count, 1)
        self.assertEqual((t1.bid, t2.bid), (50000.0, 2000.0))

    def test_binance_tick_applies_min_spread_and_open_pnl_includes_swap(self):
        binance_data._tick_cache.clear()
        fake_resp = MagicMock()
        fake_resp.json.return_value = [
            {"symbol": "XRPUSDT", "bidPrice": "0.7608", "askPrice": "0.7609"},
        ]
        xrp_cfg = {
            "api_symbol": "XRP/USD",
            "lot": 80,
            "digits": 5,
            "min_spread": 0.00444,
            "server_time": "EU",
            "swap_per_night": {"SELL": -0.00066},
        }
        with patch("trading_bot.providers.binance.requests.get", return_value=fake_resp):
            binance_data.prefetch_ticks([xrp_cfg])
            t = binance_data.tick(xrp_cfg)
        # mid = 0.76085, half = 0.00222 -> bid = 0.75863, ask = 0.76307
        self.assertEqual(t.bid, 0.75863)
        self.assertEqual(t.ask, 0.76307)

        fake_bot = MagicMock(infos={"XRPUSD": {"contract_size": 1}})
        trade = {
            "direction": "SELL",
            "entry": 0.768,
            "sl": 0.83026,
            "risk": 4.98,
            "sent": "2026-12-28T16:00:00+07:00",
        }
        now = at(date(2026, 12, 29), "14:53")
        money, r_val = bot.SignalBot.calc_open_pnl(fake_bot, "XRPUSD", xrp_cfg, trade, t, now=now)
        # (0.768 - 0.76307) * 80 - 0.00066 * 80 = 0.3944 - 0.0528 = 0.3416 -> 0.34
        self.assertEqual(money, 0.34)
        self.assertAlmostEqual(r_val, 0.34 / 4.98, places=4)

    def test_update_open_entry_updates_state_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_path, csv_path = tmp_path / "state.json", tmp_path / "signals.csv"
            fake_bot = MagicMock()
            fake_bot.cfg = {
                "assets": {
                    "XRPUSD": {"lot": 80, "digits": 5, "contract_size": 1},
                }
            }
            fake_bot.infos = {"XRPUSD": {"contract_size": 1}}
            fake_bot.state = {
                "assets": {
                    "XRPUSD": {
                        "day": "2026-12-29",
                        "open": {
                            "date": "2026-12-29",
                            "direction": "SELL",
                            "entry": 0.768,
                            "sl": 0.83026,
                            "tp": 0.61235,
                            "lot": 80,
                            "risk": 4.98,
                            "reward": 12.45,
                        },
                    }
                }
            }
            fake_bot.asset_state = lambda name: bot.SignalBot.asset_state(fake_bot, name)
            fake_bot._update_csv_rows = lambda pred, upd: bot.SignalBot._update_csv_rows(fake_bot, pred, upd)

            with patch.object(storage, "STATE_FILE", state_path), patch.object(storage, "CSV_FILE", csv_path):
                storage.append_csv_row({
                    "date": "2026-12-29", "time": "10:00:00", "symbol": "XRPUSD",
                    "direction": "SELL", "entry": 0.768, "sl": 0.83026, "tp": 0.61235,
                    "lot": 80, "risk": 4.98, "reward": 12.45, "result": "OPEN",
                })
                ok, _ = bot.SignalBot.update_open_entry(fake_bot, "xrpusd", 0.765)
                self.assertTrue(ok)
                self.assertEqual(fake_bot.state["assets"]["XRPUSD"]["open"]["entry"], 0.765)
                self.assertEqual(fake_bot.state["assets"]["XRPUSD"]["open"]["risk"], 5.22)
                rows = storage.read_csv_rows()
                self.assertEqual(float(rows[0]["entry"]), 0.765)
                self.assertEqual(float(rows[0]["risk"]), 5.22)

                # Giá mới vượt SL phải bị từ chối
                ok_bad, _ = bot.SignalBot.update_open_entry(fake_bot, "XRPUSD", 0.85)
                self.assertFalse(ok_bad)

                # Cập nhật cả lot và chỉ cập nhật lot
                ok_lot, msg_lot = bot.SignalBot.update_open_entry(fake_bot, "XRPUSD", None, 40)
                self.assertTrue(ok_lot)
                self.assertIn("Lot:", msg_lot)
                self.assertEqual(fake_bot.state["assets"]["XRPUSD"]["open"]["lot"], 40.0)
                self.assertEqual(fake_bot.state["assets"]["XRPUSD"]["open"]["risk"], 2.61)
                rows = storage.read_csv_rows()
                self.assertEqual(float(rows[0]["lot"]), 40.0)
                self.assertEqual(float(rows[0]["risk"]), 2.61)

                # Lot <= 0 hoặc không nhập gì phải bị từ chối
                ok_zero, _ = bot.SignalBot.update_open_entry(fake_bot, "XRPUSD", None, 0)
                self.assertFalse(ok_zero)
                ok_empty, _ = bot.SignalBot.update_open_entry(fake_bot, "XRPUSD")
                self.assertFalse(ok_empty)

    def test_status_hides_unfollowed_open_trade(self):
        import asyncio
        from types import SimpleNamespace
        import discord
        from trading_bot.bot.commands import register_commands

        today = datetime.now(bot.VN).date().isoformat()

        class DummyProv:
            def tick(self, acfg):
                return SimpleNamespace(bid=100.0, ask=101.0, time=0)

            def tick_age(self, acfg):
                return 0

        class DummyBot:
            def __init__(self):
                self.cfg = {
                    "data_source": "mt5",
                    "assets": {
                        "BTCUSD": {"enabled": True, "lot": 0.01, "contract_size": 1, "trade_weekends": True},
                        "XRPUSD": {"enabled": True, "lot": 80, "contract_size": 1, "trade_weekends": True},
                    },
                }
                self.infos = {"BTCUSD": {"contract_size": 1}, "XRPUSD": {"contract_size": 1}}
                self.data = DummyProv()
                self.state = {
                    "assets": {
                        "BTCUSD": {
                            "day": today,
                            "open": {
                                "date": today, "direction": "BUY", "entry": 99.0,
                                "sl": 95.0, "tp": 109.0, "lot": 0.01, "risk": 0.04,
                                "followed": "no",
                            },
                        },
                        "XRPUSD": {
                            "day": today,
                            "open": {
                                "date": today, "direction": "BUY", "entry": 99.0,
                                "sl": 95.0, "tp": 109.0, "lot": 80, "risk": 320.0,
                                "followed": "yes",
                            },
                        },
                    }
                }
                self.tree = discord.app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))

            def asset_state(self, name):
                return self.state["assets"].setdefault(name, {"day": None, "open": None})

            def provider(self, acfg):
                return self.data

            async def prefetch_ticks(self, assets):
                return None

            def calc_open_pnl(self, name, acfg, trade, tick, now=None):
                return bot.SignalBot.calc_open_pnl(self, name, acfg, trade, tick, now=now)

        dummy = DummyBot()
        register_commands(dummy, lambda fn, *a: fn(*a))
        status_cmd = dummy.tree.get_command("status")

        sent = {}

        class DummyInteraction:
            class _Resp:
                async def defer(self):
                    return None

            class _Followup:
                async def send(self, embed=None):
                    sent["embed"] = embed

            response = _Resp()
            followup = _Followup()

        asyncio.run(status_cmd.callback(DummyInteraction()))
        fields = {f.name: f.value for f in sent["embed"].fields}
        open_field = next(v for k, v in fields.items() if k.startswith("▸ Đang mở lệnh"))
        done_field = next(v for k, v in fields.items() if k.startswith("▸ Đã xử lý hôm nay"))
        self.assertIn("XRPUSD", open_field)
        self.assertNotIn("BTCUSD", open_field)
        self.assertIn("BTCUSD", done_field)

    def test_entry_command_supports_and_autocompletes_all_enabled_symbols(self):
        import asyncio
        import discord
        from trading_bot.bot.commands import register_commands

        class DummyBot:
            def __init__(self):
                self.cfg = {
                    "assets": {
                        "GOLDmicro": {"enabled": True, "lot": 0.1, "contract_size": 1},
                        "BTCUSD": {"enabled": True, "lot": 0.01, "contract_size": 1},
                        "ETHUSD": {"enabled": False, "lot": 0.02, "contract_size": 1},
                        "XRPUSD": {"enabled": True, "lot": 80, "contract_size": 1},
                    }
                }
                self.infos = {}
                self.state = {
                    "assets": {
                        "GOLDmicro": {"day": "2026-12-29", "open": None},
                        "BTCUSD": {
                            "day": "2026-12-29",
                            "open": {
                                "date": "2026-12-29", "direction": "BUY",
                                "entry": 90000.0, "sl": 89000.0, "tp": 92500.0, "lot": 0.01,
                            },
                        },
                        "XRPUSD": {"day": "2026-12-29", "open": None},
                    }
                }
                self.tree = discord.app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))

            def asset_state(self, name):
                return self.state["assets"].setdefault(name, {"day": None, "open": None})

        dummy = DummyBot()
        register_commands(dummy, lambda fn, *a: fn(*a))
        entry_cmd = dummy.tree.get_command("entry")
        self.assertIn("lot", entry_cmd._params)
        self.assertFalse(entry_cmd._params["price"].required)
        self.assertFalse(entry_cmd._params["lot"].required)
        autocomplete_cb = entry_cmd._params["symbol"].autocomplete

        choices = asyncio.run(autocomplete_cb(MagicMock(), ""))
        self.assertEqual([c.value for c in choices], ["BTCUSD", "GOLDmicro", "XRPUSD"])
        self.assertIn("đang mở BUY @ 90000.0", choices[0].name)

        filtered = asyncio.run(autocomplete_cb(MagicMock(), "gold"))
        self.assertEqual([c.value for c in filtered], ["GOLDmicro"])


if __name__ == "__main__":
    unittest.main()
