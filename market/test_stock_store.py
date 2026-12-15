"""Kiểm thử offline cho stock_store.py:  python market/test_stock_store.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from stock_store import compute_valuation, deaccumulate, merge_fin, merge_prices, empty_px, pick_fields

# 1. merge_prices: hàng cũ nằm ngoài cửa sổ mới được nhân hệ số khi nguồn điều chỉnh lại
old = empty_px()
for d, c in [("2020-01-02", 100), ("2020-01-03", 110), ("2020-01-06", 120)]:
    for k in "ohlc": old[k].append(float(c))
    old["d"].append(d); old["r"].append(float(c)); old["v"].append(1.0)
# nguồn điều chỉnh cổ tức: mọi giá điều chỉnh ×0.5; cửa sổ mới chỉ từ 01-03
new = [["2020-01-03", 55, 55, 55, 55, 110, 1], ["2020-01-06", 60, 60, 60, 60, 120, 1], ["2020-01-07", 62, 62, 62, 62, 124, 1]]
px, info = merge_prices(old, new)
assert px["d"] == ["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"], px["d"]
assert px["c"] == [50.0, 55, 60, 62], px["c"]          # 01-02 được nhân 0.5
assert px["r"][0] == 100.0                               # giá thô không đổi
assert info["added"] == 1 and info["updated"] == 2 and info["rescaled"] == 1

# 2. merge_fin: bootstrap ước lượng, rồi quan sát quý mới / số liệu sửa
base = dict(np=100, eq=1000, mi=0, cap=1e9, rev=500, pbt=120, int=10, da=20, debt=300, cash=100, div=0)
fresh = [dict(y=2025, q=q, **base) for q in (1, 2, 3, 4)]
fin, i = merge_fin([], fresh, "2026-03-01")
assert [r["src"] for r in fin] == ["estimated"] * 4 and fin[0]["seen"] == "2025-05-15"
assert fin[3]["seen"] == "2026-02-14"
fin, i = merge_fin(fin, fresh, "2026-03-02")             # không đổi → không thêm
assert len(fin) == 4 and not i["new_quarters"]
fin, i = merge_fin(fin, fresh + [dict(y=2026, q=1, **{**base, "np": 150})], "2026-05-10")
assert i["new_quarters"] == ["Q1/2026"] and fin[-1]["seen"] == "2026-05-10" and fin[-1]["src"] == "observed"
rev = [dict(y=2026, q=1, **{**base, "np": 140})]
fin, i = merge_fin(fin, fresh + rev, "2026-06-01")
assert i["revised"] == ["Q1/2026"] and len([r for r in fin if (r["y"], r["q"]) == (2026, 1)]) == 2
fin, _ = merge_fin(fin, fresh + rev, "2026-06-02", overrides={(2026, 1): "2026-04-20"})
q1 = [r for r in fin if (r["y"], r["q"]) == (2026, 1)]
assert [r["seen"] for r in q1] == ["2026-04-20", "2026-06-01"] and q1[0]["src"] == "manual", q1

# 3. deaccumulate
ytd = {(2024, 1): 10, (2024, 2): 20, (2024, 3): 30, (2024, 4): 40, (2025, 1): 11, (2025, 2): 22, (2025, 3): 33, (2025, 4): 44}
out, mode = deaccumulate(ytd)
assert mode == "ytd" and out[(2024, 4)] == 10 and out[(2025, 2)] == 11
flat = {(2024, 1): 10, (2024, 2): 10, (2024, 3): 11, (2024, 4): 9, (2025, 1): 10, (2025, 2): 12, (2025, 3): 10, (2025, 4): 10}
assert deaccumulate(flat)[1] == "quarter"
neg = {k: -v for k, v in ytd.items()}
o2, m2 = deaccumulate(neg)
assert m2 == "ytd" and o2[(2025, 3)] == -11

# 4. compute_valuation: đúng thời điểm áp dụng BCTC + giữ giá trị ÂM
px = empty_px()
dates = ["2026-05-08", "2026-05-09", "2026-05-10", "2026-05-11"]
for d in dates:
    for k in "ohlc": px[k].append(20000.0)
    px["d"].append(d); px["r"].append(20000.0); px["v"].append(1.0)
fin = [dict(y=2025, q=q, end=f"2025-{q*3:02d}-28", seen="2025-12-01", src="estimated", **base) for q in (1, 2, 3, 4)]
fin.append(dict(y=2026, q=1, end="2026-03-31", seen="2026-05-10", src="observed", **{**base, "np": -400, "eq": -50}))
v = compute_valuation(px, fin)
sh = 1e9 / 10000
mcap = 20000 * sh
assert v["pe"][0] == round(mcap / 400, 2) and v["pe"][1] == v["pe"][0]    # trước ngày công bố: TTM cũ (4 quý = 400)
ttm_new = 100 * 3 - 400                                                   # Q2+Q3+Q4/2025 + Q1/2026 = -100
assert v["pe"][2] == round(mcap / ttm_new, 2) and v["pe"][2] < 0, v["pe"]   # âm được giữ
assert v["pb"][1] == round(mcap / 1000, 2) and v["pb"][2] == round(mcap / -50, 2) and v["pb"][3] < 0
assert v["ps"][0] == round(mcap / 2000, 2)
ev = mcap + 300 - 100
assert v["evs"][0] == round(ev / 2000, 2) and v["eveb"][0] == round(ev / (4 * 150), 2)
assert v["dy"][0] == 0.0
# thiếu 1 quý trong chuỗi 4 quý → TTM None
v2 = compute_valuation(px, [r for r in fin if (r["y"], r["q"]) != (2025, 3)])
assert v2["pe"][0] is None and v2["pb"][0] is not None
# EV để trống khi không có nợ/tiền (ngân hàng...)
bank = [dict(r, debt=None, cash=None, rev=None) for r in fin]
vb = compute_valuation(px, bank)
assert vb["eveb"][0] is None and vb["evs"][0] is None and vb["ps"][0] is None and vb["pe"][0] is not None

# 5. pick_fields: chỉ giữ dòng cha
m = [{"field": "bsa56", "titleVi": "Vay và nợ thuê tài chính ngắn hạn"},
     {"field": "bsa57", "titleVi": "Vay ngắn hạn", "parent": "bsa56"},
     {"field": "bsa71", "titleVi": "Vay và nợ thuê tài chính dài hạn"}]
assert pick_fields(m, r"^(vay|nợ thuê tài chính).*(ngắn hạn|dài hạn)") == ["bsa56", "bsa71"]
print("ALL STOCK STORE TESTS PASSED")
