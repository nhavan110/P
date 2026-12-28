Dưới đây là **Prompt 3A** và **Prompt 3B** (tách riêng phần Frontend JS và Backend Python của Bước 3) để bạn copy-paste đưa AI thực hiện lần lượt từng phần một cách an toàn nhất:

---

### Prompt 3A — Bước 3A: Tách `assets/js/chart-tools.js` thành các module nhỏ

```text
Hãy thực hiện Phần A của Bước 3: tách file `assets/js/chart-tools.js` (~1.924 dòng) thành các module nhỏ, dễ đọc và dễ bảo trì cho AI/con người, đảm bảo giữ nguyên 100% hành vi runtime trên GitHub Pages và GitHub Actions (không dùng bundler, tiếp tục dùng thẻ <script> theo đúng thứ tự trong `index.html`).

Yêu cầu chi tiết:
1. Đọc kỹ toàn bộ `assets/js/chart-tools.js`, `index.html`, `tests/test_indicators.mjs` và các file JS có gọi hàm từ `chart-tools.js` (xem `docs/frontend-map.md`).
2. Tạo thư mục `assets/js/chart/` và tách nội dung thành 4 module rõ ranh giới trách nhiệm:
   - `assets/js/chart/indicators.js`: định nghĩa chỉ báo (`MKT_IND_DEFS`, `MKT_CALC_TYPES`, `MKT_VAL_TYPES`) và các hàm tính toán thuần (SMA, EMA, BB, RSI, MACD, thống kê trung vị/độ lệch chuẩn). Phải khớp hoàn toàn với `tests/test_indicators.mjs`.
   - `assets/js/chart/drawings.js`: logic công cụ vẽ (đường thẳng, đường ngang, hồi quy, kênh song song), chọn/kéo nét vẽ, thanh màu/độ dày, lưu `ptv1.drawings.*` và `ptv1.drawStyle`.
   - `assets/js/chart/touch.js`: `mktEnableDoubleTap` và các xử lý cảm ứng trên thiết bị di động.
   - `assets/js/chart/stock-chart.js`: dựng `lightweight-charts`, pane giá/khối lượng/chỉ báo/định giá, markers sự kiện D/T/H/E, fullscreen & đồng bộ khung nhìn.
3. Cập nhật `index.html`:
   - Xóa thẻ `<script src="assets/js/chart-tools.js?v=..."></script>` (hoặc giữ lại file rỗng nếu cần thiết, nhưng tốt hơn là thay bằng 4 thẻ script trỏ đến 4 file trong `assets/js/chart/` theo đúng thứ tự phụ thuộc).
   - Tăng tham số `?v=...` cho các file JS/CSS vừa thay đổi.
4. Cập nhật `scripts/assemble_site.sh` (nếu cần copy thư mục `assets/js/chart/` vào `_site/`).
5. Kiểm tra và chạy thử:
   - Chạy `node --check` kiểm tra cú pháp các file JS mới.
   - Chạy `node tests/test_indicators.mjs` để xác nhận test chỉ báo pass 100%.

Báo cáo kết quả chi tiết sau khi hoàn thành.
```

---

### Prompt 3B — Bước 3B: Tách `portfolio/update_portfolio.py` thành các module gọn gàng

```text
Hãy thực hiện Phần Б của Bước 3: tách file `portfolio/update_portfolio.py` (~1.106 dòng) thành các module nhỏ, dễ đọc và dễ bảo trì, đảm bảo giữ nguyên 100% hành vi runtime và tương thích 100% với các test hiện có (`tests/test_portfolio_calc.py`).

Yêu cầu chi tiết:
1. Đọc kỹ `portfolio/update_portfolio.py` và `tests/test_portfolio_calc.py`.
2. Tách phần logic tính toán và xuất file ra các module gọn gàng trong `portfolio/`:
   - `portfolio/dnse_loader.py`: đọc và chuẩn hóa `holdings_history.csv`, `positions.csv`, `event_manual.csv` (bao gồm tách phí `FEE`).
   - `portfolio/metrics.py`: tính DR, CR, XIRR, Sharpe, MaxDrawdown, đóng góp theo mã/ngành (giữ nguyên tên hàm công khai hoặc re-export tại `update_portfolio.py` để `tests/test_portfolio_calc.py` không bị vỡ).
   - `portfolio/excel_export.py`: xuất `data/MyPortfolio.xlsx`.
   - `portfolio/update_portfolio.py`: chỉ giữ vai trò điều phối chính (fetch giá + gọi 3 module trên + ghi `data/portfolio_history.csv`, `data/data.json`).
3. Cập nhật tài liệu (`AGENTS.md`, `docs/architecture.md`) phản ánh cấu trúc file mới của portfolio.
4. Kiểm tra và chạy thử:
   - Chạy `python -m py_compile portfolio/*.py` để kiểm tra syntax.
   - Chạy `python tests/test_portfolio_calc.py` và các test liên quan để đảm bảo không lệch hành vi.

Báo cáo kết quả chi tiết sau khi hoàn thành.
```
