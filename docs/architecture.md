# Kiến trúc hệ thống (repo P)

Repo gồm 3 thành phần chính: **4 GitHub Actions workflows** sinh & commit dữ liệu tĩnh, **1 Cloudflare Worker** làm proxy/KV/cron trigger, và **1 script đóng gói (`scripts/assemble_site.sh`)** xuất `_site/` lên GitHub Pages.

## 1. Bốn luồng GitHub Actions Workflows

Tất cả workflow deploy đều tách `build-site` → `deploy` và xếp hàng chung `concurrency.group: pages-deploy` (`cancel-in-progress: false`) để không ghi đè Pages chồng nhau.

| Workflow | Kích hoạt | Việc làm chính | Dữ liệu ghi & commit |
| --- | --- | --- | --- |
| `.github/workflows/update.yml` (`Update Portfolio`) | Push `data/dnse/manifest.json` trên `main`, hoặc `workflow_dispatch` | Cài `requirements.txt` (+ `vendor/vnai_stub` & `vnstock@v4.0.4`), chạy test `test_portfolio_calc.py` + `test_company_financials.py` → `portfolio/update_portfolio.py` → `upload_to_drive.py` (tùy chọn) → cài LibreOffice + `fetch_company_financials.py` (tùy chọn) → `overview_ai.py` (tùy chọn, thoát 0 khi lỗi) | `git add data/` (dùng merge driver `geminiusage` khi rebase) |
| `.github/workflows/stocks.yml` (`Update Stocks`) | Song song với `update.yml` khi push `data/dnse/manifest.json`; cron dự phòng `0 12 * * 1-5` (19:00 VN, job `guard` bỏ qua nếu hôm nay đã có `update.yml` chạy do push); hoặc `workflow_dispatch` (input `full_fin`) | Chạy test `test_stock_store.py`, `test_fetch_stocks.py`, `test_fin_probe.py`, `test_ai_events.py` → `market/fetch_stocks.py` → `market/ai_events.py --apply` (áp phán quyết đã lưu, không gọi AI). Nếu có mã có BCTC mới/sửa thì job `trigger-bctc` dispatch repo BCTC (`BCTC_DISPATCH_TOKEN`) | `git add data/stocks/` |
| `.github/workflows/market.yml` (`Update Market`) | `workflow_dispatch` (input `source`, `full_fred` — Worker gửi `source=cloudflare` lúc 08:00 VN mỗi ngày); cron dự phòng `30 1 * * *` (08:30 VN, `guard` bỏ qua nếu hôm nay đã có lượt `cloudflare` chạy/thành công) | Test `test_market_store.py` → `market/fetch_market.py` → test `test_ai_stats.py`, `test_ai_outlook.py`, `test_gemini_ledger.py`, `test_ai_events.py`, `test_article_text.py`, `test_web_search.py` → `market/ai_stats.py` → `market/ai_outlook.py` → `market/ai_events.py` → `market/ai_forecast.py` (3 bước AI đều `continue-on-error: true`) | `git add data/market/ data/news/gemini_usage.json` + `data/forecast_ai.json`, `data/events_ai.json` nếu tồn tại (dùng merge driver `geminiusage`) |
| `.github/workflows/news.yml` (`Update News`) | `workflow_dispatch` (input `source` — Worker gửi `source=cloudflare` lúc 08:00 VN); cron dự phòng `30 1 * * *` (08:30 VN, `guard` tương tự `market.yml`) | Cài `crawl/requirements.txt` (Python 3.12) → `crawl/news_pipeline.py` → ghi tóm tắt `crawl/_out/run_log.md` vào `$GITHUB_STEP_SUMMARY` (chỉ upload artifact `news-debug` khi job fail) | `git add data/news_feed.json data/news/` (dùng merge driver `geminiusage`) |

### Gộp sổ hạn mức Gemini dùng chung
- `news.yml`, `market.yml`, `update.yml` đều có thể ghi `data/news/gemini_usage.json` (1 dòng JSON).
- `.gitattributes` gán `data/news/gemini_usage.json merge=geminiusage`.
- Cả 3 workflow cấu hình `git config merge.geminiusage.driver "python3 crawl/gemini_router.py merge-driver %O %A %B"` để cộng dồn request theo công thức `A + B - BASE` khi `git pull --rebase`.

### Code dùng chung backend (`shared/`)

| Module | Nội dung | Nơi dùng |
| --- | --- | --- |
| `shared/gemini_router.py` | `GeminiRouter`, `MODEL_CHAIN`, `MODEL_LIMITS`, sổ hạn mức, `merge_ledgers` | `news_pipeline.py`, `ai_outlook.py`, `ai_events.py`, `ai_forecast.py`, `overview_ai.py` |
| `shared/common.py` | `VN_TZ`, `read_json`, `write_json_atomic` | `portfolio/`, `market/`, router |

- `crawl/gemini_router.py` là shim: chạy trực tiếp thì gọi `shared.gemini_router.main()` (merge driver), được import thì trỏ thẳng tới module `shared.gemini_router`.
- `shared/` chỉ phụ thuộc thư viện chuẩn khi import (`google-genai` nạp lười), không được copy lên `_site/`.
- `pyproject.toml` đặt `pythonpath = ["."]` và `testpaths = ["tests"]` cho pytest. Workflow không dùng pytest mà chạy từng `python tests/test_xxx.py`.

### Pipeline Danh mục (`portfolio/`)

| File | Vai trò |
| --- | --- |
| `update_portfolio.py` | Điểm chạy duy nhất: cấu hình, lấy giá (cổ phiếu: VNDirect; VNINDEX: VNDirect, dự phòng vnstock), cập nhật `data/price_history.csv`, kiểm tra thiếu giá, gọi các module, ghi `data/portfolio_history.csv` và `data/data.json` |
| `dnse_loader.py` | Đọc & chuẩn hoá `holdings_history.csv`, `positions.csv`, `event_manual.csv`; gán D/W, phí `FEE` vào phiên giao dịch |
| `metrics.py` | E1, vốn có sẵn, DR/CR/MR/YR, Sharpe, MaxDrawdown, Beta/Alpha/Volatility/Correlation, XIRR, lợi suất & đóng góp theo mã/ngành |
| `excel_export.py` | Ghi và định dạng `data/MyPortfolio.xlsx` |

- Luồng phụ thuộc một chiều: `update_portfolio` → `dnse_loader`, `metrics`, `excel_export`; `metrics` → `dnse_loader`.
- Thứ tự gọi các hàm `add_*` trong `update_portfolio.py` quyết định thứ tự cột của `portfolio_history.csv`.

## 2. Vai trò của `worker/src/index.js` (`p-market-worker`)

Cấu hình trong `worker/wrangler.toml`: bind KV `WATCHLIST_KV`, `ALLOWED_ORIGIN` mặc định `https://nhavan110.github.io`, `GH_OWNER=nhavan110`, `GH_REPO=P`, `GH_REF=main`, cron `0 1 * * *` (08:00 VN).

1. **Quản lý CORS, Rate limit & Health**:
   - Kiểm tra `Origin` theo `ALLOWED_ORIGIN` (chấp nhận `localhost`/`127.0.0.1` khi `DEV_MODE=1`).
   - Giới hạn thô `80 request/phút/IP` trong isolate memory.
   - `GET /api/health` trả `{ ok: true, time }`.
2. **Đồng bộ dữ liệu cá nhân qua Cloudflare KV (`WATCHLIST_KV`)**:
   - Xác thực bằng header `Authorization` (mã bí mật dài ≥ `MIN_SECRET_LEN = 8`, băm SHA-256 làm key KV).
   - `GET/PUT /api/watchlist` (`wl:<sha256>`): lưu tối đa 200 mã CK.
   - `GET/PUT /api/prefs` (`pf:<sha256>`): hợp nhất các khóa `ptv1.*` (trừ `ptv1.marketSecret`, `ptv1.workerUrl`) theo timestamp `t` mới hơn thắng, giới hạn 900 KB.
3. **Proxy GET theo whitelist + Cache API**:
   - **VNDirect finfo (`api-finfo.vndirect.com.vn/v4`)**: `/api/vnd/prices` (TTL 15 phút, tự phân trang tối đa 8 trang và chuẩn hóa giá ×1000 kèm `rawClose`), `/api/vnd/profile`, `/api/vnd/personnel` (lọc trường an toàn), `/api/vnd/forecast` (TTL 12 giờ).
   - **Vietcap IQ (`iq.vietcap.com.vn`)**: `/api/vci/details`, `/api/vci/shareholder`, `/api/vci/relationship`, `/api/vci/statistics-financial`, và `/api/vci/valuation-inputs` (tổng hợp BCTC quý từ `metrics` + `INCOME_STATEMENT` + `BALANCE_SHEET`). Mọi gọi upstream Vietcap đều giãn cách ≥ 3 giây, TTL 12 giờ.
4. **Cron Trigger → GitHub Actions**:
   - Handler `scheduled()` ánh xạ `CRON_WORKFLOWS['0 1 * * *'] = ['market.yml', 'news.yml']` (phải khớp `crons` trong `wrangler.toml`).
   - Gọi GitHub API `workflow_dispatch` kèm `inputs: { source: 'cloudflare' }`, thử lại tối đa 2 lần (cách 5 giây).

## 3. Cách `scripts/assemble_site.sh` đóng gói `_site/`

Được gọi ở job `build-site` của cả 4 workflow để dựng site tĩnh công khai (không chứa bí mật/lịch sử giao dịch):

- **Copy vào `_site/`**:
  - `index.html`, toàn bộ `assets/`, `manifest.webmanifest` (nếu có), `icons/*.png` (nếu có).
  - JSON gốc: `data/data.json`, `data/companies.json`, `data/company_ai.json`, `data/overview_ai.json`, `data/forecast_ai.json`, `data/news_feed.json` (bỏ qua nếu thiếu).
  - Thư mục con: `data/market/*.json` và `data/stocks/*.json`.
  - Bổ sung `market/wichart_keys.json` → `_site/data/market/wichart_keys.json`.
  - Tạo file rỗng `_site/.nojekyll`.
- **Chủ đích loại bỏ khỏi `_site/`**:
  - Xóa rõ `_site/data/market/ai_stats.json` (chỉ dùng cho AI trong workflow).
  - Không copy `data/dnse/` (lịch sử giao dịch), `data/news/` (cache nội bộ & sổ hạn mức), `data/events_ai.json`, `data/*.csv`, `data/*.xlsx`, `archive/`, mã nguồn Python/JS backend.
