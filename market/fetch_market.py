"""Tải dữ liệu thị trường cho tab Thị trường (SSI room ngoại, rổ chỉ số, FRED vĩ mô).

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

EXCHANGES = ("hose", "hnx", "upcom")
ROOM_FIELDS = (
    "stockSymbol",
    "exchange",
    "tradingDate",
    "buyForeignQtty",
    "sellForeignQtty",
    "buyForeignValue",
    "sellForeignValue",
    "remainForeignQtty",
    "refPrice",
    "matchedPrice",
)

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
    {"id": "DFF", "name": "Lãi suất Fed Funds hiệu lực (ngày)", "unit": "%", "freq": "d"},
    {"id": "FEDFUNDS", "name": "Lãi suất Fed Funds bình quân tháng", "unit": "%", "freq": "m"},
    {"id": "SOFR", "name": "Lãi suất qua đêm SOFR", "unit": "%", "freq": "d"},
    {"id": "DGS2", "name": "Lợi suất TPCP Mỹ 2 năm", "unit": "%", "freq": "d"},
    {"id": "DGS5", "name": "Lợi suất TPCP Mỹ 5 năm", "unit": "%", "freq": "d"},
    {"id": "DGS10", "name": "Lợi suất TPCP Mỹ 10 năm", "unit": "%", "freq": "d"},
    {"id": "T10Y2Y", "name": "Chênh lệch lợi suất 10Y - 2Y", "unit": "%", "freq": "d"},
    {"id": "T10YIE", "name": "Lạm phát kỳ vọng hoà vốn 10 năm", "unit": "%", "freq": "d"},
    {"id": "DTWEXBGS", "name": "Chỉ số USD Broad (Fed)", "unit": "điểm", "freq": "d"},
    {"id": "DEXCHUS", "name": "Tỷ giá CNY/USD", "unit": "CNY/USD", "freq": "d"},
    {"id": "CPIAUCSL", "name": "CPI Mỹ (1982-84=100)", "unit": "điểm", "freq": "m"},
    {"id": "PCEPILFE", "name": "PCE lõi Mỹ (2017=100)", "unit": "điểm", "freq": "m"},
    {"id": "UNRATE", "name": "Tỷ lệ thất nghiệp Mỹ", "unit": "%", "freq": "m"},
    {"id": "PAYEMS", "name": "Việc làm phi nông nghiệp Mỹ (nghìn người)", "unit": "nghìn người", "freq": "m"},
    {"id": "VIXCLS", "name": "Chỉ số biến động VIX", "unit": "điểm", "freq": "d"},
    {"id": "DCOILWTICO", "name": "Giá dầu WTI (giao ngay)", "unit": "USD/thùng", "freq": "d"},
    {"id": "DCOILBRENTEU", "name": "Giá dầu Brent (giao ngay)", "unit": "USD/thùng", "freq": "d"},
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def fetch_room_ngoai() -> dict:
    rows: list[dict] = []
    counts: dict[str, int] = {}
    for ex in EXCHANGES:
        url = f"https://iboard-query.ssi.com.vn/stock/exchange/{ex}"
        resp = requests.get(url, headers=SSI_HEADERS, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("code") != "SUCCESS" or not isinstance(payload.get("data"), list):
            raise ValueError(f"SSI {ex}: cấu trúc không hợp lệ (code={payload.get('code')})")
        data = payload["data"]
        counts[ex] = len(data)
        for item in data:
            if not isinstance(item, dict) or not item.get("stockSymbol"):
                continue
            rows.append({k: item.get(k) for k in ROOM_FIELDS})
        time.sleep(0.3)
    return {"updated_at": _now_iso(), "counts": counts, "data": rows}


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
    if not api_key:
        raise ValueError("Thiếu FRED_API_KEY")
    series_out: dict[str, dict] = {}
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
            payload = resp.json()
        except Exception as exc:
            # Không bao giờ để lọt api_key trong thông báo lỗi
            raise RuntimeError(f"FRED {sid}: lỗi HTTP ({type(exc).__name__})") from None
        obs = payload.get("observations")
        if not isinstance(obs, list):
            raise ValueError(f"FRED {sid}: thiếu observations")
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
        time.sleep(0.15)
    return {"updated_at": _now_iso(), "series": series_out}


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    status_path = OUT_DIR / "status.json"
    status: dict = {"updated_at": _now_iso(), "sources": {}}

    tasks = [
        ("room_ngoai", OUT_DIR / "room_ngoai.json", fetch_room_ngoai),
        ("baskets", OUT_DIR / "baskets.json", fetch_baskets),
        ("fred", OUT_DIR / "fred.json", lambda: fetch_fred(os.environ.get("FRED_API_KEY", "").strip())),
    ]

    for name, out_path, fn in tasks:
        try:
            result = fn()
            _write_json(out_path, result)
            status["sources"][name] = {"ok": True, "updated_at": result["updated_at"]}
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
