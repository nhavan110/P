"""Chạy mỗi ngày (workflow stocks.yml): lấy giá + BCTC quý của các mã theo dõi, NỐI vào dữ liệu đã lưu trong
data/stocks/<MÃ>.json, tính lại chuỗi định giá. Xem market/stock_store.py để biết cấu trúc file.

Danh sách mã = hợp của:
  - data/stocks/tickers.txt (mỗi dòng 1 mã, '#' là ghi chú)
  - các cột mã trong data/dnse/holdings_history.csv (danh mục đang/đã nắm giữ)
  - Danh sách theo dõi trên web (Cloudflare Worker KV: GET {WATCHLIST_WORKER_URL}/api/watchlist, header Authorization = WATCHLIST_SECRET)
    (KHÔNG còn đọc data/companies.json nữa)

Sửa ngày công bố BCTC cho đúng thực tế: data/stocks/publish_dates.csv  (cột: ticker,year,quarter,date  với date=YYYY-MM-DD).

Biến môi trường (tuỳ chọn):  STOCKS_FULL_FIN=1  tải đủ BCTC mọi mã (mặc định chỉ thứ Hai; ngày khác thăm dò 1 request/mã);  STOCKS_ONLY=FPT,HPG  chỉ chạy các mã này;  STOCKS_FROM=2015-01-01  mốc bắt đầu lần đầu;  BCTC_TRIGGER_FILE=đường dẫn  ghi danh sách mã có BCTC quý/năm mới hoặc bị sửa (để kích hoạt repo BCTC).
"""
from __future__ import annotations

import csv
import json
import math
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT, ROOT / "market"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from shared.common import VN_TZ, write_json_atomic  # noqa: E402
from stock_store import (FIN_FIELDS, SHARE_STEP_MIN, _cap_by_quarter, check_events_vs_prices, compute_dividend_events, compute_valuation,  # noqa: E402
                         deaccumulate, empty_px, MEETING_CODES, merge_events, merge_fin, merge_prices, parse_event, parse_meeting, pick_fields, share_schedule,\
                         px_to_rows, rows_to_px)

OUT_DIR = ROOT / "data" / "stocks"
VND_URL = "https://api-finfo.vndirect.com.vn/v4/stock_prices"
VCI_BASE = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/company"
VCI_ORIGIN = "https://trading.vietcap.com.vn/"
VCI_EVENTS_URL = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/events"
VCI_GAP_S = 3.0
OVERLAP_DAYS = 90
PROBE_QUARTERS = 8               # thăm dò BCTC: so ~8 quý gần nhất của kết quả kinh doanh với bản đã lưu
EV_CODES = ("DIV", "ISS")        # DIV = cổ tức tiền mặt; ISS = phát hành cổ phiếu (thưởng, cổ tức bằng cp, quyền mua...)
EV_PAGE_SIZE = 200
EV_LOOKBACK_DAYS = 120           # các lần chạy sau: chỉ tải sự kiện công bố gần đây (nguồn dời ngày thì cùng id nên bản mới ghi đè)
EV_LOOKAHEAD_DAYS = 365
EV_RETRIES = (2, 4, 8)
EV_GAP_S = 1.0                   # nhịp giữa các trang sự kiện (dlck-vn không giãn; vòng lặp từng mã mới cần ≥ 3 s)
EV_MAX_ELEMENTS = 9000           # endpoint kiểu Elasticsearch thường cắt ở 10.000 bản ghi (from + size) → cửa sổ báo nhiều hơn thì chia đôi
EV_MIN_SPAN_DAYS = 7             # không chia nhỏ hơn 7 ngày; hỏng ở cửa sổ này thì ném lỗi
HTTP_RETRY_DELAYS = (1, 3)       # giá + BCTC: chỉ thử lại lỗi tạm thời (mạng, timeout, 429, 5xx)
RESERVED_COLS = {"date", "D", "W"}
INDEX_CODE = "VNINDEX"             # chỉ số: chỉ lưu giá + khối lượng, không nằm trong danh sách mã cổ phiếu
VND_INDEX_URL = "https://api-finfo.vndirect.com.vn/v4/vnmarket_prices"

_last_vci = 0.0


def today_vn() -> str:
    return datetime.now(VN_TZ).date().isoformat()


MARKET_FINAL_HM = (15, 15)       # sau 15:15 giờ VN mới coi nến của ngày hôm nay là nến CHỐT (ATC xong 14:45)


def session_not_final() -> bool:
    """True khi nến của HÔM NAY có thể chưa chốt (ngày thường, trước 15:15 giờ VN) → không được ghi nến hôm nay.
    Ghi đè bằng STOCKS_ALLOW_INTRADAY=1 nếu thật sự muốn lưu giá tạm."""
    if os.environ.get("STOCKS_ALLOW_INTRADAY", "").strip() == "1":
        return False
    now = datetime.now(VN_TZ)
    return now.weekday() < 5 and (now.hour, now.minute) < MARKET_FINAL_HM


def drop_today(px: dict, today: str) -> dict:
    """Bỏ nến ngày `today` (nếu có) khỏi px đã lưu."""
    rows = px_to_rows(px)
    if today not in rows:
        return px
    rows.pop(today)
    return rows_to_px(rows) if rows else empty_px()


def _http_get(url: str, **kw):
    for delay in (*HTTP_RETRY_DELAYS, None):
        try:
            resp = requests.get(url, **kw)
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if delay is None or (code is not None and code != 429 and code < 500):
                raise
            time.sleep(delay)


# ───────────────────────── danh sách mã + ghi đè ─────────────────────────
def fetch_web_watchlist() -> set[str] | None:
    """Danh sách theo dõi trên web (Worker KV). Trả None nếu chưa cấu hình / lỗi / rỗng.
    Rỗng cũng coi là lỗi: Worker trả [] khi sai mã bí mật (KV key khác) nên không phân biệt được với danh sách rỗng thật."""
    base = os.environ.get("WATCHLIST_WORKER_URL", "").strip().rstrip("/")
    secret = os.environ.get("WATCHLIST_SECRET", "").strip()
    if not base or not secret:
        print("[watchlist] chưa cấu hình WATCHLIST_WORKER_URL / WATCHLIST_SECRET")
        return None
    try:
        resp = requests.get(f"{base}/api/watchlist", timeout=30,
                            headers={"Authorization": secret, "User-Agent": "P-stocks-updater/1.0", "Accept": "application/json"})
        resp.raise_for_status()
        j = resp.json()
        tk = {str(t).strip().upper() for t in (j.get("tickers") or []) if str(t).strip()}
    except Exception as exc:  # noqa: BLE001
        print(f"[watchlist] lỗi: {type(exc).__name__}: {exc}")
        return None
    if not tk:
        print("[watchlist] Worker trả danh sách rỗng (hoặc sai mã bí mật)")
        return None
    print(f"[watchlist] {len(tk)} mã từ web: {', '.join(sorted(tk))}")
    return tk


def load_tickers() -> list[str]:
    s: set[str] = set()
    f = OUT_DIR / "tickers.txt"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip().upper()
            if line:
                s.add(line)
    h = ROOT / "data" / "dnse" / "holdings_history.csv"
    if h.exists():
        with h.open(encoding="utf-8-sig", newline="") as fh:
            header = next(csv.reader(fh), [])
        s.update(c.strip().upper() for c in header if c.strip() and c.strip() not in RESERVED_COLS)
    wl = fetch_web_watchlist()
    if wl is not None:
        s.update(wl)
    else:                                                     # không lấy được danh sách web → KHÔNG để danh sách teo lại: giữ các mã đã có file
        kept = {f.stem.upper() for f in OUT_DIR.glob("*.json") if f.stem.upper() != "INDEX"}
        print(f"::warning title=Không đọc được danh sách theo dõi trên web::dùng tạm {len(kept)} mã đã có file trong data/stocks/ "
              "(kiểm tra secrets WATCHLIST_WORKER_URL / WATCHLIST_SECRET).")
        s.update(kept)
    only = os.environ.get("STOCKS_ONLY", "").strip()
    if only:
        s &= {x.strip().upper() for x in only.split(",")}
    return sorted(t for t in s if t.isalnum() and len(t) <= 10 and t != INDEX_CODE)


def load_overrides() -> dict[str, dict]:
    out: dict[str, dict] = {}
    f = OUT_DIR / "publish_dates.csv"
    if f.exists():
        with f.open(encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                try:
                    ds = datetime.strptime(r["date"].strip(), "%Y-%m-%d").date().isoformat()
                    out.setdefault(r["ticker"].strip().upper(), {})[(int(r["year"]), int(r["quarter"]))] = ds
                except (KeyError, ValueError, AttributeError):
                    print(f"[WARN] publish_dates.csv: bỏ dòng sai định dạng {dict(r)}")
                    continue
    return out


# ───────────────────────── giá (VNDirect finfo) ─────────────────────────
def fetch_prices(ticker: str, start: str) -> list[list]:
    index = ticker == INDEX_CODE           # chỉ số tính bằng điểm (không nhân 1000, không có giá điều chỉnh)
    base, scale = (VND_INDEX_URL, 1) if index else (VND_URL, 1000)
    rows, page, total = [], 1, None
    while True:
        url = f"{base}?q=code:{ticker}~date:gte:{start}&sort=date:asc&size=2500&page={page}"
        resp = _http_get(url, headers={"User-Agent": "P-stocks-updater/1.0"}, timeout=30)
        payload = resp.json()
        data = payload.get("data") or []
        rows.extend(data)
        if payload.get("totalElements") is not None:
            total = int(payload["totalElements"])
        if page >= int(payload.get("totalPages") or 1) or not data:
            break
        page += 1
    if total is not None and len(rows) < total:          # VNDirect có thể cắt trang im lặng (docs/sources/market-vndirect-finfo.md của dlck-vn)
        raise RuntimeError(f"giá {ticker}: nhận {len(rows)}/{total} dòng — thiếu trang, không ghi")
    out = []
    for r in rows:
        close = r.get("adClose") if r.get("adClose") is not None else r.get("close")
        if not r.get("date") or close is None or not 0 < float(close) < math.inf:   # 0 / NaN = thiếu giá, không ghi đè số cũ
            continue
        raw = r.get("close") if r.get("close") is not None else close

        def k(x, fb):  # nghìn đồng → đồng (chỉ số: giữ nguyên điểm)
            return round(float(x if x is not None else fb) * scale, 2)

        o, h, l = (r.get(n) for n in (("open", "high", "low") if index else ("adOpen", "adHigh", "adLow")))
        out.append([r["date"], k(o, close), k(h, close), k(l, close),
                    k(close, close), k(raw, raw), float(r.get("nmVolume") or 0)])
    return out


# ───────────────────────── BCTC quý (Vietcap IQ) ─────────────────────────
def _vci_wait(gap: float | None = None) -> None:
    global _last_vci
    wait = (VCI_GAP_S if gap is None else gap) - (time.time() - _last_vci)
    if wait > 0:
        time.sleep(wait)
    _last_vci = time.time()


def vci_get(path: str) -> dict:
    _vci_wait()
    resp = _http_get(f"{VCI_BASE}/{path}", timeout=30, headers={
        "User-Agent": "P-stocks-updater/1.0", "Accept": "application/json",
        "Referer": VCI_ORIGIN, "Origin": VCI_ORIGIN})
    j = resp.json()
    if not j or j.get("successful") is not True:
        raise RuntimeError("Vietcap IQ trả phản hồi không hợp lệ")
    return j.get("data") or {}


# ───────────────────────── sự kiện quyền: cổ tức + phát hành (Vietcap IQ v1/events) ─────────────────────────
def _events_page(code: str, page: int, d0: str, d1: str) -> dict:
    """1 trang `v1/events`; thử lại 3 lần, hỏng hẳn thì ném lỗi (không ghi nửa chừng)."""
    params = {"fromDate": d0, "toDate": d1, "eventCode": code, "page": page, "size": EV_PAGE_SIZE}
    err = "?"
    for attempt in range(len(EV_RETRIES) + 1):
        _vci_wait(EV_GAP_S)
        try:
            resp = requests.get(VCI_EVENTS_URL, params=params, timeout=30, headers={
                "User-Agent": "P-stocks-updater/1.0", "Accept": "application/json",
                "Referer": VCI_ORIGIN, "Origin": VCI_ORIGIN})
            j = resp.json() if resp.status_code == 200 else None
            data = (j or {}).get("data")
            if j and j.get("successful") is True and isinstance(data, dict) and isinstance(data.get("content"), list):
                return data
            err = f"HTTP {resp.status_code}"
        except (requests.RequestException, ValueError) as exc:
            err = f"{type(exc).__name__}: {exc}"
        if attempt < len(EV_RETRIES):
            time.sleep(EV_RETRIES[attempt])
    raise RuntimeError(f"v1/events {code} trang {page} hỏng sau {len(EV_RETRIES) + 1} lần ({err})")


def _fetch_window(code: str, d0: date, d1: date, keep: dict[str, list[dict]], parse=parse_event) -> None:
    """Tải trọn 1 cửa sổ [d0, d1] của 1 loại sự kiện, KIỂM đủ số bản ghi theo totalElements (như guard của dlck-vn: thiếu trang là lỗi,
    không bao giờ ghi nửa vời). Cửa sổ báo quá nhiều bản ghi (> EV_MAX_ELEMENTS) hoặc hỏng → chia đôi và thử lại từng nửa."""
    span = (d1 - d0).days
    got: list[dict] = []
    try:
        data = _events_page(code, 0, d0.isoformat(), d1.isoformat())
        total = data.get("totalElements")
        total = None if total is None else int(total)
        if total is not None and total > EV_MAX_ELEMENTS and span >= EV_MIN_SPAN_DAYS:
            raise OverflowError(f"{total} bản ghi")
        page, n = 0, 0
        while True:
            content = data["content"]
            n += len(content)
            got.extend(ev for ev in map(parse, content) if ev)
            total_pages = int(data.get("totalPages") or 1)
            if not content or data.get("last") is True or page + 1 >= total_pages:
                break
            page += 1
            data = _events_page(code, page, d0.isoformat(), d1.isoformat())
        if total is not None and n < total:
            raise RuntimeError(f"v1/events {code} {d0}→{d1}: nhận {n}/{total} bản ghi — thiếu trang")
    except (OverflowError, RuntimeError) as exc:
        if span < EV_MIN_SPAN_DAYS:
            raise RuntimeError(f"v1/events {code} {d0}→{d1} vẫn lỗi ở cửa sổ nhỏ nhất: {exc}") from None
        mid = d0 + timedelta(days=span // 2)
        print(f"[events] {code} {d0}→{d1}: {exc} → chia đôi")
        _fetch_window(code, d0, mid, keep, parse)
        _fetch_window(code, mid + timedelta(days=1), d1, keep, parse)
        return
    for ev in got:
        if ev["tk"] in keep:
            keep[ev["tk"]].append(ev)


def fetch_events(tickers: set[str], d0: str, d1: str, codes=EV_CODES, parse=parse_event) -> dict[str, list[dict]]:
    """Tải TOÀN THỊ TRƯỜNG sự kiện DIV + ISS trong [d0, d1] (endpoint không lọc theo mã) rồi giữ lại các mã đang theo dõi.
    Tải theo từng NĂM (dlck-vn chỉ dùng cửa sổ 90 ngày; một truy vấn 2013→nay có thể vượt trần số bản ghi của endpoint), mỗi cửa sổ tự chia
    nhỏ nếu cần và được kiểm đủ trang. Một cửa sổ hỏng hẳn → ném lỗi (không trả dữ liệu thiếu năm).
    Trả {mã: [sự kiện gọn (parse_event)]}; mã không có sự kiện nào → danh sách rỗng."""
    out: dict[str, list[dict]] = {t: [] for t in tickers}
    start, end = date.fromisoformat(d0), date.fromisoformat(d1)
    for code in codes:
        y0 = start
        while y0 <= end:
            y1 = min(date(y0.year, 12, 31), end)
            _fetch_window(code, y0, y1, out, parse)
            y0 = y1 + timedelta(days=1)
    for t, evs in out.items():                    # loại trùng theo id của nguồn (nếu một sự kiện lọt vào 2 cửa sổ) rồi sắp theo ngày
        out[t] = sorted({e["id"]: e for e in evs}.values(), key=lambda e: (e.get("ex") or e.get("pub") or "", e["id"]))
    return out


def _num(rec: dict | None, code: str | None):
    if not rec or not code:
        return None
    v = rec.get(code)
    if v is None:
        v = rec.get(code.lower(), rec.get(code.upper()))
    try:
        x = None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None
    return x if x is None or math.isfinite(x) else None


def _quarters(section: dict) -> dict[tuple, dict]:
    out = {}
    for rec in section.get("quarters") or []:
        y, q = rec.get("yearReport"), rec.get("lengthReport", rec.get("quarterReport"))
        if isinstance(y, int) and isinstance(q, int) and 1 <= q <= 4:
            out[(y, q)] = rec
    return out


def _pub_date(rec: dict | None) -> str | None:
    """publicDate của 1 quý trong financial-statement (Vietcap), dạng 'YYYY-MM-DD[THH:MM:SS]'; thiếu/sai dạng → None."""
    v = (rec or {}).get("publicDate")
    return v[:10] if isinstance(v, str) and len(v) >= 10 and v[4] == "-" and v[7] == "-" else None


_PROBE_IS_CACHE: dict[str, dict] = {}
_ANN_CACHE: dict[str, dict] = {}       # số liệu NĂM lấy ra từ cùng phản hồi BCTC (không tốn thêm request)


def annual_fundamentals(is_doc: dict, bs_doc: dict, m_is: list[dict], m_bs: list[dict], debt_fields: list[str]) -> dict[str, dict]:
    """{năm: {rev, gp, np, assets, equity, debt}} cho bảng So sánh. Chỉ tiêu không khớp tên → None (web hiện "—")."""
    def one(metrics, *patterns):
        for p in patterns:
            found = pick_fields(metrics, p)
            if found:
                return found[0]
        return None

    f_rev = one(m_is, r"^tổng thu nhập hoạt động", r"^doanh thu thuần")
    f_gp = one(m_is, r"^(lợi nhuận gộp|lãi gộp)")
    f_assets = one(m_bs, r"^tổng (cộng )?tài sản")

    def years(section):
        return {r["yearReport"]: r for r in (section or {}).get("years") or []
                if isinstance(r.get("yearReport"), int) and r.get("lengthReport", r.get("quarterReport")) == 5}

    isy, bsy = years(is_doc), years(bs_doc)
    out: dict[str, dict] = {}
    for y in sorted(set(isy) | set(bsy)):
        i_r, b_r = isy.get(y), bsy.get(y)
        debts = [_num(b_r, f) for f in debt_fields]
        row = {"rev": _num(i_r, f_rev), "gp": _num(i_r, f_gp), "np": _num(i_r, "isa22"),
               "assets": _num(b_r, f_assets), "equity": _num(b_r, "bsa78"),
               "debt": sum(d or 0 for d in debts) if debt_fields and b_r else None}
        if any(v is not None for v in row.values()):
            out[str(y)] = row
    return out


def fetch_fundamentals(ticker: str) -> tuple[list[dict], dict]:
    base = f"{ticker}/financial-statement"
    metrics = vci_get(f"{base}/metrics")
    cached_is = _PROBE_IS_CACHE.pop(ticker, None)
    is_doc = cached_is if cached_is is not None else vci_get(f"{base}?section=INCOME_STATEMENT")
    bs_doc = vci_get(f"{base}?section=BALANCE_SHEET")
    cf_doc = vci_get(f"{base}?section=CASH_FLOW")
    m_is, m_bs, m_cf = (metrics.get(k) or [] for k in ("INCOME_STATEMENT", "BALANCE_SHEET", "CASH_FLOW"))

    # Mã chỉ tiêu cố định đã dùng ở worker (isa22, bsa78, bsa175/bsa80); các chỉ tiêu còn lại nhận theo TÊN
    # (mã khác nhau giữa doanh nghiệp / ngân hàng / chứng khoán). Không khớp → None, định giá liên quan sẽ để trống.
    first = lambda lst: (lst[0] if lst else None)  # noqa: E731
    fields = {
        "rev": first(pick_fields(m_is, r"^doanh thu thuần")),
        "pbt": first(pick_fields(m_is, r"^(tổng )?(lợi nhuận|lãi/\(lỗ\))( kế toán)?(/lỗ)? trước thuế")) or "isa16",
        "npt": first(pick_fields(m_is, r"^(lợi nhuận|lãi/\(lỗ\))( kế toán| thuần)? sau thuế")) or "isa20",
        "int": first(pick_fields(m_is, r"chi phí lãi vay")),
        "da": first(pick_fields(m_cf, r"khấu hao", exclude=r"chênh lệch|lãi")),
        "div": first(pick_fields(m_cf, r"cổ tức.*(đã trả|trả cho)")),
        "cash": first(pick_fields(m_bs, r"^tiền và (các khoản )?tương đương tiền")),
        "st_inv": first(pick_fields(m_bs, r"^(các khoản )?đầu tư (tài chính )?ngắn hạn")),
        "debt": pick_fields(m_bs, r"^(vay|nợ thuê tài chính).*(ngắn hạn|dài hạn)", exclude=r"đến hạn"),
        "mi": pick_fields(m_bs, r"lợi ích.*(thiểu số|không kiểm soát)", exclude=r"trước\s*20\d\d"),
    }
    # Dòng cha/con của "lợi ích CĐKKS" xử lý trong pick_fields (chỉ giữ dòng cha)
    _ANN_CACHE[ticker] = annual_fundamentals(is_doc, bs_doc, m_is, m_bs, fields["debt"])

    isq, bsq, cfq = _quarters(is_doc), _quarters(bs_doc), _quarters(cf_doc)
    cf_series = {}
    for f in ("da", "div"):
        raw = {k: _num(r, fields[f]) for k, r in cfq.items()}
        cf_series[f], mode = deaccumulate(raw)
        fields[f"{f}_mode"] = mode

    fresh = []
    for key in sorted(set(isq) | set(bsq)):
        i_r, b_r = isq.get(key), bsq.get(key)
        eq = _num(b_r, "bsa78")
        mi = sum(_num(b_r, f) or 0 for f in fields["mi"])
        if eq is not None and (mi < 0 or mi > eq):
            mi = 0
        cap_175 = _num(b_r, "bsa175")
        cap = cap_175 or _num(b_r, "bsa80")      # ngân hàng trả bsa175 = 0 → lấy vốn điều lệ (như worker)
        cash, inv = _num(b_r, fields["cash"]), _num(b_r, fields["st_inv"])
        debts = [_num(b_r, f) for f in fields["debt"]]
        absn = lambda x: None if x is None else abs(x)  # noqa: E731
        rec = {
            "y": key[0], "q": key[1],
            "np": _num(i_r, "isa22"), "npt": _num(i_r, fields["npt"]), "eq": eq, "mi": mi, "cap": cap,
            "rev": _num(i_r, fields["rev"]), "pbt": _num(i_r, fields["pbt"]), "int": absn(_num(i_r, fields["int"])),
            "da": absn(cf_series["da"].get(key)), "div": absn(cf_series["div"].get(key)),
            "debt": sum(d or 0 for d in debts) if fields["debt"] and b_r else None,
            "cash": None if cash is None and inv is None else (cash or 0) + (inv or 0),
            "pub": _pub_date(i_r) or _pub_date(b_r),          # ngày công bố thật của nguồn (không lưu vào FIN_FIELDS; merge_fin kiểm tính hợp lệ)
        }
        if rec["np"] is None and rec["eq"] is None:
            continue
        fresh.append(rec)
    return fresh, fields


def annual_np(section: dict) -> dict[str, float]:
    """Lợi nhuận sau thuế (isa22) theo NĂM từ cùng phản hồi INCOME_STATEMENT (mảng `years`, lengthReport = 5). Năm chưa có số → bỏ."""
    out: dict[str, float] = {}
    for rec in (section or {}).get("years") or []:
        y, l = rec.get("yearReport"), rec.get("lengthReport", rec.get("quarterReport"))
        v = _num(rec, "isa22")
        if isinstance(y, int) and l == 5 and v is not None:
            out[str(y)] = v
    return out


def annual_changes(old: dict | None, new: dict) -> list[str]:
    """Các năm có BCTC năm MỚI hoặc lợi nhuận bị sửa so với bản đã lưu (meta.annual_np). old=None (chưa từng lưu) → chỉ ghi mốc, trả []."""
    if old is None:
        return []
    return [y for y, v in sorted(new.items())
            if y not in old or old[y] is None or not math.isclose(v, old[y], rel_tol=1e-9, abs_tol=1e-6)]


def fin_unchanged(ticker: str, old_fin: list[dict], section: dict | None = None,
                  fields: dict | None = None) -> bool:
    """Thăm dò 1 request (INCOME_STATEMENT): True nếu không có quý mới và mọi chỉ tiêu đã lưu thuộc INCOME_STATEMENT
    (isa22, và nếu truyền `fields` thì gồm cả npt/rev/pbt/int) của toàn bộ các quý trong phản hồi đều trùng bản mới nhất đã lưu.
    Lỗi mạng/phản hồi → ném lỗi để nơi gọi chạy đủ 4 request (không đoán là không đổi)."""
    latest: dict[tuple, dict] = {}
    for r in old_fin:
        k = (r["y"], r["q"])
        if k not in latest or r["seen"] >= latest[k]["seen"]:
            latest[k] = r
    quarters = _quarters(section if section is not None else vci_get(f"{ticker}/financial-statement?section=INCOME_STATEMENT"))
    check_fields = [("np", "isa22", False)]
    if fields:
        for fk, abs_flag in (("npt", False), ("rev", False), ("pbt", False), ("int", True)):
            col = fields.get(fk)
            if col:
                check_fields.append((fk, col, abs_flag))
    for key in sorted(quarters):
        qrec = quarters[key]
        np_new = _num(qrec, "isa22")
        prev = latest.get(key)
        if prev is None:
            if np_new is None:
                continue                      # quý chưa có số liệu kết quả kinh doanh → chưa tính là quý mới
            return False                      # quý mới chưa lưu
        for fk, col, abs_flag in check_fields:
            new_v = _num(qrec, col)
            if abs_flag and new_v is not None:
                new_v = abs(new_v)
            old_v = prev.get(fk)
            if fk != "np" and new_v is None and col not in qrec:
                continue                      # phản hồi thăm dò tối giản không chứa cột này
            if (new_v is None) != (old_v is None):
                return False
            if new_v is not None and not math.isclose(new_v, old_v, rel_tol=1e-9, abs_tol=1e-6):
                return False                  # chỉ tiêu quý cũ bị sửa
    return True


# ───────────────────────── chỉ số VNINDEX ─────────────────────────
def process_index(today: str) -> int:
    """Nối giá VNINDEX vào data/stocks/VNINDEX.json (chỉ có px). Trả số phiên."""
    path = OUT_DIR / f"{INDEX_CODE}.json"
    px = json.loads(path.read_text(encoding="utf-8"))["px"] if path.exists() else empty_px()
    intraday = session_not_final()
    if intraday:
        px = drop_today(px, today)
    if px["d"]:
        start = (datetime.strptime(px["d"][-1], "%Y-%m-%d") - timedelta(days=OVERLAP_DAYS)).date().isoformat()
    else:
        start = os.environ.get("STOCKS_FROM", "2010-01-01")
    rows = fetch_prices(INDEX_CODE, start)
    if intraday:
        rows = [r for r in rows if r[0] < today]
    # Chỉ số không có giá điều chỉnh → ghi đè theo ngày, KHÔNG co giãn lịch sử như merge_prices
    merged = {**px_to_rows(px), **{r[0]: r[1:] for r in rows}}
    if not merged:
        raise RuntimeError("không có dữ liệu giá")
    px = rows_to_px(merged)
    write_json_atomic(path, {"ticker": INDEX_CODE, "updated": today, "px": px})
    return len(px["d"])


# ───────────────────────── từng mã ─────────────────────────
def process(ticker: str, today: str, overrides: dict, new_events: list[dict] | None = None, full_fin: bool = True,
            new_meetings: list[dict] | None = None) -> dict:
    path = OUT_DIR / f"{ticker}.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    px = old.get("px") or empty_px()
    intraday = session_not_final()
    if intraday:                                              # chạy giữa phiên: xoá nến tạm hôm nay đã lỡ lưu, và không nhận nến hôm nay
        px = drop_today(px, today)

    if px["d"]:
        start = (datetime.strptime(px["d"][-1], "%Y-%m-%d") - timedelta(days=OVERLAP_DAYS)).date().isoformat()
    else:
        start = os.environ.get("STOCKS_FROM", "2010-01-01")
    new_rows = fetch_prices(ticker, start)
    if intraday:
        new_rows = [r for r in new_rows if r[0] < today]
    px, pinfo = merge_prices(px, new_rows)
    if not px["d"]:
        raise RuntimeError("không có dữ liệu giá")

    # BCTC: ngày thường thăm dò 1 request, chỉ tải đủ 4 request khi có quý mới/số quý cũ bị sửa; full_fin (thứ Hai hoặc STOCKS_FULL_FIN=1) luôn tải đủ.
    # Lỗi BCTC không được chặn giá: đã có fin lưu sẵn thì dùng lại và vẫn ghi giá mới; mã chưa từng có fin thì vẫn ném lỗi như trước.
    old_fin, old_fields = old.get("fin") or [], (old.get("meta") or {}).get("fields")
    fin_mode = "full"
    fresh, fields = [], old_fields or {}
    # 1 request INCOME_STATEMENT dùng chung cho thăm dò quý (fin_unchanged) và thăm dò BCTC NĂM (annual_np). Lỗi → các nhánh dưới tự xử lý như cũ.
    is_probe = None
    try:
        is_probe = vci_get(f"{ticker}/financial-statement?section=INCOME_STATEMENT")
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] {ticker}: không tải được INCOME_STATEMENT để thăm dò ({type(exc).__name__}: {exc})")
    try:
        unchanged = False
        if not full_fin and old_fin and old_fields:
            try:
                unchanged = fin_unchanged(ticker, old_fin, is_probe, fields=old_fields)
            except Exception as exc:  # noqa: BLE001 - thăm dò lỗi → không đoán là không đổi, tải đủ
                print(f"[WARN] {ticker}: thăm dò BCTC lỗi {type(exc).__name__}: {exc} (tải đủ 4 request)")
        if unchanged:
            fin_mode = "skip"
        else:
            if is_probe is not None:
                _PROBE_IS_CACHE[ticker] = is_probe
            try:
                fresh, fields = fetch_fundamentals(ticker)
            finally:
                _PROBE_IS_CACHE.pop(ticker, None)
    except Exception as exc:  # noqa: BLE001
        if not old_fin:
            raise
        fin_mode, fresh, fields = "fallback", [], old_fields or {}
        print(f"[WARN] {ticker}: BCTC lỗi {type(exc).__name__}: {exc} (dùng BCTC đã lưu, vẫn ghi giá mới)")
    fin, finfo = merge_fin(old_fin, fresh, today, overrides.get(ticker),
                           missing=(old.get("meta") or {}).get("fin_missing"))
    new_ann = _ANN_CACHE.pop(ticker, None)
    ann = {**(old.get("ann") or {}), **new_ann} if new_ann is not None else old.get("ann")
    meetings = old.get("mt")
    if new_meetings is not None:
        meetings, _ = merge_events(meetings, new_meetings)
    # BCTC NĂM: so lợi nhuận năm với mốc đã lưu trong meta.annual_np (lần đầu chỉ ghi mốc, không kích hoạt)
    old_annual = (old.get("meta") or {}).get("annual_np")
    new_annual = annual_np(is_probe) if is_probe is not None else None
    annual_new = annual_changes(old_annual, new_annual) if new_annual is not None else []
    annual_store = {**(old_annual or {}), **new_annual} if new_annual is not None else old_annual
    # Lý do cần chạy lại repo BCTC: quý mới / quý bị sửa (bỏ qua mã mới thêm lần đầu: old_fin rỗng) và năm mới / năm bị sửa
    bctc = ([f"quý {x} mới" for x in finfo["new_quarters"]] + [f"quý {x} sửa" for x in finfo["revised"]] if old_fin else []) \
        + [f"năm {y}" for y in annual_new]
    # Sự kiện quyền: nối vào bản đã lưu. Tải hỏng (new_events=None) → dùng bản đã lưu; chưa từng có → events = None:
    # KHÔNG suy đoán từ giá/BCTC — không có điểm cổ tức, val.dy = null, số cp áp từ cuối quý có vốn góp mới.
    stored_ev = old.get("ev")
    if new_events is not None:
        events, einfo = merge_events(stored_ev, new_events)
    else:
        events, einfo = stored_ev, {"added": 0, "changed": 0}
    val = compute_valuation(px, fin, events=events)
    ev_check = check_events_vs_prices(px, events) if events is not None else None

    doc = {
        "ticker": ticker, "updated": today, "px": px, "fin": fin, "val": val,
        "dy_events": compute_dividend_events(px, events=events),
        **({"ev": events} if events is not None else {}),
        **({"mt": meetings} if meetings is not None else {}),
        **({"ann": ann} if ann is not None else {}),
        "meta": {"fields": fields, "price_first": px["d"][0], "price_last": px["d"][-1],
                 **({"fin_missing": finfo["missing"]} if finfo["missing"] else {}),
                 **({"annual_np": annual_store} if annual_store is not None else {}),
                 "ev_status": "source" if events is not None else "missing",
                 **({"ev_check": ev_check} if ev_check is not None else {}),
                 "note": "val: giá trị âm được giữ; null = không tính được (thiếu dữ liệu hoặc mẫu số = 0)"},
    }
    write_json_atomic(path, doc)
    caps = [c for _, c in _cap_by_quarter(fin)]
    big = sum(1 for a, b in zip(caps, caps[1:]) if abs(b / a - 1) >= SHARE_STEP_MIN)         # lần vốn góp đổi ≥ 3%
    hit = sum(1 for x in share_schedule(px, fin, events=events) if x["ex"])                    # trong đó ghép được với đợt chia thưởng thật
    return {"price": pinfo, "fin": finfo, "fin_mode": fin_mode, "fields": fields, "bars": len(px["d"]), "last": px["d"][-1],
            "ev": einfo, "bctc": bctc, "cap_big": big, "cap_hit": hit, "n_div": len(doc["dy_events"]), "ev_check": ev_check,
            "ev_src": "nguồn" if events is not None else "CHƯA CÓ (không hiển thị cổ tức, không suy đoán)"}


def _lacks_key(ticker: str, key: str) -> bool:
    """True nếu mã chưa có file / file hỏng / thiếu khoá `key` (1 file hỏng không được làm dừng cả lượt chạy)."""
    try:
        return key not in json.loads((OUT_DIR / f"{ticker}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = today_vn()
    tickers = load_tickers()
    overrides = load_overrides()
    print(f"[stocks] {today} · {len(tickers)} mã: {', '.join(tickers)}")
    if session_not_final():
        print(f"::warning title=Đang giữa phiên::Chưa qua {MARKET_FINAL_HM[0]}:{MARKET_FINAL_HM[1]} giờ VN → KHÔNG ghi nến ngày {today} (nến chưa chốt). "
              "Chạy lại sau giờ đóng cửa.")
    index, failed, no_ev = {}, [], []
    bctc_trigger: dict[str, list[str]] = {}          # mã có BCTC quý/năm mới hoặc bị sửa → workflow gọi repo BCTC
    full_fin = os.environ.get("STOCKS_FULL_FIN") == "1" or date.fromisoformat(today).weekday() == 0     # thứ Hai: làm mới đầy đủ BCTC mọi mã
    print(f"[fin] {'tải đủ 4 request/mã' if full_fin else 'thăm dò 1 request/mã, chỉ tải đủ khi có thay đổi'}")

    # Sự kiện quyền (cổ tức tiền, cổ phiếu thưởng...) tải MỘT LẦN cho mọi mã. Có mã chưa từng lưu sự kiện → tải từ STOCKS_EV_FROM (mặc định 2013);
    # còn lại chỉ tải cửa sổ gần đây. Tải hỏng → cảnh báo, mã nào đã có sự kiện thì dùng bản đã lưu (không làm hỏng giá/BCTC).
    need_full = any(_lacks_key(t, "ev") for t in tickers)
    d0 = os.environ.get("STOCKS_EV_FROM", "2013-01-01") if need_full else (date.fromisoformat(today) - timedelta(days=EV_LOOKBACK_DAYS)).isoformat()
    d1 = (date.fromisoformat(today) + timedelta(days=EV_LOOKAHEAD_DAYS)).isoformat()
    ev_by_ticker: dict[str, list[dict]] | None = None
    try:
        ev_by_ticker = fetch_events(set(tickers), d0, d1)
        print(f"[events] {d0} → {d1}: " + ", ".join(f"{t} {len(v)}" for t, v in sorted(ev_by_ticker.items())))
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] sự kiện quyền: {type(exc).__name__}: {exc} (dùng bản đã lưu; mã chưa có thì để trống, KHÔNG suy đoán)")

    # ĐHCĐ: tải riêng, hỏng thì chỉ mất phần này (cổ tức/giá/BCTC không bị ảnh hưởng)
    need_mt = any(_lacks_key(t, "mt") for t in tickers)
    mt_d0 = os.environ.get("STOCKS_EV_FROM", "2013-01-01") if need_mt else (date.fromisoformat(today) - timedelta(days=EV_LOOKBACK_DAYS)).isoformat()
    mt_by_ticker: dict[str, list[dict]] | None = None
    try:
        got = fetch_events(set(tickers), mt_d0, d1, MEETING_CODES, parse_meeting)
        print(f"[ĐHCĐ] {mt_d0} → {d1}: " + ", ".join(f"{t} {len(v)}" for t, v in sorted(got.items())))
        if need_mt and not any(got.values()):
            print("::warning title=Không có sự kiện ĐHCĐ::Nguồn trả rỗng cho mọi mã — kiểm tra mã sự kiện AGME/EGME.")
        else:
            mt_by_ticker = got
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] ĐHCĐ: {type(exc).__name__}: {exc} (dùng bản đã lưu)")

    for t in tickers:
        try:
            f = OUT_DIR / f"{t}.json"       # mã chưa có số liệu năm (file cũ) → tải đủ BCTC một lần
            no_ann = f.exists() and _lacks_key(t, "ann")
            r = process(t, today, overrides, None if ev_by_ticker is None else ev_by_ticker.get(t, []), full_fin or no_ann,
                        None if mt_by_ticker is None else mt_by_ticker.get(t, []))
            print(f"[OK] {t}: {r['bars']} phiên (đến {r['last']}) · giá +{r['price']['added']}/~{r['price']['updated']}"
                  f"{' · rescale k=%.4f' % r['price']['k'] if r['price']['rescaled'] else ''}"
                  f" · BCTC [{r['fin_mode']}] mới: {r['fin']['new_quarters'] or '-'} · sửa: {r['fin']['revised'] or '-'}")
            print(f"     chỉ tiêu khớp: { {k: v for k, v in r['fields'].items() if v} }")
            print(f"     sự kiện quyền: +{r['ev']['added']} mới / ~{r['ev']['changed']} đổi · cổ tức & số cp theo {r['ev_src']}"
                  f" · {r['n_div']} đợt cổ tức · vốn góp đổi ≥3%: {r['cap_big']} lần, ghép được với đợt thưởng/chia: {r['cap_hit']}")
            if r["bctc"]:
                bctc_trigger[t] = r["bctc"]
                print(f"     >>> BCTC thay đổi: {', '.join(r['bctc'])} → sẽ báo repo BCTC cập nhật")
            if r["fin"]["dated_from_source"]:
                print(f"     ngày công bố BCTC từ nguồn: {', '.join(r['fin']['dated_from_source']) or '-'}")
            if r["ev_check"] is not None:
                c = r["ev_check"]
                print(f"     đối chiếu sự kiện ↔ giá điều chỉnh: {c['checked']} đợt kiểm · sự kiện không thấy giá nhảy: {c['no_adjustment'] or '-'}"
                      f" · giá nhảy không có sự kiện: {c['adjustment_no_event'] or '-'}")
            else:
                no_ev.append(t)
            index[t] = {"last": r["last"], "bars": r["bars"]}
        except Exception as exc:  # noqa: BLE001 - 1 mã lỗi không làm hỏng các mã khác (giữ file cũ)
            failed.append(t)
            print(f"[WARN] {t}: {type(exc).__name__}: {exc} (giữ file cũ)")
            old = OUT_DIR / f"{t}.json"
            if old.exists():
                index[t] = {"stale": True}
    try:
        print(f"[OK] {INDEX_CODE}: {process_index(today)} phiên")
    except Exception as exc:  # noqa: BLE001 - lỗi chỉ số không làm hỏng phần cổ phiếu
        print(f"::warning title=Không cập nhật được {INDEX_CODE}::{type(exc).__name__}: {exc}")
    tf = os.environ.get("BCTC_TRIGGER_FILE", "").strip()      # workflow đọc file này (danh sách mã cách nhau dấu phẩy) để kích hoạt repo BCTC
    if tf:
        Path(tf).write_text(",".join(sorted(bctc_trigger)), encoding="utf-8")
    if bctc_trigger:
        print(f"[bctc] mã cần cập nhật BCTC đầy đủ: {', '.join(sorted(bctc_trigger))}")
    if no_ev:
        print(f"::warning title=Thiếu lịch sự kiện quyền::{len(no_ev)} mã chưa có lịch cổ tức/chia thưởng từ Vietcap ({', '.join(no_ev)}) — "
              "pane cổ tức để trống, số cổ phiếu áp từ cuối quý. Chạy lại workflow Update Stocks.")
    write_json_atomic(OUT_DIR / "index.json", {"updated": today, "tickers": index, "failed": failed})
    return 1 if tickers and len(failed) == len(tickers) else 0


if __name__ == "__main__":
    raise SystemExit(main())
