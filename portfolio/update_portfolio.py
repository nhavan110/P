"""Điều phối pipeline Danh mục: lấy giá -> đọc DNSE -> tính chỉ số -> xuất file.

  dnse_loader.py   đọc & chuẩn hoá data/dnse/*
  metrics.py       mọi phép tính
  excel_export.py  data/MyPortfolio.xlsx

Đây là script chạy tuần tự từ trên xuống; tests/test_portfolio_calc.py exec mã nguồn này và thay
nguyên văn 3 dòng (lấy giá cổ phiếu, lấy VNINDEX, guard giữa phiên)."""
# ── IMPORTS ──────────────────────────────────────────────────────────────────
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

import numpy as np
import pandas as pd
import requests

# Một số tên bên dưới chỉ được re-export để giữ giao diện cũ của file này.
from dnse_loader import (NON_SYMBOL_COLS, check_against_positions, collect_dw, holdings_by_session,
                         load_fee_by_session, load_holdings_history, load_symbol_cashflows,
                         load_trades, next_trading_day, read_dnse_avg_cost, split_fees)
from excel_export import export_excel, header_map, merge_runs
from metrics import (MAX_DAILY_MOVE, MIN_OBS_RISK, MIN_XIRR_DAYS, RISK_FREE_RATE, TRADING_DAYS,
                     add_cashflow_columns, add_period_returns, add_portfolio_value, add_returns,
                     add_risk_metrics, add_sharpe_drawdown, add_xirr, allocate_custody_fees,
                     apply_opening_position, build_cashflows, build_transaction_events,
                     compute_positions, compute_symbol_returns, safe_num, xirr)

try:
    from vnstock import Vnstock
    # ── WORKAROUND: bug trong vnstock.core.utils.env.get_hosting_service() ──────
    # Hàm này không có nhánh else, nên khi chạy trên môi trường không phải
    # Colab/Codespace/Replit/Kaggle/HF Spaces (vd: GitHub Actions runner), biến
    # `hosting_service` không được gán -> UnboundLocalError. Lỗi này bị tenacity
    # retry rồi che thành `tenacity.RetryError` khi gọi stock.quote.history().
    # Patch lại hàm để trả về giá trị mặc định an toàn thay vì crash.
    import vnstock.core.utils.env as _vnstock_env

    _original_get_hosting_service = _vnstock_env.get_hosting_service

    def _safe_get_hosting_service():
        try:
            result = _original_get_hosting_service()
        except UnboundLocalError:
            result = None
        return result or "Local or Unknown"

    _vnstock_env.get_hosting_service = _safe_get_hosting_service
except Exception:  # noqa: BLE001 - vnstock chỉ dùng làm fallback cho VNINDEX
    Vnstock = None

# ── CẤU HÌNH ─────────────────────────────────────────────────────────────────
BASE_DIR     = Path(__file__).resolve().parent.parent
PRICE_HISTORY_FILE     = BASE_DIR / "data" / "price_history.csv"      # giá thô (input/cache), KHÔNG chứa W/D hay kết quả
DNSE_DIR                = BASE_DIR / "data" / "dnse"                  # DNSE (chạy local) đẩy lên đây, xem DNSE/publish_to_github.py
HOLDINGS_FILE           = DNSE_DIR / "holdings_history.csv"           # SOURCE OF TRUTH: số lượng từng mã + D/W theo ngày
DNSE_EVENTS_FILE        = DNSE_DIR / "event_manual.csv"               # chỉ để nhận diện phí lưu ký (object = FEE); không dùng tính toán nào khác
DNSE_POSITIONS_FILE     = DNSE_DIR / "positions.csv"                  # vị thế hiện tại của DNSE, chỉ để đối chiếu dòng mới nhất
PORTFOLIO_HISTORY_FILE  = BASE_DIR / "data" / "portfolio_history.csv"  # output: toàn bộ dữ liệu đã tính, ghi lại mỗi lần chạy
OUTPUT_FILE  = BASE_DIR / "data" / "MyPortfolio.xlsx"                  # output: bản Excel định dạng đẹp để xem/Drive
JSON_FILE    = BASE_DIR / "data" / "data.json"   # trong thư mục data/, khớp với fetch('data/data.json') trong index.html và được workflow "git add data/" commit
SHEET_NAME   = "Sheet1"
VNI_START    = "2022-06-01"

# Map mã CP → ngành, dùng cho Allocation/Position Contribution (mục 4).
# Mã chưa có trong map sẽ hiện "Khác" (xem SECTOR_DEFAULT).
SECTOR_DEFAULT = "Khác"
SECTOR_MAP = {
    "HPG": "Thép", "TCB": "Ngân hàng", "MBB": "Ngân hàng",
    "FPT": "Công nghệ", "PNJ": "Bán lẻ", "FRT": "Bán lẻ", "MWG": "Bán lẻ",
    "DL1": "Hạ tầng & Năng lượng", "FOX": "Viễn thông", "VGI": "Viễn thông",
    "HAG": "Nông nghiệp",
}


# ── 0. ĐỌC holdings_history.csv (DNSE) — danh sách mã + số lượng + D/W ──────
holdings_hist, stock_codes = load_holdings_history(HOLDINGS_FILE)
if not stock_codes or holdings_hist[stock_codes].abs().sum().sum() == 0:
    print("ℹ️  holdings_history.csv chưa có mã nào đang/đã giữ — không có gì để tính. Bỏ qua lần chạy này.")
    sys.exit(0)
HISTORY_START = holdings_hist["date"].min()   # lịch sử + so sánh VNINDEX bắt đầu từ ngày này
print(f"📂 holdings_history.csv: {len(holdings_hist)} dòng, mã: {stock_codes}, bắt đầu {HISTORY_START:%d/%m/%Y}")


# ── 1. ĐỌC LỊCH SỬ GIÁ (price_history.csv — chỉ giá thô) ────────────────────
def load_price_history(path: Path) -> pd.DataFrame:
    cols = ["date", *stock_codes, "VNINDEX"]
    if not path.exists():
        return pd.DataFrame(columns=cols).astype({"date": "datetime64[ns]"})
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"], format="%d/%m/%Y")
    # Giá 0 trong file cũ thực chất là "thiếu dữ liệu" (do .fillna(0) trước đây) -> NaN,
    # để được bù lại từ API và không bị coi là giá thật (E1 = 0 -> DR = -100%).
    _num = [c for c in df.columns if c != "date"]
    df[_num] = df[_num].apply(pd.to_numeric, errors="coerce").replace([0, np.inf, -np.inf], np.nan)
    # Ngày trùng (vd gộp git): mỗi cột lấy giá trị có dữ liệu sau cùng — index trùng sẽ làm combine_first lỗi.
    return df.groupby("date", as_index=False, sort=True).last()[list(df.columns)]


price_hist = load_price_history(PRICE_HISTORY_FILE)


# ── 2. LẤY GIÁ CỔ PHIẾU TỪ API (VNDirect finfo) ───────────────────────────
VND_FINFO_URL = "https://api-finfo.vndirect.com.vn/v4"
VND_HEADERS = {"User-Agent": "P-portfolio-updater/1.0"}


HTTP_RETRY_DELAYS = (1, 3)   # giây; chỉ thử lại lỗi tạm thời (mạng, timeout, 429, 5xx)


def _http_get(url: str, timeout: int):
    for delay in (*HTTP_RETRY_DELAYS, None):
        try:
            resp = requests.get(url, headers=VND_HEADERS, timeout=timeout)
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if delay is None or (code is not None and code != 429 and code < 500):
                raise
            time.sleep(delay)


def _fetch_vnd_paginated(endpoint: str, query: str, size: int = 2500) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while True:
        url = f"{VND_FINFO_URL}/{endpoint}?q={query}&sort=date:asc&size={size}&page={page}"
        resp = _http_get(url, timeout=20)
        payload = resp.json()
        data = payload.get("data") or []
        rows.extend(data)
        total_pages = int(payload.get("totalPages") or 1)
        total_elements = int(payload.get("totalElements") or len(rows))
        if page >= total_pages or len(rows) >= total_elements or not data:
            break
        page += 1
    return rows


def fetch_stock_prices_vndirect(codes: list, start_date: str = VNI_START) -> pd.DataFrame:
    """Lấy giá đóng cửa THÔ (close * 1000 VND) từ VNDirect finfo.

    Phải là giá thô, không dùng adClose: price_history.csv là giá thô bất biến, và logic thưởng
    cổ phiếu (ghi tăng số lượng đúng ngày giá bị hạ) cần thấy đúng bước giảm giá ngày không hưởng quyền.
    """
    query = f"code:{','.join(codes)}~date:gte:{start_date}"
    rows = _fetch_vnd_paginated("stock_prices", query, size=2500)
    if not rows:
        return pd.DataFrame(columns=["date", *codes])
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df["price"] = pd.to_numeric(df["close"], errors="coerce") * 1000.0
    wide = (
        df.pivot_table(index="date", columns="code", values="price", aggfunc="last")
        .reindex(columns=codes)
        .reset_index()
    )
    wide.columns.name = None
    return wide


def fetch_stock_prices(codes: list) -> pd.DataFrame:
    """Giá thô từ VNDirect finfo — nguồn duy nhất. Lỗi/rỗng -> dừng, giữ nguyên dữ liệu cũ."""
    df = fetch_stock_prices_vndirect(codes, start_date=VNI_START)
    if df.empty:
        raise RuntimeError("VNDirect stock_prices trả rỗng — dừng, giữ nguyên dữ liệu cũ")
    print(f"📡 VNDirect stock_prices: {len(df)} phiên")
    missing = [c for c in codes if df[c].dropna().empty]
    if missing:
        print(f"⚠️  VNDirect không có giá cho: {missing} — dùng giá đã lưu (nếu có).")
    return df


df_prices = fetch_stock_prices(stock_codes)
df_prices[stock_codes] = df_prices[stock_codes].replace(0, np.nan)


# ── 3. LẤY VNINDEX (VNDirect vnmarket_prices chính, vnstock dự phòng) ────────
def fetch_vnindex(start_date: str = VNI_START) -> pd.DataFrame:
    try:
        rows = _fetch_vnd_paginated("vnmarket_prices", f"code:VNINDEX~date:gte:{start_date}", size=2000)
        if rows:
            df = pd.DataFrame(rows)
            df["date"] = pd.to_datetime(df["date"])
            df["VNINDEX"] = pd.to_numeric(df["close"], errors="coerce")
            df = df[["date", "VNINDEX"]].dropna(subset=["VNINDEX"]).drop_duplicates(subset="date")
            print(f"📡 VNDirect vnmarket_prices (VNINDEX): {len(df)} phiên")
            return df
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️  VNDirect vnmarket_prices lỗi ({exc}), thử fallback vnstock...")

    if Vnstock is None:
        raise RuntimeError("Cả VNDirect vnmarket_prices lẫn vnstock đều không khả dụng cho VNINDEX")
    today_str = datetime.now(VN_TZ).strftime("%Y-%m-%d")
    stock = Vnstock().stock(symbol="VNINDEX", source="VCI")
    return (
        stock.quote.history(start=start_date, end=today_str)
        .rename(columns={"time": "date", "close": "VNINDEX"})
        .assign(date=lambda x: pd.to_datetime(x["date"]))
        .iloc[::-1]
        [["date", "VNINDEX"]]
    )


df_vni = fetch_vnindex(VNI_START)
df_vni["VNINDEX"] = df_vni["VNINDEX"].replace(0, np.nan)

df_prices["date"] = pd.to_datetime(df_prices["date"])
df_all = df_prices.merge(df_vni, on="date", how="left")


# ── 4. NỐI VỚI DỮ LIỆU CŨ, LƯU LẠI price_history.csv (chỉ giá thô) ──────────
last_update = price_hist["date"].max() if not price_hist.empty else (pd.Timestamp(VNI_START) - pd.Timedelta(days=1))

# Mã mới (chưa có cột trong price_history.csv): lấy giá lịch sử từ API để bù các ngày cũ.
_px_api = df_prices.drop_duplicates(subset="date").set_index("date")
_new_codes = [c for c in stock_codes if c not in price_hist.columns]
for _c in stock_codes:
    if _c not in price_hist.columns:
        price_hist[_c] = np.nan
    # Bù mọi ô thiếu (không chỉ mã mới): API còn giá thì điền, không còn thì để trống (NaN).
    if _c in _px_api.columns:
        price_hist[_c] = price_hist[_c].fillna(price_hist["date"].map(_px_api[_c]))
if _new_codes:
    print(f"➕ Mã mới, đã bù giá lịch sử từ API: {_new_codes}")

# VNINDEX thiếu ở các phiên đã lưu (vd: hôm đó vnstock chưa có) -> sửa lại khi API đã có,
# vì df_new chỉ lấy các ngày > last_update nên nếu không sửa thì ô thiếu sẽ tồn tại mãi.
if "VNINDEX" not in price_hist.columns:
    price_hist["VNINDEX"] = np.nan
price_hist["VNINDEX"] = price_hist["VNINDEX"].fillna(
    price_hist["date"].map(df_vni.drop_duplicates(subset="date").set_index("date")["VNINDEX"]))

_refresh_from = last_update - pd.Timedelta(days=7)
df_new     = df_all[df_all["date"] >= _refresh_from]
# Chạy giữa phiên (ngày thường, trước 15:15 giờ VN): nến hôm nay chưa chốt. Nếu lỡ ghi giá tạm sẽ làm sai phiên mới nhất
# → bỏ nến hôm nay, chờ lần chạy sau giờ đóng cửa. Các phiên cũ trong 7 ngày gần nhất được làm mới nếu API có giá hợp lệ.
_now_vn = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
if _now_vn.weekday() < 5 and (_now_vn.hour, _now_vn.minute) < (15, 15):
    _before = len(df_new)
    df_new = df_new[df_new["date"] < pd.Timestamp(_now_vn.date())]
    if len(df_new) < _before:
        print(f"⚠️ Đang giữa phiên (trước 15:15 giờ VN): bỏ nến ngày {_now_vn.date()} chưa chốt.")
if not df_new.empty and not price_hist.empty:
    _upd = df_new.drop_duplicates(subset="date", keep="last").set_index("date")
    _ph = price_hist.set_index("date")
    _ph = _upd.combine_first(_ph).rename_axis("date").reset_index()
    price_hist = _ph[list(price_hist.columns)].sort_values("date").reset_index(drop=True)
elif not df_new.empty:
    price_hist = (
        df_new.drop_duplicates(subset="date", keep="last")
        .sort_values("date")
        .reset_index(drop=True)
    )

price_hist_out = price_hist.copy()
price_hist_out["date"] = price_hist_out["date"].dt.strftime("%d/%m/%Y")
PRICE_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
_tmp_px = PRICE_HISTORY_FILE.with_suffix(PRICE_HISTORY_FILE.suffix + ".tmp")
price_hist_out.to_csv(_tmp_px, index=False)
os.replace(_tmp_px, PRICE_HISTORY_FILE)
print(f"✅ Đã lưu: {PRICE_HISTORY_FILE} ({len(price_hist_out)} dòng)")

# df_pr = bảng làm việc trong bộ nhớ (mới nhất trước, khớp quy ước cũ) — không
# ghi đè price_history.csv, các cột tính toán bên dưới chỉ tồn tại trong biến
# này rồi xuất ra portfolio_history.csv / MyPortfolio.xlsx / data.json.
_price_cols = [*stock_codes, "VNINDEX"]
_pw = price_hist.copy()
_pw[_price_cols] = _pw[_price_cols].ffill()      # phiên thiếu giá -> dùng giá gần nhất trước đó
df_pr = _pw.sort_values("date", ascending=False).reset_index(drop=True)
_raw_missing = price_hist.set_index("date")[_price_cols].isna()   # ô thiếu giá thật (để cảnh báo)


# ── 5. LỊCH SỬ BẮT ĐẦU TỪ NGÀY ĐẦU TIÊN CỦA holdings_history.csv ────────────
# price_history.csv vẫn giữ nguyên toàn bộ giá cũ, nhưng danh mục/VNINDEX/lợi nhuận/
# Sharpe/XIRR chỉ tính từ HISTORY_START trở đi.
df_pr = df_pr[df_pr["date"] >= HISTORY_START].reset_index(drop=True)
if df_pr.empty:
    print(f"ℹ️  Chưa có phiên giao dịch nào từ {HISTORY_START:%d/%m/%Y} — bỏ qua lần chạy này.")
    sys.exit(0)

df_pr["date_str"] = df_pr["date"].dt.strftime("%d/%m/%Y")
trading_days = np.sort(df_pr["date"].values)   # datetime64, tăng dần


# ── 5b. SỐ LƯỢNG TỪNG MÃ THEO NGÀY ──────────────────────────────────────────
holdings = holdings_by_session(df_pr, holdings_hist, stock_codes)

# Cảnh báo / chặn khi đang giữ mã mà thiếu giá (không để E1 sai lặng lẽ).
_miss = _raw_missing.reindex(df_pr["date"])[stock_codes]
_miss.index = df_pr.index
_held_missing = _miss & (holdings[stock_codes] > 0)
if _held_missing.values.any():
    for _c in stock_codes:
        _ds = df_pr.loc[_held_missing[_c], "date"]
        if len(_ds):
            print(f"⚠️  {_c}: thiếu giá {len(_ds)} phiên khi đang giữ "
                  f"({_ds.min():%d/%m/%Y}..{_ds.max():%d/%m/%Y}) — dùng giá phiên gần nhất trước đó.")
_still_na = df_pr[stock_codes].isna() & (holdings[stock_codes] > 0)
if _still_na.values.any():
    print("❌ Có mã đang giữ nhưng hoàn toàn không có giá (kể cả phiên trước) — dừng để tránh số liệu sai:")
    for _c in stock_codes:
        if _still_na[_c].any():
            print(f"   {_c}: {df_pr.loc[_still_na[_c], 'date'].dt.strftime('%d/%m/%Y').tolist()}")
    sys.exit(1)
df_pr[stock_codes] = df_pr[stock_codes].fillna(0.0)   # chỉ còn NaN ở ngày chưa giữ/niêm yết -> không ảnh hưởng E1

# ── 5c. D / W TỪ holdings_history.csv ───────────────────────────────────────
dw = collect_dw(holdings_hist, trading_days)

# ── 5d. PHÍ LƯU KÝ / DỊCH VỤ TÀI KHOẢN (object = FEE trong event_manual.csv) ──
# Phí vẫn nằm trong D (nạp thêm tiền để trả phí) nên XIRR / ProfitYear / profit_total
# đã tính đúng. Nhưng phí là CHI PHÍ chứ không phải vốn mua cổ phiếu, nên khi tính
# DR phải tách nó khỏi D: không đưa vào mẫu số vốn, mà trừ thẳng vào lãi/lỗ.
fee_by_session = load_fee_by_session(DNSE_EVENTS_FILE, trading_days)
fees_total = float(sum(fee_by_session.values()))
if fee_by_session:
    print(f"ℹ️  Phí lưu ký/dịch vụ (đã nằm trong D): {fees_total:,.0f} đ qua {len(fee_by_session)} phiên.")
dw_trade = split_fees(dw, fee_by_session)     # D/W đã bỏ phí


# ── 6. E1, VỐN CÓ SẴN, CỘT D/W ──────────────────────────────────────────────
add_portfolio_value(df_pr, holdings, stock_codes)
opening_qty = apply_opening_position(df_pr, holdings, stock_codes, dw, dw_trade, DNSE_EVENTS_FILE, trading_days)
cashflows = build_cashflows(dw)
df_pr = add_cashflow_columns(df_pr, cashflows)

check_against_positions(DNSE_POSITIONS_FILE, holdings_hist, stock_codes)
transaction_events = build_transaction_events(holdings_hist, stock_codes, dw_trade, trading_days)


# ── 7. CHỈ SỐ HIỆU SUẤT (thứ tự gọi = thứ tự cột trong portfolio_history.csv) ─
BASE_DATE = add_returns(df_pr, holdings, stock_codes, _pw, fee_by_session)
add_sharpe_drawdown(df_pr)
risk_total = add_risk_metrics(df_pr)
xirr_total, profit_total = add_xirr(df_pr, cashflows)

symbol_returns = compute_symbol_returns(
    df_pr, holdings, stock_codes,
    symbol_cashflows=load_symbol_cashflows(DNSE_EVENTS_FILE, stock_codes, trading_days),
    holdings_hist=holdings_hist, dw_trade=dw_trade, opening_qty=opening_qty)
positions_data = compute_positions(
    df_pr, holdings, stock_codes, symbol_returns,
    dnse_avg=read_dnse_avg_cost(DNSE_POSITIONS_FILE), sector_map=SECTOR_MAP, sector_default=SECTOR_DEFAULT)
trades_data = load_trades(DNSE_EVENTS_FILE)


# ── 8. XUẤT portfolio_history.csv (toàn bộ dữ liệu đã tính) ─────────────────
# File này là OUTPUT (derived), ghi đè hoàn toàn mỗi lần chạy — không phải nơi
# lưu trữ dữ liệu gốc nữa. Nguồn dữ liệu gốc thật sự là data/dnse/holdings_history.csv
# (từ DNSE) và price_history.csv (giá thô) — 2 file đó không được xoá.
df_pr["date"] = pd.to_datetime(df_pr["date"]).dt.strftime("%d/%m/%Y")
df_pr = df_pr.drop(columns=["date_str"], errors="ignore")

cols_to_drop = ["DR+1", "DR+1(VNI)", "CR+1", "CR+1(VNI)", "CR(VNI)",
                "MonthYear", "Cumulative_DR_M", "Year", "Year_tmp",
                "Cumulative_DR_Y", "Cumulative_DR_Y(VNI)", "_active"]
df_save = df_pr.drop(columns=[c for c in cols_to_drop if c in df_pr.columns])
PORTFOLIO_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
_tmp_ph = PORTFOLIO_HISTORY_FILE.with_suffix(PORTFOLIO_HISTORY_FILE.suffix + ".tmp")
df_save.to_csv(_tmp_ph, index=False)
os.replace(_tmp_ph, PORTFOLIO_HISTORY_FILE)
print(f"✅ Đã lưu: {PORTFOLIO_HISTORY_FILE}")


# ── 9. THỐNG KÊ THÁNG / NĂM + XUẤT MyPortfolio.xlsx ─────────────────────────
add_period_returns(df_pr)
export_excel(df_pr, stock_codes, OUTPUT_FILE)


# ── 12. XUẤT JSON CHO WEB DASHBOARD ──────────────────────────────────────────
def export_json(df: pd.DataFrame, path: Path, events: list = None, positions: dict = None, trades: list = None) -> None:
    records = df.copy()
    records["date"] = pd.to_datetime(records["date"], format="%d/%m/%Y")
    records = records.sort_values("date")
    records["date"] = records["date"].dt.strftime("%Y-%m-%d")

    keep_cols = [c for c in [
        "date", *stock_codes, "VNINDEX",
        "E1", "W", "E0", "D", "DR", "DR(VNI)", "CR", "CR(VNI)",
        "MR", "YR", "YR(VNI)", "Sharpe", "MaxDrawdown",
        "Sharpe_Total", "MaxDrawdown_Total",
        "Beta", "Alpha", "Volatility", "Correlation", "XIRR_Year", "ProfitYear",
    ] if c in records.columns]

    history = []
    for _, row in records[keep_cols].iterrows():
        rec = {"date": row["date"]}
        for c in keep_cols:
            if c == "date":
                continue
            rec[c] = safe_num(row[c])
        history.append(rec)

    latest = records.iloc[-1]
    summary = {
        "last_updated": datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "portfolio_value": safe_num(latest.get("E1")),
        "cumulative_return": safe_num(latest.get("CR")),
        "cumulative_return_vni": safe_num(latest.get("CR(VNI)")),
        "sharpe_ratio": safe_num(latest.get("Sharpe")),
        "max_drawdown": safe_num(latest.get("MaxDrawdown")),
        "sharpe_total": safe_num(latest.get("Sharpe_Total")),
        "max_drawdown_total": safe_num(latest.get("MaxDrawdown_Total")),
        "beta_total": safe_num(risk_total.get("beta")),
        "alpha_total": safe_num(risk_total.get("alpha")),
        "volatility_total": safe_num(risk_total.get("volatility")),
        "correlation_total": safe_num(risk_total.get("correlation")),
        "xirr_total": safe_num(xirr_total),
        "profit_total": safe_num(profit_total),
        "fees_total": safe_num(fees_total),
        "base_date": BASE_DATE.strftime("%Y-%m-%d") if BASE_DATE is not None else None,   # mốc 0% của biểu đồ % tích lũy
    }

    # Số lượng nắm giữ theo ngày (cùng thứ tự với history) — dùng cho biểu đồ phân bổ theo thời gian
    holdings_rows = []
    for idx, row in records.iterrows():
        rec = {"date": row["date"]}
        for c in stock_codes:
            rec[c] = safe_num(holdings.loc[idx, c]) if idx in holdings.index else 0.0
        holdings_rows.append(rec)

    payload = {"summary": summary, "stock_codes": stock_codes, "history": history, "holdings": holdings_rows}
    if events is not None:
        payload["events"] = events
    if positions is not None:
        payload["positions"] = positions
    if trades is not None:
        payload["trades"] = trades

    path.parent.mkdir(parents=True, exist_ok=True)
    _tmp_js = path.with_suffix(path.suffix + ".tmp")
    with open(_tmp_js, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
    os.replace(_tmp_js, path)
    print(f"✅ Đã xuất: {path}")


export_json(df_pr, JSON_FILE, events=transaction_events, positions=positions_data, trades=trades_data)
