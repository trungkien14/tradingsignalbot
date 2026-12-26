# PROGRESS

## Đã làm (đã kiểm chứng)
- 25/12: `bot.py --check` đạt 8/8 test; MT5 kết nối được; GOLDmicro contract 1 oz, lot min 0.1, USD, đòn bẩy 66.

- 26/12: `unittest` 18/18 (gồm test lỗi 4, 5, 6); `bot.py --check` đạt, tuổi giá 62/2/3 giây; bot khởi động trên máy, tải được 2 tin USD.

## Chưa kiểm chứng
- Lỗi 4, 5, 6 trên luồng live (test đã đạt): thử `/status` lúc vừa khởi động và cuối tuần.
- 26/12: sao lưu/khôi phục qua Discord. Cần kênh riêng tư (xem, gửi, đính kèm file, đọc lịch sử) và `DISCORD_BACKUP_CHANNEL_ID` trên Render/.env; thử restart rồi `/export`, `/status`.
- 26/12: chạm TP/SL thì ghi kết quả sớm (dò M1 mỗi giờ, thêm tối đa ~72 lượt API/ngày); lệnh đã ghi kết quả không còn được nhắc đóng.
- 26/12: API key Twelve Data gửi qua header `Authorization`, không còn trong URL/lỗi/log.
- 26/12: lỗi một mã không còn chặn mã sau, có báo Discord (`step()` + 1 test).
- 26/12: live BTC/ETH tải 60 ngày H1 (trước 14) để EMA200 khớp backtest.
- 26/12: sửa giờ giá Twelve Data (`last_quote_at`); `/status` hiện công khai, kèm tuổi giá. Cần restart bot; theo dõi quota API (trước đây cảnh báo giá cũ chặn bớt lời gọi).
- backtest.py, luồng live của bot.py, tính ký quỹ (mới rà bằng mắt).
- MT5 báo balance 0.0 (tài khoản chưa nạp hoặc đăng nhập nhầm?).
- `server_time: EU` cho XM; `min_spread: 0.51` lấy từ lúc sàn nghỉ, đo lại khi thị trường mở.
- Tin nhắn Discord và luồng live: cần thị trường mở (25/12 nghỉ lễ).

## Còn dở
Lỗi tìm thấy khi rà 26/12 (chưa sửa, xếp theo mức độ):
- `news`, `early_close` trong config.json đang trống, người dùng tự điền.

## Bước tiếp
1. `backtest.py`. 2. Tạo bot Discord và .env (README bước 5-6). 3. Chạy bot vài ngày trên demo, đối chiếu giờ nến với chart.

## Lệnh tôi cần chạy
- `.venv\Scripts\python bot.py --check` (tuổi giá BTC/ETH phải dưới 600 giây)
- `.venv\Scripts\python backtest.py`

## Script SQL
- Không có.
