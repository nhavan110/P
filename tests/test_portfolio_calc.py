"""Kiểm thử HỒI QUY phần tính toán của update_portfolio.py:  python market/test_portfolio_calc.py  (offline, không gọi API).

Dựng danh mục giả lập 2 mã qua 2 năm (mua, mua thêm, bán một phần, cổ tức tiền, thưởng cổ phiếu 20%, phí lưu ký, bán hết),
chạy ĐÚNG mã nguồn update_portfolio.py (chỉ thay 2 lệnh gọi API bằng giá giả lập) rồi đối chiếu với một phép tính ĐỘC LẬP
viết lại từ sổ sự kiện: giá trị danh mục, DR/CR (TWR), lợi nhuận tuyệt đối, XIRR tổng + từng năm, Sharpe, Beta, ProfitYear."""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "portfolio"))     # dnse_loader / metrics / excel_export: mã được exec từ thư mục tạm nên phải chỉ đường
tmp = Path(tempfile.mkdtemp())
(tmp / "data" / "dnse").mkdir(parents=True)

# ───── 1. Kịch bản giả lập ─────
rng = np.random.default_rng(7)
days = pd.bdate_range("2025-10-01", "2026-04-30")
n = len(days)
walk = lambda p0, vol: p0 * np.exp(np.cumsum(rng.normal(0, vol, n)))      # noqa: E731
pa, pb_adj, vni = np.round(walk(20000, .015), -1), walk(50000, .012), np.round(walk(1200, .008), 2)
ex_cash, ex_bonus = pd.Timestamp("2026-02-19"), pd.Timestamp("2026-03-10")
pb = pb_adj.copy()
pb[days >= ex_cash] -= 500          # giá thô tụt đúng ngày không hưởng quyền cổ tức tiền 500đ/cp
pb[days >= ex_bonus] /= 1.2         # và tụt /1.2 ngày không hưởng quyền thưởng 20%
px = pd.DataFrame({"A": pa, "B": np.round(pb, -1), "VNINDEX": vni}, index=days)
P = lambda s, d: float(px.loc[pd.Timestamp(d), s])                       # noqa: E731

ev = []     # date, object, event, quantity, deposit, withdraw


def buy(d, s, q):
    g = q * P(s, d); ev.append((d, s, "BUY", q, g + round(g * .0015), 0.0))


def sell(d, s, q):
    g = q * P(s, d); ev.append((d, s, "SELL", -q, 0.0, -(g - round(g * .0015) - round(g * .001))))


buy("2025-10-02", "A", 1000); buy("2025-10-09", "B", 800); buy("2025-11-14", "A", 500); sell("2025-12-22", "A", 600)
ev.append(("2026-02-23", "B", "DIVIDEND", 0, round(500 * 800 * .95), 0.0))      # nhận tiền ròng thuế, sau ngày không hưởng quyền
ev.append(("2026-03-10", "B", "SPLIT", 160, 0.0, 0.0))                          # thưởng 20% ghi tăng SL đúng ngày không hưởng quyền
ev.append(("2025-12-31", "FEE", "PAY", 0, 9000.0, 0.0)); ev.append(("2026-03-31", "FEE", "PAY", 0, 12000.0, 0.0))
buy("2026-03-18", "A", 300); sell("2026-04-15", "B", 960); sell("2026-04-22", "A", 1200)
ev.sort(key=lambda r: r[0])

qa = qb = 0
rows = {}
for d, s, e, q, dep, wd in ev:
    r = rows.setdefault(d, {"net": 0.0})
    qa, qb = qa + (q if s == "A" else 0), qb + (q if s == "B" else 0)
    r["A"], r["B"] = qa, qb
    r["net"] += (-dep if e == "DIVIDEND" else dep) + wd           # D ròng = mua + phí - bán - cổ tức nhận
hh = pd.DataFrame([{"date": pd.Timestamp(d).strftime("%d/%m/%Y"), "A": r["A"], "B": r["B"], "D": float(max(r["net"], 0)), "W": float(max(-r["net"], 0))}
                   for d, r in sorted(rows.items(), reverse=True)])
hh.to_csv(tmp / "data/dnse/holdings_history.csv", index=False)
pd.DataFrame([{"date": d, "object": s, "event": e, "quantity": q, "price/amount": 0, "buying/selling fee": 0, "selling tax": 0,
               "tranfer fee": 0, "deposit": dep, "withdraw": wd, "note": ""} for d, s, e, q, dep, wd in ev]
             ).to_csv(tmp / "data/dnse/event_manual.csv", index=False, encoding="utf-8-sig")
pd.DataFrame(columns=["vị thế", "Khối lượng cộng dồn", "Giá vốn trung bình"]).to_csv(tmp / "data/dnse/positions.csv", index=False, encoding="utf-8-sig")
out = px.reset_index(names="date"); out["date"] = out["date"].dt.strftime("%d/%m/%Y"); out.to_csv(tmp / "data/price_history.csv", index=False)

# ───── 2. Chạy update_portfolio.py thật (chỉ thay lệnh gọi API bằng giá từ price_history.csv) ─────
src = (ROOT / "portfolio" / "update_portfolio.py").read_text(encoding="utf-8")
for old, new in [
    ("df_prices = fetch_stock_prices(stock_codes)",
     '_raw = pd.read_csv(PRICE_HISTORY_FILE); _raw["date"] = pd.to_datetime(_raw["date"], format="%d/%m/%Y"); df_prices = _raw[["date", *stock_codes]].copy()'),
    ("df_vni = fetch_vnindex(VNI_START)", 'df_vni = _raw[["date", "VNINDEX"]].dropna().copy()'),
    ("if _now_vn.weekday() < 5 and (_now_vn.hour, _now_vn.minute) < (15, 15):", "if False:"),     # bỏ guard giữa phiên (phụ thuộc đồng hồ)
]:
    assert old in src, f"update_portfolio.py đã đổi, cập nhật test: {old!r}"
    src = src.replace(old, new)
g = {"__file__": str(tmp / "portfolio" / "update_portfolio.py"), "__name__": "__main__"}
log = io.StringIO()
with contextlib.redirect_stdout(log):
    exec(compile(src, str(tmp / "portfolio" / "update_portfolio.py"), "exec"), g)
assert "⚠️" not in log.getvalue() and "❌" not in log.getvalue(), log.getvalue()

js = json.loads((tmp / "data/data.json").read_text(encoding="utf-8"))
H = pd.DataFrame(js["history"]); H["date"] = pd.to_datetime(H["date"]); H = H.set_index("date"); S = js["summary"]

# ───── 3. Tính ĐỘC LẬP từ sổ sự kiện ─────
qty = {s: pd.Series(0.0, index=days) for s in "AB"}
for d, s, e, q, dep, wd in ev:
    if s in qty:
        qty[s][days >= pd.Timestamp(d)] += q
V = sum(qty[s] * px[s] for s in "AB")
cin, cout, fee = (pd.Series(0.0, index=days) for _ in range(3))
for d, s, e, q, dep, wd in ev:
    d = pd.Timestamp(d)
    if s == "FEE": fee[d] += dep
    elif e == "BUY": cin[d] += dep
    elif e == "SELL": cout[d] += -wd
    elif e == "DIVIDEND": cout[d] += dep
net = cin - cout
base = V.shift(1).fillna(0) + net.clip(lower=0)
dr = ((V + (-net).clip(lower=0) - base - fee) / base.where(base > 0)).fillna(0)
Hd = H.reindex(days)
first = H.index[0]
m = days >= first
assert np.allclose(V[m].values, Hd["E1"][m].values), "E1 (giá trị danh mục) lệch"
assert np.abs(dr[m].values - Hd["DR"][m].values).max() < 1e-9, "DR theo phiên lệch"
cr = float((1 + dr[m]).prod() - 1)
assert abs(cr - H["CR"].iloc[-1]) < 1e-9, (cr, H["CR"].iloc[-1])

profit = float(V.iloc[-1] + cout.sum() - cin.sum() - fee.sum())
assert abs(profit - S["profit_total"]) < 1, (profit, S["profit_total"])
assert abs(S["fees_total"] - fee.sum()) < 1
py = H.groupby(H.index.year)["ProfitYear"].first()
assert abs(py.sum() - S["profit_total"]) < 1, "ProfitYear các năm phải cộng đúng bằng lợi nhuận tổng"


def xirr_ref(cfs):                                  # chia đôi: độc lập với newton/brentq của P
    t0 = cfs[0][0]
    f = lambda r: sum(a / (1 + r) ** ((d - t0).days / 365) for d, a in cfs)       # noqa: E731
    lo, hi = -0.95, 50.0
    for _ in range(300):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if f(lo) * f(mid) <= 0 else (mid, hi)
    return mid


flow = lambda d: -(cin[d] - cout[d]) - fee[d]                                          # noqa: E731
cfs = [(d, flow(d)) for d in days if flow(d)] + [(days[-1], V.iloc[-1])]
assert abs(xirr_ref(cfs) - S["xirr_total"]) < 1e-6, (xirr_ref(cfs), S["xirr_total"])
for y in sorted(set(days.year)):
    yd = days[days.year == y]
    prev = days[days < yd[0]]
    cf = ([(prev[-1], -V[prev[-1]])] if len(prev) else []) + [(d, flow(d)) for d in yd if flow(d)] + [(yd[-1], V[yd[-1]])]
    got = H.loc[H.index.year == y, "XIRR_Year"].iloc[0]
    assert abs(xirr_ref(cf) - got) < 1e-6, (y, xirr_ref(cf), got)

act = base > 0
r = dr[act & m]
rv = px["VNINDEX"].pct_change().fillna(0)
rv[days == first] = px["VNINDEX"][first] / px["VNINDEX"][days[days < first][-1]] - 1       # mốc 0% = đóng cửa phiên liền trước phiên đầu
rv = rv[act & m]
cagr = (1 + r).prod() ** (252 / len(r)) - 1
assert abs((cagr - .04) / (r.std(ddof=0) * np.sqrt(252)) - S["sharpe_total"]) < 1e-6
assert abs(((r - r.mean()) * (rv - rv.mean())).mean() / ((rv - rv.mean()) ** 2).mean() - S["beta_total"]) < 1e-6

# Thưởng cổ phiếu phải TRUNG TÍNH: lợi suất mã B (từ sổ sự kiện) không được dính cú rơi giá thô -17% ngày không hưởng quyền
sr = g["symbol_returns"]["B"]["total"]
eb, wb = qty["B"] * px["B"], pd.Series(0.0, index=days)
db = pd.Series(0.0, index=days)
for d, s, e, q, dep, wd in ev:
    if s == "B":
        d = pd.Timestamp(d)
        if e == "BUY": db[d] += dep
        elif e == "SELL": wb[d] += -wd
        elif e == "DIVIDEND": wb[d] += dep
bb = eb.shift(1).fillna(0) + db
drb = ((eb + wb - bb) / bb.where(bb > 0)).fillna(0)
assert abs(float((1 + drb[m]).prod() - 1) - sr) < 0.003, (float((1 + drb[m]).prod() - 1), sr)     # chênh lệch chỉ là phần phí lưu ký chia theo mã

# Đóng góp theo mã (bao gồm cả mã đã bán hết ở closed_items) phải cộng đúng bằng CR và YR
pos_data = js["positions"]
all_contribs = pos_data["items"] + pos_data.get("closed_items", [])
assert len(all_contribs) == 2 and pos_data["items"] == [], pos_data   # kịch bản này bán hết cả A lẫn B
sum_ct = sum(it["contribution_total"] for it in all_contribs)
sum_cy = sum(it["contribution_year"] for it in all_contribs)
last_year = int(H.index.year.max())
yr_expected = float((1 + H.loc[H.index.year == last_year, "DR"]).prod() - 1)
assert abs(sum_ct - H["CR"].iloc[-1]) < 1e-6, (sum_ct, H["CR"].iloc[-1])
assert abs(sum_cy - yr_expected) < 1e-6, (sum_cy, yr_expected)

# add_xirr phải trả cùng kết quả dù df_pr bị đảo thứ tự / xáo index (tra E0 theo ngày, không dùng start_idx + 1)
from metrics import add_xirr as _add_xirr
_df_base = g["df_pr"].copy()
_df_base["date"] = pd.to_datetime(_df_base["date"], format="%d/%m/%Y")
_df_base["Year_tmp"] = _df_base["date"].dt.year
_df_shuf = _df_base.sample(frac=1.0, random_state=42).copy()
_df_shuf.index = _df_shuf.index * 10 + 3
_xt1, _pt1 = _add_xirr(_df_base, g["cashflows"])
_xt2, _pt2 = _add_xirr(_df_shuf, g["cashflows"])
assert abs(_xt1 - _xt2) < 1e-9 and abs(_pt1 - _pt2) < 1e-6
for _y in _df_base["Year_tmp"].unique():
    _py1 = _df_base.loc[_df_base["Year_tmp"] == _y, "ProfitYear"].iloc[0]
    _py2 = _df_shuf.loc[_df_shuf["Year_tmp"] == _y, "ProfitYear"].iloc[0]
    assert abs(_py1 - _py2) < 1e-6, (_y, _py1, _py2)
    _xy1 = _df_base.loc[_df_base["Year_tmp"] == _y, "XIRR_Year"].iloc[0]
    _xy2 = _df_shuf.loc[_df_shuf["Year_tmp"] == _y, "XIRR_Year"].iloc[0]
    assert abs(_xy1 - _xy2) < 1e-9, (_y, _xy1, _xy2)
assert abs(float(g["df_pr"].loc[g["df_pr"]["Year"] == last_year, "ProfitYear"].iloc[0]) - float(H.loc[H.index.year == last_year, "ProfitYear"].iloc[0])) < 1e-6
print("ALL PORTFOLIO CALC TESTS PASSED")
