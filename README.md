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

## Tab Doanh nghiệp (đánh giá AI)

Tab **Doanh nghiệp** hiển thị mỗi mã 1 ô (chỉ số nhanh + đánh giá của Gemini AI); bấm vào ô để xem các sheet số liệu.

```
fetch_company_financials.py ─► data/companies.json ─► company_ai.py ─► data/company_ai.json ─► tab Doanh nghiệp
                                (sheet chi_so_tai_chinh, mọi mã)  (1 request Gemini)
```

- `company_ai.py` chạy trong `update.yml` ngay sau bước fetch; **gộp tất cả mã vào đúng 1 request** (prompt chứa sheet `chi_so_tai_chinh` của từng mã).
- Mỗi mã có hash riêng của sheet `chi_so_tai_chinh` lưu trong `company_ai.json`. Chỉ mã **mới hoặc có dữ liệu thay đổi** mới được gửi Gemini (gộp trong 1 request); mã không đổi giữ nguyên đánh giá lần gần nhất; không mã nào đổi thì 0 request. Sửa prompt/schema: đổi `PROMPT_VERSION` trong `company_ai.py` là mọi mã tự được đánh giá lại ở lần chạy kế (hash có kèm phiên bản prompt). Buộc đánh giá lại thủ công: đặt `COMPANY_AI_FORCE=1`. Mỗi mã nhận 6 nhóm chấm (ROE, Tăng trưởng, Biên lợi nhuận, Đòn bẩy & lãi vay, Chi phí, Vốn lưu động & dòng tiền) + điểm mạnh/yếu/rủi ro/cần theo dõi; tab Doanh nghiệp hiện mỗi mã 1 hàng.
- Cần secret `GEMINI_API_KEY` (dùng chung với tab Tin tức). Thiếu key / hết hạn mức / output lỗi → giữ nguyên `company_ai.json` cũ, workflow không lỗi.
- Chỉnh nội dung đánh giá: sửa prompt trong `build_prompt()` rồi chạy với `COMPANY_AI_FORCE=1` để đánh giá lại; chỉ số hiện trên ô nằm ở `CO_CARD_METRICS` trong `index.html`.

## Lưu ý / bẫy hay gặp

- **Không** sửa tay `holdings_history.csv`, `portfolio_history.csv`, `data.json`, `MyPortfolio.xlsx` — mất ngay lần chạy sau.
- Nếu `holdings_history.csv` chưa có mã nào (DNSE chưa có vị thế/giao dịch), script thoát sớm, không ghi output.
- Dòng cuối của `holdings_history.csv` lệch `positions.csv` sẽ in cảnh báo ⚠️ trong log Actions.
- Lỗi Google Drive 403 thường do: (1) chưa share quyền Editor folder cho
service account, hoặc (2) chưa enable Google Drive API cho project đó
trong Google Cloud Console.
