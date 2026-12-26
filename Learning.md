# Learning (từ khóa vận hành)

## Monitoring
- Phát hiện dữ liệu cũ (staleness check), event time và giờ mở nến (bucket time)
  - Cảnh báo phân biệt thế nào giữa thị trường nghỉ và đường truyền hỏng?
  - Ai báo cho bạn khi chính tiến trình giám sát chết?
- Trạng thái "chưa kiểm tra" khác "đã phục hồi" (unknown state, false recovery)
  - Ngừng kiểm tra theo lịch thì cảnh báo đang mở nên xử lý thế nào?

## Độ tin cậy
- Sao lưu/khôi phục trạng thái ngoài máy (RPO)
  - Khôi phục lỗi thì làm gì để không đè bản tốt?
  - Lần gần nhất bạn thử khôi phục thật là khi nào?
- Cô lập lỗi (fault isolation), lộ bí mật qua thông báo lỗi và log
  - Lỗi lặp lại liên tục thì cảnh báo thế nào để không bị spam?
  - Key đã nằm trong log thì xử lý ra sao?
- Ghi file nguyên tử, lưu trạng thái chống gửi trùng (idempotency)
  - Tiến trình chết giữa lúc gửi tin và lưu trạng thái thì sao?

## Gọi dịch vụ ngoài
- Thử lại có giãn cách (retry cooldown, backoff, jitter), giới hạn tốc độ (rate limit)
  - Nguồn phụ chết thì nên chạy tiếp (fail-open) hay dừng (fail-closed)?
  - Làm sao biết một nguồn đã hỏng nhiều giờ liền?
- Lời gọi chặn trong event loop, đẩy sang thread pool, hạn phản hồi interaction (defer)
  - Đo thế nào để biết event loop đang bị chặn?
  - Một lời gọi treo trên luồng phụ duy nhất thì việc gì bị kẹt theo?
