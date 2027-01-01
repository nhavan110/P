# AGENTS.md — Hướng dẫn nhanh cho AI Agent (repo P)

Dashboard đầu tư cá nhân (HTML/JS tĩnh trên GitHub Pages) + dữ liệu tự động qua GitHub Actions + Cloudflare Worker proxy/đồng bộ.

## Bản đồ thư mục & file trọng tâm

Muốn sửa tab/tính năng nào thì mở đúng file sau:

- **Khung trang & điều hướng**: `index.html` (chứa 5 container `#page-overview`, `#page-market`, `#page-news`, `#page-table`, `#page-watchlist`, nạp `assets/css/app.css` và 13 file JS theo thứ tự phụ thuộc), `assets/js/nav.js`, `assets/css/app.css`.
- **Tab Danh mục & Số liệu**: `assets/js/core.js` (tải `data/data.json`, `data/overview_ai.json`; render bảng, tỷ trọng, chỉ số), `assets/js/chart.js` (biểu đồ hiệu suất, panel rủi ro, đồng bộ `ptv1.*` lên Worker KV).
- **Tab Thị trường & Danh sách theo dõi**:
  - `assets/js/market.js`: điều phối 3 sub-tab (`Cổ phiếu`, `Vĩ mô & hàng hoá`, `Thành phần chỉ số`), trang `Danh sách theo dõi`, gọi Worker `/api/watchlist`.
  - `assets/js/market-detail.js`: hồ sơ 1 mã, rổ chỉ số (`baskets.json`), vĩ mô (`fred.json`, `wichart.json`, `derived.json`, `ai_outlook.json`).
  - `assets/js/chart/` (nạp đúng thứ tự này): `indicators.js` (định nghĩa & công thức chỉ báo thuần), `drawings.js` (công cụ vẽ), `touch.js` (chạm đúp), `stock-chart.js` (`renderMktChart`: giá, pane định giá từ `data/stocks/<MÃ>.json`, marker sự kiện).
  - `assets/js/company.js`: phân tích doanh nghiệp (`data/companies.json`, `data/company_ai.json`) trong `Thị trường → Cổ phiếu → Hồ sơ`.
  - `assets/js/forecast.js`: dự phóng định giá theo kế hoạch KD & `data/forecast_ai.json`.
  - `assets/js/combo.js`: mô phỏng gộp nhiều mã theo P/B, P/E, P/S dự phóng.
- **Tab Tin tức**: `assets/js/news.js` (đọc `data/news_feed.json`, lọc theo sao/mã).
- **Pipeline Danh mục (`portfolio/`)**:
  - `portfolio/update_portfolio.py`: điều phối (lấy giá, cập nhật `data/price_history.csv`, gọi 3 module dưới) → `data/portfolio_history.csv`, `data/data.json`. Cấu hình đường dẫn và `SECTOR_MAP` nằm ở đây (`market/ai_outlook.py` đọc `SECTOR_MAP` từ file này bằng `ast`, đừng chuyển đi).
  - `portfolio/dnse_loader.py`: đọc & chuẩn hoá `data/dnse/*` (holdings, positions, event_manual, tách phí `FEE`).
  - `portfolio/metrics.py`: E1, D/W, DR/CR/YR, XIRR, Sharpe, MaxDrawdown, Beta/Alpha, lợi suất & đóng góp theo mã/ngành.
  - `portfolio/excel_export.py`: xuất và định dạng `data/MyPortfolio.xlsx`.
  - `portfolio/upload_to_drive.py`: tải `data/MyPortfolio.xlsx` lên Google Drive.
  - `portfolio/fetch_company_financials.py`: đọc file `.xlsx` doanh nghiệp trên Drive (tính lại công thức bằng LibreOffice trong CI) → `data/companies.json`.
  - `portfolio/overview_ai.py`: gọi Gemini (1 request có hash cache) → `data/overview_ai.json`.
- **Pipeline Thị trường & Cổ phiếu (`market/`)**:
  - `market/fetch_market.py` + `market/market_store.py`: nối dữ liệu SSI baskets & FRED → `data/market/*.json`.
  - `market/fetch_stocks.py` + `market/stock_store.py`: nối giá, BCTC quý, sự kiện quyền & tính lại định giá → `data/stocks/<MÃ>.json`.
  - `market/ai_stats.py`: tính bảng thống kê offline → `data/market/ai_stats.json`.
  - `market/ai_outlook.py` + `market/ai_outlook_prompt.md`: gọi Gemini có cổng tiết kiệm → `data/market/ai_outlook.json` & `ai_outlook_history.json`.
  - `market/ai_events.py`: lọc sự kiện phát hành trùng (`data/events_ai.json`); cờ `--apply` áp phán quyết offline lên `data/stocks/`.
  - `market/ai_forecast.py`: dự phóng LNST/doanh thu/sự kiện bằng Gemini → `data/forecast_ai.json`.
- **Code dùng chung backend (`shared/`)**:
  - `shared/gemini_router.py`: `GeminiRouter`, `MODEL_CHAIN`/`MODEL_LIMITS`, sổ hạn mức `data/news/gemini_usage.json` và logic merge driver. Sửa router ở ĐÂY.
  - `shared/common.py`: `VN_TZ`, `read_json`, `write_json_atomic`. Chỉ dùng thư viện chuẩn (`stocks.yml` chỉ cài `requests`).
  - `pyproject.toml`: cấu hình pytest (`pythonpath = ["."]`). CI vẫn chạy `python tests/test_xxx.py`, nên script chạy trực tiếp phải tự thêm thư mục gốc vào `sys.path` trước khi `import shared`.
  - `portfolio/update_portfolio.py` cố ý giữ `VN_TZ` riêng: `tests/test_portfolio_calc.py` exec mã nguồn file này từ thư mục tạm, nơi không có `shared/`. Cũng vì vậy test tự thêm `portfolio/` vào `sys.path`; các module con được import phẳng (`from metrics import ...`) và không tự định nghĩa đường dẫn dữ liệu (nhận qua tham số, để test không ghi vào `data/` thật). Test thay nguyên văn 3 dòng trong `update_portfolio.py` (lấy giá cổ phiếu, lấy VNINDEX, guard giữa phiên).
- **Pipeline Tin tức (`crawl/`)**:
  - `crawl/news_pipeline.py`: crawl tin, gom nhóm, chấm sao & viết bối cảnh qua Gemini → `data/news_feed.json`, cache `data/news/*`.
  - `crawl/gemini_router.py`: shim mỏng trỏ sang `shared/gemini_router.py` (giữ CLI `merge-driver` cho workflow và `import gemini_router` cũ).
  - `crawl/article_text.py`, `crawl/web_search.py`: tải nội dung bài báo & tra tin (Antigravity SDK / Google News RSS).
- **Cloudflare Worker (`worker/`)**: `worker/src/index.js` & `worker/wrangler.toml` (API KV watchlist/prefs, proxy VNDirect/Vietcap IQ, Cron Trigger kích hoạt `market.yml` + `news.yml`).
- **Đóng gói GitHub Pages**: `scripts/assemble_site.sh` (tạo thư mục `_site/`).
- **Workflow CI/CD**: `.github/workflows/{update,stocks,market,news}.yml`; build + deploy Pages dùng chung `.github/workflows/pages.yml`.
- **Tài liệu chi tiết**: `docs/architecture.md`, `docs/data-contracts.md`, `docs/frontend-map.md`.

## Quy tắc bất biến (Guardrails)

1. **Không sửa tay hoặc commit đè dữ liệu sinh tự động**:
   - `data/dnse/*` (dữ liệu gốc từ máy local DNSE; đẩy `manifest.json` sẽ kích hoạt `update.yml` & `stocks.yml`).
   - `data/portfolio_history.csv`, `data/data.json`, `data/MyPortfolio.xlsx` (do pipeline `portfolio/update_portfolio.py` sinh).
   - `data/news/gemini_usage.json` (sổ hạn mức Gemini dùng chung giữa `news.yml`, `market.yml`, `update.yml`).
   - Lưu ý: `data/company_ai.json` là file tổng hợp/commit tay, không có bước AI nào ghi đè. Trước khi tạo/sửa file này, đọc và làm theo `docs/company-ai-prompt.md`, rồi chạy `python tests/test_company_ai.py`.
2. **Mọi script gọi Gemini phải thoát mã 0 khi thiếu `GEMINI_API_KEY` hoặc hết hạn mức**:
   - Áp dụng bắt buộc cho `portfolio/overview_ai.py`, `market/ai_outlook.py`, `crawl/news_pipeline.py` (cũng như `market/ai_events.py`, `market/ai_forecast.py`). Khi lỗi AI phải giữ nguyên dữ liệu cũ.
   - Luôn đi qua `shared/gemini_router.py` để cộng đúng sổ `data/news/gemini_usage.json`.
3. **Đồng bộ đóng gói web**: Khi thêm hoặc đổi tên bất kỳ file JSON công khai nào cho dashboard, **bắt buộc cập nhật `scripts/assemble_site.sh`**. Không đưa `data/dnse/`, `data/news/`, `data/market/ai_stats.json`, `archive/`, file `.xlsx` hoặc `.py` lên `_site/`.
4. **Cache-busting frontend**: Khi sửa bất kỳ file nào trong `assets/js/*` hoặc `assets/css/app.css`, **phải tăng tham số `?v=...`** tương ứng trong `index.html`.
5. **Merge driver cho sổ hạn mức Gemini**: `crawl/gemini_router.py` đang được `.github/workflows/{market,news,update}.yml` gọi làm git merge driver (`git config merge.geminiusage.driver "python3 crawl/gemini_router.py merge-driver %O %A %B"`), khớp với dòng `data/news/gemini_usage.json merge=geminiusage` trong `.gitattributes`. File này là shim, logic nằm ở `shared/gemini_router.py`, nên không xoá `shared/`. Không đổi CLI `merge-driver %O %A %B` hoặc format sổ mà không cập nhật đồng thời `.gitattributes` và cả 3 workflow.
6. **Không ignore `data/` trong `.gitignore`**: Repo dùng git làm nơi lưu dữ liệu & cache cho GitHub Actions/Pages. File lớn được loại khỏi AI index qua `.aiignore`.

## Kiểm thử offline sau khi sửa code

Chạy đúng nhóm test liên quan (hoặc toàn bộ) trước khi kết thúc. Lưu ý không cần mạng, không cần `GEMINI_API_KEY`:

### Python (`tests/test_*.py`)
```bash
# Nhóm danh mục & doanh nghiệp (chạy trong update.yml)
python tests/test_portfolio_calc.py
python tests/test_company_financials.py
python tests/test_company_ai.py

# Nhóm cổ phiếu & sự kiện (chạy trong stocks.yml)
python tests/test_stock_store.py
python tests/test_fetch_stocks.py
python tests/test_fin_probe.py
python tests/test_ai_events.py

# Nhóm thị trường, thống kê, AI & crawl (chạy trong market.yml + test router)
python tests/test_market_store.py
python tests/test_ai_stats.py
python tests/test_ai_outlook.py
python tests/test_gemini_ledger.py
python tests/test_gemini_rotate.py
python tests/test_article_text.py
python tests/test_web_search.py
```

### Node.js (`tests/test_*.mjs`)
```bash
node tests/test_forecast.mjs
node tests/test_indicators.mjs
```

## Ghi chú môi trường & an toàn
- `vnai` / `vnstock` trong `update.yml` có workaround qua `./vendor/vnai_stub` và cài `--no-deps` từ GitHub do PyPI quarantine.
- Worker yêu cầu `MIN_SECRET_LEN = 8` khớp với `MKT_MIN_SECRET_LEN` trong `assets/js/core.js`, và chuỗi cron `0 1 * * *` trong `worker/wrangler.toml` phải khớp `CRON_WORKFLOWS` trong `worker/src/index.js`.
