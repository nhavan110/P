"""Tính toán danh mục: E1, D/W, DR/CR, Sharpe, MaxDrawdown, Beta/Alpha, XIRR, lợi suất & đóng góp theo mã/ngành.

Không tự định nghĩa đường dẫn dữ liệu. Các hàm add_* ghi thêm cột vào df_pr (mới nhất trước) tại chỗ,
trừ add_cashflow_columns trả về bảng mới. Thứ tự gọi quyết định thứ tự cột trong portfolio_history.csv."""
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq, newton

from dnse_loader import first_day_qty_delta, next_trading_day

RISK_FREE_RATE = 0.04
TRADING_DAYS   = 252

# Ngưỡng tối thiểu để các chỉ số thống kê có ý nghĩa. Dưới ngưỡng -> None (dashboard hiện "—").
MIN_OBS_RISK   = 20    # số phiên CÓ VỐN tối thiểu cho Sharpe / Beta / Alpha / Volatility / Correlation
MIN_XIRR_DAYS  = 30    # số ngày tối thiểu giữa dòng tiền đầu và cuối để XIRR (quy năm) đáng tin
MAX_DAILY_MOVE = 0.10    # HOSE biên độ ±7%: giảm mạnh hơn mức này mà không có SPLIT/DIVIDEND cùng ngày -> cảnh báo


# ── TIỆN ÍCH ─────────────────────────────────────────────────────────────────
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
    cashflows = [(d, cf) for d, cf in cashflows if cf and np.isfinite(cf)]   # dòng 0 đ / NaN không phải dòng tiền
    if len(cashflows) < 2:
        return None
    d0 = min(d for d, _ in cashflows)
    if all(d == d0 for d, _ in cashflows):   # mọi dòng tiền cùng 1 ngày -> XIRR không xác định
        return None

    ts = [(d - d0).days / 365.0 for d, _ in cashflows]
    cfs = [cf for _, cf in cashflows]

    def npv(rate):
        if rate <= -1:
            return np.nan
        return sum(cf / (1 + rate) ** t for cf, t in zip(cfs, ts))

    def dnpv(rate):
        if rate <= -1:
            return np.nan
        return sum(-t * cf / (1 + rate) ** (t + 1) for cf, t in zip(cfs, ts))

    try:
        with np.errstate(all="ignore"):
            r = newton(npv, 0.1, fprime=dnpv, maxiter=100)
        if not np.isfinite(r) or r <= -1:      # Newton văng ra vùng vô nghĩa -> dùng Brent
            raise RuntimeError("newton không hội tụ vào miền hợp lệ")
        return float(r)
    except (RuntimeError, OverflowError, ZeroDivisionError):
        # Dò khoảng đổi dấu gần 0 nhất và mở rộng trần lên > 1000%/năm (tối đa 1e5%)
        grid = [-0.9999, -0.9, -0.5, -0.2, 0.0, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 50.0, 100.0, 1000.0]
        pairs = []
        with np.errstate(all="ignore"):
            vals = [npv(x) for x in grid]
            for i in range(len(grid) - 1):
                a, b = grid[i], grid[i + 1]
                fa, fb = vals[i], vals[i + 1]
                if not (np.isfinite(fa) and np.isfinite(fb)):
                    continue
                if fa == 0:
                    return float(a)
                if fa * fb < 0:
                    pairs.append((abs(0.5 * (a + b)), a, b))
        for _, a, b in sorted(pairs):
            try:
                with np.errstate(all="ignore"):
                    return float(brentq(npv, a, b))
            except ValueError:
                continue
        return None


# ── VỐN & DÒNG TIỀN ──────────────────────────────────────────────────────────
def add_portfolio_value(df_pr: pd.DataFrame, holdings: pd.DataFrame, stock_codes: list) -> None:
    """E1 = Σ giá × số lượng."""
    df_pr["E1"] = (df_pr[stock_codes] * holdings[stock_codes]).sum(axis=1)


def apply_opening_position(df_pr: pd.DataFrame, holdings: pd.DataFrame, stock_codes: list,
                           dw: dict, dw_trade: dict, events_file: Path, trading_days):
    """Cộng cổ phiếu có sẵn trước ngày đầu vào D (sửa dw, dw_trade tại chỗ).
    Trả về SL có sẵn theo mã (Series), hoặc None nếu không suy ra được từ event_manual.csv."""
    # Ngày đầu có thể đã có sẵn cổ phiếu mua TRƯỚC DNSE_FROM_DATE. Số lượng có sẵn =
    # SL cuối ngày đầu - biến động SL trong chính ngày đó (BUY/SELL/SPLIT… trong event_manual.csv).
    # Giá trị thị trường của phần có sẵn được coi là vốn nạp ban đầu (D) của ngày đầu — kể cả khi
    # ngày đó có thêm lệnh mua khác (trước đây điều kiện "không có lệnh mua" làm lọt trường hợp này).
    _opening_qty = None
    _first_idx = df_pr["date"].idxmin()
    _first_day = df_pr.loc[_first_idx, "date"]
    _first_e1  = float(df_pr.loc[_first_idx, "E1"])
    _delta = first_day_qty_delta(events_file, stock_codes, _first_day, trading_days)
    if _delta is not None:
        _qty_first = holdings.loc[_first_idx, stock_codes].astype(float)
        _opening_qty = (_qty_first - pd.Series(_delta)).clip(lower=0.0)
        _opening_value = float((_opening_qty * df_pr.loc[_first_idx, stock_codes]).sum())
    else:   # không có event_manual.csv -> quay về quy tắc cũ
        _opening_value = _first_e1 if (_first_e1 > 0 and dw_trade.get(_first_day, [0.0, 0.0])[0] == 0) else 0.0
    if _opening_value > 0:
        dw.setdefault(_first_day, [0.0, 0.0])[0] += _opening_value
        dw_trade.setdefault(_first_day, [0.0, 0.0])[0] += _opening_value
        print(f"ℹ️  Ngày đầu {_first_day:%d/%m/%Y} đã có sẵn cổ phiếu từ trước: coi giá trị {_opening_value:,.0f} là vốn nạp ban đầu (D).")
    return _opening_qty


def build_cashflows(dw: dict) -> pd.DataFrame:
    """Bảng D/W theo (ngày, loại) — dùng chung cho cột D/W, XIRR và events."""
    _cf_rows = []
    for day, (d_val, w_val) in sorted(dw.items()):
        if d_val:
            _cf_rows.append((day.strftime("%d/%m/%Y"), "D", d_val))
        if w_val:
            _cf_rows.append((day.strftime("%d/%m/%Y"), "W", w_val))
    cashflows = pd.DataFrame(_cf_rows, columns=["date", "type", "value"])
    return cashflows


def add_cashflow_columns(df_pr: pd.DataFrame, cashflows: pd.DataFrame) -> pd.DataFrame:
    """Trả về df_pr mới có thêm cột W, D."""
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
    return df_pr


# ── 6b. SỰ KIỆN GIAO DỊCH GỘP THEO NGÀY CHO MARKER + TOOLTIP TRÊN CHART ──────
# Dựng từ holdings_history.csv: so số lượng mỗi dòng với dòng trước đó (dòng đầu
# so với 0). Mỗi phiên giao dịch có đổi số lượng -> 1 event:
#   - stocks / corp_stocks : {symbol: delta_qty}, dấu +/- theo tăng/giảm
#   - cash_in / cash_out   : D / W của phiên đó
# Quy tắc: đổi số lượng mà KHÔNG có tiền (D = W = 0) là cổ phiếu thưởng/chia tách
# (category "corporate_action", đưa vào corp_stocks); còn lại là "trade".
# Ngày chỉ có D/W mà số lượng không đổi (cổ tức, phí lưu ký) không tạo event.
def build_transaction_events(hold: pd.DataFrame, codes: list, dw_by_day: dict, trading_days) -> list:
    by_day = {}
    prev = {c: 0.0 for c in codes}
    for _, row in hold.iterrows():
        cur = {c: float(row[c]) for c in codes}
        deltas = {c: cur[c] - prev[c] for c in codes if cur[c] != prev[c]}
        prev = cur
        if not deltas:
            continue
        day = next_trading_day(row["date"], trading_days)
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


# ── HIỆU SUẤT & RỦI RO ───────────────────────────────────────────────────────
def add_returns(df_pr: pd.DataFrame, holdings: pd.DataFrame, stock_codes: list,
                price_rows: pd.DataFrame, fee_by_session: dict):
    """Thêm E0, DR, DR(VNI), CR... Trả về BASE_DATE (mốc 0%) hoặc None.
    price_rows: toàn bộ giá đã ffill, kể cả trước ngày bắt đầu danh mục."""
    # Chuỗi nội bộ (không xuất ra file): phí, và D/W đã tách phí — chỉ dùng cho DR
    _fee_s = df_pr["date"].map(fee_by_session).fillna(0.0)
    _net_trade = df_pr["D"] - df_pr["W"] - _fee_s
    _d_trade = _net_trade.clip(lower=0.0)
    _w_trade = (-_net_trade).clip(lower=0.0)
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
    _prev_px = price_rows[(price_rows["date"] < _first_session) & price_rows["VNINDEX"].notna()]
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
    return BASE_DATE


def _annualized_sharpe(dr: pd.Series, cr1_end: float) -> float:
    """Sharpe dùng chung cho bản theo năm và bản Tổng. `dr` CHỈ gồm các phiên có vốn đang
    đầu tư (ngày danh mục trống DR=0 không được tính, nếu không sẽ kéo thấp độ biến động
    và làm lệch CAGR). Ít hơn MIN_OBS_RISK phiên -> NaN (chưa đủ mẫu)."""
    n = len(dr)
    if n < MIN_OBS_RISK:
        return np.nan
    std = dr.std(ddof=0)
    if not std > 1e-12 or not (cr1_end > 0):      # DR không đổi: std chỉ còn nhiễu float -> Sharpe vô nghĩa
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


def add_sharpe_drawdown(df_pr: pd.DataFrame) -> None:
    """Sharpe & MaxDrawdown theo năm và toàn lịch sử; thêm Year_tmp, YR."""
    df_pr["Sharpe"]      = np.nan
    df_pr["MaxDrawdown"] = np.nan

    # Cần tính năm (Year) trước để group
    df_pr["Year_tmp"] = pd.to_datetime(df_pr["date"], format="%d/%m/%Y").dt.year
    df_pr["YR"] = df_pr.groupby("Year_tmp")["DR+1"].transform(lambda s: s.cumprod().iloc[-1] - 1)

    _dates = pd.to_datetime(df_pr["date"], format="%d/%m/%Y")
    for _, idx in df_pr.groupby("Year_tmp").groups.items():
        sl = df_pr.loc[idx]
        act = sl[sl["_active"]]
        df_pr.loc[idx, "Sharpe"] = _annualized_sharpe(act["DR"], (act["DR"] + 1).prod())
        sl_asc = sl.loc[_dates.loc[idx].sort_values(kind="mergesort").index]
        df_pr.loc[idx, "MaxDrawdown"] = _max_drawdown(sl_asc["DR"]) if len(act) else np.nan

    # ── 7c. SHARPE & MAX DRAWDOWN — BẢN TỔNG LỊCH SỬ (mục 3) ─────────────────────
    # Không group theo năm — chạy trên toàn bộ chuỗi DR/CR+1. Sharpe tổng dùng CAGR
    # (không dùng CR thô) vì CR trải nhiều năm sẽ méo tỷ lệ so với rf (lãi suất/năm).
    _act_all = df_pr[df_pr["_active"]]
    sharpe_total = _annualized_sharpe(_act_all["DR"], (_act_all["DR"] + 1).prod())
    _all_asc = df_pr.loc[_dates.sort_values(kind="mergesort").index]
    max_dd_total = _max_drawdown(_all_asc["DR"]) if len(_act_all) else np.nan

    df_pr["Sharpe_Total"]      = sharpe_total
    df_pr["MaxDrawdown_Total"] = max_dd_total


def _risk_metrics(dr: pd.Series, dr_vni: pd.Series) -> dict:
    """Beta/Alpha/Volatility/Correlation trên 1 lát cắt DR/DR(VNI). Alpha và
    Volatility luôn annualize bằng TRADING_DAYS (252) — kể cả khi lát cắt là
    bản Tổng nhiều năm hay 1 năm có số ngày lẻ (chốt thiết kế: không đổi 252)."""
    rf_daily = RISK_FREE_RATE / TRADING_DAYS
    dr     = pd.to_numeric(dr, errors="coerce")
    dr_vni = pd.to_numeric(dr_vni, errors="coerce")
    if len(dr) < MIN_OBS_RISK:     # chưa đủ phiên có vốn -> không đưa ra số vô nghĩa
        return {"beta": np.nan, "alpha": np.nan, "volatility": np.nan, "correlation": np.nan}
    dr_mean, vni_mean = dr.mean(), dr_vni.mean()

    cov     = ((dr - dr_mean) * (dr_vni - vni_mean)).mean()  # Cov quần thể (ddof=0)
    var_vni = ((dr_vni - vni_mean) ** 2).mean()               # Var quần thể, đồng bộ STDEVP
    beta    = cov / var_vni if var_vni > 1e-16 else np.nan

    alpha_daily = dr_mean - (rf_daily + beta * (vni_mean - rf_daily)) if pd.notna(beta) else np.nan
    alpha       = alpha_daily * TRADING_DAYS if pd.notna(alpha_daily) else np.nan

    volatility  = dr.std(ddof=0) * np.sqrt(TRADING_DAYS)
    correlation = dr.corr(dr_vni)

    return {"beta": beta, "alpha": alpha, "volatility": volatility, "correlation": correlation}


def add_risk_metrics(df_pr: pd.DataFrame) -> dict:
    """Beta/Alpha/Volatility/Correlation theo năm và toàn lịch sử. Trả về bộ số toàn lịch sử."""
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

    _act_all = df_pr[df_pr["_active"]]
    risk_total = _risk_metrics(_act_all["DR"], _act_all["DR(VNI)"])
    df_pr["Beta_Total"]        = risk_total["beta"]
    df_pr["Alpha_Total"]       = risk_total["alpha"]
    df_pr["Volatility_Total"]  = risk_total["volatility"]
    df_pr["Correlation_Total"] = risk_total["correlation"]
    return risk_total


# ── XIRR ─────────────────────────────────────────────────────────────────────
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


def _xirr_if_long_enough(cfs: list):
    """XIRR là lãi suất QUY NĂM: danh mục chỉ tồn tại vài ngày thì kết quả (vd -18%/năm cho
    3 ngày) không có ý nghĩa -> None khi khoảng cách dòng tiền đầu-cuối < MIN_XIRR_DAYS."""
    # Bỏ dòng 0 đ (vd E0 đầu năm khi danh mục đang trống): nếu giữ, nó kéo dài khoảng thời gian một cách giả.
    cfs = [(d, amt) for d, amt in cfs if amt]
    if len(cfs) < 2:
        return None
    span = (max(d for d, _ in cfs) - min(d for d, _ in cfs)).days
    if span < MIN_XIRR_DAYS:
        return None
    try:
        return xirr(cfs)
    except Exception:
        return None


def add_xirr(df_pr: pd.DataFrame, cashflows: pd.DataFrame):
    """Thêm XIRR_Year, ProfitYear. Trả về (xirr_total, profit_total)."""
    _cf_parsed = _parsed_cashflows(cashflows)

    # XIRR tổng: toàn bộ D/W (holdings_history.csv) + 1 dòng cuối = E1 hiện tại (dương), ngày mới nhất
    _latest_idx  = df_pr["date"].idxmax()
    _latest_date = df_pr.loc[_latest_idx, "date"].date()
    _latest_e1   = float(df_pr.loc[_latest_idx, "E1"])
    _cfs_total   = _cf_parsed + [(_latest_date, _latest_e1)]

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
        year_df   = df_pr.loc[idx]
        start_idx = year_df["date"].idxmin()
        end_idx   = year_df["date"].idxmax()
        start_dt  = df_pr.loc[start_idx, "date"]
        # Vốn đầu kỳ = E1 của phiên CUỐI năm trước (= E0 của phiên đầu năm), không phải E1 của phiên
        # đầu năm (E1 đó đã gồm dòng tiền D/W của chính phiên đầu năm -> bị tính 2 lần).
        # Tra theo ngày để không phụ thuộc vào thứ tự sắp xếp/index của df_pr.
        prev_df = df_pr.loc[df_pr["date"] < start_dt]
        if not prev_df.empty:
            _prev_idx = prev_df["date"].idxmax()
            e0_date   = df_pr.loc[_prev_idx, "date"].date()
            e0_value  = float(df_pr.loc[_prev_idx, "E1"])
        else:
            e0_date, e0_value = start_dt.date(), 0.0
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
    return xirr_total, profit_total


# ── LỢI SUẤT TỪNG MÃ & VỊ THẾ ────────────────────────────────────────────────
# ── 7e. LỢI SUẤT TỪNG MÃ — CÙNG CÔNG THỨC DR CỦA TOÀN DANH MỤC ───────────────
# DR_mã = (E1 + W - E0 - D - phí) / (E0 + D), tính riêng cho từng mã rồi nhân dồn:
#   return_total = Π(1 + DR_mã) - 1 (toàn lịch sử), return_year = cùng cách trong năm mới nhất.
# Dòng tiền từng mã lấy từ event_manual.csv (BUY -> D, SELL -> W, DIVIDEND -> W ròng sau thuế).
# Quy ước: cổ phiếu thưởng / cổ tức bằng CP ghi tăng số lượng vào NGÀY KHÔNG HƯỞNG QUYỀN (cùng
# ngày giá bị hạ), cổ tức tiền coi như rút về ngay ngày đó, đã trừ thuế -> giá hạ được bù đúng
# phiên, không còn cú lỗ giả. Ngày ghi nhận do phía DNSE (event_manual.py) quyết định.
# Phí lưu ký: DNSE chỉ báo theo TÀI KHOẢN (depositFeeAmount), không có theo mã -> chia cho từng
# mã theo (số cổ phiếu × số ngày giữ) trong kỳ tính phí, rồi tính vào phiên cuối mã còn được giữ.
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


def compute_symbol_returns(df_pr: pd.DataFrame, holdings: pd.DataFrame, codes: list, *,
                           symbol_cashflows: tuple, holdings_hist: pd.DataFrame, dw_trade: dict,
                           opening_qty: pd.Series = None) -> dict:
    """{mã: {"year": r | None, "total": r | None}} — Π(1+DR_mã) bằng công thức DR toàn danh mục."""
    flows, fees, qty_events = symbol_cashflows     # từ dnse_loader.load_symbol_cashflows
    if flows is None:
        return {}
    asc = df_pr.sort_values("date").reset_index()
    idx = asc["index"]
    dates = asc["date"]
    year_last = int(dates.dt.year.max())
    fee_alloc = allocate_custody_fees(fees, holdings_hist, codes, dates)
    opening = opening_qty                             # SL có sẵn từ trước ngày đầu (nếu có)
    out, tot_check = {}, {"D": 0.0, "W": 0.0, "fee": 0.0}
    net_by_day = pd.Series(0.0, index=dates)           # Σ (D - W) theo ngày của mọi mã — để so với phía danh mục
    gains_by_sym = {}
    port_e0 = pd.Series(0.0, index=dates)
    port_e1 = pd.Series(0.0, index=dates)
    port_qty_abs = pd.Series(0.0, index=dates)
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
        gain = e1 + w - base - fee
        dr = (gain / base.where(base > 0)).fillna(0.0)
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
        port_e0 += e0
        port_e1 += e1
        port_qty_abs += pd.Series(np.abs(qty), index=dates)
        gains_by_sym[c] = gain
        cum = (1 + dr).cumprod()
        total = float(cum.iloc[-1] - 1) if (base > 0).any() else None
        in_year = (dates.dt.year == year_last).to_numpy()
        year_r = float((1 + dr[in_year]).prod() - 1) if (base[in_year] > 0).any() else None
        out[c] = {"year": year_r, "total": total, "contrib_year": None, "contrib_total": None}

    # Đóng góp chính xác vào lợi suất danh mục (liên kết kép theo từng phiên):
    #   contrib_{c,t} = gain_{c,t} / port_base_t  =>  Σ_c contrib_{c,t} = DR_t
    #   C_c = Σ_t (Π_{s<t}(1 + DR_s)) * contrib_{c,t}  =>  Σ_c C_c = Π_t(1 + DR_t) - 1 = CR (hoặc YR).
    # Bao gồm cả các mã đã bán hết (qty = 0 ở ngày cuối).
    port_d = net_by_day.clip(lower=0.0)
    port_w = (-net_by_day).clip(lower=0.0)
    port_base = port_e0 + port_d
    no_cap = (port_e1 == 0) & (port_w == 0) & ((port_e0 == 0) | (port_qty_abs == 0))
    active = (port_base > 0) & ~no_cap
    port_gain = sum(gains_by_sym.values(), pd.Series(0.0, index=dates))
    dr_port = (port_gain / port_base.where(active)).fillna(0.0)
    cum_prev_total = (1 + dr_port).cumprod().shift(1).fillna(1.0)
    in_year = (dates.dt.year == year_last).to_numpy()
    cum_prev_year = (1 + dr_port[in_year]).cumprod().shift(1).fillna(1.0)
    base_active = port_base.where(active)
    for c in codes:
        if out[c]["total"] is not None:
            daily_c = (gains_by_sym[c] / base_active).fillna(0.0)
            out[c]["contrib_total"] = float((cum_prev_total * daily_c).sum())
        if out[c]["year"] is not None:
            daily_c_y = (gains_by_sym[c][in_year] / base_active[in_year]).fillna(0.0)
            out[c]["contrib_year"] = float((cum_prev_year * daily_c_y).sum())
    # Đối chiếu dòng tiền từng mã với D/W toàn danh mục (đã bỏ phí).
    # Phía danh mục bù trừ (net) D - W theo từng ngày (mua và bán cùng ngày chỉ còn phần chênh), còn
    # phía từng mã thì D, W giữ riêng. So tổng D và tổng W thô sẽ luôn lệch khi có mua + bán cùng ngày
    # -> cảnh báo giả. Vì vậy so sánh D - W đã bù trừ theo từng ngày ở cả hai phía.
    port_net = pd.Series({day: float(dv) - float(wv) for day, (dv, wv) in dw_trade.items()}, dtype=float)
    diff = net_by_day.sub(port_net, fill_value=0.0)
    bad_days = diff[diff.abs() > 1]
    if not bad_days.empty:
        _all_d = float(sum(v[0] for v in dw_trade.values()))
        _all_w = float(sum(v[1] for v in dw_trade.values()))
        _ex = ", ".join(f"{day:%d/%m/%Y}: {v:+,.0f}" for day, v in bad_days.head(3).items())
        print(f"⚠️  Dòng tiền ròng (D-W) cộng theo mã lệch toàn danh mục ở {len(bad_days)} ngày ({_ex}"
              f"{', …' if len(bad_days) > 3 else ''}); tổng toàn danh mục đã bỏ phí: D={_all_d:,.0f}, W={_all_w:,.0f}"
              f" — kiểm tra event_manual.csv vs holdings_history.csv.")
    return out


# ── 7f. ALLOCATION + POSITION CONTRIBUTION (mục 4) — chỉ tính ngày mới nhất ──
def compute_positions(df_pr: pd.DataFrame, holdings: pd.DataFrame, codes: list, symbol_returns: dict = None, *,
                      dnse_avg: dict, sector_map: dict, sector_default: str) -> dict:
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

    # Bước 2: weight + return_year/return_total + contribution (liên kết kép theo từng phiên từ compute_symbol_returns)
    items = []
    held_syms = set()
    for p in raw_positions:
        sym, qty, price, value = p["symbol"], p["qty"], p["price"], p["value"]
        held_syms.add(sym)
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

        contribution_year  = sr.get("contrib_year")
        contribution_total = sr.get("contrib_total")

        items.append({
            "symbol": sym,
            "sector": sector_map.get(sym, sector_default),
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

    # Các mã đã bán hết (qty <= 0 tại ngày mới nhất) nhưng có đóng góp trong lịch sử/trong năm.
    # Tách riêng `closed_items` để không làm lẫn bảng vị thế đang nắm giữ ở frontend,
    # đồng thời bảo toàn Σ contribution (items + closed_items) == CR / YR.
    closed_items = []
    for sym in codes:
        if sym in held_syms:
            continue
        sr = symbol_returns.get(sym, {})
        if sr.get("contrib_total") is None and sr.get("contrib_year") is None:
            continue
        closed_items.append({
            "symbol": sym,
            "sector": sector_map.get(sym, sector_default),
            "return_year":        safe_num(sr.get("year")),
            "return_total":       safe_num(sr.get("total")),
            "contribution_year":  safe_num(sr.get("contrib_year")),
            "contribution_total": safe_num(sr.get("contrib_total")),
        })

    return {"as_of_date": latest_date.strftime("%Y-%m-%d"), "items": items, "closed_items": closed_items}


def add_period_returns(df_pr: pd.DataFrame) -> None:
    """Thêm MonthYear, MR, Year, YR(VNI). Cột date vào/ra đều là chuỗi dd/mm/yyyy."""
    df_pr["date"] = pd.to_datetime(df_pr["date"], format="%d/%m/%Y")

    df_pr["MonthYear"] = df_pr["date"].dt.to_period("M")
    df_pr["MR"] = df_pr.groupby("MonthYear")["DR+1"].transform(lambda s: s.cumprod().iloc[-1] - 1)

    df_pr["Year"] = df_pr["date"].dt.year
    df_pr["YR(VNI)"] = df_pr.groupby("Year")["DR+1(VNI)"].transform(lambda s: s.cumprod().iloc[-1] - 1)

    df_pr["date"] = df_pr["date"].dt.strftime("%d/%m/%Y")
