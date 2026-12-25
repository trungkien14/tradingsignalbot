# Bot tín hiệu vàng (chỉ gửi tín hiệu, không đặt lệnh)

## Cài đặt từng bước (Windows)

1. **Python**: cài Python 3.12 bản 64-bit từ python.org. Ở màn hình đầu, tick "Add python.exe to PATH".
2. **MT5**: mở terminal XM, đăng nhập. Trong Market Watch, chuột phải > Show All để thấy `GOLDmicro`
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
   - Mục OAuth2 > URL Generator: chọn scope `bot`, quyền `View Channels` và `Send Messages`.
     Mở link vừa tạo để mời bot vào server của bạn.
   - Trong Discord: Settings > Advanced > bật Developer Mode. Chuột phải kênh > Copy Channel ID.
6. **File .env**: chạy `copy .env.example .env`, rồi `notepad .env`, dán token và ID kênh.
   Không gửi file này cho ai. Lộ token thì Reset Token ngay.
7. **Backtest**: `.venv\Scripts\python backtest.py`
8. **Chạy bot**: `.venv\Scripts\python bot.py` (dừng bằng Ctrl+C).
   Máy phải bật, không Sleep, MT5 phải mở.

## config.json (giờ Việt Nam)

- `news`: `"2027-01-13"` bỏ cả ngày; `"2027-01-13 20:30"` chặn tín hiệu trong 60 phút trước và sau.
  Bạn tự lấy lịch CPI, việc làm, Fed từ lịch kinh tế. Tin Fed thường ra khoảng 01:00-02:00 sáng
  hôm sau theo giờ VN: muốn nghỉ thì ghi ngày (không ghi giờ).
- `early_close`: `{"2026-12-31": "22:00"}` = ngày đó sàn đóng 22:00, bot nhắc trước 15 phút.
  Bot không tự biết lịch nghỉ lễ của sàn.
- `server_time`: `EU` hoặc `US`, là quy tắc đổi giờ mùa hè của server. **Chưa kiểm chứng với XM.**
  Hai kiểu chỉ khác nhau vài tuần trong tháng 3 và tháng 10-11. Bot cảnh báo nếu giờ live bị lệch.
- `min_spread`: spread thấp nhất dùng khi backtest. Đặt theo spread thật mà `--check` in ra lúc thị trường mở.

## Giới hạn cần biết

- TP/SL/TIME trong `signals.csv` là kết quả **lý thuyết**, không phải lệnh thật của bạn.
- Backtest chỉ lọc tin có trong `news`, chưa tính trượt giá.
- Nếu Discord hoặc máy tính tắt, bot không thể cảnh báo bạn. Hãy luôn đặt SL ngay trên MT5.
- Số dư 50 $: mỗi lệnh thua tối đa khoảng 2 $ (4%), chuỗi thua liên tiếp làm vốn giảm nhanh.
