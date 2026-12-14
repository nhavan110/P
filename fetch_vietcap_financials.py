"""
Lấy BCTC (năm & quý), tỷ số tài chính, chỉ số ngân hàng (CAR, CASA, NPL, LLCR)
và sự kiện cổ tức/phát hành từ Vietcap IQ -> ghi ra data/vietcap_financials.json.

Tham khảo cấu trúc gọi & 4 bẫy chuẩn hoá từ dlck-vn (ADR-036 / SPEC-023):
- Bắt buộc gửi Origin/Referer = https://trading.vietcap.com.vn/
- Bắt buộc giãn cách GAP >= 3.0s giữa các request theo từng mã
- Tự tính 6 chỉ số ngân hàng từ NOTE + BS: nob65, nob66, nob151 (CAR), casa, ryq58 (NPL), ryq59 (LLCR)
"""
from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import time

import requests

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
COMPANIES_JSON = DATA_DIR / "companies.json"
HOLDINGS_CSV = DATA_DIR / "dnse" / "holdings_history.csv"
OUTPUT_PATH = DATA_DIR / "vietcap_financials.json"

VCI_IQ_BASE_URL = "https://iq.vietcap.com.vn/api/iq-insight-service"
VCI_ORIGIN = "https://trading.vietcap.com.vn/"
VCI_HEADERS = {
    "Origin": VCI_ORIGIN,
    "Referer": VCI_ORIGIN,
    "User-Agent": "P-vietcap-financials/1.0",
}
MIN_INTERVAL = 3.0
HTTP_TIMEOUT = 20.0
DEFAULT_TICKERS = ("HPG", "TCB", "FPT", "PNJ", "FRT", "MWG", "MBB")
SECTIONS = {
    "bs": "BALANCE_SHEET",
    "is": "INCOME_STATEMENT",
    "cf": "CASH_FLOW",
    "note": "NOTE",
}


class VciPacer:
    """Giữ khoảng cách tối thiểu GAP >= 3.0s giữa các request Vietcap IQ."""

    def __init__(self, min_interval: float = MIN_INTERVAL):
        self.min_interval = min_interval
        self._last_ts: float | None = None

    def get(self, url: str) -> dict:
        if self._last_ts is not None:
            wait = self.min_interval - (time.monotonic() - self._last_ts)
            if wait > 0:
                time.sleep(wait)
        self._last_ts = time.monotonic()
        resp = requests.get(url, headers=VCI_HEADERS, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict) or payload.get("successful") is not True:
            raise ValueError(f"Invalid Vietcap envelope from {url}")
        return payload


def discover_tickers() -> list[str]:
    tickers: set[str] = set(DEFAULT_TICKERS)
    if COMPANIES_JSON.exists():
        try:
            comp = json.loads(COMPANIES_JSON.read_text(encoding="utf-8"))
            tickers.update(k.upper() for k in (comp.get("companies") or {}).keys())
        except Exception:  # noqa: BLE001
            pass
    if HOLDINGS_CSV.exists():
        try:
            with HOLDINGS_CSV.open("r", encoding="utf-8") as f:
                header = next(csv.reader(f), [])
                for col in header:
                    c = col.strip().upper()
                    if c and c not in {"DATE", "D", "W"}:
                        tickers.add(c)
        except Exception:  # noqa: BLE001
            pass
    return sorted(tickers)


def _period_key(rec: dict) -> tuple[int, int]:
    year = int(rec.get("yearReport") or 0)
    length = rec.get("lengthReport") if "lengthReport" in rec else rec.get("quarterReport")
    if length is None:
        length = rec.get("quarter") or 0
    return (year, int(length))


def _to_period_map(records: list[dict]) -> dict[tuple[int, int], dict[str, float]]:
    out: dict[tuple[int, int], dict[str, float]] = {}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        year = rec.get("yearReport")
        length = rec.get("lengthReport") if "lengthReport" in rec else rec.get("quarterReport")
        if not isinstance(year, int) or isinstance(year, bool) or length not in (1, 2, 3, 4, 5):
            continue
        bucket = out.setdefault((year, length), {})
        for k, v in rec.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                bucket[k.lower()] = float(v)
    return out


def compute_bank_ratios(bs_records: list[dict], note_records: list[dict]) -> list[dict]:
    bs_map = _to_period_map(bs_records)
    note_map = _to_period_map(note_records)
    rows: list[dict] = []
    for year, length in sorted(set(bs_map) | set(note_map), reverse=True):
        bs = bs_map.get((year, length), {})
        no = note_map.get((year, length), {})

        nob65 = no.get("nob65") if no.get("nob65") is not None else bs.get("bsb113")
        nob66 = no.get("nob66")
        nob151 = no.get("nob151")
        if nob151 == 0:
            nob151 = None
        casa = (nob66 / nob65) if (nob65 is not None and nob65 > 0 and nob66 is not None) else None

        npl_parts = [no.get(c) for c in ("nob42", "nob43", "nob44")]
        ryq58 = None
        ryq59 = None
        if any(p is not None for p in npl_parts):
            npl_sum = sum(float(p) for p in npl_parts if p is not None)
            bsb104 = bs.get("bsb104")
            bsb105 = bs.get("bsb105")
            if bsb104 is not None and bsb104 > 0:
                ryq58 = npl_sum / float(bsb104)
            if bsb105 is not None and npl_sum > 0:
                ryq59 = (-float(bsb105)) / npl_sum

        rows.append({
            "yearReport": year,
            "lengthReport": length,
            "nob65": nob65,
            "nob66": nob66,
            "nob151_car": nob151,
            "casa": casa,
            "ryq58_npl": ryq58,
            "ryq59_llcr": ryq59,
        })
    return rows


def normalize_ratios(items: list[dict], is_bank: bool) -> tuple[list[dict], list[dict]]:
    annual: list[dict] = []
    quarterly: list[dict] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        y = it.get("yearReport")
        q = it.get("quarter")
        if not isinstance(y, int) or q not in (1, 2, 3, 4, 5):
            continue
        rec = {
            "yearReport": y,
            "quarter": q,
            "roe": it.get("roe"),
            "roa": it.get("roa"),
        }
        if is_bank:
            rec["netInterestMargin"] = it.get("netInterestMargin")
            rec["ldrLoanDepositRatio"] = it.get("ldrLoanDepositRatio")
            rec["npl"] = it.get("npl")
            llcr = it.get("loansLossReservesToNPLs")
            prov = it.get("provisionToOutstandingLoans")
            cir = it.get("costToIncome")
            rec["llcr_ryq59"] = (-llcr) if isinstance(llcr, (int, float)) else None
            rec["provisionToLoans_ryq61"] = (-prov) if isinstance(prov, (int, float)) else None
            rec["costToIncome_ryq48"] = (-cir) if isinstance(cir, (int, float)) else None
        else:
            rec["grossMargin"] = it.get("grossMargin")
            rec["afterTaxProfitMargin"] = it.get("afterTaxProfitMargin")
            rec["debtToEquity"] = it.get("debtToEquity")
            fl = it.get("financialLeverage")
            rec["financialLeverage_ryq71"] = (fl + 1.0) if isinstance(fl, (int, float)) else None

        if q == 5:
            annual.append(rec)
        else:
            quarterly.append(rec)

    annual.sort(key=lambda r: (r["yearReport"], r["quarter"]), reverse=True)
    quarterly.sort(key=lambda r: (r["yearReport"], r["quarter"]), reverse=True)
    return annual, quarterly


def main() -> None:
    tickers = discover_tickers()
    pacer = VciPacer()
    print(f"📡 Vietcap IQ: bắt đầu lấy BCTC năm/quý cho {len(tickers)} mã: {tickers}", flush=True)

    meta_by_code: dict[str, dict] = {}
    try:
        sb = pacer.get(f"{VCI_IQ_BASE_URL}/v2/company/search-bar?language=1")
        for it in sb.get("data") or []:
            if isinstance(it, dict) and it.get("code"):
                meta_by_code[it["code"]] = it
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️  search-bar lỗi: {exc}")

    companies_out: dict[str, dict] = {}
    for ticker in tickers:
        meta = meta_by_code.get(ticker, {})
        com_type = meta.get("comTypeCode")
        is_bank = (ticker in {"TCB", "MBB"}) or (com_type == "NH") or bool(meta.get("isBank"))
        sections = ("bs", "is", "cf", "note") if is_bank else ("bs", "is", "cf")

        annual_fs: dict[str, list[dict]] = {}
        quarterly_fs: dict[str, list[dict]] = {}
        errors: dict[str, str] = {}

        for kind in sections:
            url = f"{VCI_IQ_BASE_URL}/v1/company/{ticker}/financial-statement?section={SECTIONS[kind]}"
            try:
                data = pacer.get(url).get("data") or {}
                annual_fs[kind] = sorted(data.get("years") or [], key=_period_key, reverse=True)
                quarterly_fs[kind] = sorted(data.get("quarters") or [], key=_period_key, reverse=True)
            except Exception as exc:  # noqa: BLE001
                errors[kind] = f"{type(exc).__name__}: {exc}"

        ratios_ann: list[dict] = []
        ratios_qtr: list[dict] = []
        try:
            stat_items = pacer.get(f"{VCI_IQ_BASE_URL}/v1/company/{ticker}/statistics-financial").get("data") or []
            ratios_ann, ratios_qtr = normalize_ratios(stat_items, is_bank=is_bank)
        except Exception as exc:  # noqa: BLE001
            errors["statistics_financial"] = f"{type(exc).__name__}: {exc}"

        bank_ratios_ann: list[dict] = []
        bank_ratios_qtr: list[dict] = []
        if is_bank and "bs" in annual_fs and "note" in annual_fs:
            bank_ratios_ann = compute_bank_ratios(annual_fs["bs"], annual_fs["note"])
            bank_ratios_qtr = compute_bank_ratios(quarterly_fs["bs"], quarterly_fs["note"])

        companies_out[ticker] = {
            "comTypeCode": com_type,
            "isBank": is_bank,
            "annual": {
                "financial_statements": annual_fs,
                "ratios": ratios_ann,
                "bank_ratios": bank_ratios_ann,
            },
            "quarterly": {
                "financial_statements": quarterly_fs,
                "ratios": ratios_qtr,
                "bank_ratios": bank_ratios_qtr,
            },
            "errors": errors,
        }
        print(f"  ✅ {ticker} (type={com_type}): {len(annual_fs.get('bs', []))} kỳ năm, {len(quarterly_fs.get('bs', []))} kỳ quý", flush=True)

    today = date.today()
    from_d = (today - timedelta(days=90)).isoformat()
    to_d = (today + timedelta(days=365)).isoformat()
    ticker_set = set(tickers)
    events_out: list[dict] = []
    for ev_code in ("DIV", "ISS"):
        try:
            url = (
                f"{VCI_IQ_BASE_URL}/v1/events"
                f"?fromDate={from_d}&toDate={to_d}&eventCode={ev_code}&page=0&size=200"
            )
            content = (pacer.get(url).get("data") or {}).get("content") or []
            events_out.extend(ev for ev in content if ev.get("ticker") in ticker_set)
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️  events {ev_code} lỗi: {exc}")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tickers": tickers,
        "companies": companies_out,
        "events": events_out,
    }
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"✅ Đã ghi {OUTPUT_PATH} ({len(companies_out)} mã, {len(events_out)} sự kiện)", flush=True)


if __name__ == "__main__":
    main()
