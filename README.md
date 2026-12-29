# Bot tín hiệu vàng, BTC, ETH, SOL, XRP, DOGE, DOT, ADA (chỉ gửi tín hiệu, không đặt lệnh)

## Mã và chiến lược (`assets` trong `config.json`)

| Mã | Chiến lược | SL | Thoát muộn nhất | Cuối tuần |
|---|---|---|---|---|
| GOLDmicro | `asian_range`: nến H1 đóng ngoài range 08:00-12:00, lọc xu hướng `EMA50/200` | cạnh đối diện của range | 23:00 cùng ngày | nghỉ |
| BTCUSD | `donchian_trend72`: phá đỉnh/đáy 72 nến H1 theo xu hướng (`rr = 2.5`) | 3.5 x ATR(14) | 72 giờ | chạy |
| ETHUSD | `donchian_trend72`: phá đỉnh/đáy 120 nến H1 theo xu hướng, `ADX(14) >= 25` | 2.5 x ATR(14) | 72 giờ | chạy |
| SOLUSD | `donchian_trend72`: phá đỉnh/đáy 168 nến H1 theo xu hướng, `ADX(14) >= 20`, `rr = 2.5` | 4.0 x ATR(14) | 72 giờ | chạy |
| XRPUSD | `donchian_trend72` (H4): phá đỉnh/đáy 24 nến H4 theo xu hướng, `ADX(14) >= 20`, `rr = 2.5` | 4.5 x ATR(14) | 144 giờ | chạy |
| DOGEUSD | `supertrend` (H4): `ST(10, 3.0)` đảo chiều thuận `EMA200`, `rr = 2.5` | 3.5 x ATR(14) | 144 giờ | chạy |
| DOTUSD | `bb_squeeze` (H4): nén `BB(20, 2.0)` dưới trung vị 50 nến + phá vỡ thuận `EMA50/200`, `rr = 2.5` | 3.0 x ATR(14) | 144 giờ | chạy |
| ADAUSD | `bb_squeeze` (H4): nén `BB(20, 2.0)` dưới trung vị 50 nến + phá vỡ thuận `EMA50/200`, `rr = 2.5` | 3.0 x ATR(14) | 144 giờ | chạy |

TP = `rr` x khoảng SL (mặc định 1.5; `BTCUSD`, `SOLUSD`, `XRPUSD`, `DOGEUSD`, `DOTUSD`, `ADAUSD` dùng 2.5). Mỗi mã tối đa một tín hiệu mỗi ngày, và không phát mới khi lệnh cũ còn mở. Tin nhắn tín hiệu kèm **Vùng vào hợp lệ** (mặc định giữ `R:R >= 1.0`, chỉnh bằng `min_entry_rr`) để tránh đuổi giá khi mở app trễ.

Nguồn giá chọn bằng `data_source`: `twelvedata` (mặc định cho vàng, cần `TWELVEDATA_API_KEY`), `binance` (miễn phí, không cần key, đang dùng cho nhóm Crypto: `BTCUSD`, `ETHUSD`, `SOLUSD`, `XRPUSD`, `DOGEUSD`, `DOTUSD`, `ADAUSD`) hoặc `mt5` (chỉ Windows, chỉ đọc); có thể đặt riêng cho từng mã trong `assets`.

## Cài đặt từng bước (Windows)

1. **Python**: cài Python 3.12 bản 64-bit từ python.org. Ở màn hình đầu, tick "Add python.exe to PATH".
2. **MT5** (bỏ qua nếu `data_source` là `twelvedata`): mở terminal XM, đăng nhập. Trong Market Watch, chuột phải > Show All để thấy `GOLDmicro`
   (nếu XM đặt tên khác, sửa `symbol` trong `config.json`). Để nút **Algo Trading TẮT**.
   Vào Tools > Options > Charts, đặt Max bars in chart = Unlimited rồi khởi động lại MT5.
3. **Thư viện**: mở PowerShell, chạy lần lượt:
   ```
   cd D:\Vibe\TradingSignalBot
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
4. **Kiểm tra** (chạy được cả khi chưa có Discord):
   ```
   .venv\Scripts\python bot.py --check
   ```
5. **Tạo bot Discord**:
   - Vào https://discord.com/developers/applications > New Application.
   - Mục Bot > Reset Token > sao chép token.
   - Mục OAuth2 > URL Generator: chọn scope `bot` và `applications.commands`, quyền `View Channels`, `Send Messages`,
     `Attach Files`, `Read Message History`, `Add Reactions`.
     Mở link vừa tạo để mời bot vào server của bạn.
   - Trong Discord: Settings > Advanced > bật Developer Mode. Chuột phải kênh > Copy Channel ID.
6. **File .env**: chạy `notepad .env`, ghi mỗi biến một dòng dạng `TÊN=giá trị`:
   - `DISCORD_TOKEN`, `DISCORD_CHANNEL_ID` (bắt buộc).
   - `TWELVEDATA_API_KEY` (bắt buộc khi `data_source` là `twelvedata`).
   - `DISCORD_BACKUP_CHANNEL_ID` (tùy chọn): kênh riêng tư để sao lưu `state.json`, `signals.csv`.

   Không gửi file này cho ai. Lộ token thì Reset Token ngay.
7. **Backtest**: `.venv\Scripts\python backtest.py` (hoặc thêm `--mt5` / `--twelvedata` / `--binance` để ép dùng một nguồn cho tất cả mã)
8. **Chạy bot**: `.venv\Scripts\python bot.py` (dừng bằng Ctrl+C).
   Máy phải bật, không Sleep; dùng `mt5` thì MT5 phải mở.
   Lệnh Discord: `/status` (Embed phân nhóm trạng thái, kèm lãi/lỗ tạm tính `$`/`R` đã tính `min_spread` + `swap_per_night` và lượt API), `/entry` (cập nhật giá vào thực tế cho lệnh đang mở, tự tính lại rủi ro/lãi kỳ vọng), `/report` (Embed tỉ lệ thắng, lãi ròng `$`, tổng R, Profit Factor, Max DD và mục `ĐÃ THEO`), `/news`, `/export`. React `✅`/`❌` dưới tin nhắn tín hiệu để báo cho bot biết có theo lệnh hay không. Bot tự gửi tổng kết tuần vào tối Chủ Nhật và cảnh báo khi Twelve Data gần hết quota ngày hoặc lịch tin lỗi 3 lần liên tiếp.

## config.json (giờ Việt Nam)

- Tin USD mạnh trong tuần được tự tải; `news` dùng để thêm tay.
- `news`: `"2027-01-13"` bỏ cả ngày; `"2027-01-13 20:30"` chặn tín hiệu trong 60 phút trước và sau.
  Tin Fed thường ra khoảng 01:00-02:00 sáng
  hôm sau theo giờ VN: muốn nghỉ thì ghi ngày (không ghi giờ).
- `early_close`: `{"2026-12-31": "22:00"}` = ngày đó sàn đóng 22:00, bot nhắc trước 15 phút.
  Bot không tự biết lịch nghỉ lễ của sàn.
- `server_time`: `EU` hoặc `US`, là quy tắc đổi giờ mùa hè của server. **Chưa kiểm chứng với XM.**
  Hai kiểu chỉ khác nhau vài tuần trong tháng 3 và tháng 10-11. Bot cảnh báo nếu giờ live bị lệch.
- `min_spread`: spread thấp nhất dùng khi backtest. Đặt theo spread thật mà `--check` in ra lúc thị trường mở.

## Giới hạn cần biết

- TP/SL/TIME trong `signals.csv` là kết quả **lý thuyết**, không phải lệnh thật của bạn.
- Backtest chỉ lọc tin có trong `news`, đã trừ trượt giá giả định (`entry_slippage`) và phí qua đêm (`swap_per_night`), nhưng vẫn cần đối chiếu thêm trượt giá thực tế khi vào lệnh tay.
- Nếu Discord hoặc máy tính tắt, bot không thể cảnh báo bạn. Hãy luôn đặt SL ngay trên MT5.
- `max_sl_distance` đang để `null` nên rủi ro mỗi lệnh KHÔNG bị chặn trần: xem dòng "Rủi ro" trong tín hiệu
  trước khi vào lệnh. Khối lượng vào lệnh do bạn tự quyết định.
