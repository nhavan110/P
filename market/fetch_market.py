"""Tải dữ liệu thị trường cho tab Thị trường (SSI rổ chỉ số, FRED vĩ mô).

Chạy trong GitHub Actions (.github/workflows/market.yml) hoặc thủ công.
Nếu 1 nguồn lỗi, giữ nguyên file JSON cũ của nguồn đó và ghi trạng thái vào data/market/status.json.
Không bao giờ ghi FRED_API_KEY vào file hoặc log.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "market"

SSI_HEADERS = {
    "Origin": "https://iboard.ssi.com.vn/",
    "Referer": "https://iboard.ssi.com.vn/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}

BASKETS = (
    "VN30",
    "VN100",
    "VNMID",
    "VNSML",
    "HNX30",
    "VNDIAMOND",
    "VNFINLEAD",
    "VNFINSELECT",
)

FRED_SERIES: list[dict[str, str]] = [
    # --- Lãi suất & trái phiếu Mỹ ---
    {"id": "DFF", "name": "Lãi suất Fed Funds hiệu lực (ngày)", "unit": "%", "freq": "d"},
    {"id": "FEDFUNDS", "name": "Lãi suất Fed Funds bình quân tháng", "unit": "%", "freq": "m"},
    {"id": "SOFR", "name": "Lãi suất qua đêm SOFR", "unit": "%", "freq": "d"},
    {"id": "DGS3MO", "name": "Lợi suất TPCP Mỹ 3 tháng", "unit": "%", "freq": "d"},
    {"id": "DGS2", "name": "Lợi suất TPCP Mỹ 2 năm", "unit": "%", "freq": "d"},
    {"id": "DGS5", "name": "Lợi suất TPCP Mỹ 5 năm", "unit": "%", "freq": "d"},
    {"id": "DGS10", "name": "Lợi suất TPCP Mỹ 10 năm", "unit": "%", "freq": "d"},
    {"id": "DGS30", "name": "Lợi suất TPCP Mỹ 30 năm", "unit": "%", "freq": "d"},
    {"id": "T10Y2Y", "name": "Chênh lệch lợi suất 10Y - 2Y", "unit": "%", "freq": "d"},
    {"id": "T10Y3M", "name": "Chênh lệch lợi suất 10Y - 3M", "unit": "%", "freq": "d"},
    {"id": "DFII10", "name": "Lợi suất thực TIPS 10 năm", "unit": "%", "freq": "d"},
    {"id": "MORTGAGE30US", "name": "Lãi suất vay mua nhà cố định 30 năm (Mỹ)", "unit": "%", "freq": "w"},
    # --- Lạm phát Mỹ ---
    {"id": "T10YIE", "name": "Lạm phát kỳ vọng hoà vốn 10 năm", "unit": "%", "freq": "d"},
    {"id": "T5YIE", "name": "Lạm phát kỳ vọng hoà vốn 5 năm", "unit": "%", "freq": "d"},
    {"id": "MICH", "name": "Lạm phát kỳ vọng 1 năm (ĐH Michigan)", "unit": "%", "freq": "m"},
    {"id": "CPIAUCSL", "name": "CPI Mỹ", "unit": "điểm", "freq": "m"},
    {"id": "CPILFESL", "name": "CPI lõi Mỹ", "unit": "điểm", "freq": "m"},
    {"id": "PCEPI", "name": "PCE Mỹ", "unit": "điểm", "freq": "m"},
    {"id": "PCEPILFE", "name": "PCE lõi Mỹ", "unit": "điểm", "freq": "m"},
    {"id": "PPIACO", "name": "PPI Mỹ (giá sản xuất, mọi hàng hoá)", "unit": "điểm", "freq": "m"},
    # --- Việc làm, tăng trưởng Mỹ ---
    {"id": "UNRATE", "name": "Tỷ lệ thất nghiệp Mỹ", "unit": "%", "freq": "m"},
    {"id": "PAYEMS", "name": "Việc làm phi nông nghiệp Mỹ", "unit": "nghìn người", "freq": "m"},
    {"id": "ICSA", "name": "Đơn xin trợ cấp thất nghiệp lần đầu (Mỹ)", "unit": "người", "freq": "w"},
    {"id": "GDPC1", "name": "GDP thực Mỹ", "unit": "tỷ USD", "freq": "q"},
    {"id": "INDPRO", "name": "Sản xuất công nghiệp Mỹ", "unit": "điểm", "freq": "m"},
    {"id": "RSAFS", "name": "Doanh số bán lẻ Mỹ", "unit": "triệu USD", "freq": "m"},
    {"id": "HOUST", "name": "Nhà ở khởi công Mỹ", "unit": "nghìn căn", "freq": "m"},
    {"id": "UMCSENT", "name": "Niềm tin người tiêu dùng Mỹ (ĐH Michigan)", "unit": "điểm", "freq": "m"},
    # --- Tiền tệ, Fed ---
    {"id": "M2SL", "name": "Cung tiền M2 Mỹ", "unit": "tỷ USD", "freq": "m"},
    {"id": "WALCL", "name": "Tổng tài sản bảng cân đối Fed", "unit": "triệu USD", "freq": "w"},
    # --- Tỷ giá ---
    {"id": "DTWEXBGS", "name": "Chỉ số USD Broad (Fed)", "unit": "điểm", "freq": "d"},
    {"id": "DEXCHUS", "name": "Tỷ giá CNY/USD", "unit": "CNY/USD", "freq": "d"},
    {"id": "DEXJPUS", "name": "Tỷ giá JPY/USD", "unit": "JPY/USD", "freq": "d"},
    {"id": "DEXUSEU", "name": "Tỷ giá USD/EUR", "unit": "USD/EUR", "freq": "d"},
    {"id": "DEXKOUS", "name": "Tỷ giá KRW/USD", "unit": "KRW/USD", "freq": "d"},
    {"id": "DEXINUS", "name": "Tỷ giá INR/USD", "unit": "INR/USD", "freq": "d"},
    # --- Rủi ro ---
    {"id": "VIXCLS", "name": "Chỉ số biến động VIX", "unit": "điểm", "freq": "d"},
    {"id": "BAMLH0A0HYM2", "name": "Chênh lệch tín dụng trái phiếu rác Mỹ (HY OAS)", "unit": "%", "freq": "d"},
    # --- Năng lượng ---
    {"id": "DCOILWTICO", "name": "Giá dầu WTI (giao ngay)", "unit": "USD/thùng", "freq": "d"},
    {"id": "DCOILBRENTEU", "name": "Giá dầu Brent (giao ngay)", "unit": "USD/thùng", "freq": "d"},
    {"id": "DHHNGSP", "name": "Giá khí thiên nhiên Henry Hub", "unit": "USD/MMBtu", "freq": "d"},
    {"id": "PCOALAUUSDM", "name": "Giá than Úc (IMF)", "unit": "USD/tấn", "freq": "m"},
    # --- Kim loại, nông sản thế giới (IMF qua FRED, theo tháng) ---
    {"id": "PCOPPUSDM", "name": "Giá đồng thế giới (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PALUMUSDM", "name": "Giá nhôm thế giới (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PNICKUSDM", "name": "Giá niken thế giới (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PIORECRUSDM", "name": "Giá quặng sắt thế giới (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PWHEAMTUSDM", "name": "Giá lúa mì thế giới (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PMAIZMTUSDM", "name": "Giá ngô thế giới (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PSUGAISAUSDM", "name": "Giá đường thế giới (IMF)", "unit": "US cent/lb", "freq": "m"},
    {"id": "PCOFFOTMUSDM", "name": "Giá cà phê Arabica thế giới (IMF)", "unit": "US cent/lb", "freq": "m"},
    {"id": "PRICENPQUSDM", "name": "Giá gạo Thái 5% tấm (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PPOILUSDM", "name": "Giá dầu cọ thế giới (IMF)", "unit": "USD/tấn", "freq": "m"},
    {"id": "PRUBBUSDM", "name": "Giá cao su thế giới (IMF)", "unit": "US cent/lb", "freq": "m"},
    {"id": "PCOTTINDUSDM", "name": "Giá bông thế giới (IMF)", "unit": "US cent/lb", "freq": "m"},
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def fetch_baskets() -> dict:
    baskets: dict[str, list[dict]] = {}
    for name in BASKETS:
        url = f"https://iboard-query.ssi.com.vn/stock/group/{name}"
        resp = requests.get(url, headers=SSI_HEADERS, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("code") != "SUCCESS" or not isinstance(payload.get("data"), list):
            raise ValueError(f"SSI basket {name}: cấu trúc không hợp lệ (code={payload.get('code')})")
        items = []
        for item in payload["data"]:
            if not isinstance(item, dict) or not item.get("stockSymbol"):
                continue
            items.append({
                "stockSymbol": item.get("stockSymbol"),
                "exchange": item.get("exchange"),
                "companyNameVi": item.get("companyNameVi"),
                "companyNameEn": item.get("companyNameEn"),
                "refPrice": item.get("refPrice"),
                "matchedPrice": item.get("matchedPrice"),
                "priceChange": item.get("priceChange"),
                "priceChangePercent": item.get("priceChangePercent"),
                "nmTotalTradedQty": item.get("nmTotalTradedQty"),
            })
        baskets[name] = items
        time.sleep(0.3)
    return {"updated_at": _now_iso(), "baskets": baskets}


def fetch_fred(api_key: str) -> dict:
    """Tải các chuỗi FRED. Một chuỗi lỗi (ID sai/đổi, mạng) KHÔNG làm hỏng cả file:
    chuỗi đó giữ dữ liệu cũ nếu có, và được ghi vào "warnings". Chỉ báo lỗi khi không tải được chuỗi nào."""
    if not api_key:
        raise ValueError("Thiếu FRED_API_KEY")
    try:
        old_series = json.loads((OUT_DIR / "fred.json").read_text(encoding="utf-8")).get("series", {})
    except Exception:
        old_series = {}
    series_out: dict[str, dict] = {}
    warnings: list[str] = []
    fresh = 0
    for meta in FRED_SERIES:
        sid = meta["id"]
        url = "https://api.stlouisfed.org/fred/series/observations"
        params = {
            "series_id": sid,
            "file_type": "json",
            "api_key": api_key,
            "observation_start": "2010-01-01",
        }
        try:
            resp = requests.get(url, params=params, timeout=20)
            resp.raise_for_status()
            obs = resp.json().get("observations")
            if not isinstance(obs, list):
                raise ValueError("thiếu observations")
        except Exception as exc:
            # Không bao giờ để lọt api_key trong thông báo lỗi: chỉ ghi tên loại lỗi
            kept = sid in old_series
            warnings.append(f"{sid}: {type(exc).__name__} ({'giữ dữ liệu cũ' if kept else 'bỏ qua'})")
            print(f"[WARN] FRED {sid}: {type(exc).__name__} ({'giữ dữ liệu cũ' if kept else 'bỏ qua'})")
            if kept:
                series_out[sid] = old_series[sid]
            time.sleep(0.15)
            continue
        points = []
        for o in obs:
            raw = o.get("value")
            val = None if raw in (None, "", ".") else float(raw)
            points.append([o.get("date"), val])
        series_out[sid] = {
            "id": sid,
            "name": meta["name"],
            "unit": meta["unit"],
            "freq": meta["freq"],
            "data": points,
        }
        fresh += 1
        time.sleep(0.15)
    if fresh == 0:
        raise RuntimeError("FRED: không tải được chuỗi nào (kiểm tra FRED_API_KEY / mạng)")
    result: dict = {"updated_at": _now_iso(), "series": series_out}
    if warnings:
        result["warnings"] = warnings
    return result


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    status_path = OUT_DIR / "status.json"
    status: dict = {"updated_at": _now_iso(), "sources": {}}

    tasks = [
        ("baskets", OUT_DIR / "baskets.json", fetch_baskets),
        ("fred", OUT_DIR / "fred.json", lambda: fetch_fred(os.environ.get("FRED_API_KEY", "").strip())),
    ]

    for name, out_path, fn in tasks:
        try:
            result = fn()
            warnings = result.pop("warnings", None)
            _write_json(out_path, result)
            status["sources"][name] = {"ok": True, "updated_at": result["updated_at"]}
            if warnings:
                status["sources"][name]["warnings"] = warnings
            print(f"[OK] {name} -> {out_path.name}")
        except Exception as exc:
            msg = str(exc)
            status["sources"][name] = {
                "ok": False,
                "error": msg,
                "kept_existing": out_path.exists(),
                "checked_at": _now_iso(),
            }
            print(f"[WARN] {name} lỗi: {msg} (giữ file cũ={out_path.exists()})")

    _write_json(status_path, status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
