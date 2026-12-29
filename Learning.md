# Learning (DevOps / MLOps)

## (1) Gọi dịch vụ ngoài
- Thử lại & giới hạn: `retry cooldown`, `backoff`, `jitter`, `rate limit`, `multi-provider routing / quota offloading` (tách nguồn theo loại tài sản để giảm tải API có giới hạn ngày)
- Hiệu năng mạng: `HTTP Keep-Alive / connection pooling` (`requests.Session` tái sử dụng TCP/TLS), `batch prefetching` (gom nhiều symbol vào 1 API call để tránh độ trễ tuần tự)
- Gọi chặn & bất đồng bộ: `blocking call trong event loop`, `thread pool offload`, `interaction defer / response deadline`

## (2) Độ tin cậy & khôi phục
- Sao lưu trạng thái: `off-host backup / restore`, `RPO`
- Cô lập lỗi & bí mật: `fault isolation`, `secret leakage qua thông báo lỗi và log`
- Ghi trạng thái: `atomic file write`, `idempotency (chống gửi trùng)`

## (3) Logging, monitoring & debug
- Dữ liệu cũ: `staleness check`, `event time`, `bucket time (giờ mở nến)`
- Độ phủ dữ liệu: `silent truncation`, `API pagination`
- Trạng thái cảnh báo: `unknown state`, `false recovery`, `consecutive failure threshold` (ngưỡng lỗi liên tiếp mới báo), `quota alerting` (cảnh báo trước khi chạm trần ngày)

## (4) Đánh giá chiến lược & chống overfitting
- Đo lường đúng lợi thế: `R-multiple expectancy`, `Profit Factor (PF)`, `Recovery Factor (PnL / Max DD)`, `lot cố định vs risk % cố định`
- Chi phí thực tế: `spread`, `slippage`, `swap_per_night` (phí qua đêm có thể đảo chiều lợi nhuận), `Max Slippage / Entry Zone` (bảo toàn R:R tối thiểu khi vào trễ), `timeframe & cost-to-ATR ratio` (spread/slippage cao trên H1 có thể ăn mòn kỳ vọng R; nâng khung lên H4 giúp tăng ATR và giảm tỷ trọng chi phí/1R)
- Chống overfitting: `parameter sensitivity (plateau vs spike)`, `semi-annual / walk-forward stability`, `live-backtest parity (lịch sử nến đồng nhất)`, `t-stat / p-value của Mean R`, `Bootstrap resampling & độ tập trung Top 5% lệnh thắng`

## Câu hỏi (phân loại theo chủ đề)

Thử lại & giới hạn
- Nguồn phụ chết thì nên chạy tiếp (fail-open) hay dừng (fail-closed)?
- Làm sao biết một nguồn đã hỏng nhiều giờ liền?

Gọi chặn & bất đồng bộ
- Đo thế nào để biết event loop đang bị chặn?
- Một lời gọi treo trên luồng phụ duy nhất thì việc gì bị kẹt theo?

Sao lưu trạng thái
- Khôi phục lỗi thì làm gì để không đè bản tốt?
- Lần gần nhất bạn thử khôi phục thật là khi nào?

Cô lập lỗi & bí mật
- Lỗi lặp lại liên tục thì cảnh báo thế nào để không bị spam?
- Key đã nằm trong log thì xử lý ra sao?

Ghi trạng thái
- Tiến trình chết giữa lúc gửi tin và lưu trạng thái thì sao?

Dữ liệu cũ
- Cảnh báo phân biệt thế nào giữa thị trường nghỉ và đường truyền hỏng?
- Ai báo cho bạn khi chính tiến trình giám sát chết?

Độ phủ dữ liệu
- Làm sao phát hiện job chạy thành công nhưng chỉ nhận một phần dữ liệu yêu cầu?

Trạng thái cảnh báo
- Ngừng kiểm tra theo lịch thì cảnh báo đang mở nên xử lý thế nào?

Đánh giá & chống overfitting
- Tại sao lãi USD dương nhưng tổng R vẫn có thể âm khi đánh lot cố định?
- Làm sao phân biệt bộ tham số nằm trên vùng ổn định (plateau) với một điểm tối ưu ăn may (spike)?
- Tại sao logic lấy nến ở bot live phải khớp độ dài lịch sử với backtest khi bật bộ lọc EMA/ADX?
- Khi giá chạy trễ lúc vào tay, giữ R:R tối thiểu thế nào để không phá vỡ kỳ vọng dương của chiến lược?
- Vì sao một chiến lược có tổng R dương trên cao nguyên tham số vẫn có thể có `p-value > 0.10` hoặc đảo chiều âm khi bỏ Top 5% lệnh thắng lớn nhất?
