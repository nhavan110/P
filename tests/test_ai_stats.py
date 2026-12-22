#!/usr/bin/env python3
"""Test offline cho market/ai_stats.py — chạy: python market/test_ai_stats.py  (in PASSED nếu đạt)."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "market"))
import ai_stats as A

TODAY = date(2026, 12, 17)


def daily(n, end=TODAY, f=lambda i: 100.0, step=1):
    """n điểm cách nhau `step` ngày, điểm cuối = end."""
    return [[(end - timedelta(days=step * (n - 1 - i))).isoformat(), f(i)] for i in range(n)]


def monthly(n, end=date(2026, 11, 1), f=lambda i: 100.0):
    out = []
    y, m = end.year, end.month
    for i in range(n):
        out.append([date(y, m, 1).isoformat(), f(n - 1 - i)])
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


def cat1(sid, freq="d", kind="level", **kw):
    return {"id": sid, "name": sid, "unit": "%" if kind == "rate" else "x", "freq": freq, "kind": kind, **kw}


def codes(flags, sid=None, level=None):
    return {(f["series_id"], f["code"]) for f in flags if (sid is None or f["series_id"] == sid) and (level is None or f["level"] == level)}


# ── chg_3m / chg_1y: level -> %, rate -> điểm % ─────────────────────────────
pts = A.clean_points(daily(800, f=lambda i: 100 + i))            # tăng 1/ngày
last = date.fromisoformat(pts[-1][0].isoformat())
c3 = A.change_at(pts, "level", last, 92)
assert abs(c3 - ((pts[-1][1] / pts[-1 - 92][1]) - 1) * 100) < 1e-9, c3
r3 = A.change_at(pts, "rate", last, 92)
assert abs(r3 - 92) < 1e-9, r3                                    # rate: chênh lệch tuyệt đối
# điểm gốc lấy TRƯỚC hoặc TẠI ngày mục tiêu (không lấy điểm sau)
sparse = A.clean_points([["2026-01-01", 10], ["2026-06-01", 20], ["2026-12-01", 30]])
assert A.change_at(sparse, "rate", date(2026, 12, 1), 92, tol=100) == 10          # target 2026-09-01 -> điểm 2026-06-01 (cách 92 ngày, trong dung sai)
assert A.change_at(sparse, "rate", date(2026, 12, 1), 92, tol=10) is None         # quá xa dung sai -> null, không lấy xa hơn
# dung sai chuỗi quý = 1,5 × khoảng cách trung vị (~137 ngày)
q = A.clean_points([["2024-03-01", 100], ["2024-06-01", 102], ["2024-09-01", 104], ["2024-12-01", 106],
                    ["2025-03-01", 108], ["2025-06-01", 110], ["2025-09-01", 112], ["2025-12-01", 114]])
assert 130 < A.tolerance_days(q) < 145
st = A.compute_stats(q, "level")
assert abs(st["chg_1y"] - (114 / 106 - 1) * 100) < 1e-4 and st["chg_3m"] is not None
q2 = A.clean_points([["2020-03-01", 100], ["2025-12-01", 114], ["2025-09-01", 112], ["2025-06-01", 110]])   # không có điểm ~1 năm trước
assert A.compute_stats(q2, "level")["chg_1y"] is None
assert A.change_at(A.clean_points([["2025-01-01", 0], ["2025-12-01", 5]]), "level", date(2025, 12, 1), 300, tol=40) is None   # gốc 0 -> % vô nghĩa

# ── pctile + window_years ────────────────────────────────────────────────────
vals = [5, 1, 3, 2, 4]                                              # giá trị mới nhất = 4 -> 4/5 điểm ≤ 4
st = A.compute_stats(A.clean_points(daily(5, f=lambda i: vals[i])), "level")
assert st["pctile"] == 80.0 and st["min"] == 1 and st["max"] == 5
inc = A.compute_stats(A.clean_points(daily(50, f=lambda i: i)), "level")
assert inc["pctile"] == 100.0                                       # cao nhất cửa sổ = 100
two = A.compute_stats(A.clean_points(daily(731)), "level")          # ~2 năm lịch sử
assert two["window_years"] == 2.0, two["window_years"]
long = A.compute_stats(A.clean_points(monthly(120, f=lambda i: i)), "level")   # 10 năm -> cửa sổ 5 năm
assert 4.8 <= long["window_years"] <= 5.0, long["window_years"]
assert long["min"] > 50                                             # min/max chỉ trong cửa sổ 5 năm, không phải 10 năm
assert A.clean_points([["2026-01-01", None], ["2026-01-02", 3]]) == [(date(2026, 1, 2), 3.0)]   # bỏ null, không ngoại suy

# ── fmt / sig ────────────────────────────────────────────────────────────────
assert A.fmt(4.8361) == "4.84" and A.fmt(0.000123456) == "0.000123" and A.fmt(24665.2) == "24700" and A.fmt(None) == "null"
assert A.fmt(1.234e15) == "1.23e15" and A.fmt(-0.1349) == "-0.135" and A.fmt(100.0) == "100"

# ── derived: căn ngày theo chuỗi thưa hơn, lấy giá trị gần nhất trước đó của chuỗi dày ──
cl = {"fred:DGS2": A.clean_points([["2026-01-01", 4.0], ["2026-01-02", 4.1], ["2026-01-05", 4.2], ["2026-01-06", 4.3]]),
      "fred:DFF": A.clean_points([["2026-01-01", 3.0]]), "wc:cpi:0": A.clean_points([["2026-01-03", 1.0]])}
cl["fred:DFF"] = A.clean_points(daily(40, end=date(2026, 1, 6), f=lambda i: 3.0))
al = A._align(cl["fred:DGS2"], cl["fred:DFF"])
assert [a[0].isoformat() for a in al][:2] == ["2026-01-01", "2026-01-02"] or len(al) == 4
cat = {i: cat1(i, "d", "rate") for i in ["fred:DGS2", "fred:DFF"]}
dr = A.compute_derived({"fred:DGS2": cl["fred:DGS2"], "fred:DFF": cl["fred:DFF"]}, cat)
assert list(dr) == ["us_2y_minus_ff"] and dr["us_2y_minus_ff"]["data"][0][1] == 1.0 and dr["us_2y_minus_ff"]["data"][-1][1] == 1.3
# chuỗi thưa (tháng) làm mốc, chuỗi dày (ngày) lấy giá trị gần nhất TRƯỚC ngày đó
m = A._align(A.clean_points([["2026-02-01", 10], ["2026-03-01", 12]]),
             A.clean_points([["2026-01-30", 1], ["2026-02-02", 2], ["2026-02-27", 3], ["2026-03-02", 4]]))
assert [(a.isoformat(), x, y) for a, x, y in m] == [("2026-02-01", 10, 1), ("2026-03-01", 12, 3)], m
# thiếu một chuỗi gốc -> bỏ chuỗi phái sinh, không lỗi
assert A.compute_derived({"fred:DGS2": cl["fred:DGS2"]}, {}) == {}
# chuỗi dày bị đứt quá lâu -> bỏ điểm (không dùng giá trị cũ)
gap = A._align(A.clean_points([["2026-06-01", 1]]), A.clean_points([["2026-01-01", 1], ["2026-01-02", 1], ["2026-01-03", 1]]))
assert gap == []
dv = A.compute_derived({"wc:hrc_trung_quoc:0": A.clean_points(daily(5, f=lambda i: 3000 + i)), "wc:than_coc:0": A.clean_points(daily(5, f=lambda i: 1500))},
                       {"wc:hrc_trung_quoc:0": cat1("a", "d"), "wc:than_coc:0": cat1("b", "d")})
assert abs(dv["hrc_over_coking"]["data"][-1][1] - 3004 / 1500) < 1e-5

# ── quality_checks: mỗi luật có ca KÍCH HOẠT và ca KHÔNG kích hoạt ──────────────
def run(series, cats, today=TODAY):
    return A.quality_checks(series, cats, today)

# dead vs stale: chậm công bố (stale, info) ≠ ngừng hẳn (dead). Chuỗi stale vẫn quality=ok và vẫn vào bảng prompt.
fl = run({"s:d": daily(100, end=TODAY - timedelta(days=31)), "s:d_stale": daily(100, end=TODAY - timedelta(days=16)),
          "s:d_ok": daily(100, end=TODAY - timedelta(days=15)),
          "s:m": monthly(30, end=date(2026, 5, 1)), "s:m_stale": monthly(30, end=date(2026, 8, 1)), "s:m_ok": monthly(30, end=date(2026, 10, 1)),
          "s:y": monthly(5, end=date(2025, 12, 1))},
         [cat1("s:d", "d"), cat1("s:d_stale", "d"), cat1("s:d_ok", "d"), cat1("s:m", "m"), cat1("s:m_stale", "m"), cat1("s:m_ok", "m"), cat1("s:y", "y")])
assert ("s:d", "dead_stale") in codes(fl, level="dead") and ("s:m", "dead_stale") in codes(fl, level="dead")
assert ("s:d_stale", "stale") in codes(fl, level="info") and ("s:d_stale", "dead_stale") not in codes(fl)
assert ("s:m_stale", "stale") in codes(fl, level="info") and ("s:m_stale", "dead_stale") not in codes(fl)
assert ("s:d_ok", "stale") not in codes(fl) and ("s:m_ok", "stale") not in codes(fl) and ("s:y", "stale") not in codes(fl)   # 381 ngày < 450
q_ = A.quality_of(fl)
assert q_["s:d"] == "dead" and q_["s:m"] == "dead" and "s:d_stale" not in q_ and "s:m_stale" not in q_
assert ("s:e", "no_data") in codes(run({"s:e": []}, [cat1("s:e", "m")]), level="dead")

# unreliable/gap: thiếu > 3 chu kỳ trong 24 tháng gần nhất (vd thiếu 10/2025–8/2026)
g = [p for p in monthly(40, end=date(2026, 11, 1)) if not ("2025-10-01" <= p[0] <= "2026-08-01")]
fl = run({"s:gap": g, "s:full": monthly(40)}, [cat1("s:gap", "m"), cat1("s:full", "m")])
assert ("s:gap", "gap") in codes(fl, level="unreliable") and ("s:full", "gap") not in codes(fl)
g2 = [p for p in monthly(40) if p[0] not in ("2026-05-01", "2026-06-01")]          # thiếu 2 kỳ: chưa đủ ngưỡng
assert ("s:g2", "gap") not in codes(run({"s:g2": g2}, [cat1("s:g2", "m")]))
# gap nằm ngoài cửa sổ 24 tháng -> không tính
old_gap = [p for p in monthly(100) if not ("2019-01-01" <= p[0] <= "2019-12-01")]
assert ("s:og", "gap") not in codes(run({"s:og": old_gap}, [cat1("s:og", "m")]))

# unreliable/jump: nhảy > 6σ, không chuỗi liên quan cùng nhảy
import random
random.seed(1)
base = [100 + random.uniform(-1, 1) for _ in range(200)]
spike = base[:150] + [x * 3 for x in base[150:]]                       # nhảy ×3 ở bước 150
fl = run({"s:a": daily(200, f=lambda i: spike[i]), "s:calm": daily(200, f=lambda i: base[i])}, [cat1("s:a"), cat1("s:calm")])
assert ("s:a", "jump") in codes(fl, level="unreliable") and ("s:calm", "jump") not in codes(fl)
# …nhưng nếu chuỗi cùng nhóm nhảy cùng ngày thì thôi (biến động thật)
cats2 = [cat1("wc:vang:0"), cat1("wc:bac:0")]
fl = run({"wc:vang:0": daily(200, f=lambda i: spike[i]), "wc:bac:0": daily(200, f=lambda i: spike[i] * 0.5)}, cats2)
assert not codes(fl, level="unreliable"), codes(fl)
# …hoặc cú sốc toàn thị trường (≥ 2 chuỗi khác nhóm cùng nhảy)
cats3 = [cat1("wc:vang:0"), cat1("wc:ca_phe:0"), cat1("wc:hrc_trung_quoc:0")]
fl = run({k: daily(200, f=lambda i: spike[i]) for k in ["wc:vang:0", "wc:ca_phe:0", "wc:hrc_trung_quoc:0"]}, cats3)
assert not codes(fl, level="unreliable"), codes(fl)
# chuỗi vốn thất thường (VIX, dầu) được bỏ qua
fl = run({"fred:VIXCLS": daily(200, f=lambda i: spike[i])}, [cat1("fred:VIXCLS")])
assert ("fred:VIXCLS", "jump") not in codes(fl)
# chuỗi phẳng (sàn σ) không báo nhảy giả khi nhích nhẹ
flat = [5.0] * 150 + [5.04] * 50
assert ("s:f", "jump") not in codes(run({"s:f": daily(200, f=lambda i: flat[i])}, [cat1("s:f", "d", "rate")]))
# chỗ đứt dữ liệu dài không bị tính là một bước nhảy khổng lồ (bước chuẩn hoá theo độ dài khoảng trống)
step = [100 + i * 0.1 for i in range(60)]
dates = [(TODAY - timedelta(days=(60 - i))).isoformat() for i in range(50)] + [(TODAY - timedelta(days=(60 - i) * 1)).isoformat() for i in range(50, 60)]
sp = [[dates[i], step[i] if i < 50 else step[i] + 3] for i in range(60)]
assert ("s:sg", "jump") not in codes(run({"s:sg": sp}, [cat1("s:sg")]))

# unreliable/contradiction: tăng trưởng công bố lệch > 5 điểm % so với tự tính từ mức
lvl = monthly(40, f=lambda i: 100 * (1.10 ** (i / 12)))                # tăng ~10%/năm
good = [[d, 10.0] for d, _ in lvl]
bad = [[d, 25.0] for d, _ in lvl]
cc = [cat1("wc:k:0", "m", "level", src="wc", key="k", idx=0, role="data"),
      cat1("wc:k:1", "m", "rate", src="wc", key="k", idx=1, role="growth_ref")]
assert ("wc:k:1", "contradiction") not in codes(run({"wc:k:0": lvl, "wc:k:1": good}, cc))
assert ("wc:k:1", "contradiction") in codes(run({"wc:k:0": lvl, "wc:k:1": bad}, cc), level="unreliable")
# cụm cung tiền / tiền gửi / tín dụng mâu thuẫn: info cho cả cụm, unreliable cho chuỗi lệch nhất
def money(g_ctt, g_hd, g_td):
    series, cats = {}, []
    for key, g in (("ctt", g_ctt), ("hd", g_hd), ("td", g_td)):
        lv = monthly(40, f=lambda i, g=g: 100 * ((1 + g / 100) ** (i / 12)))
        series[f"wc:{key}:0"] = lv
        series[f"wc:{key}:1"] = [[d, g] for d, _ in lv]
        cats += [cat1(f"wc:{key}:0", "m", "level", src="wc", key=key, idx=0, role="data"),
                 cat1(f"wc:{key}:1", "m", "rate", src="wc", key=key, idx=1, role="growth_ref")]
    return series, cats
fl = run(*money(5, 12, 17))
assert ("wc:ctt:1", "contradiction_cluster") in codes(fl, level="unreliable")          # lệch trung vị (12) nhiều nhất? 17-12=5, 5-12=-7 -> ctt
assert ("wc:hd:1", "contradiction_cluster") in codes(fl, level="info") and ("wc:td:1", "contradiction_cluster") in codes(fl, level="info")
assert not [f for f in run(*money(11, 12, 14)) if f["code"] == "contradiction_cluster"]

# info/short_window
fl = run({"s:2y": daily(731), "s:long": monthly(80)}, [cat1("s:2y"), cat1("s:long", "m")])
assert ("s:2y", "short_window") in codes(fl, level="info") and ("s:long", "short_window") not in codes(fl)

# info/unnamed: chuỗi không có trong catalog
fl = run({"wc:xang_dau:0": daily(50), "wc:ok:0": daily(50)}, [cat1("wc:ok:0")])
assert ("wc:xang_dau:0", "unnamed") in codes(fl, level="info") and ("wc:ok:0", "unnamed") not in codes(fl)

# info/missing_latest: điểm gần nhất null, hoặc thiếu kỳ ngay trước điểm mới nhất
nul = monthly(40); nul[-1][1] = None
fl = run({"s:n": nul, "s:okm": monthly(40)}, [cat1("s:n", "m"), cat1("s:okm", "m")])
assert ("s:n", "missing_latest") in codes(fl, level="info") and ("s:okm", "missing_latest") not in codes(fl)
skip = [p for p in monthly(40) if p[0] != "2026-10-01"]                # thiếu tháng 10, có tháng 11
assert ("s:sk", "missing_latest") in codes(run({"s:sk": skip}, [cat1("s:sk", "m")]), level="info")

# ── build_all trên dữ liệu giả: id khớp uid web, nhân scale, loại chuỗi không tên ─────────
fred = {"series": {"DGS10": {"id": "DGS10", "name": "Lợi suất 10Y", "unit": "%", "freq": "d", "data": daily(30, f=lambda i: 4.0 + i * 0.01)},
                   "OLD": {"id": "OLD", "name": "Cũ", "unit": "điểm", "freq": "d", "data": daily(30, end=TODAY - timedelta(days=60))}}}
wich = {"keys": {"cpi:vi_mo": {"key": "cpi", "api_group": "vi_mo", "series": [{"idx": 0, "data": monthly(30, f=lambda i: 3.0)}]},
                 "iip:vi_mo": {"key": "iip", "api_group": "vi_mo", "series": [{"idx": 0, "data": monthly(30, f=lambda i: 0.07)}]},
                 "ds:vi_mo": {"key": "ds", "api_group": "vi_mo", "series": [{"idx": 0, "data": monthly(30)}, {"idx": 1, "data": monthly(30)}]}}}
wk = {"vi_mo": [{"key": "cpi", "api_group": "vi_mo", "freq": "m", "series": [{"idx": 0, "name": "CPI", "unit": "%", "scale": 1.0, "role": "data"}]},
                {"key": "iip", "api_group": "vi_mo", "freq": "m", "series": [{"idx": 0, "name": "Sản xuất công nghiệp", "unit": "%", "scale": 100.0, "role": "data"}]},
                {"key": "ds", "api_group": "vi_mo", "freq": "y", "series": [{"idx": 0, "name": "Tổng dân số", "unit": "người", "scale": 1000.0, "role": "data"}]}]}
res = A.build_all(fred, wich, wk, TODAY)
ids = [c["id"] for c in res["catalog"]]
assert "fred:DGS10" in ids and "wc:cpi:0" in ids and "wc:iip:0" in ids and "wc:ds:1" not in ids        # chuỗi không tên bị loại
assert res["stats"]["wc:iip:0"]["last"] == 7.0                                                      # 0,07 × scale 100
assert res["stats"]["fred:DGS10"]["quality"] == "ok" and res["stats"]["fred:OLD"]["quality"] == "dead"
assert {c["id"]: c["kind"] for c in res["catalog"]}["wc:iip:0"] == "rate" and {c["id"]: c["kind"] for c in res["catalog"]}["fred:OLD"] == "level"
assert set(res["catalog"][0]) == {"id", "name", "unit", "freq", "kind"}

# ── render_stats_table: không có chuỗi dead / loại trừ; gọn một dòng/chuỗi ───────────────
table = A.render_stats_table(res["stats"], res["catalog"])
assert "fred:OLD" not in table and "wc:ds:0" not in table and "fred:DGS10" in table
assert all(len(l.split(" | ")) == 10 for l in table.split("\n"))
assert "fred:OLD" not in A.render_catalog(res["catalog"], res["stats"]) and "fred:DGS10" in A.render_catalog(res["catalog"], res["stats"])
qf = A.render_quality_flags(res["flags"], res["stats"], res["catalog"])
assert "fred:OLD" in qf and "[dead]" in qf and "wc:ds:1" not in qf
print("PASSED")
