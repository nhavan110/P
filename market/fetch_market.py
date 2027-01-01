"""Tải dữ liệu thị trường cho tab Thị trường (SSI rổ chỉ số, FRED vĩ mô).

Chạy trong GitHub Actions (.github/workflows/market.yml) hoặc thủ công.
Nếu 1 nguồn lỗi, giữ nguyên file JSON cũ của nguồn đó và ghi trạng thái vào data/market/status.json.
Không bao giờ ghi FRED_API_KEY vào file hoặc log.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT, ROOT / "market"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from market_store import (FRED_LOOKBACK_DAYS, fred_window_start, merge_basket_history, merge_fred_points, session_date,  # noqa: E402
                          merge_wichart_points, wichart_points)
from shared.common import VN_TZ, read_json, write_json_atomic as _write_json  # noqa: E402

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


def _read_json(path: Path) -> dict | None:
    data = read_json(path)
    return data if isinstance(data, dict) else None


def _session() -> requests.Session:
    """Session tự thử lại lỗi kết nối / 429 / 5xx. Không thử lại read-timeout để job (20 phút) không bị kéo dài."""
    session = requests.Session()
    retry = Retry(total=2, connect=1, read=0, status=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                  raise_on_status=False, respect_retry_after_header=False)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_baskets() -> dict:
    old_baskets = _read_json(OUT_DIR / "baskets.json") or {}
    old_map = old_baskets.get("baskets") or {}
    baskets: dict[str, list[dict]] = {}
    warnings: list[str] = []
    fresh = 0
    stale: list[str] = []
    with _session() as session:
        session.headers.update(SSI_HEADERS)
        for name in BASKETS:
            url = f"https://iboard-query.ssi.com.vn/stock/group/{name}"
            try:
                resp = session.get(url, timeout=20)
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
                if not items:
                    raise ValueError(f"SSI basket {name}: danh sách rỗng")
                baskets[name] = items
                fresh += 1
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"SSI basket {name}: {exc}")
                stale.append(name)
                if name in old_map:
                    baskets[name] = old_map[name]
            time.sleep(0.3)
    if not fresh:
        raise RuntimeError("Không tải được rổ SSI nào: " + "; ".join(warnings))
    out: dict = {"updated_at": _now_iso(), "baskets": baskets}
    if warnings:
        out["warnings"] = warnings
        out["stale"] = stale
    return out


def fetch_fred(api_key: str) -> dict:
    """Tải các chuỗi FRED và NỐI vào dữ liệu đã lưu (không ghi đè cả chuỗi): chỉ tải lại cửa sổ FRED_LOOKBACK_DAYS ngày cuối,
    điểm cũ hơn giữ nguyên. Đặt FRED_FULL=1 để ép tải lại toàn bộ từ 2010. Một chuỗi lỗi (ID sai/đổi, mạng) KHÔNG làm hỏng cả file:
    chuỗi đó giữ dữ liệu cũ nếu có, và được ghi vào "warnings". Chỉ báo lỗi khi không tải được chuỗi nào."""
    if not api_key:
        raise ValueError("Thiếu FRED_API_KEY")
    fred_path = OUT_DIR / "fred.json"
    old_series = {}
    if fred_path.exists():
        try:
            old_series = json.loads(fred_path.read_text(encoding="utf-8")).get("series", {})
        except Exception as exc:
            raise RuntimeError(f"fred.json cũ bị lỗi cú pháp ({type(exc).__name__}), dừng để không mất lịch sử") from exc
    full = os.environ.get("FRED_FULL", "").strip() not in ("", "0")
    series_out: dict[str, dict] = {}
    warnings: list[str] = []
    fresh = 0
    added = revised = 0
    with _session() as session:
        for meta in FRED_SERIES:
            sid = meta["id"]
            url = "https://api.stlouisfed.org/fred/series/observations"
            old_points = old_series.get(sid, {}).get("data")
            window_start = fred_window_start(old_points, FRED_LOOKBACK_DAYS, full)
            params = {
                "series_id": sid,
                "file_type": "json",
                "api_key": api_key,
                "observation_start": window_start,
            }
            try:
                resp = session.get(url, params=params, timeout=20)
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
                if raw in (None, "", "."):
                    val = None
                else:
                    try:
                        val = float(raw)
                    except (TypeError, ValueError):
                        val = None
                    if val is not None and not math.isfinite(val):
                        val = None
                points.append([o.get("date"), val])
            points, info = merge_fred_points(old_points, points, window_start)
            added += info["added"]
            revised += info["revised"]
            series_out[sid] = {
                "id": sid,
                "name": meta["name"],
                "unit": meta["unit"],
                "freq": meta["freq"],
                "data": points,
            }
            fresh += 1
            time.sleep(0.15)
    print(f"[FRED] {'tải đủ' if full else 'nối thêm'}: +{added} điểm mới, {revised} điểm bị nguồn sửa, {fresh}/{len(FRED_SERIES)} chuỗi")
    if fresh == 0:
        raise RuntimeError("FRED: không tải được chuỗi nào (kiểm tra FRED_API_KEY / mạng)")
    result: dict = {"updated_at": _now_iso(), "series": series_out}
    if warnings:
        result["warnings"] = warnings
    return result


WICHART_URL = "https://api.wichart.vn/vietnambiz/vi-mo"
WICHART_KEYS_FILE = ROOT / "market" / "wichart_keys.json"


def fetch_wichart() -> dict:
    """Tải các key WiChart (vĩ mô / tiền tệ / hàng hoá) theo danh sách market/wichart_keys.json và NỐI vào data/market/wichart.json.
    Điểm cũ không bao giờ bị xoá (kể cả khi WiChart cắt bớt lịch sử); điểm trùng ngày lấy bản mới.
    Giá trị lưu là giá trị GỐC (web tự nhân `scale` khi vẽ). Một key lỗi giữ nguyên dữ liệu cũ của key đó."""
    cfg = json.loads(WICHART_KEYS_FILE.read_text(encoding="utf-8"))
    wc_path = OUT_DIR / "wichart.json"
    old_keys = {}
    if wc_path.exists():
        try:
            old_keys = json.loads(wc_path.read_text(encoding="utf-8")).get("keys", {})
        except Exception as exc:
            raise RuntimeError(f"wichart.json cũ bị lỗi cú pháp ({type(exc).__name__}), dừng để không mất lịch sử") from exc
    keys_out: dict[str, dict] = {}
    warnings: list[str] = []
    fresh = added = revised = 0
    total = 0
    with _session() as session:
        session.headers.update({"User-Agent": SSI_HEADERS["User-Agent"]})
        for group, items in cfg.items():
            if group.startswith("_") or not isinstance(items, list):
                continue
            for item in items:
                key, api_group = item["key"], item.get("api_group", group)
                ck = f"{key}:{api_group}"   # cùng cách đặt khoá với macroCache trong index.html
                total += 1
                params = {"name": key} if api_group != "hang_hoa" else {"key": "hang_hoa", "name": key}
                try:
                    resp = session.get(WICHART_URL, params=params, timeout=25)
                    resp.raise_for_status()
                    series = ((resp.json() or {}).get("chart") or {}).get("series")
                    if not isinstance(series, list) or not series:
                        raise ValueError("thiếu chart.series")
                except Exception as exc:
                    kept = ck in old_keys
                    warnings.append(f"{ck}: {type(exc).__name__} ({'giữ dữ liệu cũ' if kept else 'bỏ qua'})")
                    print(f"[WARN] WiChart {ck}: {type(exc).__name__} ({'giữ dữ liệu cũ' if kept else 'bỏ qua'})")
                    if kept:
                        keys_out[ck] = old_keys[ck]
                    time.sleep(0.2)
                    continue
                old_by_idx = {s.get("idx"): s.get("data") for s in old_keys.get(ck, {}).get("series", [])}
                out_series = []
                for idx, raw in enumerate(series):
                    try:
                        data, info = merge_wichart_points(old_by_idx.get(idx), wichart_points(raw))
                        added += info["added"]
                        revised += info["revised"]
                        out_series.append({"idx": idx, "data": data})
                    except Exception as exc:
                        warnings.append(f"{ck}[{idx}]: {type(exc).__name__}")
                        if old_by_idx.get(idx) is not None:
                            out_series.append({"idx": idx, "data": old_by_idx[idx]})
                # Nguồn trả ít series hơn lần trước → giữ series cũ, không xoá lịch sử
                have = {s["idx"] for s in out_series}
                out_series += [s for s in old_keys.get(ck, {}).get("series", []) if s.get("idx") not in have]
                keys_out[ck] = {"key": key, "api_group": api_group, "series": out_series}
                fresh += 1
                time.sleep(0.2)
    print(f"[WiChart] +{added} điểm mới, {revised} điểm bị nguồn sửa, {fresh}/{total} key")
    if fresh == 0:
        raise RuntimeError("WiChart: không tải được key nào")
    result: dict = {"updated_at": _now_iso(), "keys": keys_out}
    if warnings:
        result["warnings"] = warnings
    return result


def update_basket_history(snapshot: dict, stale: tuple = ()) -> None:
    """Nối ảnh chụp rổ hôm nay vào data/market/baskets_history.json (baskets.json vẫn chỉ là bản mới nhất cho web)."""
    path = OUT_DIR / "baskets_history.json"
    hist = None
    if path.exists():
        try:
            hist = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(f"baskets_history.json cũ bị lỗi cú pháp ({type(exc).__name__}), dừng để không mất lịch sử") from exc
    today = session_date(datetime.now(VN_TZ))
    if today is None:
        print("[OK] baskets_history: đang trong phiên, không ghi ảnh chụp chưa chốt")
        return
    hist, res = merge_basket_history(hist, today, snapshot["baskets"], stale)
    if res != "skipped":
        _write_json(path, hist)
    print(f"[OK] baskets_history: {res} ({today}), tổng {len(hist['days'])} phiên")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    status_path = OUT_DIR / "status.json"
    status: dict = {"updated_at": _now_iso(), "sources": {}}

    fred_key = os.environ.get("FRED_API_KEY", "").strip()
    tasks = [
        ("baskets", OUT_DIR / "baskets.json", fetch_baskets),
        ("wichart", OUT_DIR / "wichart.json", fetch_wichart),
        ("fred", OUT_DIR / "fred.json", lambda: fetch_fred(fred_key)),
    ]

    ok_count = 0
    for name, out_path, fn in tasks:
        try:
            result = fn()
            warnings = result.pop("warnings", None) or []
            stale = tuple(result.pop("stale", ()))
            _write_json(out_path, result)
            status["sources"][name] = {"ok": True, "updated_at": result["updated_at"]}
            ok_count += 1
            if name == "baskets":
                try:
                    update_basket_history(result, stale)
                except Exception as exc:
                    warnings.append(f"baskets_history: {exc}")
                    print(f"[WARN] baskets_history lỗi: {exc}")
            if warnings:
                status["sources"][name]["warnings"] = warnings
            print(f"[OK] {name} -> {out_path.name}")
        except Exception as exc:
            msg = str(exc)
            if fred_key:
                msg = msg.replace(fred_key, "***")
            status["sources"][name] = {
                "ok": False,
                "error": msg,
                "kept_existing": out_path.exists(),
                "checked_at": _now_iso(),
            }
            print(f"[WARN] {name} lỗi: {msg} (giữ file cũ={out_path.exists()})")

    _write_json(status_path, status)
    return 0 if ok_count > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
