# CONTEXT — Trading Signal Bot (Python + Discord)

## Mục tiêu
Bot Discord CHỈ gửi tín hiệu (vàng, BTC, ETH, SOL, XRP, DOGE, DOT, ADA), không đặt lệnh. Người dùng tự quyết định vào lệnh; kết quả TP/SL/TIME là lý thuyết.

## Quyết định kiến trúc
- Chỉ đọc MT5: mọi lời gọi MT5 nằm trong `trading_bot/providers/mt5.py`; test cấm hàm đặt lệnh.
- `trading_bot/strategy/` thuần (không MT5, không Discord), dùng chung cho bot live và backtest để hai bên không lệch logic.
- Ba nguồn dữ liệu cùng một bộ hàm (`connected`, `verify`, `bars`, `closed_h1`, `tick`, `tick_age`, `margin`); chọn mặc định bằng `data_source` trong `config.json` (`mt5`, `twelvedata` hoặc `binance`) và có thể ghi đè riêng cho từng mã trong `assets` (hiện `GOLDmicro` dùng `twelvedata`, nhóm Crypto dùng `binance` qua `data-api.binance.vision` không cần API key).
- Cấu hình theo mã: khối `assets` trong `config.json` ghi đè giá trị chung (`asset_cfg`); hỗ trợ bật/tắt bằng `enabled` (`true`/`false`), `digits` làm tròn giá, `timeframe` (`1h` hoặc `4h`, H4 lấy 240 ngày lịch sử để đủ EMA200) và `exit_mode` (`23:00` hoặc `<N>h` như `72h`/`144h`). Mỗi mã chọn `strategy`: `asian_range` (hỗ trợ `trend_filter`: `ema50_200` / `ema200`, live tải 60 ngày nến H1 để khớp backtest), `rsi_pullback`, `donchian_trend72` (hỗ trợ `donchian_lookback`, `min_adx` theo ADX14 Wilder, `sl_atr_mult` và `rr` riêng theo mã), `bb_squeeze` (nén Bollinger Band `20, 2.0` dưới trung vị 50 nến + phá vỡ thuận `EMA50/200`), `supertrend` (`ST(10, 3.0)` đảo chiều thuận `EMA200`).
- Mọi giờ đổi sang giờ VN ngay khi đọc; quy tắc giờ server cấu hình bằng `server_time`.
- Lời gọi chặn (HTTP, MT5) chạy ngoài event loop trên đúng 1 luồng phụ, để thư viện MT5 và cache/bộ đếm Twelve Data không bị gọi song song.
- Trạng thái ở `state.json` (ghi nguyên tử) để khởi động lại không phát trùng.
- `signals.csv` chỉ ghi thêm: một dòng OPEN lúc phát, một dòng kết quả khi chạm TP/SL hoặc hết giờ (kèm cột `followed` để ghi nhận `✅`/`❌` khi người dùng react).
- Lưu bền miễn phí: sao lưu `state.json`, `signals.csv` vào kênh Discord riêng (`DISCORD_BACKUP_CHANNEL_ID`); chỉ khôi phục khi file local chưa có; khôi phục lỗi thì không sao lưu.
- Lịch tin: tin USD mạnh trong tuần tự tải (`trading_bot/providers/news.py`), gộp với `news` nhập tay; tải lỗi thì bot vẫn chạy, thử lại sau 30 phút.
- Có biến `PORT` thì mở HTTP health server (dùng khi chạy trên Render).

## Cấu trúc
- `bot.py`, `backtest.py`: entrypoint chạy bot (`python bot.py [--check]`) và backtest (`python backtest.py`).
- `trading_bot/config.py`: đường dẫn (`ROOT`, `STATE_FILE`, `CSV_FILE`), đọc `config.json`, tiện ích múi giờ (`VN`, `to_vn`, `server_date`, `exit_time`).
- `trading_bot/strategy/`: chiến lược thuần (`indicators.py` cho EMA/ATR/RSI/ADX/Bollinger/Supertrend; `signals.py` cho lọc xu hướng, tín hiệu và cảnh báo sớm; `trade.py` cho tạo lệnh, `valid_entry_limit`, mô phỏng TP/SL, PnL và `trade_swap`).
- `trading_bot/providers/`: nguồn giá (`mt5.py`, `twelvedata.py`, `binance.py` hỗ trợ `prefetch_ticks` & `min_spread`) và lịch tin ForexFactory (`news.py`).
- `trading_bot/bot/`: `client.py` (`SignalBot` & vòng lặp), `commands.py` (`/status`, `/report`, `/news`, `/export`, `/entry`), `reports.py` (`build_report_embed`, thống kê `ĐÃ THEO`), `storage.py` (đọc/ghi `state.json` & `signals.csv`).
- `tests/test_strategy.py`: bộ unit test (`python -m unittest -v`).
- `config.json`, `requirements.txt`.

## Setup
Xem README.md; lệnh đang cần chạy ở PROGRESS.md.
