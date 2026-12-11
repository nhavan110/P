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
