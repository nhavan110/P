# Portfolio Tracker

Tự động cập nhật giá trị danh mục đầu tư qua GitHub Actions (chạy mỗi khi DNSE đẩy dữ liệu mới), xuất ra
Excel (`MyPortfolio.xlsx`), JSON cho dashboard web (`data.json`), và backup
lên Google Drive.

## Kiến trúc dữ liệu

```
[Máy local, IP VN]                                 [GitHub: repo P]
event_manual.py ─► event_manual.csv ─┐
                ─► positions.csv ────┼─ publish_to_github.py ─► data/dnse/*  ─► portfolio/update_portfolio.py
                ─► holdings_history.csv ┘   (manifest.json đẩy cuối, kích hoạt workflow)   (giá từ API)

data/dnse/holdings_history.csv ─┐
data/price_history.csv ─────────┴─► portfolio/update_portfolio.py ─┬─► data/portfolio_history.csv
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
| `data/price_history.csv` | Giá đóng cửa **thô** (cột `close` của VNDirect, không phải `adClose`; các mã + VNINDEX). Mã mới sẽ được bù giá lịch sử từ API | ✅ Có (để sửa giá sai) |
| `data/portfolio_history.csv`, `data/data.json`, `data/MyPortfolio.xlsx` | **Output**, ghi đè mỗi lần chạy | ❌ Không |
| `data/archive/` | Dữ liệu giai đoạn cũ (2022 → trước khi dùng DNSE), P không đọc. Thư mục này **không nằm trong repo** (chỉ giữ cục bộ nếu bạn có); `assemble_site.sh` luôn bỏ qua nó | — |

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
- Thứ tự các bước: `portfolio/update_portfolio.py` (tính toán + ghi các file trong
`data/`) → `portfolio/upload_to_drive.py` (đẩy `MyPortfolio.xlsx` lên Google Drive)
→ commit + push toàn bộ thay đổi trong `data/` về repo.
- Job `deploy` (cùng file `update.yml`, chạy sau job `update`) đưa `index.html`, `data/data.json`,
`data/companies.json` lên GitHub Pages, thay cho workflow tự động “pages build and deployment”.
**Cài đặt 1 lần:** Settings → Pages → Build and deployment → Source = **GitHub Actions**.
Các file nhạy cảm (`data/dnse/`, `data/archive/`) không được đưa lên site.

> **Quyền riêng tư:** site GitHub Pages là **công khai**, và `data/data.json` **được đưa lên đó**. File này chứa giá trị danh mục,
> số lượng từng mã, dòng tiền nạp/rút (D/W) và lịch sử giao dịch đã gộp theo ngày. Chỉ `data/dnse/` (sổ lệnh gốc) là được giấu.
> Nếu bạn không muốn ai có link cũng xem được các số này, hãy dùng repo/Pages riêng tư hoặc đặt site sau lớp xác thực
> (vd Cloudflare Access) trước khi chia sẻ link.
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

Workflow **riêng** `.github/workflows/stocks.yml` ("Update Stocks") chạy song song với Update Portfolio khi DNSE push dữ liệu (không còn do Cloudflare kích hoạt), có lịch dự phòng 19:00 giờ VN thứ Hai–thứ Sáu nếu hôm nay chưa có lượt Update Portfolio do push (xem mục "Lịch chạy"), hoặc bấm Run workflow,
độc lập với Update Portfolio / Update News / Update Market.

```
market/fetch_stocks.py ─► data/stocks/<MÃ>.json ─► index.html (biểu đồ nhiều pane)
  VNDirect: giá OHLCV (thô + điều chỉnh)        market/stock_store.py: nối dữ liệu + tính định giá
  Vietcap IQ: BCTC quý (KQKD, CĐKT, LCTT)       tests/test_stock_store.py: kiểm thử offline (chạy trong workflow)
```

- **Mã được theo dõi** = `data/stocks/tickers.txt` ∪ các cột mã trong `data/dnse/holdings_history.csv` ∪ danh sách theo dõi trên web (Worker KV, qua secrets `WATCHLIST_WORKER_URL` + `WATCHLIST_SECRET`). Không còn đọc `companies.json`. Không đọc được danh sách web → dùng tạm các mã đã có file trong `data/stocks/`.
  Mã ngoài danh sách vẫn xem được giá + RSI/MACD (lấy trực tiếp qua Worker) nhưng không có pane định giá.
- **Nối, không ghi đè:** giá thô bất biến, chỉ nối thêm; giá điều chỉnh bị nguồn tính lại mỗi khi có cổ tức/chia tách nên phần trùng ngày
  lấy bản mới, phần cũ đã rời khỏi cửa sổ nguồn được nhân hệ số cho khớp. Nhờ vậy lịch sử không bị mất dù nguồn chỉ trả một khoảng thời gian.
- **BCTC theo ngày công bố thực tế:** mỗi quý Vietcap trả kèm `publicDate` → dùng làm `seen` (ngày bắt đầu vào P/E, P/B...; `src = source`).
  Chỉ nhận khi nằm trong [cuối quý, cuối quý + 200 ngày] và không ở tương lai (nguồn có thể cập nhật lại `publicDate` khi sửa BCTC); ngoài khoảng đó
  thì quý mới xuất hiện dùng ngày bot thấy lần đầu (`observed`), quý có sẵn lúc bắt đầu theo dõi dùng cuối quý + 45 ngày (`estimated`, không đánh dấu trên biểu đồ).
  Quý đã lưu ở dạng `estimated`/`observed` được tự nâng lên `source` ở lần chạy sau khi nguồn có ngày hợp lệ. Quý bị sửa số vẫn thêm phiên bản mới với `seen` = ngày bot thấy.
  Ghi đè bằng tay (ưu tiên cao nhất): `data/stocks/publish_dates.csv` (`ticker,year,quarter,date`, `src = manual`).
- **Chuỗi định giá** (`val`: pe, pb, ps, eveb, evs, dy) được **tính lại toàn bộ** từ giá + BCTC mỗi lần chạy, nên sửa công thức là áp dụng cho cả lịch sử.
  Giá trị âm được giữ nguyên; `null` = thiếu dữ liệu hoặc mẫu số = 0. Ngân hàng/chứng khoán không có nợ vay/doanh thu thuần theo tên chỉ tiêu
  doanh nghiệp nên P/S, EV/EBITDA, EV/Sales để trống.
- **Sự kiện quyền từ nguồn** (`ev` trong file mã; `fetch_events` ở `fetch_stocks.py`): `GET iq.vietcap.com.vn/api/iq-insight-service/v1/events?eventCode=DIV|ISS&fromDate&toDate&page&size`
  (endpoint toàn thị trường, không lọc theo mã nên tải một lần rồi giữ các mã theo dõi). Mỗi bản ghi gọn: `id, tk, c, t (tiêu đề), ex (GDKHQ), rec, pay, pub, vps (cổ tức tiền, đồng/cp, chỉ DIV), r (cp mới/cp cũ, chỉ ISS)`.
  Lần đầu tải từ `STOCKS_EV_FROM` (mặc định 2013-01-01), các lần sau chỉ 120 ngày gần nhất + 365 ngày tới; nối theo `id` (nguồn dời ngày vẫn cùng id, bản mới ghi đè), không xoá lịch sử.
  Tải **theo từng năm**, mỗi cửa sổ kiểm đủ số bản ghi theo `totalElements` (thiếu trang là lỗi, như guard của dlck-vn); cửa sổ báo > 9.000 bản ghi hoặc bị nguồn từ chối thì tự **chia đôi** tới tối thiểu 7 ngày
  (endpoint có thể có trần số bản ghi; dlck-vn chỉ dùng cửa sổ 90 ngày). Một cửa sổ hỏng hẳn → không ghi gì (không để thiếu năm).
  Tải hỏng → giữ bản đã lưu; mã chưa từng có sự kiện thì **để trống và cảnh báo** (dòng `::warning::` ở cuối log), không suy đoán.
- **Tỷ suất cổ tức từng lần chia** (`dy_events`: `{d, y, q, amt, rec, pay}`): mỗi sự kiện DIV có `ex` và `vps` → `d` = phiên giao dịch đầu tiên ≥ `ex`,
  `y = vps ÷ giá đóng cửa THÔ phiên liền trước d × 100` (= tổng cổ tức ÷ vốn hoá phiên liền trước, không cần BCTC). Bỏ sự kiện tương lai, thiếu `ex`/`vps`, hoặc `ex` không có giá quanh đó
  (cách phiên gần nhất > 10 ngày). Không cộng dồn 4 quý như `val.dy`. Biểu đồ vẽ dạng điểm.
- **Số cổ phiếu theo ngày** (`share_schedule`): vốn góp ÷ mệnh giá chỉ biết ở cuối quý, nhưng giá thô tụt ngay ngày không hưởng quyền. Khi số cp đổi ≥ 3% giữa hai quý (s = vốn quý sau ÷ vốn quý trước),
  ghép với 1–2 đợt **phát hành miễn phí** (ISS có tiêu đề cổ tức bằng cổ phiếu / cổ phiếu thưởng / chia tách; quyền mua, riêng lẻ, ESOP không tính) có `ex` trong khoảng 150 ngày trước quý trước đến cuối quý sau
  sao cho Π(1 + r) ≈ s (sai ≤ 5%); số cp nhân đúng tỷ lệ **từ ngày `ex`** rồi chốt về vốn góp thật ở cuối quý. Không ghép được thì áp từ cuối quý. Nhờ vậy vốn hoá, P/E, P/B không nhảy bậc đầu quý sau.
- **Không suy đoán khi thiếu sự kiện** (mã chưa từng tải được `ev`; `meta.ev_status = "missing"`): `dy_events` rỗng, `val.dy = null`, số cổ phiếu áp từ cuối quý có vốn góp mới.
  (Trước đây có đường dự phòng suy ngày không hưởng quyền từ bước nhảy giá và khoản cổ tức đã chi trên BCTC; đã bỏ vì chỉ là xấp xỉ.)
- **ĐHCĐ** (`mt` trong file mã): cùng endpoint với `eventCode=AGME|EGME`, tải riêng nên hỏng không ảnh hưởng cổ tức/giá. Biểu đồ đánh dấu **D** (không hưởng quyền), **T** (trả cổ tức tiền), **H** (ĐHCĐ), **E** (BCTC quý), kể cả sự kiện sắp tới; nút **Lịch** gom theo ngày cho 1 mã hoặc mọi mã đang giữ + theo dõi.
- **So sánh** (`ann` trong file mã = số liệu năm lấy từ cùng phản hồi BCTC; thiếu thì dùng `data/companies.json`): ROE, ROA, CAGR 5 năm, biên gộp/ròng, D/E (nợ vay / vốn chủ), P/E, P/B.
- **Đối chiếu sự kiện ↔ giá điều chỉnh** (`meta.ev_check`, in ở log từng mã, hiện thành ghi chú dưới biểu đồ nếu có lệch): với mỗi đợt cổ tức/phát hành đủ lớn (≥ 0,3%) kiểm giá điều chỉnh của VNDirect có nhảy bậc quanh `ex` (± 2 phiên) không,
  và ngược lại mỗi bước nhảy của hệ số điều chỉnh có sự kiện giải thích không. Chỉ để kiểm, không sinh dữ liệu.
- **Biểu đồ** (`index.html`, giao diện tối kiểu TradingView; thư viện `lightweight-charts`): một thanh trên gọn (chọn chu kỳ nến + nút **Chỉ báo**),
  cột công cụ vẽ bên trái, thanh dưới chọn khoảng xem (3T · 6T · 1N · 3N · 5N · Tất cả) và thang Log.
  - **Chỉ báo nhập tay số bất kỳ**: bấm **Chỉ báo** → SMA, EMA (chu kỳ), Bollinger (chu kỳ + độ lệch), RSI (chu kỳ), MACD (nhanh/chậm/tín hiệu); thêm nhiều đường cùng loại
    (vd SMA 13 + SMA 50). Mỗi chỉ báo đổi được tham số và màu ngay trong bảng, hoặc bấm biểu tượng bánh răng / ✕ hiện khi rê chuột lên chú giải trên biểu đồ.
    Định giá P/E · P/B · P/S · EV/EBITDA · EV/Sales · Tỷ suất cổ tức bật/tắt ở cùng bảng; pane định giá có 3 đường nét đứt mờ (trung vị, trung vị ± 1σ trên các giá trị dương trong khoảng đang xem).
  - **Không có mặc định cứng**: mọi lựa chọn (mã, Hồ sơ/Biểu đồ, chu kỳ nến, khoảng xem, chỉ báo và tham số, khối lượng, Log, nam châm) và cả khung nhìn khi kéo/phóng to
    được nhớ theo lần đóng gần nhất (`localStorage`, khoá `ptv1.chart2`, `ptv1.marketTicker`, `ptv1.marketStockView`). Chỉ lần đầu tiên chưa có gì mới dùng nến ngày, 1 năm, chỉ có khối lượng.
  - **Công cụ vẽ** (đường thẳng, đường ngang, hồi quy, kênh song song, nam châm): mỗi nét có **màu và độ dày riêng** (thanh nổi trên biểu đồ khi đang vẽ hoặc chọn nét; màu/độ dày đang chọn được nhớ cho nét mới);
    lưu theo mã trong `localStorage`. Kiểm thử phần tính toán: `node tests/test_indicators.mjs`.
- Log của workflow in ra **mã chỉ tiêu đã khớp theo tên** (doanh thu, khấu hao, nợ vay, tiền, cổ tức…) và chế độ lưu chuyển tiền tệ (`ytd` = cộng dồn
  đã được tách về từng quý). Sau lần chạy đầu hãy đối chiếu các dòng này với BCTC thật.

## Tab Tin tức (workflow riêng)

Thứ tự tab: Danh mục → Thị trường → Tin tức → Số liệu → Danh sách theo dõi. Tab **Tin tức** hiển thị bản tin đầu tư do workflow **riêng** `.github/workflows/news.yml`
("Update News") tạo ra — độc lập với workflow chính ở trên.

```
crawl/news_pipeline.py ──► data/news_feed.json ──► tab Tin tức (index.html)
  RSS (CafeF, Vietstock, VnEconomy, Reuters/Bloomberg qua Google News...)
  → lọc/chấm điểm bằng regex → Gemini chấm 1-5 sao + viết câu bối cảnh
```

- **Lịch chạy:** Cloudflare Worker kích hoạt lúc **08:00 giờ VN mỗi ngày** (kể cả thứ Bảy, Chủ nhật, ngày lễ), cùng lúc với Update Market.
  Lịch dự phòng 08:30 giờ VN (GitHub `schedule`) chỉ chạy nếu hôm nay Cloudflare chưa kích hoạt. Update News **không còn** chạy theo Update Portfolio.
  Xem mục "Lịch chạy" bên dưới. Bấm **Run workflow** ở Update News chỉ chạy tin.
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
  Muốn thử bộ lọc mà không crawl lại:
  `NEWS_LOAD_FROM_JSON=crawl/_out/news_raw.json python crawl/news_pipeline.py`.
- **Tab nhớ vị trí:** dashboard nhớ tab xem lần gần nhất (localStorage, khóa `ptv1.lastPage`); link có sẵn
  `#news`, `#table`... (id trang giữ nguyên dù tên hiển thị đã đổi: overview = Danh mục, table = Số liệu, watchlist = Danh sách theo dõi; `#company` cũ tự chuyển sang Thị trường) vẫn ưu tiên hơn giá trị đã nhớ.

## Đánh giá AI tab Danh mục

Gemini đọc các chỉ số + biến động của danh mục (đúng những gì tab Danh mục đang hiển thị) rồi viết nhận định ngắn;
hiện trên cùng khối **Tổng giá trị danh mục / Tích lũy / % Tích lũy** .

```
portfolio/update_portfolio.py ─► data/data.json ─► portfolio/overview_ai.py ─► data/overview_ai.json ─► tab Danh mục
                       (summary, history, positions, events)   (1 request Gemini)
```

- `portfolio/overview_ai.py` chạy trong `update.yml` ngay sau `portfolio/fetch_company_financials.py`; rút gọn `data.json` thành 1 prompt (chỉ số tổng, % theo năm so với VNINDEX, 20 phiên gần nhất, vị thế/tỷ trọng/đóng góp, sự kiện mua bán) và gọi Gemini **đúng 1 request**.
- Hash của dữ liệu đầu vào (không gồm `last_updated`) lưu trong `overview_ai.json`. Dữ liệu không đổi → 0 request; có phiên giao dịch mới → 1 request. Sửa prompt/schema: đổi `PROMPT_VERSION` trong `portfolio/overview_ai.py`. Buộc đánh giá lại: `OVERVIEW_AI_FORCE=1`. Xem prompt mà không gọi Gemini: `OVERVIEW_AI_DRY=1 python portfolio/overview_ai.py`.
- Cần secret `GEMINI_API_KEY` (dùng chung với tab Tin tức). Thiếu key / hết hạn mức / output lỗi → giữ nguyên `overview_ai.json` cũ, workflow không lỗi.
- Schema `overview_ai.json`: `tone` (Tốt/Ổn/Cảnh báo), `headline`, `summary`, `points[]` (`label`, `tone`, `text`; 3-5 mục), `watch[]` (2-3 mục), kèm `as_of_date`, `model`, `hash`, `generated_at`.
- Chỉ số rủi ro (Sharpe, Beta...) còn `n/a` khi số phiên chưa đủ; prompt đã dặn AI nói "chưa đủ dữ liệu" thay vì diễn giải.

## Tab Thị trường

Tab **Thị trường** có bốn sub-tab (**So sánh** đứng thứ ba): **Cổ phiếu** (Hồ sơ doanh nghiệp + Biểu đồ kỹ thuật / định giá theo ngày của 1 mã), **Vĩ mô & hàng hoá** (Việt Nam & Mỹ/quốc tế, không giới hạn số chuỗi), **Thành phần chỉ số** (các rổ VN30, VN100…). **Danh sách theo dõi** (mã cá nhân + đồng bộ Worker) là tab lớn riêng. Mở lại đúng sub-tab đã xem lần gần nhất.

### Kiến trúc & file mới

- **GitHub Actions (`.github/workflows/market.yml`)**: chạy `market/fetch_market.py` lúc `08:00` giờ VN (`01:00 UTC`) mỗi ngày do Cloudflare Worker cron kích hoạt qua `workflow_dispatch` (dự phòng 08:30 giờ VN bằng `schedule:` của GitHub, xem mục "Lịch chạy"), hoặc bấm tay, ghi dữ liệu tĩnh vào:
  - `data/market/baskets.json` (8 rổ chỉ số SSI: `VN30`, `VN100`, `VNMID`, `VNSML`, `HNX30`, `VNDIAMOND`, `VNFINLEAD`, `VNFINSELECT`)
  - `data/market/fred.json` (17 chuỗi FRED)
  - `data/market/status.json` (trạng thái từng nguồn; lỗi 1 nguồn vẫn giữ file cũ, không làm hỏng workflow)
- **Script dùng chung (`scripts/assemble_site.sh`)**: cả 3 workflow (`update.yml`, `news.yml`, `market.yml`) cùng gọi để đóng gói `_site/`, đảm bảo không sót `data/market/*.json` và không đưa `data/dnse/`, `data/archive/`, `data/news/`, `.py`, `.xlsx` lên site công khai.
- **Cấu hình WiChart (`market/wichart_keys.json`)**: danh sách key vĩ mô, tiền tệ/lãi suất, hàng hoá (trình duyệt gọi thẳng WiChart vì API hỗ trợ CORS `*`, parse `epoch_ms` theo `Asia/Ho_Chi_Minh`).
- **Cloudflare Worker (`worker/src/index.js`, `worker/wrangler.toml`)**:
  - `GET/PUT /api/watchlist`: đồng bộ danh sách theo dõi vào Cloudflare KV, khoá lưu bằng `SHA-256(mã bí mật)` (không lưu mã gốc). Mã bí mật vừa là khoá vừa là mật khẩu nên tối thiểu 4 ký tự; bộ đếm rate-limit chỉ nằm trong bộ nhớ từng isolate nên mã càng dài càng an toàn.
  - Proxy `GET` theo whitelist + Cache API (15 phút cho giá, 12 giờ cho hồ sơ) tới VNDirect finfo (`stock_prices` nhân 1000 dùng giá điều chỉnh, tự gom nhiều trang (2500 dòng/trang, tối đa 8 trang) rồi mới trả về, `company_profiles`, `personnel` đã lọc bỏ trường nhạy cảm, `company_forecast`) và Vietcap IQ (`details`, `shareholder`, `relationship`, `statistics-financial`, giữ giãn cách tối thiểu 3 giây).
  - `GET /api/vci/valuation-inputs?ticker=XXX`: gộp 3 lệnh Vietcap IQ (`financial-statement/metrics`, `INCOME_STATEMENT`, `BALANCE_SHEET`) rồi trả JSON gọn theo quý (`np` = LNST cổ đông công ty mẹ `isa22`, `eq` = vốn chủ sở hữu `bsa78`, `mi` = lợi ích cổ đông không kiểm soát, `cap` = vốn góp cổ phiếu phổ thông). Dùng cho biểu đồ P/E, P/B (xem bên dưới). Cache 12 giờ.

### Cách tính P/E, P/B theo ngày

- **Vốn hoá ngày t** = giá đóng cửa **chưa điều chỉnh** (VNDirect `close`) × số cổ phiếu = `cap / 10.000` (mệnh giá 10.000đ), đổi tại ngày không hưởng quyền của cổ phiếu thưởng/chia tách (xem trên), còn lại tại cuối quý ghi nhận vốn góp mới.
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
4. Lấy URL Worker vừa deploy (dạng `https://p-market-worker.<subdomain>.workers.dev`), điền vào hằng số `MARKET_WORKER_URL` trong `index.html` (hoặc nhập trực tiếp trong sub-tab **Danh sách theo dõi** của tab Thị trường).

### Lịch chạy

| Workflow | Chạy khi nào | Ai kích hoạt |
|---|---|---|
| `market.yml` + `news.yml` | **08:00 giờ VN mỗi ngày** (kể cả thứ Bảy, Chủ nhật, lễ) | Cloudflare Worker, cron `0 1 * * *` (UTC), gửi kèm input `source=cloudflare` |
| `market.yml` + `news.yml` (dự phòng) | 08:30 giờ VN mỗi ngày, **chỉ khi hôm nay Cloudflare chưa kích hoạt** | GitHub `schedule` (`30 1 * * *`) |
| `update.yml` (Update Portfolio) | Khi `data/dnse/manifest.json` đổi (~19:00 giờ VN) hoặc bấm tay | Máy local đẩy DNSE |
| `stocks.yml` (Update Stocks) | Chạy **song song** với Update Portfolio khi DNSE đẩy `data/dnse/manifest.json` (bấm tay Update Portfolio thì không) | `push` |
| `stocks.yml` (dự phòng) | 19:00 giờ VN thứ Hai–thứ Sáu, **chỉ khi hôm nay (giờ VN) chưa có lượt Update Portfolio do push** | GitHub `schedule` (`0 12 * * 1-5`) |

Cả bốn workflow đều bấm tay được bất cứ lúc nào.

**Cách lịch dự phòng 08:30 nhận biết Cloudflare đã chạy:** Worker gửi input `source=cloudflare`, workflow ghi nó vào tên lượt chạy (`run-name`, vd "Update News (cloudflare)").
Lúc 08:30 job `guard` gọi GitHub API tìm lượt `workflow_dispatch` có tên chứa `cloudflare` tạo từ 07:45 giờ VN hôm nay; có thì bỏ qua (job `market`/`news` và `build-site`, `deploy` đều hiện "skipped"), không có thì chạy và ghi `::warning::`.
Bấm tay (input `source` mặc định `manual`) không làm lịch dự phòng bị bỏ qua.

**Lịch dự phòng của `stocks.yml`:** job `guard` hỏi GitHub API xem hôm nay (từ 00:00 giờ VN) đã có lượt `update.yml` do `push` chưa; có thì bỏ qua, không thì chạy. DNSE cũng đẩy khoảng 19:00 nên hai việc có thể đua nhau: nếu lịch dự phòng kiểm tra trước khi DNSE đẩy, stocks chạy 2 lần (dự phòng + push). Không hại, chỉ tốn thời gian.

Cloudflare Worker chỉ có 1 Cron Trigger (UTC, khai báo trong `worker/wrangler.toml`), gọi GitHub API `workflow_dispatch` cho cả `market.yml` và `news.yml`. Hai lệnh gọi độc lập: một cái lỗi không chặn cái kia.
Chuỗi cron trong `wrangler.toml` phải khớp y hệt `CRON_WORKFLOWS` ở `worker/src/index.js`.
Gọi lỗi (khác HTTP 204) thì Worker thử lại tối đa 2 lần, vẫn lỗi thì lượt cron báo thất bại trong log của Worker.
**Thứ tự triển khai:** push các workflow mới lên GitHub **trước**, rồi mới `npx wrangler deploy`. Worker bản mới gửi input `source`; workflow cũ chưa khai báo input này sẽ bị GitHub từ chối (HTTP 422).

**Thiết lập:**

1. Điền `GH_OWNER`, `GH_REPO`, `GH_REF` (nhánh mặc định, thường `main`) trong `[vars]` của `worker/wrangler.toml`.
2. Tạo **fine-grained personal access token** trên GitHub (Settings → Developer settings → Personal access tokens): chỉ chọn đúng repo P,
   *Repository permissions → Actions: Read and write*. Đặt hạn dùng và **ghi lại ngày hết hạn** — token hết hạn thì lịch ngừng chạy.
3. Lưu token làm secret rồi deploy (không ghi token vào file nào trong repo):
   ```bash
   cd worker
   npx wrangler secret put GH_TOKEN
   npx wrangler deploy
   ```

**Test tay:**

- Gọi thẳng GitHub (đọc token từ biến môi trường, tránh gõ token trực tiếp vào lệnh bị lưu lịch sử; dòng `read` không hiện token và không lưu history):
  ```bash
  read -rs GH_TOKEN && export GH_TOKEN
  curl -i -X POST \
    -H "Authorization: Bearer $GH_TOKEN" \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    https://api.github.com/repos/<OWNER>/<REPO>/actions/workflows/market.yml/dispatches \
    -d '{"ref":"main"}'
  ```
  Trả về `HTTP/2 204` là thành công.
- Chạy thử handler `scheduled` ở máy: `cd worker && npx wrangler dev --test-scheduled`, rồi mở
  `http://localhost:8787/__scheduled?cron=0+1+*+*+*` (bản Wrangler mới có thể dùng `/cdn-cgi/handler/scheduled?cron=...`).
  Lưu ý `wrangler dev` cần `GH_TOKEN` trong file `worker/.dev.vars` (**tuyệt đối đừng commit file này**) và sẽ kích hoạt workflow thật.

> [!WARNING]
> Nếu Worker cron lỗi, `market.yml` và `news.yml` tự chạy bằng lịch dự phòng 08:30 giờ VN. Nếu **cả hai** hỏng, vào tab **Actions** → chọn workflow → **Run workflow** để chạy tay.

### Chạy tay workflow Thị trường

Trên GitHub: tab **Actions** → **Update Market** → **Run workflow**.

> [!WARNING]
> Các API thị trường (SSI, VNDirect, Vietcap IQ, WiChart) là endpoint không chính thức phục vụ mục đích theo dõi cá nhân; có thể thay đổi cấu trúc hoặc giới hạn tần suất bất cứ lúc nào. Không dùng cho mục đích thương mại hoặc tự động hoá tần suất cao.


## Phân tích doanh nghiệp (Thị trường → Cổ phiếu → Hồ sơ)

Phần này (trước đây là tab **Phân tích**) đọc tĩnh `data/companies.json` (số liệu, do `portfolio/fetch_company_financials.py` tạo) và `data/company_ai.json`.
`company_ai.json` **không còn được workflow tạo/ghi đè**: file này do bạn tự tổng hợp (AI ngoài) rồi commit lên repository.
Workflow chỉ copy nó lên Pages. Đã xoá `company_ai.py` và bước Gemini của tab này khỏi `update.yml`.

Giao diện: chọn mã bằng các nút mã hoặc ô nhập mã; bên dưới phân tích là bảng số liệu theo sheet, rồi tới hồ sơ trực tiếp. Thẻ tóm tắt gồm (tên, ngành, xếp loại, thẻ loại/sao chất lượng, `tagline`, `summary`, 6 chip nhóm chấm); bấm vào hàng (hoặc "Xem chi tiết") để mở chi tiết:
mô hình kinh doanh (`business`), cập nhật mới nhất (`latest`), 6 nhóm chấm (`scores`), điểm mạnh/yếu/rủi ro/theo dõi, câu chuyện doanh nghiệp + 3 kịch bản (`outlook`), ghi chú định giá/dữ liệu và nguồn (`sources`).
Khối nào thiếu trong JSON thì tự ẩn. Khối nhận định AI của tab Danh mục (`overview_ai.json`) nằm trên cùng, phía trên thẻ "Tổng giá trị danh mục"; chưa có file thì khối này không hiện.

## Dùng trên điện thoại (đồng bộ nét vẽ & cảm ứng)

### Đồng bộ giữa máy tính và điện thoại
`localStorage` chỉ nằm trong 1 trình duyệt của 1 thiết bị, nên nét vẽ, chỉ báo, khoảng xem… đặt ở máy tính không tự hiện trên điện thoại.
Vì vậy mọi khoá `ptv1.*` được đồng bộ qua Cloudflare Worker (`GET/PUT /api/prefs`, lưu trong KV theo `SHA-256(mã bí mật)`). Mỗi khoá có mốc thời gian, khoá nào mới hơn thì thắng, Worker tự hợp nhất nên 2 thiết bị ghi gần nhau không đè mất dữ liệu của nhau.

- **Không đồng bộ** (mỗi thiết bị giữ riêng): URL Worker + mã bí mật, tab/mã đang xem lần gần nhất. Danh sách theo dõi vẫn dùng `/api/watchlist` như cũ.
- **Cài 1 lần:**
  1. `cd worker && npx wrangler deploy` (để Worker có `/api/prefs`).
  2. Máy tính: tab Danh sách theo dõi → nhập URL Worker + mã bí mật → *Lưu & Đồng bộ* → *Sao chép link cho điện thoại*.
  3. Gửi link sang điện thoại (Ghi chú, Zalo "Cloud của tôi"…) và mở bằng trình duyệt một lần. Mã nằm sau dấu `#` nên không gửi lên máy chủ, và bị xoá khỏi thanh địa chỉ ngay.
- **Khi nào đồng bộ:** tự đẩy lên sau mỗi lần chỉnh (và ngay khi tab bị ẩn), tự kéo về lúc mở trang. Muốn thấy thay đổi từ thiết bị kia thì mở lại trang. Mục *Đồng bộ nét vẽ & cài đặt biểu đồ* trong Danh sách theo dõi hiện trạng thái và có nút *Đồng bộ ngay*.
- **Nếu báo "Worker chưa có /api/prefs":** Worker chưa được deploy lại bằng bản mới. Thiết lập vẫn lưu trên máy, chỉ chưa đồng bộ.
- **Thêm vào Màn hình chính (tuỳ chọn):** repo có `manifest.webmanifest` + `icons/`. iOS xoá dữ liệu trang web không dùng sau khoảng 7 ngày, còn ứng dụng đã thêm vào màn hình chính thì không bị. Dù bị xoá, chỉ cần mở lại link thiết lập là lấy lại nét vẽ và cài đặt từ Worker. Trên iOS, app ở màn hình chính có kho lưu trữ riêng, nên nếu thêm vào màn hình chính thì mở lại link thiết lập một lần trong app đó.

### Thao tác trên biểu đồ bằng cảm ứng
- **Vẽ:** chọn công cụ ở cột bên trái, rồi chạm lần lượt các điểm (đường thẳng và hồi quy 2 điểm, đường ngang 1 điểm, kênh song song 3 điểm). Việc vẽ xử lý ngay khi nhấc ngón tay, không phụ thuộc sự kiện `click`.
- **Chọn / chỉnh:** ở chế độ con trỏ, chạm vào nét vẽ để chọn, kéo điểm hoặc thân nét để chỉnh. Chạm vào vùng trống để bỏ chọn. Khi kéo, trang không cuộn theo.
- **Đổi màu bằng chạm 2 lần** (thay cho nhấn đúp chuột): chạm 2 lần nhanh vào nét vẽ, đường giá, chỉ báo hoặc mã so sánh thì mở bảng chọn màu. Chạm ra ngoài để đóng. Điện thoại không có sự kiện `dblclick` nên `mktEnableDoubleTap` tự nhận diện rồi phát sự kiện này.
- **Thanh màu/độ dày:** nằm gọn 1 hàng đầu biểu đồ (vuốt ngang nếu dài). Có nút **✕** để ẩn. Trên điện thoại, chọn xong màu hoặc độ dày thì thanh tự ẩn, chạm lại vào nét để hiện lại.
- **Giao diện:** vùng chạm lớn hơn (~40px), ô nhập cỡ 16px để iOS không tự phóng to trang, nút Ghim/Xoá của danh sách theo dõi hiện ở dòng đang chọn (không cần rê chuột).

## Lưu ý / bẫy hay gặp

- **Không** sửa tay `holdings_history.csv`, `portfolio_history.csv`, `data.json`, `MyPortfolio.xlsx` — mất ngay lần chạy sau.
- Nếu `holdings_history.csv` chưa có mã nào (DNSE chưa có vị thế/giao dịch), script thoát sớm, không ghi output.
- Dòng cuối của `holdings_history.csv` lệch `positions.csv` sẽ in cảnh báo ⚠️ trong log Actions.
- Lỗi Google Drive 403 thường do: (1) chưa share quyền Editor folder cho
service account, hoặc (2) chưa enable Google Drive API cho project đó
trong Google Cloud Console.

## Cấu trúc thư mục
- `index.html` + `assets/css`, `assets/js`: web (sửa tab dự phóng ở `assets/js/forecast.js`)
- `portfolio/`: cập nhật danh mục, Drive, dữ liệu doanh nghiệp
- `market/`: dữ liệu thị trường, giá cổ phiếu, AI
- `crawl/`: tin tức · `tests/`: kiểm thử · `data/`: dữ liệu · `worker/`: Cloudflare · `archive/`: lưu trữ
