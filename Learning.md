# Learning (từ khóa vận hành)

## Monitoring
- Phát hiện dữ liệu cũ (staleness check), event time và giờ mở nến (bucket time)
  - Cảnh báo phân biệt thế nào giữa thị trường nghỉ và đường truyền hỏng?
  - Ai báo cho bạn khi chính tiến trình giám sát chết?

## Độ tin cậy
- Sao lưu/khôi phục trạng thái ngoài máy (RPO)
  - Khôi phục lỗi thì làm gì để không đè bản tốt?
  - Lần gần nhất bạn thử khôi phục thật là khi nào?
- Cô lập lỗi (fault isolation), lộ bí mật qua thông báo lỗi và log
  - Lỗi lặp lại liên tục thì cảnh báo thế nào để không bị spam?
  - Key đã nằm trong log thì xử lý ra sao?
- Ghi file nguyên tử, lưu trạng thái chống gửi trùng (idempotency)
  - Tiến trình chết giữa lúc gửi tin và lưu trạng thái thì sao?
