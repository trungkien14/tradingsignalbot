# CONTEXT (quyết định kiến trúc)

- Chỉ đọc MT5: mọi lời gọi MT5 nằm trong mt5_data.py; test cấm hàm đặt lệnh.
- strategy.py thuần, dùng chung cho bot live và backtest để hai bên không lệch logic.
- Mọi giờ đổi sang giờ VN ngay khi đọc; quy tắc giờ server cấu hình bằng `server_time`.
- Trạng thái ở state.json (ghi nguyên tử) để khởi động lại không phát trùng.
- signals.csv chỉ ghi thêm: một dòng OPEN lúc phát, một dòng kết quả lúc hết giờ.
- Lưu bền miễn phí: sao lưu state.json, signals.csv vào kênh Discord riêng (`DISCORD_BACKUP_CHANNEL_ID`); chỉ khôi phục khi file local chưa có; khôi phục lỗi thì không sao lưu.
