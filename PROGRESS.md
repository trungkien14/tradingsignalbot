# PROGRESS — Trading Signal Bot

## QUY ƯỚC GHI (đọc trước, áp dụng mọi phiên)
1. **Việc còn dở / chưa kiểm chứng / bước tiếp theo CHỈ ghi ở MỤC 1 (Sổ việc).** Nhật ký (mục 2) chỉ ghi ĐÃ LÀM.
2. Cuối phiên: (a) thêm 1-3 dòng vào Nhật ký; (b) việc mới thêm vào Sổ việc; (c) việc xong chuyển sang mục 3 "Đã đóng" kèm ngày, KHÔNG xóa lặng; (d) cập nhật dòng "Cập nhật lần cuối".
3. Phân biệt CHƯA KIỂM CHỨNG (code đã viết, chưa chạy) với CHƯA LÀM.
4. Mỗi dòng Sổ việc: việc | vì sao | file/vị trí | ưu tiên.
5. Kiến trúc/quyết định thiết kế -> CONTEXT.md, không ghi ở đây.

## 1. SỔ VIỆC (NGUỒN SỰ THẬT DUY NHẤT) — cập nhật lần cuối: 28/12

### A. Nợ KIỂM CHỨNG (làm trước khi thêm tính năng)
- [A13] Bot trên host: kiểm `/status`, sau đó restart xem có giữ được trạng thái không, và host có tự ngủ không. | bạn báo đã chạy, chưa có kết quả kiểm | `bot.py`, host | CAO
- [B6] Theo dõi tín hiệu trên demo (forward test) cho bộ tham số mới (`GOLDmicro` `ema50_200`, `ETHUSD` `donchian_lookback=120, min_adx=25`, `BTCUSD` `donchian_lookback=72, min_adx=0, rr=2.5, sl_atr_mult=3.5`, `SOLUSD` `donchian_lookback=168, min_adx=20, rr=2.5, sl_atr_mult=4.0`, `XRPUSD` `H4, donchian_lookback=24, min_adx=20, rr=2.5, sl_atr_mult=4.5, 144h`, `DOGEUSD` `H4, supertrend, sl_atr_mult=3.5, rr=2.5, 144h`, `DOTUSD` & `ADAUSD` `H4, bb_squeeze, sl_atr_mult=3.0, rr=2.5, 144h`) và ghi giá khớp tay để đo trượt giá thực tế (giữ lot nhỏ `0.01` BTC, `1` SOL, `80` XRP, `600` DOGE, `20` DOT, `90` ADA; `SOLUSD`, `XRPUSD`, `DOGEUSD`, `DOTUSD`, `ADAUSD` đều đã điền chi phí thật từ MT5 XM). | tránh overfit dữ liệu quá khứ & kiểm tra chi phí thực tế | `config.json`, `signals.csv` | TB

- [A14] `/news` mới: chỉ tin sắp tới, chú thích m/m q/q y/y, trả lời công khai. Chạy `bot.py --check`, deploy lên host rồi gõ `/news`. | code đã sửa 26/12, chưa chạy | `bot.py` `cmd_news` | TB

- [A15] Bỏ vốn `balance` 50 $: chạy `backtest.py`. | code đã sửa 26/12, chưa chạy | `config.json`, `backtest.py`, `twelvedata_data.py` | TB

- [A16] Tin tín hiệu đã bỏ Ký quỹ, Spread: chạy `bot.py --check`, deploy, xem tín hiệu kế tiếp. | chưa chạy | `bot.py` `step_asset` | TB

### B. Tính năng/cải tiến CHƯA LÀM (chỉ làm khi bạn yêu cầu, từng cái một)
- Chưa có.

### C. Quyết định hành vi đang mở
- Chưa có.

### D. KHÔNG LÀM (chủ ý, chỉ làm nếu đổi hợp đồng)
- Đặt/sửa/đóng lệnh: bot chỉ gửi tín hiệu.

### Bước tiếp
1. Kiểm A13; thực hiện B6 (theo dõi forward test trên demo và đo trượt giá thực tế).

## 2. NHẬT KÝ PHIÊN (chỉ ghi ĐÃ LÀM)
- 25/12 (đã kiểm chứng): `bot.py --check` đạt 8/8 test; MT5 kết nối được; GOLDmicro contract 1 oz, lot min 0.1, USD, đòn bẩy 66.
- 26/12 (đã kiểm chứng): `unittest` 18/18 (gồm test lỗi 4, 5, 6); `bot.py --check` đạt, tuổi giá 62/2/3 giây; bot khởi động trên máy, tải được 2 tin USD.
- 26/12: viết code các mục A2-A7 (trạng thái kiểm chứng ở Sổ việc).
- 26/12: chuyển PROGRESS.md, CONTEXT.md, Learning.md sang khung tài liệu mới (đã kiểm chứng: bạn xem diff và chấp nhận).
- 26/12: sửa README.md cho khớp code (A12).
- 26/12: sửa code B2 (chưa chạy).
- 26/12: thêm chi phí và báo cáo gộp vào backtest (chưa chạy).
- 26/12 (đã kiểm chứng): `backtest.py` chạy được, dữ liệu 31/05-25/12. GOLDmicro 131 lệnh +77.99 $ (DD 16.43); BTCUSD 49 lệnh +188.06 $ (DD 62.33); ETHUSD 48 lệnh -7.25 $ (DD 11.45).
- 26/12: thêm báo cáo theo R vào backtest (chưa chạy).
- 26/12 (đã kiểm chứng): lấy thông số MT5 (XM) để điền `swap_per_night` cho `BTCUSD`/`ETHUSD`; chạy lại backtest (Twelve Data) ra gộp 1252 lệnh +31.27 $ (-2.4R, Max DD 333.95 $), phát hiện `BTCUSD` lỗ sau swap (-27.15 $, DD 297.93 $).
- 26/12 (đã kiểm chứng): chạy thử nghiệm & kiểm tra sensitivity/bán niên chống overfitting trên dữ liệu MT5 thật; cập nhật `strategy.py`, `bot.py`, `backtest.py`, `config.json`, `test_strategy.py` (`unittest` 20/20 pass; `backtest.py --mt5` đạt gộp 564 lệnh, +97.92 $, +40.7R, Max DD 42.28 $).
- 26/12 (đã kiểm chứng): backtest `BTCUSD` intraday (đóng 23:00 VN, `nights=0`) trên 26.267 nến H1 MT5 thật (27/12/2023-25/12/2026) cho thấy `asian_range`, `rsi_pullback`, `donchian_trend72` đều không dương ổn định theo `$` qua cả 3 năm sau spread (30 $) + slippage (20 $) -> giữ `BTCUSD` tắt.
- 26/12 (đã kiểm chứng): nâng cấp `/report` & tổng kết tuần (tổng R, PF, Max DD, tổng gộp), thêm cảnh báo sức khỏe bot (Twelve Data >= 85% quota ngày, lỗi `news_feed` >= 3 lần liên tiếp) và vùng giá vào lệnh hợp lệ (`valid_entry_limit`, mặc định `R:R >= 1.0`) trong tin nhắn tín hiệu (`unittest` 22/22 pass; `bot.py --check` đạt).

- 26/12: sửa `/news` (lọc tin đã qua, chú thích kỳ so sánh, bỏ ephemeral); chưa chạy (A14).

- 26/12: bỏ vốn 50 $ khỏi config, backtest, Twelve Data, README; chưa chạy (A15).

- 26/12: bỏ dòng Ký quỹ, Spread khỏi tin tín hiệu; chưa chạy (A16).

- 26/12: thêm `SOLUSD` (`donchian_trend72`) vào `config.json`, README; chưa chạy (A17).
- 26/12 (đã kiểm chứng): backtest, quét tham số & kiểm định chống overfit (walk-forward theo năm/nửa năm, plateau, Bootstrap 5.000 lần) cho `SOLUSD` và `BTCUSD`; thêm `sl_atr_mult` vào `strategy.py`, nâng cấp `BTCUSD` (`enabled: true`, `donchian_trend72`, `LB=72, ADX=0, RR=2.5, SL=3.5` -> `+18.2R`, `+88.88 $`, dương cả 3 năm) & `SOLUSD` (`LB=168, ADX=20, RR=2.5, SL=4.0` -> `+19.5R`, `+158.83 $`); `unittest` 22/22 pass, push `6326fce` lên `master`.
- 28/12 (đã kiểm chứng): chạy test đối chứng nghỉ khung `23:00-07:00` VN (3 năm: giảm từ `+84.4R` xuống `+56.7R` nên không áp dụng); nghiên cứu 3 cặp Forex (`EURUSD`, `GBPUSD`, `USDJPY`) trên 3 năm H1/H4 (đều có `t < 1.0`, chưa đủ lợi thế).
- 28/12 (đã kiểm chứng): thêm `binance_data.py` (`data-api.binance.vision`, không cần API key), hỗ trợ `data_source` riêng theo từng mã trong `bot.py` và `backtest.py`, chuyển `BTCUSD`, `ETHUSD`, `SOLUSD` sang `binance` (`GOLDmicro` giữ `twelvedata`); `bot.py --check` đạt 23/23 `unittest` và tuổi giá live 23/1/0/0 giây.
- 28/12 (đã kiểm chứng): quét 6 mã crypto Binance (`XRP`, `BNB`, `AVAX`, `LINK`, `DOGE`, `ADA`); thêm `XRPUSD` với thông số MT5 XM thật (`lot=80`, `digits=5`, `spread/slip=0.00444`, `swap=-0.00066`), hỗ trợ `digits`, `timeframe: "4h"`, `exit_mode: "144h"` trong `strategy.py`, `binance_data.py`, `bot.py`, `backtest.py`; nâng cấp `XRPUSD` lên `H4` (`LB=24, ADX=20, SL=4.5, RR=2.5, 144h`) đạt `72 lệnh | +159.94 $ | +5.3R | DD 6.9R` (dương cả 3 năm, `74/81 = 91.4%` lưới tham số dương, Bootstrap `P(R>0)=71.6%`, `p=0.279`); `bot.py --check` đạt `23/23` unit test.
- 28/12 (đã kiểm chứng): thêm tính năng gắn sẵn reaction `✅`/`❌` dưới tin nhắn tín hiệu và lắng nghe `on_raw_reaction_add` để ghi nhận cột `followed` vào `state.json` & `signals.csv`, tách thống kê `ĐÃ THEO (✅)` trong `/report` và tổng kết tuần (`bot.py --check` đạt `24/24` unit test).
- 28/12 (đã kiểm chứng): nghiên cứu mở rộng 20 mã (6 Chỉ số/Hàng hóa MT5 + 14 Crypto XM qua Binance 3 năm H1/H4) và 4 chiến thuật mới; thêm `bb_squeeze` & `supertrend` vào `strategy.py`, tích hợp `DOGEUSD` (`supertrend` H4 -> `+15.5R`, `+121.80 $`), `DOTUSD` (`bb_squeeze` H4 -> `+17.5R`, `+213.31 $`), `ADAUSD` (`bb_squeeze` H4 -> `+16.8R`, `+26.99 $`) cùng thông số MT5 XM thật (và cập nhật `SOLUSD`: `spread=0.36`, `swap=-0.0503`); `bot.py --check` đạt `25/25` unit test (tuổi giá `22/1/1/1/1/0/0/0` giây), `backtest.py` gộp 8 mã đạt `1262 lệnh | +922.24 $ | +138.0R | Max DD 42.5R`.

## 3. ĐÃ ĐÓNG
- [A17] 26/12 (đã kiểm chứng): hoàn tất backtest & nâng cấp `SOLUSD` sang `LB=168, ADX=20, RR=2.5, SL=4.0` (`+19.5R`, `+158.83 $` / 3 năm; chi phí XM thật chuyển sang theo dõi ở [B6]).
- [B5] 26/12 (đã kiểm chứng): điền `swap_per_night` thật từ MT5 XM (`BTCUSD`: `-19.64 / -13.09`, `ETHUSD`: `-0.65 / -0.43`) và tắt `BTCUSD` (`enabled: false`), thêm lọc `ema50_200` cho `GOLDmicro` và `donchian_lookback=120, min_adx=25` cho `ETHUSD`.
- [B3] 26/12 (đã kiểm chứng): 1252 lệnh, +3.3R (TB +0.003R), sụt 42.9R, chưa tính swap. Không nhóm mã/chiều nào dương cả 2024, 2025 và 2026 -> chưa lọc, chưa có lợi thế được chứng minh.
- [B2] 26/12 (đã kiểm chứng): dữ liệu 27/12/2023-25/12/2026, chờ 429 hoạt động.
- [B4] 26/12 (đã kiểm chứng): net sau trượt giá (chưa có swap) GOLD +36.32 $ (DD 93.08), BTC +29.53 $ (DD 257.87), ETH +24.79 $ (DD 32.08), gộp +90.64 $ (DD 301.83), 1252 lệnh.
- [A12] README.md sửa theo code: đóng 26/12, bạn đã xem diff.

## Lệnh tôi cần chạy
- `.venv\Scripts\python bot.py --check` (tuổi giá BTC/ETH phải dưới 600 giây)
- `.venv\Scripts\python backtest.py`

## Script SQL
- Không có.
