# ── IMPORTS ──────────────────────────────────────────────────────────────────
import json
import sys
from copy import copy
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

import numpy as np
import pandas as pd
import requests
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, NamedStyle, PatternFill, Side
from openpyxl.utils import get_column_letter
from scipy.optimize import brentq, newton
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
API_TEMPLATE = "https://api.simplize.vn/api/historical/quote/prices/{}?page=0&size=600"
NON_SYMBOL_COLS = {"date", "D", "W"}   # các cột còn lại của holdings_history.csv đều là mã CK

RISK_FREE_RATE = 0.04
TRADING_DAYS   = 252

# Ngưỡng tối thiểu để các chỉ số thống kê có ý nghĩa. Dưới ngưỡng -> None (dashboard hiện "—").
MIN_OBS_RISK   = 20    # số phiên CÓ VỐN tối thiểu cho Sharpe / Beta / Alpha / Volatility / Correlation
MIN_XIRR_DAYS  = 30    # số ngày tối thiểu giữa dòng tiền đầu và cuối để XIRR (quy năm) đáng tin

# Map mã CP → ngành, dùng cho Allocation/Position Contribution (mục 4).
# Mã chưa có trong map sẽ hiện "Khác" (xem SECTOR_DEFAULT).
SECTOR_DEFAULT = "Khác"
SECTOR_MAP = {
    "HPG": "Thép", "TCB": "Ngân hàng", "MBB": "Ngân hàng",
    "FPT": "Công nghệ", "PNJ": "Bán lẻ", "FRT": "Bán lẻ", "MWG": "Bán lẻ",
}


# ── HÀM TIỆN ÍCH DÙNG CHUNG ───────────────────────────────────────────────────
def safe_num(x):
    """Trả về float hợp lệ, hoặc None nếu là NaN/Infinity (JSON chuẩn không
    chấp nhận NaN/Infinity — trình duyệt sẽ báo lỗi parse nếu để lọt vào)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(v):
        return None
    return v


# ── HÀM XIRR (mục 5) — dùng để tính lãi suất nội bộ trên chuỗi cashflow không
# đều theo thời gian. Đặt sớm vì không phụ thuộc df_pr, chỉ nhận list (date, amount).
def xirr(cashflows: list) -> float:
    """cashflows: list các (ngày, số tiền có dấu). Âm = tiền ra khỏi túi NĐT
    (D, hoặc E0 giả định mua vào đầu kỳ). Dương = tiền về túi NĐT
    (W, hoặc E1 giả định bán ra cuối kỳ)."""
    if len(cashflows) < 2:
        return None
    d0 = min(d for d, _ in cashflows)
    if all(d == d0 for d, _ in cashflows):   # mọi dòng tiền cùng 1 ngày -> XIRR không xác định
        return None

    def npv(rate):
        return sum(cf / (1 + rate) ** ((d - d0).days / 365) for d, cf in cashflows)

    try:
        with np.errstate(all="ignore"):
            r = newton(npv, 0.1, maxiter=100)
        if not np.isfinite(r) or r <= -1:      # Newton văng ra vùng vô nghĩa -> dùng Brent
            raise RuntimeError("newton không hội tụ vào miền hợp lệ")
        return float(r)
    except (RuntimeError, OverflowError, ZeroDivisionError):
        try:
            with np.errstate(all="ignore"):
                return brentq(npv, -0.9999, 10)
        except ValueError:
            return None


# ── 0. ĐỌC holdings_history.csv (DNSE) — danh sách mã + số lượng + D/W ──────
def load_holdings_history(path: Path):
    """Đọc data/dnse/holdings_history.csv (ngày dd/mm/yyyy). Trả về (df tăng dần theo
    ngày, danh sách mã). Mã = mọi cột trừ date, D, W — danh sách động, không giới hạn."""
    if not path.exists():
        print(f"❌ Không tìm thấy {path}. DNSE (máy local) phải chạy publish_to_github.py trước.")
        sys.exit(1)
    df = pd.read_csv(path, encoding="utf-8-sig")
    df.columns = [str(c).strip() for c in df.columns]
    df["date"] = pd.to_datetime(df["date"].astype(str).str.strip(), format="%d/%m/%Y")
    codes = [c for c in df.columns if c not in NON_SYMBOL_COLS]
    for c in codes + ["D", "W"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0) if c in df.columns else 0.0
    df = (df.drop_duplicates(subset="date", keep="last")
            .sort_values("date").reset_index(drop=True))
    return df, codes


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
    df[_num] = df[_num].apply(pd.to_numeric, errors="coerce").replace(0, np.nan)
    return df.sort_values("date").reset_index(drop=True)


price_hist = load_price_history(PRICE_HISTORY_FILE)


# ── 2. LẤY GIÁ CỔ PHIẾU TỪ API (VNDirect finfo chính, Simplize dự phòng) ───
VND_FINFO_URL = "https://api-finfo.vndirect.com.vn/v4"
VND_HEADERS = {"User-Agent": "P-portfolio-updater/1.0"}


def _fetch_vnd_paginated(endpoint: str, query: str, size: int = 2500) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while True:
        url = f"{VND_FINFO_URL}/{endpoint}?q={query}&sort=date:asc&size={size}&page={page}"
        resp = requests.get(url, headers=VND_HEADERS, timeout=20)
        resp.raise_for_status()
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


def fetch_stock_prices_simplize(codes: list) -> pd.DataFrame:
    """Nguồn dự phòng Simplize: lấy giá đóng cửa cho từng mã."""
    frames = []
    for code in codes:
        resp = requests.get(API_TEMPLATE.format(code), headers=VND_HEADERS, timeout=10)
        resp.raise_for_status()
        df = pd.DataFrame(resp.json()["data"])
        df["date"] = pd.to_datetime(df["date"], unit="s").dt.normalize()
        frames.append(df.set_index("date")["priceClose"].rename(code))
    return pd.concat(frames, axis=1).reset_index()   # outer join tự động


def fetch_stock_prices(codes: list) -> pd.DataFrame:
    """Lấy giá cổ phiếu: ưu tiên VNDirect finfo, tự động bù/dự phòng bằng Simplize."""
    df_vnd = None
    try:
        df_vnd = fetch_stock_prices_vndirect(codes, start_date=VNI_START)
        print(f"📡 VNDirect stock_prices: {len(df_vnd)} phiên")
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️  VNDirect stock_prices lỗi ({exc}), chuyển sang Simplize...")

    if df_vnd is None or df_vnd.empty:
        return fetch_stock_prices_simplize(codes)

    missing_codes = [c for c in codes if c not in df_vnd.columns or df_vnd[c].dropna().empty]
    if missing_codes:
        print(f"ℹ️  Bù mã thiếu từ Simplize: {missing_codes}")
        try:
            df_fb = fetch_stock_prices_simplize(missing_codes)
            df_vnd = df_vnd.set_index("date").combine_first(df_fb.set_index("date")).reset_index()
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️  Simplize fallback lỗi cho {missing_codes}: {exc}")
    return df_vnd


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
    today_str = date.today().strftime("%Y-%m-%d")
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

df_new     = df_all[df_all["date"] > last_update]
# Chạy giữa phiên (ngày thường, trước 15:15 giờ VN): nến hôm nay chưa chốt. Vì df_new chỉ lấy ngày > last_update nên
# nếu lỡ ghi giá tạm thì sẽ KẸT mãi trong price_history.csv → bỏ nến hôm nay, chờ lần chạy sau giờ đóng cửa.
_now_vn = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
if _now_vn.weekday() < 5 and (_now_vn.hour, _now_vn.minute) < (15, 15):
    _before = len(df_new)
    df_new = df_new[df_new["date"] < pd.Timestamp(_now_vn.date())]
    if len(df_new) < _before:
        print(f"⚠️ Đang giữa phiên (trước 15:15 giờ VN): bỏ nến ngày {_now_vn.date()} chưa chốt.")
price_hist = (
    pd.concat([price_hist, df_new], ignore_index=True)
    .drop_duplicates(subset="date", keep="last")
    .sort_values("date")
    .reset_index(drop=True)
)

price_hist_out = price_hist.copy()
price_hist_out["date"] = price_hist_out["date"].dt.strftime("%d/%m/%Y")
PRICE_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
price_hist_out.to_csv(PRICE_HISTORY_FILE, index=False)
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


def next_trading_day(d):
    """Phiên giao dịch đầu tiên >= ngày d (D/W rơi vào ngày nghỉ được dồn sang phiên kế tiếp)."""
    i = np.searchsorted(trading_days, np.datetime64(d), side="left")
    return pd.Timestamp(trading_days[i]) if i < len(trading_days) else None


# ── 5b. SỐ LƯỢNG TỪNG MÃ THEO NGÀY: lấy dòng gần nhất <= ngày đó (P tự điền các ngày giữa)
_tmp = df_pr[["date"]].copy()
_tmp["_i"] = df_pr.index
# merge_asof bắt buộc 2 khóa cùng độ phân giải: pandas mới có thể cho datetime64[us] ở bên này
# và datetime64[ns] ở bên kia -> ép cả hai về [ns].
_tmp["date"] = _tmp["date"].astype("datetime64[ns]")
_hh = holdings_hist[["date", *stock_codes]].copy()
_hh["date"] = _hh["date"].astype("datetime64[ns]")
holdings = (
    pd.merge_asof(_tmp.sort_values("date"), _hh,
                  on="date", direction="backward")
    .set_index("_i").reindex(df_pr.index)[stock_codes].fillna(0.0)
)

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
# Mỗi dòng có D hoặc W được gán vào phiên giao dịch đầu tiên >= ngày dòng đó.
_dw = {}   # phiên -> [D, W]
_unmapped = []
for _, r in holdings_hist.iterrows():
    if not (r["D"] or r["W"]):
        continue
    day = next_trading_day(r["date"])
    if day is None:
        _unmapped.append(r["date"].strftime("%d/%m/%Y"))
        continue
    slot = _dw.setdefault(day, [0.0, 0.0])
    slot[0] += float(r["D"])
    slot[1] += float(r["W"])
if _unmapped:
    print(f"⚠️  D/W ở các ngày chưa có phiên giao dịch (chưa có giá): {_unmapped} — chưa được tính.")


# ── 5d. PHÍ LƯU KÝ / DỊCH VỤ TÀI KHOẢN (object = FEE trong event_manual.csv) ──
# Phí vẫn nằm trong D (nạp thêm tiền để trả phí) nên XIRR / ProfitYear / profit_total
# đã tính đúng. Nhưng phí là CHI PHÍ chứ không phải vốn mua cổ phiếu, nên khi tính
# DR phải tách nó khỏi D: không đưa vào mẫu số vốn, mà trừ thẳng vào lãi/lỗ.
def load_fee_by_session(path: Path) -> dict:
    """{phiên giao dịch: tổng phí lưu ký}. Cùng cách gán phiên với D/W (next_trading_day)."""
    if not path.exists():
        print("ℹ️  Không có data/dnse/event_manual.csv — không tách được phí lưu ký khỏi D.")
        return {}
    ev = pd.read_csv(path, encoding="utf-8-sig")
    ev.columns = [str(c).strip() for c in ev.columns]
    if not {"date", "object", "deposit"} <= set(ev.columns):
        print("⚠️  event_manual.csv thiếu cột date/object/deposit — không tách được phí lưu ký.")
        return {}
    ev = ev[ev["object"].astype(str).str.strip().str.upper() == "FEE"]
    out = {}
    for _, r in ev.iterrows():
        amt = pd.to_numeric(r["deposit"], errors="coerce")
        dt = pd.to_datetime(str(r["date"]).strip()[:10], errors="coerce")
        if pd.isna(amt) or pd.isna(dt) or not amt:
            continue
        day = next_trading_day(dt)
        if day is not None:
            out[day] = out.get(day, 0.0) + float(amt)
    return out


_fee_by_session = load_fee_by_session(DNSE_EVENTS_FILE)
fees_total = float(sum(_fee_by_session.values()))
if _fee_by_session:
    print(f"ℹ️  Phí lưu ký/dịch vụ (đã nằm trong D): {fees_total:,.0f} đ qua {len(_fee_by_session)} phiên.")

# Dòng tiền thuộc về giao dịch (đã bỏ phí): T = D - W - phí; T > 0 mua ròng, T < 0 bán/cổ tức ròng.
_dw_trade = {}
for _day, (_d, _w) in _dw.items():
    _t = round(_d - _w - _fee_by_session.get(_day, 0.0))
    _dw_trade[_day] = [max(_t, 0.0), max(-_t, 0.0)]

# ── 6. TÍNH E1 (VECTORIZED): E1 = Σ giá × số lượng ──────────────────────────
df_pr["E1"] = (df_pr[stock_codes] * holdings[stock_codes]).sum(axis=1)

# Ngày đầu có thể đã có sẵn cổ phiếu mua TRƯỚC DNSE_FROM_DATE. Số lượng có sẵn =
# SL cuối ngày đầu - biến động SL trong chính ngày đó (BUY/SELL/SPLIT… trong event_manual.csv).
# Giá trị thị trường của phần có sẵn được coi là vốn nạp ban đầu (D) của ngày đầu — kể cả khi
# ngày đó có thêm lệnh mua khác (trước đây điều kiện "không có lệnh mua" làm lọt trường hợp này).
_first_idx = df_pr["date"].idxmin()
_first_day = df_pr.loc[_first_idx, "date"]
_first_e1  = float(df_pr.loc[_first_idx, "E1"])


def _first_day_qty_delta(path: Path, codes: list, first_day):
    """{mã: biến động SL trong phiên đầu} từ event_manual.csv; None nếu không có/không đọc được."""
    if not path.exists():
        return None
    try:
        ev = pd.read_csv(path, encoding="utf-8-sig")
        ev.columns = [str(c).strip() for c in ev.columns]
        if not {"date", "object", "quantity"}.issubset(ev.columns):
            return None
        ev["date"] = pd.to_datetime(ev["date"].astype(str).str.strip(), errors="coerce")
        ev["quantity"] = pd.to_numeric(ev["quantity"], errors="coerce").fillna(0.0)
    except Exception:
        return None
    out = {c: 0.0 for c in codes}
    if not ev["object"].astype(str).str.strip().isin(codes).any():
        return None      # file không có sự kiện nào của các mã đang giữ -> không đủ cơ sở để suy ra SL có sẵn
    for _, r in ev.iterrows():
        sym = str(r["object"]).strip()
        if sym not in out or pd.isna(r["date"]) or r["quantity"] == 0:
            continue
        if next_trading_day(r["date"]) == first_day:
            out[sym] += float(r["quantity"])
    return out


_delta = _first_day_qty_delta(DNSE_EVENTS_FILE, stock_codes, _first_day)
if _delta is not None:
    _qty_first = holdings.loc[_first_idx, stock_codes].astype(float)
    _opening_qty = (_qty_first - pd.Series(_delta)).clip(lower=0.0)
    _opening_value = float((_opening_qty * df_pr.loc[_first_idx, stock_codes]).sum())
else:   # không có event_manual.csv -> quay về quy tắc cũ
    _opening_value = _first_e1 if (_first_e1 > 0 and _dw_trade.get(_first_day, [0.0, 0.0])[0] == 0) else 0.0
if _opening_value > 0:
    _dw.setdefault(_first_day, [0.0, 0.0])[0] += _opening_value
    _dw_trade.setdefault(_first_day, [0.0, 0.0])[0] += _opening_value
    print(f"ℹ️  Ngày đầu {_first_day:%d/%m/%Y} đã có sẵn cổ phiếu từ trước: coi giá trị {_opening_value:,.0f} là vốn nạp ban đầu (D).")

# Bảng D/W theo (ngày, loại) — dùng chung cho cột D/W, XIRR và events
_cf_rows = []
for day, (d_val, w_val) in sorted(_dw.items()):
    if d_val:
        _cf_rows.append((day.strftime("%d/%m/%Y"), "D", d_val))
    if w_val:
        _cf_rows.append((day.strftime("%d/%m/%Y"), "W", w_val))
cashflows = pd.DataFrame(_cf_rows, columns=["date", "type", "value"])

if not cashflows.empty:
    wd = (
        cashflows.groupby(["date", "type"])["value"].sum()
        .unstack(fill_value=0.0)
        .reindex(columns=["W", "D"], fill_value=0.0)
    )
else:
    wd = pd.DataFrame(columns=["W", "D"])

df_pr = df_pr.merge(wd, left_on="date_str", right_index=True, how="left")
df_pr[["W", "D"]] = df_pr[["W", "D"]].fillna(0.0)

# Chuỗi nội bộ (không xuất ra file): phí, và D/W đã tách phí — chỉ dùng cho DR
_fee_s = df_pr["date"].map(_fee_by_session).fillna(0.0)
_net_trade = (df_pr["D"] - df_pr["W"] - _fee_s).round()
_d_trade = _net_trade.clip(lower=0.0)
_w_trade = (-_net_trade).clip(lower=0.0)

# Đối chiếu dòng mới nhất của holdings_history.csv với positions.csv của DNSE
def check_against_positions(path: Path, hold_hist: pd.DataFrame, codes: list) -> None:
    if not path.exists():
        print("ℹ️  Không có data/dnse/positions.csv để đối chiếu.")
        return
    pos = pd.read_csv(path, encoding="utf-8-sig")
    if pos.empty or "vị thế" not in pos.columns:
        actual = {}
    else:
        actual = dict(zip(pos["vị thế"], pd.to_numeric(pos["Khối lượng cộng dồn"], errors="coerce").fillna(0.0)))
    latest = hold_hist.iloc[-1]
    bad = {c: (float(latest[c]), float(actual.get(c, 0.0)))
           for c in codes if abs(float(latest[c]) - float(actual.get(c, 0.0))) > 1e-9}
    bad.update({c: (0.0, float(q)) for c, q in actual.items() if c not in codes and q})
    if bad:
        print(f"⚠️  holdings_history (dòng mới nhất) lệch positions.csv: {bad}  (mã: holdings, positions)")
    else:
        print("✅ holdings_history (dòng mới nhất) khớp positions.csv.")


check_against_positions(DNSE_POSITIONS_FILE, holdings_hist, stock_codes)


# ── 6b. SỰ KIỆN GIAO DỊCH GỘP THEO NGÀY CHO MARKER + TOOLTIP TRÊN CHART ──────
# Dựng từ holdings_history.csv: so số lượng mỗi dòng với dòng trước đó (dòng đầu
# so với 0). Mỗi phiên giao dịch có đổi số lượng -> 1 event:
#   - stocks / corp_stocks : {symbol: delta_qty}, dấu +/- theo tăng/giảm
#   - cash_in / cash_out   : D / W của phiên đó
# Quy tắc: đổi số lượng mà KHÔNG có tiền (D = W = 0) là cổ phiếu thưởng/chia tách
# (category "corporate_action", đưa vào corp_stocks); còn lại là "trade".
# Ngày chỉ có D/W mà số lượng không đổi (cổ tức, phí lưu ký) không tạo event.
def build_transaction_events(hold: pd.DataFrame, codes: list, dw_by_day: dict) -> list:
    by_day = {}
    prev = {c: 0.0 for c in codes}
    for _, row in hold.iterrows():
        cur = {c: float(row[c]) for c in codes}
        deltas = {c: cur[c] - prev[c] for c in codes if cur[c] != prev[c]}
        prev = cur
        if not deltas:
            continue
        day = next_trading_day(row["date"])
        if day is None:
            continue
        slot = by_day.setdefault(day, {})
        for c, q in deltas.items():
            slot[c] = slot.get(c, 0.0) + q

    events = []
    for day, slot in by_day.items():
        stocks = {c: q for c, q in slot.items() if q != 0}
        if not stocks:
            continue
        d_val, w_val = dw_by_day.get(day, [0.0, 0.0])
        category = "trade" if (d_val or w_val) else "corporate_action"
        event = {
            "date":        day.strftime("%Y-%m-%d"),
            "category":    category,
            "stocks":      {},
            "corp_stocks": {},
            "cash_in":     safe_num(d_val) if d_val else 0.0,
            "cash_out":    safe_num(w_val) if w_val else 0.0,
        }
        target_key = "corp_stocks" if category == "corporate_action" else "stocks"
        event[target_key] = {sym: safe_num(qty) for sym, qty in stocks.items()}
        events.append(event)

    events.sort(key=lambda e: e["date"])
    return events


transaction_events = build_transaction_events(holdings_hist, stock_codes, _dw_trade)


# ── 7. TÍNH CÁC CHỈ SỐ HIỆU SUẤT ─────────────────────────────────────────────
df_pr["E0"] = df_pr["E1"].shift(-1)
df_pr.loc[df_pr.index[-1], "E0"] = 0

# Phí lưu ký nằm trong D nhưng là chi phí: tách khỏi vốn (mẫu số) và trừ vào lãi/lỗ (tử số).
#   lãi/lỗ = E1 + W_gd - E0 - D_gd - phí ;  vốn = E0 + D_gd   (D_gd/W_gd = D/W đã bỏ phí)
# Khi không có phí thì D_gd = D, W_gd = W -> công thức y hệt cũ.
_dr_base           = df_pr["E0"] + _d_trade
# Không có vốn đầu tư (E1 = 0, W_gd = 0, E0 = 0 hoặc toàn bộ SL = 0) thì phí không có mẫu số
# để chia -> DR = 0 (tránh -100% làm sập CR+1 và MaxDrawdown). Khoản phí này vẫn nằm trong
# ProfitYear / profit_total / XIRR (do D), chỉ không hiện trong lợi suất theo thời gian (CR/Sharpe).
_no_invested_cap   = (df_pr["E1"] == 0) & (_w_trade == 0) & (
    (df_pr["E0"] == 0) | (holdings[stock_codes].abs().sum(axis=1) == 0)
)
df_pr["_active"]   = (_dr_base > 0) & ~_no_invested_cap   # phiên có vốn đang đầu tư (dùng cho Sharpe/Beta/...)
df_pr["DR"]        = (((df_pr["E1"] + _w_trade) - _dr_base - _fee_s) / _dr_base.where((_dr_base != 0) & ~_no_invested_cap)).fillna(0.0)   # không có vốn -> DR = 0
df_pr["DR(VNI)"]   = (df_pr["VNINDEX"].div(df_pr["VNINDEX"].shift(-1)).sub(1)
                      .replace([np.inf, -np.inf], 0).fillna(0))
# Mốc 0% = đóng cửa phiên liền trước phiên đầu tiên (vd: 30/11 nếu mua ngày 01/12), để biến động của
# chính phiên đầu tiên được tính cho cả VNINDEX lẫn danh mục (DR của phiên đầu đã so với vốn bỏ vào).
BASE_DATE = None
_first_session = df_pr["date"].min()
_prev_px = _pw[(_pw["date"] < _first_session) & _pw["VNINDEX"].notna()]
if not _prev_px.empty:
    _bi = _prev_px["date"].idxmax()
    BASE_DATE = _prev_px.loc[_bi, "date"]
    _base_vni = float(_prev_px.loc[_bi, "VNINDEX"])
    _oldest = df_pr["date"].idxmin()
    if _base_vni > 0 and pd.notna(df_pr.loc[_oldest, "VNINDEX"]):
        df_pr.loc[_oldest, "DR(VNI)"] = df_pr.loc[_oldest, "VNINDEX"] / _base_vni - 1
    print(f"📍 Mốc 0%: {BASE_DATE:%d/%m/%Y} (VNINDEX {_base_vni:,.2f}) — phiên đầu {_first_session:%d/%m/%Y}")
else:
    print("ℹ️  Không có giá VNINDEX trước phiên đầu tiên — mốc 0% là chính phiên đầu tiên.")

df_pr["DR+1"]      = df_pr["DR"] + 1
df_pr["DR+1(VNI)"] = df_pr["DR(VNI)"] + 1

df_pr["CR+1"]      = df_pr["DR+1"][::-1].cumprod()[::-1]
df_pr["CR+1(VNI)"] = df_pr["DR+1(VNI)"][::-1].cumprod()[::-1]
df_pr["CR"]        = df_pr["CR+1"] - 1
df_pr["CR(VNI)"]   = df_pr["CR+1(VNI)"] - 1


# ── 7b. TÍNH SHARPE RATIO & MAX DRAWDOWN DẠNG SỐ (mới, cho JSON dashboard) ──
df_pr["Sharpe"]      = np.nan
df_pr["MaxDrawdown"] = np.nan

# Cần tính năm (Year) trước để group
df_pr["Year_tmp"] = pd.to_datetime(df_pr["date"], format="%d/%m/%Y").dt.year
df_pr["YR"] = df_pr.groupby("Year_tmp")["DR+1"].transform(lambda s: s.cumprod().iloc[-1] - 1)

def _annualized_sharpe(dr: pd.Series, cr1_end: float) -> float:
    """Sharpe dùng chung cho bản theo năm và bản Tổng. `dr` CHỈ gồm các phiên có vốn đang
    đầu tư (ngày danh mục trống DR=0 không được tính, nếu không sẽ kéo thấp độ biến động
    và làm lệch CAGR). Ít hơn MIN_OBS_RISK phiên -> NaN (chưa đủ mẫu)."""
    n = len(dr)
    if n < MIN_OBS_RISK:
        return np.nan
    std = dr.std(ddof=0)
    if not std or not (cr1_end > 0):
        return np.nan
    cagr = cr1_end ** (TRADING_DAYS / n) - 1
    return (cagr - RISK_FREE_RATE) / (std * np.sqrt(TRADING_DAYS))


def _max_drawdown(dr_oldest_first: pd.Series) -> float:
    """Max drawdown tính từ vốn ban đầu: chuỗi giá trị bắt đầu bằng mốc gốc 1.0, nên khoản
    lỗ ngay phiên đầu tiên cũng được tính (trước đây bị bỏ sót)."""
    dr = pd.to_numeric(dr_oldest_first, errors="coerce").fillna(0.0).to_numpy(float)
    curve = np.concatenate([[1.0], np.cumprod(1.0 + dr)])
    peaks = np.maximum.accumulate(curve)
    return float(((curve - peaks) / peaks).min())


for _, idx in df_pr.groupby("Year_tmp").groups.items():
    idx = sorted(idx)                         # df_pr giảm dần theo ngày: idx tăng = mới -> cũ
    sl = df_pr.loc[idx]
    act = sl[sl["_active"]]
    df_pr.loc[idx, "Sharpe"] = _annualized_sharpe(act["DR"], (act["DR"] + 1).prod())
    df_pr.loc[idx, "MaxDrawdown"] = _max_drawdown(sl["DR"].iloc[::-1]) if len(act) else np.nan


# ── 7c. SHARPE & MAX DRAWDOWN — BẢN TỔNG LỊCH SỬ (mục 3) ─────────────────────
# Không group theo năm — chạy trên toàn bộ chuỗi DR/CR+1. Sharpe tổng dùng CAGR
# (không dùng CR thô) vì CR trải nhiều năm sẽ méo tỷ lệ so với rf (lãi suất/năm).
_act_all = df_pr[df_pr["_active"]]
sharpe_total = _annualized_sharpe(_act_all["DR"], (_act_all["DR"] + 1).prod())
max_dd_total = _max_drawdown(df_pr["DR"].iloc[::-1]) if len(_act_all) else np.nan

df_pr["Sharpe_Total"]      = sharpe_total
df_pr["MaxDrawdown_Total"] = max_dd_total


# ── 7d. RISK/MARKET METRICS: BETA, ALPHA, VOLATILITY, CORRELATION (mục 2) ───
rf_daily = RISK_FREE_RATE / TRADING_DAYS


def _risk_metrics(dr: pd.Series, dr_vni: pd.Series) -> dict:
    """Beta/Alpha/Volatility/Correlation trên 1 lát cắt DR/DR(VNI). Alpha và
    Volatility luôn annualize bằng TRADING_DAYS (252) — kể cả khi lát cắt là
    bản Tổng nhiều năm hay 1 năm có số ngày lẻ (chốt thiết kế: không đổi 252)."""
    dr     = pd.to_numeric(dr, errors="coerce")
    dr_vni = pd.to_numeric(dr_vni, errors="coerce")
    if len(dr) < MIN_OBS_RISK:     # chưa đủ phiên có vốn -> không đưa ra số vô nghĩa
        return {"beta": np.nan, "alpha": np.nan, "volatility": np.nan, "correlation": np.nan}
    dr_mean, vni_mean = dr.mean(), dr_vni.mean()

    cov     = ((dr - dr_mean) * (dr_vni - vni_mean)).mean()  # Cov quần thể (ddof=0)
    var_vni = ((dr_vni - vni_mean) ** 2).mean()               # Var quần thể, đồng bộ STDEVP
    beta    = cov / var_vni if var_vni else np.nan

    alpha_daily = dr_mean - (rf_daily + beta * (vni_mean - rf_daily)) if pd.notna(beta) else np.nan
    alpha       = alpha_daily * TRADING_DAYS if pd.notna(alpha_daily) else np.nan

    volatility  = dr.std(ddof=0) * np.sqrt(TRADING_DAYS)
    correlation = dr.corr(dr_vni)

    return {"beta": beta, "alpha": alpha, "volatility": volatility, "correlation": correlation}


df_pr["Beta"]        = np.nan
df_pr["Alpha"]       = np.nan
df_pr["Volatility"]  = np.nan
df_pr["Correlation"] = np.nan

for _, idx in df_pr.groupby("Year_tmp").groups.items():
    idx = sorted(idx)
    _sl = df_pr.loc[idx]
    _sl = _sl[_sl["_active"]]          # chỉ các phiên có vốn đang đầu tư
    m = _risk_metrics(_sl["DR"], _sl["DR(VNI)"])
    df_pr.loc[idx, "Beta"]        = m["beta"]
    df_pr.loc[idx, "Alpha"]       = m["alpha"]
    df_pr.loc[idx, "Volatility"]  = m["volatility"]
    df_pr.loc[idx, "Correlation"] = m["correlation"]

risk_total = _risk_metrics(_act_all["DR"], _act_all["DR(VNI)"])
df_pr["Beta_Total"]        = risk_total["beta"]
df_pr["Alpha_Total"]       = risk_total["alpha"]
df_pr["Volatility_Total"]  = risk_total["volatility"]
df_pr["Correlation_Total"] = risk_total["correlation"]


# ── 7e. XIRR (mục 5) — lãi suất nội bộ trên chuỗi cashflow thật (D/W) ────────
# Quy ước dấu: D = âm (tiền ra mua CP), W = dương (tiền về từ bán CP) — khớp mục 1,
# vì danh mục không giữ tiền mặt nên D/W trong holdings_history.csv chính là dòng tiền thật.
def _parsed_cashflows(cashflows_df: pd.DataFrame) -> list:
    parsed = []
    for _, row in cashflows_df.iterrows():
        try:
            d = datetime.strptime(str(row["date"]).strip(), "%d/%m/%Y").date()
        except ValueError:
            continue
        try:
            amt = float(row["value"])
        except (TypeError, ValueError):
            continue
        amt = -amt if str(row["type"]).strip().upper() == "D" else amt
        parsed.append((d, amt))
    return parsed


_cf_parsed = _parsed_cashflows(cashflows)

# XIRR tổng: toàn bộ D/W (holdings_history.csv) + 1 dòng cuối = E1 hiện tại (dương), ngày mới nhất
_latest_idx  = df_pr.index[0]
_latest_date = df_pr.loc[_latest_idx, "date"].date()
_latest_e1   = float(df_pr.loc[_latest_idx, "E1"])
_cfs_total   = _cf_parsed + [(_latest_date, _latest_e1)]

def _xirr_if_long_enough(cfs: list):
    """XIRR là lãi suất QUY NĂM: danh mục chỉ tồn tại vài ngày thì kết quả (vd -18%/năm cho
    3 ngày) không có ý nghĩa -> None khi khoảng cách dòng tiền đầu-cuối < MIN_XIRR_DAYS."""
    if len(cfs) < 2:
        return None
    span = (max(d for d, _ in cfs) - min(d for d, _ in cfs)).days
    if span < MIN_XIRR_DAYS:
        return None
    try:
        return xirr(cfs)
    except Exception:
        return None


xirr_total = _xirr_if_long_enough(_cfs_total)

# Lợi nhuận tổng (giá trị tuyệt đối, VNĐ) = E1 hiện tại - vốn ròng đã bỏ vào.
# Vì amt trong _cf_parsed đã mang dấu chuẩn (D = âm, W = dương, giống góc nhìn
# NĐT), tổng toàn bộ dòng tiền trong _cfs_total (kể cả E1 cuối) chính là lợi
# nhuận: E1 + sum(D âm) + sum(W dương) = E1 - (tổng D) + (tổng W).
profit_total = sum(amt for _, amt in _cfs_total)

# XIRR theo năm: E0 đầu năm (âm, giá trị E1 tại ngày giao dịch đầu tiên của năm) +
# D/W phát sinh trong năm (nguyên dấu, không double-count với E0/E1 vì đó chỉ là
# mốc định giá) + E1 cuối năm (dương, giá trị E1 tại ngày giao dịch cuối năm).
df_pr["XIRR_Year"]   = np.nan
df_pr["ProfitYear"]  = np.nan
for year, idx in df_pr.groupby("Year_tmp").groups.items():
    idx = sorted(idx)
    start_idx, end_idx = idx[-1], idx[0]  # df_pr giảm dần theo ngày: idx[-1]=sớm nhất, idx[0]=muộn nhất trong năm
    # Vốn đầu kỳ = E1 của phiên CUỐI năm trước (= E0 của phiên đầu năm), không phải E1 của phiên
    # đầu năm (E1 đó đã gồm dòng tiền D/W của chính phiên đầu năm -> bị tính 2 lần).
    _prev_idx = start_idx + 1                  # df_pr giảm dần: dòng kế tiếp = phiên trước đó
    if _prev_idx in df_pr.index:
        e0_date  = df_pr.loc[_prev_idx, "date"].date()
        e0_value = float(df_pr.loc[_prev_idx, "E1"])
    else:
        e0_date, e0_value = df_pr.loc[start_idx, "date"].date(), 0.0
    e1_date  = df_pr.loc[end_idx, "date"].date()
    e1_value = float(df_pr.loc[end_idx, "E1"])

    year_cfs = [(d, amt) for d, amt in _cf_parsed if d.year == year]
    # Năm đầu tiên: vốn ban đầu đã nằm trong D của ngày đầu, không cộng thêm E0 (tránh tính 2 lần)
    start_cf = [] if year == df_pr["Year_tmp"].min() else [(e0_date, -e0_value)]
    cfs = start_cf + year_cfs + [(e1_date, e1_value)]

    xirr_year = _xirr_if_long_enough(cfs)
    df_pr.loc[idx, "XIRR_Year"] = xirr_year

    # Lợi nhuận trong năm (giá trị tuyệt đối, VNĐ) = E1 cuối năm - E0 đầu năm -
    # cộng dồn cashflow phát sinh trong năm. Dùng đúng danh sách cfs ở trên
    # (chỉ khác dấu E0 đã đảo âm để tính XIRR) nên tổng cfs = lợi nhuận năm.
    df_pr.loc[idx, "ProfitYear"] = sum(amt for _, amt in cfs)


# ── 7d. GIÁ VỐN TRUNG BÌNH DO DNSE TÍNH SẴN (data/dnse/positions.csv) ───────
# Nguồn duy nhất cho giá vốn: cột "Giá vốn trung bình" của DNSE. Trả về {mã: giá vốn TB}.
# Mã không có (hoặc ô trống/0) thì giá vốn = None, giao diện hiện "—".
def read_dnse_avg_cost(path: Path) -> dict:
    if not path.exists():
        return {}
    pos = pd.read_csv(path, encoding="utf-8-sig")
    if pos.empty or not {"vị thế", "Giá vốn trung bình"}.issubset(pos.columns):
        return {}
    avg = pd.to_numeric(pos["Giá vốn trung bình"], errors="coerce")
    return {str(sym).strip(): float(v) for sym, v in zip(pos["vị thế"], avg) if pd.notna(v) and v > 0}


# ── 7e. LỢI SUẤT TỪNG MÃ — CÙNG CÔNG THỨC DR CỦA TOÀN DANH MỤC ───────────────
# DR_mã = (E1 + W - E0 - D - phí) / (E0 + D), tính riêng cho từng mã rồi nhân dồn:
#   return_total = Π(1 + DR_mã) - 1 (toàn lịch sử), return_year = cùng cách trong năm mới nhất.
# Dòng tiền từng mã lấy từ event_manual.csv (BUY -> D, SELL -> W, DIVIDEND -> W ròng sau thuế).
# Quy ước: cổ phiếu thưởng / cổ tức bằng CP ghi tăng số lượng vào NGÀY KHÔNG HƯỞNG QUYỀN (cùng
# ngày giá bị hạ), cổ tức tiền coi như rút về ngay ngày đó, đã trừ thuế -> giá hạ được bù đúng
# phiên, không còn cú lỗ giả. Ngày ghi nhận do phía DNSE (event_manual.py) quyết định.
# Phí lưu ký: DNSE chỉ báo theo TÀI KHOẢN (depositFeeAmount), không có theo mã -> chia cho từng
# mã theo (số cổ phiếu × số ngày giữ) trong kỳ tính phí, rồi tính vào phiên cuối mã còn được giữ.
_EV_BUY, _EV_SELL, _EV_DIV, _EV_SPLIT = "BUY", "SELL", "DIVIDEND", "SPLIT"
MAX_DAILY_MOVE = 0.10    # HOSE biên độ ±7%: giảm mạnh hơn mức này mà không có SPLIT/DIVIDEND cùng ngày -> cảnh báo


def load_symbol_cashflows(path: Path, codes: list):
    """Trả về (flows, fees, qty_events):
       flows[mã][phiên] = [D, W];  fees = [(ngày, số tiền)] phí lưu ký toàn tài khoản;
       qty_events[mã] = {phiên có SPLIT hoặc DIVIDEND}. (None, None, None) nếu không có file."""
    if not path.exists():
        return None, None, None
    ev = pd.read_csv(path, encoding="utf-8-sig")
    ev.columns = [str(c).strip() for c in ev.columns]
    need = {"date", "object", "event", "quantity", "deposit", "withdraw"}
    if not need <= set(ev.columns):
        print("⚠️  event_manual.csv thiếu cột — bỏ qua tính lợi suất từng mã theo dòng tiền.")
        return None, None, None
    ev["date"] = pd.to_datetime(ev["date"].astype(str).str.strip().str[:10], errors="coerce")
    for c in ("quantity", "deposit", "withdraw"):
        ev[c] = pd.to_numeric(ev[c], errors="coerce").fillna(0.0)
    flows = {c: {} for c in codes}
    qty_events = {c: set() for c in codes}
    fees = []
    for _, r in ev.iterrows():
        if pd.isna(r["date"]):
            continue
        obj = str(r["object"]).strip()
        evt = str(r["event"]).strip().upper()
        if obj.upper() == "FEE":
            if r["deposit"]:
                fees.append((r["date"], float(r["deposit"])))
            continue
        if obj not in flows:
            continue
        day = next_trading_day(r["date"])
        if day is None:
            continue
        slot = flows[obj].setdefault(day, [0.0, 0.0])
        if evt == _EV_BUY:
            slot[0] += float(r["deposit"])
        elif evt == _EV_SELL:
            slot[1] += -float(r["withdraw"])
        elif evt == _EV_DIV:
            slot[1] += float(r["deposit"])
            qty_events[obj].add(day)
        elif evt == _EV_SPLIT:
            qty_events[obj].add(day)
    return flows, fees, qty_events


def allocate_custody_fees(fees: list, hold_hist: pd.DataFrame, codes: list, sessions) -> dict:
    """Chia phí lưu ký (theo tài khoản) cho từng mã: trọng số = Σ (số cổ phiếu × ngày) trong kỳ
    tính phí (từ lần trả trước, hoặc đầu lịch sử, đến ngày trả). Phí của mã được tính vào phiên
    cuối cùng trong kỳ mà mã còn được giữ. Trả về {mã: {phiên: số tiền}}."""
    out = {c: {} for c in codes}
    if not fees:
        return out
    hh = hold_hist.set_index("date")[codes].sort_index()
    sessions = pd.DatetimeIndex(sorted(sessions))
    prev_end = hh.index.min() - pd.Timedelta(days=1)
    for pay_day, amount in sorted(fees):
        days = pd.date_range(prev_end + pd.Timedelta(days=1), pay_day, freq="D")
        if len(days) == 0:
            continue
        q = hh.reindex(hh.index.union(days)).ffill().fillna(0.0).reindex(days)
        w = q.sum()                                   # cổ phiếu-ngày của từng mã
        if w.sum() <= 0:
            print(f"ℹ️  Phí lưu ký {amount:,.0f} đ ngày {pay_day:%d/%m/%Y}: không có cổ phiếu nào trong kỳ tính phí, không chia được cho mã nào.")
            prev_end = pay_day
            continue
        for c in codes:
            if w[c] <= 0:
                continue
            held = q.index[q[c] > 0]
            ses = sessions[(sessions >= held.min()) & (sessions <= max(held.max(), pay_day))]
            ses = [s for s in ses if q[c].asof(s) > 0] if len(ses) else []
            if not ses:
                continue
            tgt = ses[-1]
            out[c][tgt] = out[c].get(tgt, 0.0) + amount * float(w[c] / w.sum())
        prev_end = pay_day
    return out


def compute_symbol_returns(df_pr: pd.DataFrame, holdings: pd.DataFrame, codes: list) -> dict:
    """{mã: {"year": r | None, "total": r | None}} — Π(1+DR_mã) bằng công thức DR toàn danh mục."""
    flows, fees, qty_events = load_symbol_cashflows(DNSE_EVENTS_FILE, codes)
    if flows is None:
        return {}
    asc = df_pr.sort_values("date").reset_index()
    idx = asc["index"]
    dates = asc["date"]
    year_last = int(dates.dt.year.max())
    fee_alloc = allocate_custody_fees(fees, holdings_hist, codes, dates)
    opening = globals().get("_opening_qty")           # SL có sẵn từ trước ngày đầu (nếu có)
    out, tot_check = {}, {"D": 0.0, "W": 0.0, "fee": 0.0}
    net_by_day = pd.Series(0.0, index=dates)           # Σ (D - W) theo ngày của mọi mã — để so với phía danh mục
    for c in codes:
        qty = holdings.loc[idx, c].astype(float).to_numpy()
        px = df_pr.loc[idx, c].astype(float).to_numpy()
        e1 = pd.Series(px * qty, index=dates)
        e0 = e1.shift(1).fillna(0.0)
        d = pd.Series(0.0, index=dates)
        w = pd.Series(0.0, index=dates)
        for day, (dv, wv) in flows[c].items():
            if day in d.index:
                d[day] += dv
                w[day] += wv
        if opening is not None and c in opening.index and opening[c] > 0:
            d.iloc[0] += float(opening[c]) * float(px[0])      # vốn có sẵn: coi là nạp ở phiên đầu
        fee = pd.Series(0.0, index=dates)
        for day, v in fee_alloc[c].items():
            if day in fee.index:
                fee[day] += v
        base = e0 + d
        dr = ((e1 + w - base - fee) / base.where(base > 0)).fillna(0.0)
        dr[(base <= 0)] = 0.0
        # Cảnh báo: giá rơi mạnh khi đang giữ mà không có SPLIT/DIVIDEND cùng phiên -> ngày không hưởng quyền chưa khớp
        prev_px = pd.Series(px, index=dates).shift(1)
        prev_qty = pd.Series(qty, index=dates).shift(1)
        move = (pd.Series(px, index=dates) / prev_px - 1)
        for day in move.index[(move < -MAX_DAILY_MOVE) & (prev_qty > 0) & prev_px.notna()]:
            if day not in qty_events[c]:
                print(f"⚠️  {c}: giá giảm {move[day]:.1%} ngày {day:%d/%m/%Y} (> biên độ) nhưng không có "
                      f"cổ phiếu thưởng/cổ tức ghi cùng ngày — kiểm tra ngày không hưởng quyền trong event_manual.csv.")
        tot_check["D"] += float(d.sum()); tot_check["W"] += float(w.sum()); tot_check["fee"] += float(fee.sum())
        net_by_day += (d - w)
        cum = (1 + dr).cumprod()
        total = float(cum.iloc[-1] - 1) if (base > 0).any() else None
        in_year = (dates.dt.year == year_last).to_numpy()
        year_r = float((1 + dr[in_year]).prod() - 1) if (base[in_year] > 0).any() else None
        out[c] = {"year": year_r, "total": total}
    # Đối chiếu dòng tiền từng mã với D/W toàn danh mục (đã bỏ phí).
    # Phía danh mục bù trừ (net) D - W theo từng ngày (mua và bán cùng ngày chỉ còn phần chênh), còn
    # phía từng mã thì D, W giữ riêng. So tổng D và tổng W thô sẽ luôn lệch khi có mua + bán cùng ngày
    # -> cảnh báo giả. Vì vậy so sánh D - W đã bù trừ theo từng ngày ở cả hai phía.
    port_net = pd.Series({day: float(dv) - float(wv) for day, (dv, wv) in _dw_trade.items()}, dtype=float)
    diff = net_by_day.sub(port_net, fill_value=0.0)
    bad_days = diff[diff.abs() > 1]
    if not bad_days.empty:
        _all_d = float(sum(v[0] for v in _dw_trade.values()))
        _all_w = float(sum(v[1] for v in _dw_trade.values()))
        _ex = ", ".join(f"{day:%d/%m/%Y}: {v:+,.0f}" for day, v in bad_days.head(3).items())
        print(f"⚠️  Dòng tiền ròng (D-W) cộng theo mã lệch toàn danh mục ở {len(bad_days)} ngày ({_ex}"
              f"{', …' if len(bad_days) > 3 else ''}); tổng toàn danh mục đã bỏ phí: D={_all_d:,.0f}, W={_all_w:,.0f}"
              f" — kiểm tra event_manual.csv vs holdings_history.csv.")
    return out


# ── 7f. ALLOCATION + POSITION CONTRIBUTION (mục 4) — chỉ tính ngày mới nhất ──
def compute_positions(df_pr: pd.DataFrame, holdings: pd.DataFrame, codes: list, symbol_returns: dict = None) -> dict:
    symbol_returns = symbol_returns or {}
    if df_pr.empty:
        return {"as_of_date": None, "items": []}

    latest_idx  = df_pr.index[0]  # df_pr sắp xếp giảm dần theo ngày → dòng đầu = mới nhất
    latest_date = df_pr.loc[latest_idx, "date"]
    year        = latest_date.year

    year_rows = df_pr[df_pr["Year_tmp"] == year]
    year_start_idx = year_rows["date"].idxmin() if not year_rows.empty else None

    def price_on(symbol, dt):
        """Giá đóng cửa của `symbol` đúng ngày `dt` (khớp theo price_history)."""
        if dt is None or pd.isna(dt):
            return None
        rows = df_pr.loc[df_pr["date"] == dt, symbol]
        if rows.empty:
            return None
        v = rows.iloc[0]
        return float(v) if pd.notna(v) else None

    def first_held_date(sym, only_year=None):
        """Ngày đầu tiên (trong lịch sử, hoặc trong năm only_year) mà mã được nắm giữ (qty > 0)."""
        mask = holdings[sym] > 0
        if only_year is not None:
            mask &= df_pr["Year_tmp"] == only_year
        dts = df_pr.loc[mask, "date"]
        return dts.min() if not dts.empty else None

    # Giá vốn trung bình do DNSE tính sẵn (positions.csv)
    dnse_avg = read_dnse_avg_cost(DNSE_POSITIONS_FILE)

    # Bước 1: qty/giá/giá trị từng mã đang có qty > 0 tại ngày mới nhất
    raw_positions = []
    total_value = 0.0
    for sym in codes:
        qty = float(holdings.loc[latest_idx, sym])
        if qty <= 0:
            continue
        price = float(df_pr.loc[latest_idx, sym])
        value = qty * price
        total_value += value
        raw_positions.append({"symbol": sym, "qty": qty, "price": price, "value": value})

    # Bước 2: weight + return_year/return_total + contribution
    items = []
    for p in raw_positions:
        sym, qty, price, value = p["symbol"], p["qty"], p["price"], p["value"]
        weight = value / total_value if total_value else None

        # return_year / return_total: nhân dồn DR riêng của mã (cùng công thức DR toàn danh mục,
        # dòng tiền từng mã từ event_manual.csv, đã gồm cổ tức ròng thuế + phí lưu ký chia theo mã).
        # Không có event_manual.csv thì để trống (hiện "—") thay vì tính sai theo giá thô.
        sr = symbol_returns.get(sym, {})
        return_year  = sr.get("year")
        return_total = sr.get("total")

        # Giá vốn: lấy nguyên từ positions.csv của DNSE; thiếu thì để trống (None).
        avg_cost = dnse_avg.get(sym)
        cost = avg_cost * qty if avg_cost is not None else None
        pnl = value - cost if cost is not None else None
        pnl_pct = pnl / cost if (cost and pnl is not None) else None

        contribution_year  = weight * return_year  if (weight is not None and return_year  is not None) else None
        contribution_total = weight * return_total if (weight is not None and return_total is not None) else None

        items.append({
            "symbol": sym,
            "sector": SECTOR_MAP.get(sym, SECTOR_DEFAULT),
            "qty":    safe_num(qty),
            "price":  safe_num(price),
            "value":  safe_num(value),
            "weight": safe_num(weight),
            "return_year":        safe_num(return_year),
            "return_total":       safe_num(return_total),
            "avg_cost":           safe_num(avg_cost),
            "cost":               safe_num(cost),
            "pnl":                safe_num(pnl),
            "pnl_pct":            safe_num(pnl_pct),
            "contribution_year":  safe_num(contribution_year),
            "contribution_total": safe_num(contribution_total),
        })

    return {"as_of_date": latest_date.strftime("%Y-%m-%d"), "items": items}


symbol_returns = compute_symbol_returns(df_pr, holdings, stock_codes)
positions_data = compute_positions(df_pr, holdings, stock_codes, symbol_returns)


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
df_save.to_csv(PORTFOLIO_HISTORY_FILE, index=False)
print(f"✅ Đã lưu: {PORTFOLIO_HISTORY_FILE}")


# ── 9. THỐNG KÊ THÁNG / NĂM ──────────────────────────────────────────────────
df_pr["date"] = pd.to_datetime(df_pr["date"], format="%d/%m/%Y")

df_pr["MonthYear"] = df_pr["date"].dt.to_period("M")
df_pr["MR"] = df_pr.groupby("MonthYear")["DR+1"].transform(lambda s: s.cumprod().iloc[-1] - 1)

df_pr["Year"] = df_pr["date"].dt.year
df_pr["YR(VNI)"] = df_pr.groupby("Year")["DR+1(VNI)"].transform(lambda s: s.cumprod().iloc[-1] - 1)

df_pr["date"] = df_pr["date"].dt.strftime("%d/%m/%Y")


# ── 10. XUẤT MyPortfolio.xlsx ─────────────────────────────────────────────────
# Thứ tự cột cố định theo yêu cầu — "Sharpe ratio" và "Max drawdown" (dạng công
# thức Excel) được chèn thêm ở bước 11a ngay sau khi ghi file này, nên ở đây
# chỉ cần các cột số liệu gốc, không lấy 2 cột Sharpe/MaxDrawdown dạng số
# (chỉ dùng riêng cho JSON dashboard).
EXPORT_COLUMNS = [
    "date", *stock_codes, "VNINDEX",
    "E1", "W", "E0", "D", "DR", "DR(VNI)", "CR", "MR", "YR", "YR(VNI)",
]
df_export = df_pr[[c for c in EXPORT_COLUMNS if c in df_pr.columns]].copy()
df_export.to_excel(OUTPUT_FILE, index=False)


# ── 11. ĐỊNH DẠNG OPENPYXL ───────────────────────────────────────────────────
wb = load_workbook(OUTPUT_FILE)
ws = wb["Sheet1"]


def header_map(sheet) -> dict:
    return {str(c.value).strip(): c.column for c in sheet[1] if c.value}


hm = header_map(ws)


def merge_runs(sheet, letter: str, keys: pd.Series, values: dict = None):
    """Gộp ô theo từng CỤM HÀNG LIÊN TIẾP có cùng khóa (không gộp theo giá trị, vì hai nhóm
    cùng giá trị nhưng không liền kề sẽ bị gộp chồng lên các hàng ở giữa và xoá dữ liệu).
    values: {khóa: giá trị} ghi vào ô đầu của cụm (None = giữ nguyên giá trị đã ghi từ DataFrame)."""
    keys = keys.reset_index(drop=True)
    start = 0
    for i in range(1, len(keys) + 1):
        if i == len(keys) or keys.iloc[i] != keys.iloc[start]:
            r1, r2 = start + 2, i + 1
            if r2 > r1:
                sheet.merge_cells(f"{letter}{r1}:{letter}{r2}")
            if values is not None:
                v = values.get(keys.iloc[start])
                sheet[f"{letter}{r1}"] = None if (v is None or pd.isna(v)) else float(v)
            start = i


_month_key = df_pr["MonthYear"].astype(str)
_year_key  = df_pr["Year"]
merge_runs(ws, get_column_letter(hm["MR"]),      _month_key)
merge_runs(ws, get_column_letter(hm["YR"]),      _year_key)
merge_runs(ws, get_column_letter(hm["YR(VNI)"]), _year_key)

yr_vni_idx = hm.get("YR(VNI)")
if yr_vni_idx:
    # Sharpe & Max drawdown: ghi đúng các số đã tính ở bước 7 (cùng số với dashboard/JSON),
    # thay cho công thức Excel cũ (dùng YR chưa quy năm, gồm cả ngày trống, và lấy dư 1 hàng).
    _by_year = df_pr.groupby("Year")[["Sharpe", "MaxDrawdown"]].first()
    sharpe_letter = get_column_letter(yr_vni_idx + 1)
    dd_letter     = get_column_letter(yr_vni_idx + 2)
    ws[f"{sharpe_letter}1"] = "Sharpe ratio"
    ws[f"{dd_letter}1"]     = "Max drawdown"
    merge_runs(ws, sharpe_letter, _year_key, _by_year["Sharpe"].to_dict())
    merge_runs(ws, dd_letter,     _year_key, _by_year["MaxDrawdown"].to_dict())


hm = header_map(ws)

date_style = NamedStyle(name="date_fmt", number_format="DD-MM-YYYY")
int_acc    = NamedStyle(name="int_acc",  number_format='_(* #,##0_);_(* (#,##0);_(* "-"_);_(@_)')
pct_style  = NamedStyle(name="pct_2",    number_format="0.00%")


def apply_style_to_cols(sheet, col_names, style, hm):
    for name in col_names:
        ci = hm.get(name)
        if ci:
            for row in sheet.iter_rows(min_row=2, min_col=ci, max_col=ci):
                for cell in row:
                    cell.style = style


date_col = hm.get("date")
if date_col:
    for row in ws.iter_rows(min_row=2, min_col=date_col, max_col=date_col):
        for cell in row:
            cell.style = date_style

apply_style_to_cols(ws, [*stock_codes, "VNINDEX", "E1", "W", "E0", "D"], int_acc, hm)
apply_style_to_cols(ws, ["DR", "DR(VNI)", "CR", "MR", "YR", "YR(VNI)", "Max drawdown"], pct_style, hm)

sharpe_ci = hm.get("Sharpe ratio") or (yr_vni_idx + 1 if yr_vni_idx else None)
if sharpe_ci:
    for row in ws.iter_rows(min_row=1, min_col=sharpe_ci, max_col=sharpe_ci):
        for cell in row:
            cell.number_format = "0.00"

thin = Border(left=Side(style="thin"), right=Side(style="thin"),
              top=Side(style="thin"),  bottom=Side(style="thin"))
for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=1, max_col=ws.max_column):
    for cell in row:
        if cell.value is not None:
            cell.border = thin

COLOR_MAP = {
    "date": "C0FFC0",
    **{c: ("C0FFC0" if i % 2 == 0 else "CCFFFF") for i, c in enumerate(stock_codes)},
    "VNINDEX": "FFA500",
    "E1": "4F81BD", "W": "4F81BD", "E0": "4F81BD", "D": "4F81BD",
    "DR": "8E7CC3", "DR(VNI)": "8E7CC3", "CR": "8E7CC3", "MR": "8E7CC3",
    "YR": "8E7CC3", "YR(VNI)": "8E7CC3", "Sharpe ratio": "8E7CC3", "Max drawdown": "8E7CC3",
}

hm = header_map(ws)
for col_name, hex_color in COLOR_MAP.items():
    ci = hm.get(col_name)
    if ci:
        fill = PatternFill(start_color=hex_color, end_color=hex_color, fill_type="solid")
        for row in ws.iter_rows(min_row=1, min_col=ci, max_col=ci):
            for cell in row:
                cell.fill = fill

src = ws["A1"]
for col in range(2, ws.max_column + 1):
    tgt = ws.cell(row=1, column=col)
    tgt.font      = copy(src.font)
    tgt.alignment = copy(src.alignment)

COLUMN_WIDTHS = {
    "date": 10.6,
    **{c: 8.6 for c in stock_codes},
    "VNINDEX": 8.8, "E1": 11.0, "W": 11.0, "E0": 11.0, "D": 11.0,
    "DR": 8.1, "DR(VNI)": 8.1, "CR": 8.1, "MR": 8.1,
    "YR": 8.1, "YR(VNI)": 8.1, "Sharpe ratio": 11.2, "Max drawdown": 14.2,
}
hm = header_map(ws)
for name, width in COLUMN_WIDTHS.items():
    ci = hm.get(name)
    if ci:
        ws.column_dimensions[get_column_letter(ci)].width = width

wb.save(OUTPUT_FILE)
print(f"✅ Đã lưu: {OUTPUT_FILE}")


# ── 12. XUẤT JSON CHO WEB DASHBOARD ──────────────────────────────────────────
def export_json(df: pd.DataFrame, path: Path, events: list = None, positions: dict = None) -> None:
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

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"✅ Đã xuất: {path}")


export_json(df_pr, JSON_FILE, events=transaction_events, positions=positions_data)
