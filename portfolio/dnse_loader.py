"""Đọc & chuẩn hoá dữ liệu DNSE (data/dnse/): holdings_history.csv, positions.csv, event_manual.csv.

Module không tự định nghĩa đường dẫn dữ liệu: nơi gọi (update_portfolio.py) truyền vào."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

NON_SYMBOL_COLS = {"date", "D", "W"}   # các cột còn lại của holdings_history.csv đều là mã CK
EV_BUY, EV_SELL, EV_DIV, EV_SPLIT = "BUY", "SELL", "DIVIDEND", "SPLIT"


def _parse_event_dates(series: pd.Series) -> pd.Series:
    """Parse ngày trong event_manual.csv rõ ràng: chấp nhận YYYY-MM-DD hoặc DD/MM/YYYY (kèm giờ tuỳ ý), không suy đoán mm/dd/yyyy."""
    s = series.astype(str).str.strip().str.split().str[0].str[:10]
    iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    dmy = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
    out = iso.fillna(dmy)
    bad = series[out.isna() & series.notna()].astype(str).str.strip()
    bad = bad[bad != ""]
    if len(bad):
        print(f"⚠️  event_manual.csv: không đọc được ngày {bad.unique()[:3].tolist()} — các dòng này bị bỏ qua.")
    return out


def _parse_event_date(val):
    return _parse_event_dates(pd.Series([val])).iloc[0]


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
    df = df.drop_duplicates()          # dòng lặp y hệt: vô hại
    _dup = df.loc[df["date"].duplicated(), "date"]
    if len(_dup):                      # cùng ngày khác số: không đoán được dòng đúng -> dừng, giữ dữ liệu cũ
        print(f"❌ holdings_history.csv có nhiều dòng KHÁC NHAU cùng ngày {sorted({f'{d:%d/%m/%Y}' for d in _dup})} — "
              "sửa ở máy DNSE rồi đẩy lại.")
        sys.exit(1)
    df = df.sort_values("date").reset_index(drop=True)
    return df, codes


def next_trading_day(d, trading_days):
    """Phiên giao dịch đầu tiên >= ngày d (D/W rơi vào ngày nghỉ được dồn sang phiên kế tiếp).
    trading_days: mảng datetime64 tăng dần."""
    i = np.searchsorted(trading_days, np.datetime64(d), side="left")
    return pd.Timestamp(trading_days[i]) if i < len(trading_days) else None


def holdings_by_session(df_pr: pd.DataFrame, holdings_hist: pd.DataFrame, stock_codes: list) -> pd.DataFrame:
    """Số lượng từng mã theo phiên (cùng index với df_pr): lấy dòng gần nhất <= ngày đó."""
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
    return holdings


def collect_dw(holdings_hist: pd.DataFrame, trading_days) -> dict:
    """{phiên: [D, W]} từ holdings_history.csv; mỗi dòng gán vào phiên đầu tiên >= ngày dòng đó."""
    _dw = {}   # phiên -> [D, W]
    _unmapped = []
    for _, r in holdings_hist.iterrows():
        if not (r["D"] or r["W"]):
            continue
        day = next_trading_day(r["date"], trading_days)
        if day is None:
            _unmapped.append(r["date"].strftime("%d/%m/%Y"))
            continue
        slot = _dw.setdefault(day, [0.0, 0.0])
        slot[0] += float(r["D"])
        slot[1] += float(r["W"])
    if _unmapped:
        print(f"⚠️  D/W ở các ngày chưa có phiên giao dịch (chưa có giá): {_unmapped} — chưa được tính.")
    return _dw


# ── 5d. PHÍ LƯU KÝ / DỊCH VỤ TÀI KHOẢN (object = FEE trong event_manual.csv) ──
# Phí vẫn nằm trong D (nạp thêm tiền để trả phí) nên XIRR / ProfitYear / profit_total
# đã tính đúng. Nhưng phí là CHI PHÍ chứ không phải vốn mua cổ phiếu, nên khi tính
# DR phải tách nó khỏi D: không đưa vào mẫu số vốn, mà trừ thẳng vào lãi/lỗ.
def load_fee_by_session(path: Path, trading_days) -> dict:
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
        dt = _parse_event_date(r["date"])
        if pd.isna(amt) or pd.isna(dt) or not amt:
            continue
        day = next_trading_day(dt, trading_days)
        if day is not None:
            out[day] = out.get(day, 0.0) + float(amt)
    return out


def split_fees(dw: dict, fee_by_session: dict) -> dict:
    """D/W thuộc về giao dịch, đã tách phí: {phiên: [D_gd, W_gd]}."""
    # Dòng tiền thuộc về giao dịch (đã bỏ phí): T = D - W - phí; T > 0 mua ròng, T < 0 bán/cổ tức ròng.
    _dw_trade = {}
    for _day, (_d, _w) in dw.items():
        _t = round(_d - _w - fee_by_session.get(_day, 0.0))
        _dw_trade[_day] = [max(_t, 0.0), max(-_t, 0.0)]
    return _dw_trade


def first_day_qty_delta(path: Path, codes: list, first_day, trading_days):
    """{mã: biến động SL trong phiên đầu} từ event_manual.csv; None nếu không có/không đọc được."""
    if not path.exists():
        return None
    try:
        ev = pd.read_csv(path, encoding="utf-8-sig")
        ev.columns = [str(c).strip() for c in ev.columns]
        if not {"date", "object", "quantity"}.issubset(ev.columns):
            return None
        ev["date"] = _parse_event_dates(ev["date"])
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
        if next_trading_day(r["date"], trading_days) == first_day:
            out[sym] += float(r["quantity"])
    return out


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


def load_symbol_cashflows(path: Path, codes: list, trading_days):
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
    ev["date"] = _parse_event_dates(ev["date"])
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
        day = next_trading_day(r["date"], trading_days)
        if day is None:
            continue
        slot = flows[obj].setdefault(day, [0.0, 0.0])
        if evt == EV_BUY:
            slot[0] += float(r["deposit"])
        elif evt == EV_SELL:
            slot[1] += -float(r["withdraw"])
        elif evt == EV_DIV:
            slot[1] += float(r["deposit"])
            qty_events[obj].add(day)
        elif evt == EV_SPLIT:
            qty_events[obj].add(day)
    return flows, fees, qty_events


def load_trades(path: Path) -> list:
    """Danh sách giao dịch BUY/SELL từ event_manual.csv (date, symbol, side, qty, price gốc)."""
    if not path.exists():
        return []
    ev = pd.read_csv(path, encoding="utf-8-sig")
    ev.columns = [str(c).strip() for c in ev.columns]
    need = {"date", "object", "event", "quantity", "price/amount"}
    if not need <= set(ev.columns):
        return []
    ev["date"] = _parse_event_dates(ev["date"])
    ev["quantity"] = pd.to_numeric(ev["quantity"], errors="coerce")
    ev["price/amount"] = pd.to_numeric(ev["price/amount"], errors="coerce")
    out = []
    for _, r in ev.iterrows():
        if pd.isna(r["date"]) or pd.isna(r["quantity"]) or pd.isna(r["price/amount"]):
            continue
        evt = str(r["event"]).strip().upper()
        if evt not in (EV_BUY, EV_SELL):
            continue
        sym = str(r["object"]).strip().upper()
        if not sym or sym == "FEE":
            continue
        qty = abs(float(r["quantity"]))
        price = float(r["price/amount"])
        if qty <= 0 or price <= 0:
            continue
        out.append({
            "date": r["date"].strftime("%Y-%m-%d"),
            "symbol": sym,
            "side": "B" if evt == EV_BUY else "S",
            "qty": int(qty) if qty.is_integer() else qty,
            "price": int(price) if price.is_integer() else round(price, 2),
        })
    out.sort(key=lambda x: (x["date"], x["symbol"], x["side"]))
    return out
