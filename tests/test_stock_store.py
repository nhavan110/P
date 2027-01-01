"""Kiểm thử offline cho stock_store.py:  python market/test_stock_store.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "market"))
import stock_store as ss
from stock_store import check_events_vs_prices, dividend_events_from_source, dividend_label, free_issue_candidates, is_free_issue, merge_events, parse_event, compute_dividend_events, compute_valuation, detect_adjustments, share_schedule, shares_at, deaccumulate, merge_fin, merge_prices, empty_px, pick_fields, valid_pub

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
v = compute_valuation(px, fin, events=[])
sh = 1e9 / 10000
mcap = 20000 * sh
assert v["pe"][0] == round(mcap / 400, 2) and v["pe"][1] == v["pe"][0]    # trước ngày công bố: TTM cũ (4 quý = 400)
ttm_new = 100 * 3 - 400                                                   # Q2+Q3+Q4/2025 + Q1/2026 = -100
assert v["pe"][2] == round(mcap / ttm_new, 2) and v["pe"][2] < 0, v["pe"]   # âm được giữ
assert v["pb"][1] == round(mcap / 1000, 2) and v["pb"][2] == round(mcap / -50, 2) and v["pb"][3] < 0
assert v["ps"][0] == round(mcap / 2000, 2)
ev = mcap + 300 - 100
assert v["evs"][0] == round(ev / 2000, 2) and v["eveb"][0] == round(ev / (4 * 150), 2)
assert v["dy"][0] == 0.0                                                  # có lịch sự kiện (rỗng) → chưa chia đợt nào = 0
assert compute_valuation(px, fin)["dy"] == [None] * 4                      # CHƯA có lịch sự kiện → null, không suy từ BCTC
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

# 6. KHÔNG suy đoán: thiếu lịch sự kiện của nguồn thì không có điểm cổ tức, số cp áp từ cuối quý; detect_adjustments chỉ còn để đối chiếu
def mkpx(rows):
    """rows: [(date, raw, adj)]"""
    q = empty_px()
    for d, r, c in rows:
        for k in "ohlc": q[k].append(float(c))
        q["d"].append(d); q["r"].append(float(r)); q["v"].append(1.0)
    return q

def mkfin(y, qn, cap, div, seen):
    return dict(y=y, q=qn, end="", seen=seen, src="observed", np=100, eq=1000, mi=0, cap=cap, rev=500, pbt=120, int=10, da=20, debt=0, cash=0, div=div)

# cổ tức tiền mặt 5%: giá thô 100 → 95 vào 2025-06-20; giá điều chỉnh các ngày trước ×0.95
rows = [(f"2025-06-{d:02d}", 100.0, 95.0) for d in (16, 17, 18, 19)] + [(f"2025-06-{d:02d}", 95.0, 95.0) for d in (20, 23, 24, 25, 26, 27, 30)] \
     + [("2025-09-30", 95.0, 95.0), ("2025-12-31", 95.0, 95.0)]
pxe = mkpx(rows)
adj = detect_adjustments(pxe)
assert [(a["d"], round(a["rho"], 4)) for a in adj] == [("2025-06-20", 0.95)], adj
CAP = 1e6 * 10000
fe = [mkfin(2025, 1, CAP, 0, "2025-05-01"), mkfin(2025, 2, CAP, 5e6, "2025-08-01")]      # BCTC có khoản chi cổ tức 5 triệu và giá có bước nhảy → trước đây bị "ghép" thành 1 đợt
assert compute_dividend_events(pxe, fe) == [] and compute_dividend_events(pxe, fe, events=None) == []   # không có lịch nguồn → rỗng
assert compute_valuation(pxe, fe)["dy"] == [None] * len(rows)

# cổ phiếu thưởng 20% nhưng KHÔNG có sự kiện nguồn: không đoán ngày GDKHQ từ giá → số cp áp từ cuối quý có vốn góp mới
rows = [(f"2025-05-{d:02d}", 100.0, 100.0 / 1.2) for d in (12, 13, 14)] + [(f"2025-05-{d:02d}", 100.0 / 1.2, 100.0 / 1.2) for d in (15, 16, 19)] \
     + [("2025-06-30", 100.0 / 1.2, 100.0 / 1.2)]
pxs = mkpx(rows)
fs = [mkfin(2025, 1, 1e6 * 10000, 0, "2025-04-01"), mkfin(2025, 2, 1.2e6 * 10000, 0, "2025-08-01")]
assert [(x["d"], x["ex"]) for x in share_schedule(pxs, fs)] == [("2025-03-31", False), ("2025-06-30", False)]
assert [(x["d"], x["ex"]) for x in share_schedule(pxs, fs, events=[])] == [("2025-03-31", False), ("2025-06-30", False)]

# 6b. valid_pub + merge_fin dùng publicDate thật của nguồn
assert valid_pub((2025, 1), "2025-04-18T00:00:00", "2026-01-01") == "2025-04-18"
assert valid_pub((2025, 1), "2025-03-20", "2026-01-01") is None            # trước cuối quý
assert valid_pub((2025, 1), "2026-04-18", "2026-12-01") is None            # quá cuối quý + 200 ngày (nguồn có thể đã cập nhật lại khi sửa BCTC)
assert valid_pub((2025, 4), "2026-03-01", "2026-02-01") is None            # tương lai
assert valid_pub((2025, 1), None, "2026-01-01") is None and valid_pub((2025, 1), "abc", "2026-01-01") is None
fresh = [dict(y=2025, q=q, pub=p, **base) for q, p in ((1, "2025-04-20T00:00:00"), (2, "2025-07-25"), (3, None), (4, "2026-02-10"))]
fin, i = merge_fin([], fresh, "2026-03-01")
assert [(r["seen"], r["src"]) for r in fin] == [("2025-04-20", "source"), ("2025-07-25", "source"), ("2025-11-14", "estimated"), ("2026-01-30", "estimated")], fin
assert "pub" not in fin[0]
# dữ liệu đã lưu có src = 'source' nhưng muộn hơn hạn quý (vd Q2 soát xét 22/08) được tự cắt về cuối quý + 30 ngày (30/07) và đánh dấu estimated; nhập tay vẫn thắng
late_saved = [dict(y=2026, q=2, end="2026-06-30", seen="2026-08-22", src="source", **base)]
fixed_late, _ = merge_fin(late_saved, [], "2026-12-01")
assert [(r["seen"], r["src"]) for r in fixed_late] == [("2026-07-30", "estimated")], fixed_late
manual_late, _ = merge_fin(late_saved, [], "2026-12-01", overrides={(2026, 2): "2026-08-15"})
assert [(r["seen"], r["src"]) for r in manual_late] == [("2026-08-15", "manual")], manual_late
# dữ liệu đã lưu ở dạng ước lượng được nâng lên ngày công bố thật; quý 3 vẫn ước lượng; bản sửa đổi sau đó không bị kéo về trước ngày công bố
old_est, _ = merge_fin([], [dict(y=2025, q=q, **base) for q in (1, 2, 3, 4)], "2026-03-01")
old_est, _ = merge_fin(old_est, [dict(y=2025, q=1, **{**base, "np": 90})], "2025-12-01")        # bản sửa Q1 thấy ngày 2025-12-01
fresh_now = [dict(r, **({"np": 90} if r["q"] == 1 else {})) for r in fresh]                   # nguồn hiện trả số Q1 đã sửa (np=90), khớp bản mới nhất đã lưu
up, i = merge_fin(old_est, fresh_now, "2026-03-02")
assert i["dated_from_source"] == ["Q1/2025", "Q2/2025", "Q4/2025"] and not i["revised"] and not i["new_quarters"], i
assert [(r["seen"], r["src"]) for r in up if (r["y"], r["q"]) == (2025, 1)] == [("2025-04-20", "source"), ("2025-12-01", "observed")], up
# ngày bot thấy sớm hơn ngày nguồn thì giữ; nhập tay luôn thắng
keep, _ = merge_fin([dict(y=2025, q=2, end="2025-06-30", seen="2025-07-01", src="observed", **base)], [dict(y=2025, q=2, pub="2025-07-25", **base)], "2026-03-01")
assert keep[0]["seen"] == "2025-07-01" and keep[0]["src"] == "observed"
man, _ = merge_fin([], fresh, "2026-03-01", overrides={(2025, 1): "2025-04-10"})
assert (man[0]["seen"], man[0]["src"]) == ("2025-04-10", "manual")
# quý mới xuất hiện khi đã theo dõi: có publicDate hợp lệ → dùng ngày đó; không → ngày bot thấy
n1, i1 = merge_fin(fin, fresh + [dict(y=2026, q=1, pub="2026-04-22", **base)], "2026-04-25")
assert [(r["seen"], r["src"]) for r in n1 if (r["y"], r["q"]) == (2026, 1)] == [("2026-04-22", "source")]
n2, _ = merge_fin(fin, fresh + [dict(y=2026, q=1, **base)], "2026-04-25")
assert [(r["seen"], r["src"]) for r in n2 if (r["y"], r["q"]) == (2026, 1)] == [("2026-04-25", "observed")]


# 7. Sự kiện quyền lấy từ nguồn (Vietcap IQ v1/events) — mẫu bản ghi thật trích từ test của dlck-vn
FPT_DIV = {"id": "6afcdfed3b473589f04951cc", "ticker": "FPT", "eventCode": "DIV", "eventTitleVi": "Trả cổ tức bằng tiền mặt - Đợt 1 2026 - 1,000 VND",
           "publicDate": "2026-11-19T00:00:00", "recordDate": "2026-11-30T00:00:00", "exrightDate": "2026-11-27T00:00:00",
           "payoutDate": "2026-12-10T00:00:00", "valuePerShare": 1000.0, "exerciseRatio": 0.1}
BID_STK = {"id": "68101caf", "ticker": "BID", "eventCode": "ISS", "eventTitleVi": "Phát hành cổ phiếu - Trả Cổ tức bằng Cổ phiếu tỉ lệ 18.0%",
           "publicDate": "2026-12-03T00:00:00", "recordDate": "2026-12-09T00:00:00", "exrightDate": "2026-12-08T00:00:00", "exerciseRatio": 0.179636}
MSB_RGT = {"id": "6ad6b3d0", "ticker": "MSB", "eventCode": "ISS", "eventTitleVi": "Phát hành cổ phiếu - Quyền mua CP cho Cổ đông hiện hữu tỉ lệ 25.0%",
           "exrightDate": "2026-12-08T00:00:00", "exerciseRatio": 0.25}
AGM = {"id": "x1", "ticker": "FPT", "eventCode": "AGME", "eventTitleVi": "FPT - Tổ chức ĐHĐCĐ thường niên 2026", "exrightDate": "2026-03-09T00:00:00"}
assert parse_event(AGM) is None and parse_event({"ticker": "FPT", "eventCode": "DIV"}) is None        # loại khác / thiếu id
d = parse_event(FPT_DIV)
assert (d["tk"], d["c"], d["ex"], d["rec"], d["pay"], d["vps"], d["r"]) == ("FPT", "DIV", "2026-11-27", "2026-11-30", "2026-12-10", 1000.0, None), d
assert parse_event(BID_STK)["r"] == 0.179636 and parse_event(BID_STK)["vps"] is None
assert dividend_label(d["t"]) == "Đợt 1 2026" and dividend_label("Trả cổ tức bằng tiền mặt - Cả năm 2024 - 500 VND") == "Cả năm 2024" and dividend_label("") == "Cổ tức tiền"
assert is_free_issue(BID_STK["eventTitleVi"]) and not is_free_issue(MSB_RGT["eventTitleVi"]) and is_free_issue("Phát hành cổ phiếu - Cổ phiếu thưởng tỉ lệ 10%")
assert not is_free_issue("Phát hành cổ phiếu - Phát hành riêng lẻ") and not is_free_issue("Phát hành cổ phiếu - ESOP cho người lao động")
# merge theo id: bản mới ghi đè (nguồn dời ngày), không xoá sự kiện cũ
o, i = merge_events(None, [d]); assert i == {"added": 1, "changed": 0}
d2 = dict(d, ex="2026-12-01")
o, i = merge_events(o + [parse_event(BID_STK)], [d2]); assert i == {"added": 0, "changed": 1} and len(o) == 2 and [e for e in o if e["id"] == d["id"]][0]["ex"] == "2026-12-01"

# 7a. tỷ suất = cổ tức/cp ÷ giá thô PHIÊN LIỀN TRƯỚC ngày GDKHQ; điểm ở ngày GDKHQ; không cần BCTC
rows = [("2026-11-25", 44000.0, 43500.0), ("2026-11-26", 44500.0, 44000.0), ("2026-11-27", 43500.0, 43500.0), ("2026-11-30", 44000.0, 44000.0)]
pxf = mkpx(rows)
evs = [parse_event(FPT_DIV) | {"ex": "2026-11-27"}, parse_event(dict(FPT_DIV, id="dup", valuePerShare=1000.0)) | {"ex": "2026-11-27"},   # trùng (ngày, số tiền) → gộp
       parse_event(dict(FPT_DIV, id="fut", exrightDate="2027-03-01T00:00:00")),                                                          # tương lai → bỏ
       parse_event(dict(FPT_DIV, id="nov", valuePerShare=None)), parse_event(dict(FPT_DIV, id="noex", exrightDate=None)),                 # thiếu số liệu → bỏ
       parse_event(BID_STK)]
r = dividend_events_from_source(pxf, evs)
assert len(r) == 1 and r[0]["d"] == "2026-11-27" and abs(r[0]["y"] - 1000 / 44500 * 100) < 1e-3 and r[0]["q"] == "Đợt 1 2026" and r[0]["amt"] == 1000.0, r
assert r[0]["pay"] == "2026-12-10" and r[0]["rec"] == "2026-11-30"
assert compute_dividend_events(pxf, [], events=evs) == r and compute_dividend_events(pxf, [], events=[]) == []    # có events (kể cả rỗng) → đường nguồn
# GDKHQ rơi vào ngày không có giá (cuối tuần) → phiên kế tiếp; cách quá 10 ngày → bỏ
assert dividend_events_from_source(pxf, [parse_event(dict(FPT_DIV, exrightDate="2026-11-28T00:00:00"))])[0]["d"] == "2026-11-30"
assert dividend_events_from_source(pxf, [parse_event(dict(FPT_DIV, exrightDate="2026-10-01T00:00:00"))]) == []

# 7b. số cổ phiếu đổi đúng ngày GDKHQ của đợt chia thưởng thật; quyền mua (MSB) KHÔNG tính; chốt về vốn góp thật ở cuối quý
rows = [(f"2026-11-{d_:02d}", 100.0, 100.0 / 1.2) for d_ in (10, 11, 12)] + [(f"2026-11-{d_:02d}", 100.0 / 1.2, 100.0 / 1.2) for d_ in (13, 16, 17)] + [("2026-12-31", 100.0 / 1.2, 100.0 / 1.2)]
pxb = mkpx(rows)
fb = [mkfin(2026, 3, 1e6 * 10000, 0, "2026-08-01"), mkfin(2026, 4, 1.21e6 * 10000, 0, "2026-11-01")]        # +21%: thưởng 20% + ESOP ~0,8%
bonus = parse_event({"id": "b1", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Phát hành cổ phiếu - Cổ phiếu thưởng tỉ lệ 20%",
                     "exrightDate": "2026-11-13T00:00:00", "exerciseRatio": 0.2})
rights = parse_event({"id": "r1", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Phát hành cổ phiếu - Quyền mua CP cho Cổ đông hiện hữu",
                      "exrightDate": "2026-11-12T00:00:00", "exerciseRatio": 0.2})
assert [c["d"] for c in free_issue_candidates(pxb, [bonus, rights])] == ["2026-11-13"]
sb = share_schedule(pxb, fb, events=[bonus, rights])
assert [(x["d"], x["ex"]) for x in sb] == [("2026-09-30", False), ("2026-11-13", True), ("2026-12-31", False)], sb
assert shares_at(sb, "2026-11-12") == 1e6 and abs(shares_at(sb, "2026-11-13") - 1.2e6) < 1e-6 and shares_at(sb, "2026-12-31") == 1.21e6
# không có sự kiện nào khớp → như cũ: áp từ cuối quý có vốn mới
assert [(x["d"], x["ex"]) for x in share_schedule(pxb, fb, events=[rights])] == [("2026-09-30", False), ("2026-12-31", False)]
# hai đợt cùng giữa hai quý: thưởng 10% rồi cổ tức cp 20% (×1,32)
two = [parse_event({"id": "t1", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Cổ phiếu thưởng", "exrightDate": "2026-11-12T00:00:00", "exerciseRatio": 0.1}),
       parse_event({"id": "t2", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Trả cổ tức bằng cổ phiếu", "exrightDate": "2026-11-16T00:00:00", "exerciseRatio": 0.2})]
s2 = share_schedule(pxb, [mkfin(2026, 3, 1e6 * 10000, 0, "2026-08-01"), mkfin(2026, 4, 1.32e6 * 10000, 0, "2026-11-01")], events=two)
assert [x["d"] for x in s2][1:] == ["2026-11-12", "2026-11-16"] and abs(shares_at(s2, "2026-11-12") - 1.1e6) < 1e-6 and abs(shares_at(s2, "2026-11-16") - 1.32e6) < 1e-6, s2
# compute_valuation dùng lịch này: P/B không nhảy qua ngày GDKHQ
vb = compute_valuation(pxb, fb, events=[bonus])
assert vb["pb"][2] == round(100e6 / 1000, 2) and abs(vb["pb"][3] - vb["pb"][2]) < 0.01, vb["pb"]   # vốn hoá 100 triệu cả trước lẫn sau ngày GDKHQ

# 7c. val.dy theo nguồn: tổng cổ tức/cp các đợt GDKHQ trong 365 ngày gần nhất ÷ giá thô cùng ngày
pxd2 = mkpx([("2025-06-19", 100000.0, 100000.0), ("2025-06-20", 98000.0, 98000.0), ("2026-06-19", 100000.0, 100000.0),
             ("2026-06-22", 100000.0, 100000.0), ("2026-06-23", 100000.0, 100000.0)])
d2 = [parse_event({"id": "a", "ticker": "X", "eventCode": "DIV", "exrightDate": "2025-06-20T00:00:00", "valuePerShare": 2000.0}),
      parse_event({"id": "b", "ticker": "X", "eventCode": "DIV", "exrightDate": "2026-06-22T00:00:00", "valuePerShare": 3000.0})]
vd = compute_valuation(pxd2, [mkfin(2025, 1, 1e6 * 10000, 0, "2025-05-01")], events=d2)["dy"]
assert vd[0] == 0.0                                  # trước đợt đầu: chưa có đợt nào
assert abs(vd[1] - 2000 / 98000 * 100) < 1e-3        # ngày GDKHQ: đã tính đợt 2000đ
assert abs(vd[2] - 2.0) < 1e-3                       # 2026-06-19: đợt 2025-06-20 còn trong 365 ngày
assert abs(vd[3] - 3.0) < 1e-3 and abs(vd[4] - 3.0) < 1e-3   # từ 2026-06-22: đợt 2025 đã quá 365 ngày, chỉ còn đợt 3000đ

# 8. Đối chiếu lịch sự kiện nguồn ↔ bước nhảy giá điều chỉnh (VNDirect): chỉ để kiểm
rows = [(f"2026-11-{d_:02d}", 100.0, 95.0) for d_ in (2, 3, 4, 5, 6)] + [(f"2026-11-{d_:02d}", 95.0, 95.0) for d_ in (9, 10, 11, 12, 13, 16, 17, 18, 19, 20)]
pxc = mkpx(rows)
div5 = parse_event({"id": "d5", "ticker": "X", "eventCode": "DIV", "exrightDate": "2026-11-09T00:00:00", "valuePerShare": 5.0})
assert check_events_vs_prices(pxc, [div5]) == {"checked": 1, "no_adjustment": [], "adjustment_no_event": []}
c = check_events_vs_prices(pxc, [])                                              # giá nhảy mà nguồn không có sự kiện → nghi sót
assert c["adjustment_no_event"] == ["2026-11-09"] and c["checked"] == 0, c
ghost = parse_event({"id": "g", "ticker": "X", "eventCode": "DIV", "exrightDate": "2026-11-16T00:00:00", "valuePerShare": 5.0})
c = check_events_vs_prices(pxc, [div5, ghost])                                  # sự kiện mà giá không nhảy → nghi sai/huỷ
assert c["no_adjustment"] == ["2026-11-16"] and c["adjustment_no_event"] == [], c
tiny = parse_event({"id": "t", "ticker": "X", "eventCode": "DIV", "exrightDate": "2026-11-18T00:00:00", "valuePerShare": 0.1})
assert check_events_vs_prices(pxc, [div5, tiny])["checked"] == 1                # quá nhỏ (<0,3%) → không đối chiếu
rightsev = parse_event({"id": "rt", "ticker": "X", "eventCode": "ISS", "eventTitleVi": "Quyền mua", "exrightDate": "2026-11-09T00:00:00", "exerciseRatio": 0.1})
assert check_events_vs_prices(pxc, [rightsev])["adjustment_no_event"] == []     # quyền mua cũng giải thích được bước nhảy giá

# Cổ phiếu thưởng/cổ tức bằng cp đã qua ngày GDKHQ nhưng BCTC mới nhất chưa có vốn góp mới → vẫn nhân số cp từ ngày GDKHQ (không đếm đôi khi BCTC sau phản ánh)
def _pending_case():
    days = [f"2026-11-{d:02d}" for d in range(1, 11)]
    raw = [30.0] * 4 + [20.0] * 6                                   # ngày thứ 5 (2026-11-05) giá thô tụt 1/1.5
    px = {"d": days, "o": raw, "h": raw, "l": raw, "c": [20.0] * 10, "r": raw, "v": [1.0] * 10}
    mk = lambda y, q, cap: {"y": y, "q": q, "end": ss.quarter_end(y, q), "seen": ss.add_days(ss.quarter_end(y, q), 20), "src": "source",
                            **{f: None for f in ss.FIN_FIELDS}, "np": 100.0, "eq": 1000.0, "mi": 0.0, "cap": cap}
    fin = [mk(2026, 1, 1e6), mk(2026, 2, 1e6), mk(2026, 3, 1e6)]
    ev = [{"id": "x", "tk": "T", "c": "ISS", "t": "Phát hành cổ phiếu - Trả Cổ tức bằng Cổ phiếu tỉ lệ 50.0%", "ex": "2026-11-05", "rec": "2026-11-06",
           "pay": None, "pub": "2026-10-23", "vps": None, "r": 0.5}]
    return px, fin, ev


px_, fin_, ev_ = _pending_case()
st_ = ss.share_schedule(px_, fin_, events=ev_)
assert st_[-1]["d"] == "2026-11-05" and abs(st_[-1]["sh"] / st_[-2]["sh"] - 1.5) < 1e-9 and st_[-1]["ex"], st_
assert ss.share_schedule(px_, fin_, events=[])[-1]["sh"] == 1e6 / ss.PAR_VALUE                    # không có sự kiện nguồn → không suy đoán
v_ = ss.compute_valuation(px_, fin_, events=ev_)
assert abs(v_["pb"][3] - v_["pb"][4]) < 0.01, (v_["pb"][3], v_["pb"][4])                           # P/B liền mạch qua ngày GDKHQ
# BCTC quý sau đã có vốn góp +50% → đợt được ghép bình thường, không nhân đôi
fin2_ = fin_ + [{**fin_[-1], "q": 4, "end": "2026-12-31", "seen": "2027-01-20", "cap": 1.5e6}]
px2_ = {**px_, "d": px_["d"] + ["2027-01-21"], **{k: px_[k] + [px_[k][-1]] for k in ("o", "h", "l", "c", "r", "v")}}
st2_ = ss.share_schedule(px2_, fin2_, events=ev_)
assert abs(st2_[-1]["sh"] - 1.5e6 / ss.PAR_VALUE) < 1 and sum(1 for x in st2_ if x["ex"]) == 1, st2_

# ĐHCĐ: parse_meeting nhận AGME/EGME, bỏ DIV; không đụng parse_event
m = ss.parse_meeting(AGM)
assert m["c"] == "AGME" and m["ex"] == "2026-03-09" and m["meet"] is None and ss.parse_meeting(FPT_DIV) is None

# Vốn góp ngân hàng từng lưu 0 → bù tại chỗ, không sinh phiên bản sửa đổi giả
base = {f: 1.0 for f in ss.FIN_FIELDS}
old = [{"y": 2026, "q": 2, "end": "2026-06-30", "seen": "2026-07-30", "src": "source", **base, "cap": 0.0}]
got, info = ss.merge_fin(old, [{"y": 2026, "q": 2, **base, "cap": 5e12}], "2026-12-22")
assert len(got) == 1 and got[0]["cap"] == 5e12 and got[0]["seen"] == "2026-07-30" and not info["revised"]

# bản kế hoạch chưa có ngày bị thay bằng bản công bố sau (cùng loại, tỷ lệ gần nhau)
def _iss(i, title, r, pub, ex=None):
    return {"id": i, "tk": "TCB", "c": "ISS", "t": title, "ex": ex, "pub": pub, "r": r}
got, _ = merge_events([], [
    _iss("bonus60", "Cổ phiếu thưởng", 0.6, "2026-05-14"), _iss("div50", "Trả Cổ tức bằng Cổ phiếu", 0.5, "2026-10-23", "2026-10-29"),
    _iss("esopA", "Phát hành cho CBCNV", 0.00316, "2026-05-14"), _iss("esopB", "Phát hành cho CBCNV", 0.00282, "2026-11-20"),
    _iss("esopOther", "Phát hành cho CBCNV", 0.01, "2026-04-01"),                  # lệch tỷ lệ nhiều → giữ
    _iss("rightsX", "Quyền mua CP", 0.5, "2026-05-01")])                           # khác loại → giữ
assert {e["id"]: e["dup_of"] for e in got if "dup_of" in e} == {"bonus60": "div50", "esopA": "esopB"}, got
again, info = merge_events(got, [_iss("bonus60", "Cổ phiếu thưởng", 0.6, "2026-05-14")])
assert info == {"added": 0, "changed": 0} and again == got, (info, again)

# 9. merge_prices: bỏ qua nhiễu 1 phiên đầu cửa sổ overlap, dừng trước bước nhảy quyền trong overlap
old_n = empty_px()
for d, c in [("2026-01-02", 100), ("2026-01-05", 100), ("2026-01-06", 100), ("2026-01-07", 100)]:
    for k in "ohlc": old_n[k].append(float(c))
    old_n["d"].append(d); old_n["r"].append(float(c)); old_n["v"].append(1.0)
new_n = [["2026-01-05", 80, 80, 80, 80, 100, 1], ["2026-01-06", 50, 50, 50, 50, 100, 1], ["2026-01-07", 50, 50, 50, 50, 100, 1]]
px_n, info_n = merge_prices(old_n, new_n)
assert abs(info_n["k"] - 0.5) < 1e-9 and px_n["c"][0] == 50.0, (info_n, px_n)

old_e = empty_px()
for d, c in [("2026-01-02", 100), ("2026-01-05", 100), ("2026-01-06", 100), ("2026-01-07", 100), ("2026-01-08", 100)]:
    for k in "ohlc": old_e[k].append(float(c))
    old_e["d"].append(d); old_e["r"].append(float(c)); old_e["v"].append(1.0)
new_e = [["2026-01-05", 90, 90, 90, 90, 100, 1], ["2026-01-06", 90, 90, 90, 90, 100, 1], ["2026-01-07", 100, 100, 100, 100, 100, 1], ["2026-01-08", 100, 100, 100, 100, 100, 1]]
px_e, info_e = merge_prices(old_e, new_e)
assert abs(info_e["k"] - 0.9) < 1e-9 and px_e["c"][0] == 90.0, (info_e, px_e)

# 10. share_schedule: hỗ trợ >= 3 đợt phát hành giữa 2 quý, không dời ngày khi trùng end_b, ưu tiên trường `sh` nếu có
rows3 = [(f"2026-11-{d_:02d}", 100.0, 100.0 / 1.331) for d_ in (10, 11, 12, 13, 16, 17)] + [("2026-12-31", 100.0 / 1.331, 100.0 / 1.331)]
px3 = mkpx(rows3)
three = [
    parse_event({"id": "e1", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Cổ phiếu thưởng", "exrightDate": "2026-11-11T00:00:00", "exerciseRatio": 0.1}),
    parse_event({"id": "e2", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Cổ phiếu thưởng", "exrightDate": "2026-11-13T00:00:00", "exerciseRatio": 0.1}),
    parse_event({"id": "e3", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Cổ phiếu thưởng", "exrightDate": "2026-11-16T00:00:00", "exerciseRatio": 0.1}),
]
s3 = share_schedule(px3, [mkfin(2026, 3, 1e6 * 10000, 0, "2026-08-01"), mkfin(2026, 4, 1.331e6 * 10000, 0, "2026-11-01")], events=three)
assert [x["d"] for x in s3][1:] == ["2026-11-11", "2026-11-13", "2026-11-16"] and abs(shares_at(s3, "2026-11-16") - 1.331e6) < 1e-3, s3
# sự kiện đúng ngày end_b (2026-12-31) + ESOP lệch nhẹ: gộp tại chỗ vào 2026-12-31, không dời sang 2027-01-01
ev_end = [parse_event({"id": "ee", "ticker": "AAA", "eventCode": "ISS", "eventTitleVi": "Cổ phiếu thưởng", "exrightDate": "2026-12-31T00:00:00", "exerciseRatio": 0.1})]
s_end = share_schedule(px3, [mkfin(2026, 3, 1e6 * 10000, 0, "2026-08-01"), mkfin(2026, 4, 1.11e6 * 10000, 0, "2026-11-01")], events=ev_end)
assert [x["d"] for x in s_end] == ["2026-09-30", "2026-12-31"] and abs(shares_at(s_end, "2026-12-31") - 1.11e6) < 1e-3, s_end
# ưu tiên trường `sh` thực tế (có trừ cổ phiếu quỹ) thay vì cap / PAR_VALUE
f_sh = [{**mkfin(2026, 3, 1e6 * 10000, 0, "2026-08-01"), "sh": 950000}]
assert shares_at(share_schedule(px3, f_sh), "2026-10-15") == 950000
print("ALL STOCK STORE TESTS PASSED")
