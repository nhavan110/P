"""Chạy mỗi ngày (workflow stocks.yml): lấy giá + BCTC quý của các mã theo dõi, NỐI vào dữ liệu đã lưu trong
data/stocks/<MÃ>.json, tính lại chuỗi định giá. Xem market/stock_store.py để biết cấu trúc file.

Danh sách mã = hợp của:
  - data/stocks/tickers.txt (mỗi dòng 1 mã, '#' là ghi chú)
  - các cột mã trong data/dnse/holdings_history.csv (danh mục đang/đã nắm giữ)
  - các mã trong data/companies.json (tab Phân tích doanh nghiệp)

Sửa ngày công bố BCTC cho đúng thực tế: data/stocks/publish_dates.csv  (cột: ticker,year,quarter,date  với date=YYYY-MM-DD).

Biến môi trường (tuỳ chọn):  STOCKS_ONLY=FPT,HPG  chỉ chạy các mã này;  STOCKS_FROM=2015-01-01  mốc bắt đầu lần đầu.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stock_store import (FIN_FIELDS, compute_valuation, deaccumulate, empty_px, merge_fin,  # noqa: E402
                         merge_prices, pick_fields)

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "stocks"
VND_URL = "https://api-finfo.vndirect.com.vn/v4/stock_prices"
VCI_BASE = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/company"
VCI_ORIGIN = "https://trading.vietcap.com.vn/"
VCI_GAP_S = 3.0
OVERLAP_DAYS = 90
RESERVED_COLS = {"date", "D", "W"}

_last_vci = 0.0


def today_vn() -> str:
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()


# ───────────────────────── danh sách mã + ghi đè ─────────────────────────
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
    c = ROOT / "data" / "companies.json"
    if c.exists():
        try:
            s.update(k.upper() for k in json.loads(c.read_text(encoding="utf-8")).get("companies", {}))
        except Exception:  # noqa: BLE001
            pass
    only = os.environ.get("STOCKS_ONLY", "").strip()
    if only:
        s &= {x.strip().upper() for x in only.split(",")}
    return sorted(t for t in s if t.isalnum() and len(t) <= 10)


def load_overrides() -> dict[str, dict]:
    out: dict[str, dict] = {}
    f = OUT_DIR / "publish_dates.csv"
    if f.exists():
        with f.open(encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                try:
                    out.setdefault(r["ticker"].strip().upper(), {})[(int(r["year"]), int(r["quarter"]))] = r["date"].strip()
                except (KeyError, ValueError):
                    continue
    return out


# ───────────────────────── giá (VNDirect finfo) ─────────────────────────
def fetch_prices(ticker: str, start: str) -> list[list]:
    rows, page = [], 1
    while True:
        url = f"{VND_URL}?q=code:{ticker}~date:gte:{start}&sort=date:asc&size=2500&page={page}"
        resp = requests.get(url, headers={"User-Agent": "P-stocks-updater/1.0"}, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
        data = payload.get("data") or []
        rows.extend(data)
        if page >= int(payload.get("totalPages") or 1) or not data:
            break
        page += 1
    out = []
    for r in rows:
        close = r.get("adClose") if r.get("adClose") is not None else r.get("close")
        if not r.get("date") or close is None:
            continue
        raw = r.get("close") if r.get("close") is not None else close

        def k(x, fb):  # nghìn đồng → đồng
            return round(float(x if x is not None else fb) * 1000, 2)

        out.append([r["date"], k(r.get("adOpen"), close), k(r.get("adHigh"), close), k(r.get("adLow"), close),
                    k(close, close), k(raw, raw), float(r.get("nmVolume") or 0)])
    return out


# ───────────────────────── BCTC quý (Vietcap IQ) ─────────────────────────
def vci_get(path: str) -> dict:
    global _last_vci
    wait = VCI_GAP_S - (time.time() - _last_vci)
    if wait > 0:
        time.sleep(wait)
    _last_vci = time.time()
    resp = requests.get(f"{VCI_BASE}/{path}", timeout=30, headers={
        "User-Agent": "P-stocks-updater/1.0", "Accept": "application/json",
        "Referer": VCI_ORIGIN, "Origin": VCI_ORIGIN})
    resp.raise_for_status()
    j = resp.json()
    if not j or j.get("successful") is not True:
        raise RuntimeError("Vietcap IQ trả phản hồi không hợp lệ")
    return j.get("data") or {}


def _num(rec: dict | None, code: str | None):
    if not rec or not code:
        return None
    v = rec.get(code)
    if v is None:
        v = rec.get(code.lower(), rec.get(code.upper()))
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _quarters(section: dict) -> dict[tuple, dict]:
    out = {}
    for rec in section.get("quarters") or []:
        y, q = rec.get("yearReport"), rec.get("lengthReport", rec.get("quarterReport"))
        if isinstance(y, int) and isinstance(q, int) and 1 <= q <= 4:
            out[(y, q)] = rec
    return out


def fetch_fundamentals(ticker: str) -> tuple[list[dict], dict]:
    base = f"{ticker}/financial-statement"
    metrics = vci_get(f"{base}/metrics")
    is_doc = vci_get(f"{base}?section=INCOME_STATEMENT")
    bs_doc = vci_get(f"{base}?section=BALANCE_SHEET")
    cf_doc = vci_get(f"{base}?section=CASH_FLOW")
    m_is, m_bs, m_cf = (metrics.get(k) or [] for k in ("INCOME_STATEMENT", "BALANCE_SHEET", "CASH_FLOW"))

    # Mã chỉ tiêu cố định đã dùng ở worker (isa22, bsa78, bsa175/bsa80); các chỉ tiêu còn lại nhận theo TÊN
    # (mã khác nhau giữa doanh nghiệp / ngân hàng / chứng khoán). Không khớp → None, định giá liên quan sẽ để trống.
    first = lambda lst: (lst[0] if lst else None)  # noqa: E731
    fields = {
        "rev": first(pick_fields(m_is, r"^doanh thu thuần")),
        "pbt": first(pick_fields(m_is, r"^lợi nhuận (kế toán )?trước thuế")),
        "int": first(pick_fields(m_is, r"chi phí lãi vay")),
        "da": first(pick_fields(m_cf, r"khấu hao", exclude=r"chênh lệch|lãi")),
        "div": first(pick_fields(m_cf, r"cổ tức.*(đã trả|trả cho)")),
        "cash": first(pick_fields(m_bs, r"^tiền và (các khoản )?tương đương tiền")),
        "st_inv": first(pick_fields(m_bs, r"^(các khoản )?đầu tư (tài chính )?ngắn hạn")),
        "debt": pick_fields(m_bs, r"^(vay|nợ thuê tài chính).*(ngắn hạn|dài hạn)", exclude=r"đến hạn"),
        "mi": pick_fields(m_bs, r"lợi ích.*(thiểu số|không kiểm soát)", exclude=r"trước\s*20\d\d"),
    }
    # Dòng cha/con của "lợi ích CĐKKS" xử lý trong pick_fields (chỉ giữ dòng cha)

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
        cap = _num(b_r, "bsa175") or _num(b_r, "bsa80")
        cash, inv = _num(b_r, fields["cash"]), _num(b_r, fields["st_inv"])
        debts = [_num(b_r, f) for f in fields["debt"]]
        absn = lambda x: None if x is None else abs(x)  # noqa: E731
        rec = {
            "y": key[0], "q": key[1],
            "np": _num(i_r, "isa22"), "eq": eq, "mi": mi, "cap": cap,
            "rev": _num(i_r, fields["rev"]), "pbt": _num(i_r, fields["pbt"]), "int": absn(_num(i_r, fields["int"])),
            "da": absn(cf_series["da"].get(key)), "div": absn(cf_series["div"].get(key)),
            "debt": sum(d or 0 for d in debts) if fields["debt"] and b_r else None,
            "cash": None if cash is None and inv is None else (cash or 0) + (inv or 0),
        }
        if rec["np"] is None and rec["eq"] is None:
            continue
        fresh.append(rec)
    return fresh, fields


# ───────────────────────── từng mã ─────────────────────────
def process(ticker: str, today: str, overrides: dict) -> dict:
    path = OUT_DIR / f"{ticker}.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    px = old.get("px") or empty_px()

    if px["d"]:
        start = (datetime.strptime(px["d"][-1], "%Y-%m-%d") - timedelta(days=OVERLAP_DAYS)).date().isoformat()
    else:
        start = os.environ.get("STOCKS_FROM", "2010-01-01")
    new_rows = fetch_prices(ticker, start)
    px, pinfo = merge_prices(px, new_rows)
    if not px["d"]:
        raise RuntimeError("không có dữ liệu giá")

    fresh, fields = fetch_fundamentals(ticker)
    fin, finfo = merge_fin(old.get("fin") or [], fresh, today, overrides.get(ticker))
    val = compute_valuation(px, fin)

    doc = {
        "ticker": ticker, "updated": today, "px": px, "fin": fin, "val": val,
        "meta": {"fields": fields, "price_first": px["d"][0], "price_last": px["d"][-1],
                 "note": "val: giá trị âm được giữ; null = không tính được (thiếu dữ liệu hoặc mẫu số = 0)"},
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    return {"price": pinfo, "fin": finfo, "fields": fields, "bars": len(px["d"]), "last": px["d"][-1]}


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = today_vn()
    tickers = load_tickers()
    overrides = load_overrides()
    print(f"[stocks] {today} · {len(tickers)} mã: {', '.join(tickers)}")
    index, failed = {}, []
    for t in tickers:
        try:
            r = process(t, today, overrides)
            print(f"[OK] {t}: {r['bars']} phiên (đến {r['last']}) · giá +{r['price']['added']}/~{r['price']['updated']}"
                  f"{' · rescale k=%.4f' % r['price']['k'] if r['price']['rescaled'] else ''}"
                  f" · BCTC mới: {r['fin']['new_quarters'] or '-'} · sửa: {r['fin']['revised'] or '-'}")
            print(f"     chỉ tiêu khớp: { {k: v for k, v in r['fields'].items() if v} }")
            index[t] = {"last": r["last"], "bars": r["bars"]}
        except Exception as exc:  # noqa: BLE001 - 1 mã lỗi không làm hỏng các mã khác (giữ file cũ)
            failed.append(t)
            print(f"[WARN] {t}: {type(exc).__name__}: {exc} (giữ file cũ)")
            old = OUT_DIR / f"{t}.json"
            if old.exists():
                index[t] = {"stale": True}
    (OUT_DIR / "index.json").write_text(json.dumps(
        {"updated": today, "tickers": index, "failed": failed}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 1 if tickers and len(failed) == len(tickers) else 0


if __name__ == "__main__":
    raise SystemExit(main())
