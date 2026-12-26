# PROGRESS

## Đã làm (đã kiểm chứng)
- 25/12: `bot.py --check` đạt 8/8 test; MT5 kết nối được; GOLDmicro contract 1 oz, lot min 0.1, USD, đòn bẩy 66.

## Chưa kiểm chứng
- 26/12: sửa giờ giá Twelve Data (`last_quote_at`); `/status` hiện công khai, kèm tuổi giá. Cần restart bot; theo dõi quota API (trước đây cảnh báo giá cũ chặn bớt lời gọi).
- backtest.py, luồng live của bot.py, tính ký quỹ (mới rà bằng mắt).
- MT5 báo balance 0.0 (tài khoản chưa nạp hoặc đăng nhập nhầm?).
- `server_time: EU` cho XM; `min_spread: 0.51` lấy từ lúc sàn nghỉ, đo lại khi thị trường mở.
- Tin nhắn Discord và luồng live: cần thị trường mở (25/12 nghỉ lễ).

## Còn dở
- `news`, `early_close` trong config.json đang trống, người dùng tự điền.

## Bước tiếp
1. `backtest.py`. 2. Tạo bot Discord và .env (README bước 5-6). 3. Chạy bot vài ngày trên demo, đối chiếu giờ nến với chart.

## Lệnh tôi cần chạy
- `.venv\Scripts\python bot.py --check` (tuổi giá BTC/ETH phải dưới 600 giây)
- `.venv\Scripts\python backtest.py`

## Script SQL
- Không có.
