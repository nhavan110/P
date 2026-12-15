# Portfolio Tracker

Tự động cập nhật giá trị danh mục đầu tư qua GitHub Actions (chạy mỗi khi DNSE đẩy dữ liệu mới), xuất ra
Excel (`MyPortfolio.xlsx`), JSON cho dashboard web (`data.json`), và backup
lên Google Drive.

## Kiến trúc dữ liệu

```
[Máy local, IP VN]                                 [GitHub: repo P]
event_manual.py ─► event_manual.csv ─┐
                ─► positions.csv ────┼─ publish_to_github.py ─► data/dnse/*  ─► update_portfolio.py
                ─► holdings_history.csv ┘   (manifest.json đẩy cuối, kích hoạt workflow)   (giá từ API)

data/dnse/holdings_history.csv ─┐
data/price_history.csv ─────────┴─► update_portfolio.py ─┬─► data/portfolio_history.csv
                                                           ├─► data/data.json
                                                           └─► data/MyPortfolio.xlsx ──► Google Drive
```

P **không còn nhập tay**: mọi thứ về danh mục (mã, số lượng, nạp/rút) lấy từ DNSE; P chỉ lấy giá từ API.

| File | Vai trò | Được sửa tay? |
| --- | --- | --- |
| `data/dnse/holdings_history.csv` | **Nguồn tính toán chính**: số lượng từng mã + D/W theo ngày (DNSE đẩy lên) | ❌ Không (ghi đè mỗi lần DNSE chạy) |
| `data/dnse/positions.csv` | Vị thế hiện tại của DNSE: đối chiếu số lượng dòng mới nhất (✅ khớp / ⚠️ lệch) và lấy cột **Giá vốn trung bình** làm giá vốn hiển thị ở panel "Cổ phiếu đang nắm giữ" (mã thiếu giá vốn hiện "—", không tự ước tính) | ❌ Không |
| `data/dnse/event_manual.csv` | Sổ sự kiện DNSE. P chỉ đọc các dòng `object = FEE` (phí lưu ký/dịch vụ) để tách phí khỏi vốn khi tính DR; không dùng cho phần nào khác | ❌ Không |
| `data/dnse/manifest.json` | Đẩy cuối cùng, đổi là kích hoạt workflow | ❌ Không |
| `data/price_history.csv` | Giá đóng cửa thô (các mã + VNINDEX). Mã mới sẽ được bù giá lịch sử từ API | ✅ Có (để sửa giá sai) |
| `data/portfolio_history.csv`, `data/data.json`, `data/MyPortfolio.xlsx` | **Output**, ghi đè mỗi lần chạy | ❌ Không |
| `data/archive/` | Dữ liệu giai đoạn cũ (2022 → trước khi dùng DNSE), P không đọc | — |

### `holdings_history.csv`

```
date,HPG,TCB,FPT,D,W
26/11/2026,500,400,600,0,0
23/11/2026,100,200,200,7015000,0
```

- Ngày `dd/mm/yyyy`. Chỉ có các ngày số lượng đổi hoặc có D/W, cộng dòng hôm nay; P tự điền các ngày giữa
(lấy dòng gần nhất không muộn hơn ngày đó).
- Cột mã động: mọi cột trừ `date`, `D`, `W` là mã CK, không giới hạn số mã. Mã chưa có ngành trong `SECTOR_MAP` hiện “Khác”.
- `D`/`W` = dòng tiền ròng của ngày (tiền mua − tiền bán đã gồm phí/thuế + phí lưu ký − cổ tức nhận).
D/W rơi vào ngày nghỉ được dồn sang phiên giao dịch kế tiếp.
- Lịch sử và so sánh VNINDEX bắt đầu từ ngày đầu tiên của file này; lợi nhuận, Sharpe, XIRR tính lại từ đó.
- Nếu ngày đầu đã có sẵn cổ phiếu mà không có lệnh mua (mua trước `DNSE_FROM_DATE`), giá trị thị trường của số cổ phiếu đó
được coi là vốn nạp ban đầu (D) của ngày đầu.
- Đổi số lượng mà không có tiền (D = W = 0) được coi là cổ phiếu thưởng/chia tách trên biểu đồ.
- E1 = Σ giá × số lượng (không còn margin).

### Phí lưu ký / dịch vụ tài khoản (`FEE` trong `event_manual.csv`)

Phí là tiền nạp thêm để trả nên vẫn nằm trong `D` (hoặc làm giảm `W` nếu trùng ngày bán). P nhận diện nó qua `object = FEE`:

| Chỉ số | Cách tính phí |
| --- | --- |
| `ProfitYear`, `profit_total`, XIRR | Là dòng tiền ra (như D) → phí được tính vào lỗ |
| `DR` / `CR` / Sharpe / MaxDrawdown | Phí **không** vào vốn: lãi/lỗ = E1 + W − E0 − D − phí, vốn = E0 + D (D, W đã bỏ phí) |
| Lúc không giữ cổ phiếu | Không có vốn để chia nên DR = 0; phí chỉ hiện ở Profit/XIRR, không hiện ở CR |
| `data.json` → `summary.fees_total` | Tổng phí đã trả |
| Sự kiện dashboard | D/W đã bỏ phí nên ngày chỉ có phí + chia thưởng vẫn là `corporate_action` |

Không có `FEE` (hoặc thiếu `event_manual.csv`) thì kết quả y hệt cách tính cũ.

## Các flow thường dùng

### 1. Giao dịch mới

Không làm gì ở P. Chạy DNSE ở máy local (`run.bat`); nó tự đẩy `data/dnse/*` rồi `manifest.json`,
workflow của P tự chạy và cập nhật dashboard.

### 2. Sửa 1 giá đóng cửa bị sai

Sửa trực tiếp `data/price_history.csv`, tìm đúng dòng theo ngày, sửa số trong đúng cột mã CK (hoặc VNINDEX).
Script chỉ fetch giá cho những ngày **sau** ngày mới nhất đang có trong file, nên giá bạn sửa không bị ghi đè lại.

## Vận hành GitHub Actions

- Workflow `.github/workflows/update.yml` **chỉ** chạy khi `data/dnse/manifest.json` đổi (DNSE vừa đẩy dữ liệu,
khoảng 19:00 giờ VN hằng ngày) — không còn lịch cron riêng. Nếu máy chạy DNSE tắt thì P không chạy; khi đó
bấm **Run workflow** trên tab Actions để chạy tay bất cứ lúc nào.
- Thứ tự các bước: `update_portfolio.py` (tính toán + ghi các file trong
`data/`) → `upload_to_drive.py` (đẩy `MyPortfolio.xlsx` lên Google Drive)
→ commit + push toàn bộ thay đổi trong `data/` về repo.
- Job `deploy` (cùng file `update.yml`, chạy sau job `update`) đưa `index.html`, `data/data.json`,
`data/companies.json` lên GitHub Pages, thay cho workflow tự động “pages build and deployment”.
**Cài đặt 1 lần:** Settings → Pages → Build and deployment → Source = **GitHub Actions**.
Các file nhạy cảm (`data/dnse/`, `data/archive/`) không được đưa lên site.
- Cần các secret sau trong repo Settings → Secrets → Actions (`GEMINI_API_KEY` chỉ dành cho workflow tin tức, xem mục "Tab Tin tức" bên dưới):
    - `GOOGLE_SERVICE_ACCOUNT_JSON`: toàn bộ nội dung file JSON service
    account (copy nguyên khối, kể cả dấu `{ }`)
    - `GOOGLE_DRIVE_FOLDER_ID`: chỉ phần ID trong URL folder Drive, không phải
    cả link
    - Folder Drive đích phải được **share quyền Editor** cho email của service
    account (`xxx@xxx.iam.gserviceaccount.com`, xem trong file JSON), và
    **Google Drive API phải được enable** trong Google Cloud Console cho
    project chứa service account đó.

## Dữ liệu cổ phiếu theo ngày (tab Thị trường → Cổ phiếu → Biểu đồ)

Workflow **riêng** `.github/workflows/stocks.yml` ("Update Stocks") chạy mỗi ngày giao dịch lúc 17:30 giờ VN (hoặc bấm Run workflow),
độc lập với Update Portfolio / Update News / Update Market.

```
market/fetch_stocks.py ─► data/stocks/<MÃ>.json ─► index.html (biểu đồ nhiều pane)
  VNDirect: giá OHLCV (thô + điều chỉnh)        market/stock_store.py: nối dữ liệu + tính định giá
  Vietcap IQ: BCTC quý (KQKD, CĐKT, LCTT)       market/test_stock_store.py: kiểm thử offline (chạy trong workflow)
```

- **Mã được theo dõi** = `data/stocks/tickers.txt` ∪ các cột mã trong `data/dnse/holdings_history.csv` ∪ `data/companies.json`.
  Mã ngoài danh sách vẫn xem được giá + RSI/MACD (lấy trực tiếp qua Worker) nhưng không có pane định giá.
- **Nối, không ghi đè:** giá thô bất biến, chỉ nối thêm; giá điều chỉnh bị nguồn tính lại mỗi khi có cổ tức/chia tách nên phần trùng ngày
  lấy bản mới, phần cũ đã rời khỏi cửa sổ nguồn được nhân hệ số cho khớp. Nhờ vậy lịch sử không bị mất dù nguồn chỉ trả một khoảng thời gian.
- **BCTC theo ngày công bố thực tế:** mỗi lần chạy so số liệu quý lấy về với bản đã lưu. Quý mới (hoặc quý cũ bị sửa số) được ghi kèm
  `seen` = ngày bot thấy lần đầu, và từ ngày đó mới vào P/E, P/B... Quý có sẵn lúc bắt đầu theo dõi mã chưa biết ngày thật →
  ước lượng cuối quý + 45 ngày (`src = estimated`). Sửa cho đúng bằng `data/stocks/publish_dates.csv` (`ticker,year,quarter,date`).
- **Chuỗi định giá** (`val`: pe, pb, ps, eveb, evs, dy) được **tính lại toàn bộ** từ giá + BCTC mỗi lần chạy, nên sửa công thức là áp dụng cho cả lịch sử.
  Giá trị âm được giữ nguyên; `null` = thiếu dữ liệu hoặc mẫu số = 0. Ngân hàng/chứng khoán không có nợ vay/doanh thu thuần theo tên chỉ tiêu
  doanh nghiệp nên P/S, EV/EBITDA, EV/Sales để trống.
- Log của workflow in ra **mã chỉ tiêu đã khớp theo tên** (doanh thu, khấu hao, nợ vay, tiền, cổ tức…) và chế độ lưu chuyển tiền tệ (`ytd` = cộng dồn
  đã được tách về từng quý). Sau lần chạy đầu hãy đối chiếu các dòng này với BCTC thật.

## Tab Tin tức (workflow riêng)

Tab **Tin tức** (ngay sau Tổng quan) hiển thị bản tin đầu tư do workflow **riêng** `.github/workflows/news.yml`
("Update News") tạo ra — độc lập với workflow chính ở trên.

```
crawl/news_pipeline.py ──► data/news_feed.json ──► tab Tin tức (index.html)
  RSS (CafeF, Vietstock, VnEconomy, Reuters/Bloomberg qua Google News...)
  → lọc/chấm điểm bằng regex → Gemini chấm 1-5 sao + viết câu bối cảnh
```

- **Lịch chạy:** không còn cron. Update News tự chạy **ngay sau khi Update Portfolio chạy xong, nhưng chỉ khi lượt đó do DNSE
  đẩy dữ liệu mới** (trigger `workflow_run` + điều kiện `workflow_run.event == 'push'`; Update Portfolio chạy khi
  `data/dnse/manifest.json` đổi, ~19:00 giờ VN). Hai workflow chạy lần lượt nên không tranh push hay deploy Pages.
  Bấm **Run workflow** ở Update Portfolio thì **không** kéo Update News chạy theo; bấm **Run workflow** ở Update News chỉ chạy tin
  (không chạy Update Portfolio). Máy chạy DNSE tắt thì tin cũng không tự cập nhật. Lưu ý: `workflow_run` chỉ có hiệu lực khi file
  `news.yml` nằm trên nhánh mặc định của repo, và chạy cả khi Update Portfolio lỗi.
- **Thứ tự hiển thị:** nhiều sao trước, cùng số sao thì tin mới hơn trước (cả mục Tin nổi bật lẫn từng mục).
- **Secret cần có:** `GEMINI_API_KEY`. Thiếu key / hết hạn mức thì bản tin vẫn ra bằng sao ước lượng từ regex
  (tab hiện cảnh báo, không làm workflow lỗi).
- **Deploy:** mỗi lần deploy Pages thay *toàn bộ* site, nên cả `update.yml` lẫn `news.yml` đều đưa lên đủ
  `index.html`, `data.json`, `companies.json`, `news_feed.json`; hai job deploy dùng chung `concurrency: pages-deploy`.
  Sửa `index.html` thì phải chạy 1 trong 2 workflow (vd bấm Run workflow ở Update News) để site lên bản mới.
- **Bộ nhớ giữa các lượt (`data/news/`, được commit lại sau mỗi lần chạy — không xóa):**
  `triage_cache.json` (tin đã chấm sao, giữ 14 ngày), `enrich_cache.json`, `gemini_usage.json`
  (sổ hạn mức Gemini theo ngày, khớp giờ reset của Google). Runner GitHub bị xóa sau mỗi lần chạy nên thiếu các file
  này thì mỗi lượt sẽ tốn thêm request.
- **Gỡ lỗi:** trang chạy workflow có bản tóm tắt (nguồn nào lỗi, model/token đã dùng, hạn mức còn lại) và
  artifact `news-debug` (giữ 7 ngày: `news_raw.json`, digest `.md`, `run_log.md`).
- **Chỉnh bộ lọc/prompt/nguồn:** sửa trong `crawl/news_pipeline.py` (danh mục mã ở `WATCHLIST`, nguồn ở `SOURCES`).
  `crawl/news_preview_v6.ipynb` là notebook gốc để thử nghiệm; muốn thử bộ lọc mà không crawl lại:
  `NEWS_LOAD_FROM_JSON=crawl/_out/news_raw.json python crawl/news_pipeline.py`.
- **Tab nhớ vị trí:** dashboard nhớ tab xem lần gần nhất (localStorage, khóa `ptv1.lastPage`); link có sẵn
  `#news`, `#table`... vẫn ưu tiên hơn giá trị đã nhớ.

## Đánh giá AI tab Tổng quan

Gemini đọc các chỉ số + biến động của danh mục (đúng những gì tab Tổng quan đang hiển thị) rồi viết nhận định ngắn;
dự kiến hiện trên cùng khối **Tổng giá trị danh mục / Tích lũy / % Tích lũy** (phần giao diện `index.html` làm sau).

```
update_portfolio.py ─► data/data.json ─► overview_ai.py ─► data/overview_ai.json ─► tab Tổng quan
                       (summary, history, positions, events)   (1 request Gemini)
```

- `overview_ai.py` chạy trong `update.yml` ngay sau `fetch_company_financials.py`; rút gọn `data.json` thành 1 prompt (chỉ số tổng, % theo năm so với VNINDEX, 20 phiên gần nhất, vị thế/tỷ trọng/đóng góp, sự kiện mua bán) và gọi Gemini **đúng 1 request**.
- Hash của dữ liệu đầu vào (không gồm `last_updated`) lưu trong `overview_ai.json`. Dữ liệu không đổi → 0 request; có phiên giao dịch mới → 1 request. Sửa prompt/schema: đổi `PROMPT_VERSION` trong `overview_ai.py`. Buộc đánh giá lại: `OVERVIEW_AI_FORCE=1`. Xem prompt mà không gọi Gemini: `OVERVIEW_AI_DRY=1 python overview_ai.py`.
- Cần secret `GEMINI_API_KEY` (dùng chung với tab Tin tức). Thiếu key / hết hạn mức / output lỗi → giữ nguyên `overview_ai.json` cũ, workflow không lỗi.
- Schema `overview_ai.json`: `tone` (Tốt/Ổn/Cảnh báo), `headline`, `summary`, `points[]` (`label`, `tone`, `text`; 3-5 mục), `watch[]` (2-3 mục), kèm `as_of_date`, `model`, `hash`, `generated_at`.
- Chỉ số rủi ro (Sharpe, Beta...) còn `n/a` khi số phiên chưa đủ; prompt đã dặn AI nói "chưa đủ dữ liệu" thay vì diễn giải.

## Tab Thị trường

Tab **Thị trường** bổ sung bốn sub-tab: **Theo dõi** (danh sách mã cá nhân), **Cổ phiếu** (hồ sơ doanh nghiệp, phân tích kỹ thuật theo ngày, định giá P/E · P/B theo ngày), **Vĩ mô** (Việt Nam & Mỹ/quốc tế, không giới hạn số chuỗi) và **Rổ chỉ số**.

### Kiến trúc & file mới

- **GitHub Actions (`.github/workflows/market.yml`)**: chạy `market/fetch_market.py` theo lịch ngày thường (`08:45 UTC` = `15:45` giờ VN) hoặc bấm tay `workflow_dispatch`, ghi dữ liệu tĩnh vào:
  - `data/market/baskets.json` (8 rổ chỉ số SSI: `VN30`, `VN100`, `VNMID`, `VNSML`, `HNX30`, `VNDIAMOND`, `VNFINLEAD`, `VNFINSELECT`)
  - `data/market/fred.json` (17 chuỗi FRED)
  - `data/market/status.json` (trạng thái từng nguồn; lỗi 1 nguồn vẫn giữ file cũ, không làm hỏng workflow)
- **Script dùng chung (`scripts/assemble_site.sh`)**: cả 3 workflow (`update.yml`, `news.yml`, `market.yml`) cùng gọi để đóng gói `_site/`, đảm bảo không sót `data/market/*.json` và không đưa `data/dnse/`, `data/archive/`, `data/news/`, `.py`, `.xlsx` lên site công khai.
- **Cấu hình WiChart (`market/wichart_keys.json`)**: danh sách key vĩ mô, tiền tệ/lãi suất, hàng hoá (trình duyệt gọi thẳng WiChart vì API hỗ trợ CORS `*`, parse `epoch_ms` theo `Asia/Ho_Chi_Minh`).
- **Cloudflare Worker (`worker/src/index.js`, `worker/wrangler.toml`)**:
  - `GET/PUT /api/watchlist`: đồng bộ danh sách theo dõi vào Cloudflare KV, khoá lưu bằng `SHA-256(mã bí mật)` (không lưu mã gốc).
  - Proxy `GET` theo whitelist + Cache API (15 phút cho giá, 12 giờ cho hồ sơ) tới VNDirect finfo (`stock_prices` nhân 1000 dùng giá điều chỉnh, `company_profiles`, `personnel` đã lọc bỏ trường nhạy cảm, `company_forecast`) và Vietcap IQ (`details`, `shareholder`, `relationship`, `statistics-financial`, giữ giãn cách tối thiểu 3 giây).
  - `GET /api/vci/valuation-inputs?ticker=XXX`: gộp 3 lệnh Vietcap IQ (`financial-statement/metrics`, `INCOME_STATEMENT`, `BALANCE_SHEET`) rồi trả JSON gọn theo quý (`np` = LNST cổ đông công ty mẹ `isa22`, `eq` = vốn chủ sở hữu `bsa78`, `mi` = lợi ích cổ đông không kiểm soát, `cap` = vốn góp cổ phiếu phổ thông). Dùng cho biểu đồ P/E, P/B (xem bên dưới). Cache 12 giờ.

### Cách tính P/E, P/B theo ngày

- **Vốn hoá ngày t** = giá đóng cửa **chưa điều chỉnh** (VNDirect `close`) × số cổ phiếu = `cap / 10.000` của quý gần nhất đã kết thúc trước ngày t (mệnh giá 10.000đ).
- **P/E** = vốn hoá / **LNST cổ đông công ty mẹ 4 quý gần nhất (TTM)**. TTM âm hoặc 0 → bỏ điểm đó.
- **P/B** = vốn hoá / **(Vốn chủ sở hữu − Lợi ích cổ đông không kiểm soát)** của quý gần nhất. BV ≤ 0 → bỏ điểm.
- Số liệu BCTC chỉ được dùng từ **45 ngày sau ngày kết thúc quý** (hạn công bố), để không dùng số chưa công bố ở thời điểm đó.
- Khoản mục "Lợi ích cổ đông không kiểm soát" được nhận diện theo tên trong `financial-statement/metrics` (bỏ dòng ghi "trước 2015" vì khi đó nằm ngoài vốn chủ sở hữu), nên áp dụng được cho doanh nghiệp thường, ngân hàng, chứng khoán, bảo hiểm.

### Secret cần đặt

- **GitHub Actions** (Repo → Settings → Secrets and variables → Actions):
  - `FRED_API_KEY`: API key từ St. Louis Fed (FRED).

### Cách deploy Cloudflare Worker từng bước

1. Cài/chạy Wrangler và đăng nhập Cloudflare:
   ```bash
   cd worker
   npx wrangler login
   ```
2. Tạo KV namespace cho Watchlist:
   ```bash
   npx wrangler kv namespace create WATCHLIST_KV
   ```
   Copy `id` in ra và dán vào `worker/wrangler.toml` thay cho `REPLACE_WITH_YOUR_KV_NAMESPACE_ID`.
3. Kiểm tra `ALLOWED_ORIGIN` trong `worker/wrangler.toml` (mặc định `https://nhavan110.github.io`), sau đó deploy:
   ```bash
   npx wrangler deploy
   ```
4. Lấy URL Worker vừa deploy (dạng `https://p-market-worker.<subdomain>.workers.dev`), điền vào hằng số `MARKET_WORKER_URL` trong `index.html` (hoặc nhập trực tiếp trong sub-tab **Theo dõi** của tab Thị trường).

### Chạy tay workflow Thị trường

Trên GitHub: tab **Actions** → **Update Market** → **Run workflow**.

> [!WARNING]
> Các API thị trường (SSI, VNDirect, Vietcap IQ, WiChart) là endpoint không chính thức phục vụ mục đích theo dõi cá nhân; có thể thay đổi cấu trúc hoặc giới hạn tần suất bất cứ lúc nào. Không dùng cho mục đích thương mại hoặc tự động hoá tần suất cao.


## Tab Doanh nghiệp

Tab **Doanh nghiệp** đọc tĩnh `data/companies.json` (số liệu, do `fetch_company_financials.py` tạo) và `data/company_ai.json`.
`company_ai.json` **không còn được workflow tạo/ghi đè**: file này do bạn tự tổng hợp (AI ngoài) rồi commit lên repository.
Workflow chỉ copy nó lên Pages. Đã xoá `company_ai.py` và bước Gemini của tab này khỏi `update.yml`.

Giao diện: mỗi mã là 1 hàng tóm tắt (tên, ngành, xếp loại, thẻ loại/sao chất lượng, `tagline`, `summary`, 6 chip nhóm chấm); bấm vào hàng (hoặc "Xem chi tiết") để mở chi tiết:
mô hình kinh doanh (`business`), cập nhật mới nhất (`latest`), 6 nhóm chấm (`scores`), điểm mạnh/yếu/rủi ro/theo dõi, câu chuyện doanh nghiệp + 3 kịch bản (`outlook`), ghi chú định giá/dữ liệu và nguồn (`sources`).
Khối nào thiếu trong JSON thì tự ẩn. Khối nhận định AI của tab Tổng quan (`overview_ai.json`) nằm trên cùng, phía trên thẻ "Tổng giá trị danh mục"; chưa có file thì khối này không hiện.

## Lưu ý / bẫy hay gặp

- **Không** sửa tay `holdings_history.csv`, `portfolio_history.csv`, `data.json`, `MyPortfolio.xlsx` — mất ngay lần chạy sau.
- Nếu `holdings_history.csv` chưa có mã nào (DNSE chưa có vị thế/giao dịch), script thoát sớm, không ghi output.
- Dòng cuối của `holdings_history.csv` lệch `positions.csv` sẽ in cảnh báo ⚠️ trong log Actions.
- Lỗi Google Drive 403 thường do: (1) chưa share quyền Editor folder cho
service account, hoặc (2) chưa enable Google Drive API cho project đó
trong Google Cloud Console.
