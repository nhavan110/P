"""Kiểm thử offline cho market_store.py:  python market/test_market_store.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "market"))
import market_store as ms

# FRED: chưa có dữ liệu cũ → tải đủ từ 2010
assert ms.fred_window_start(None) == "2010-01-01" and ms.fred_window_start([]) == "2010-01-01"
old = [["2010-01-01", 1.0], ["2024-01-01", 2.0], ["2025-12-01", 3.0], ["2026-01-01", 4.0]]
ws = ms.fred_window_start(old, lookback=730)
assert ws == "2024-01-02", ws                                   # lùi 730 ngày từ 2026-01-01
assert ms.fred_window_start(old, full=True) == "2010-01-01"

# FRED: điểm cũ trước cửa sổ giữ nguyên, trong cửa sổ lấy bản mới, thêm điểm mới
new = [["2025-12-01", 3.5], ["2026-01-01", 4.0], ["2026-02-01", 5.0]]
m, info = ms.merge_fred_points(old, new, ws)
assert m == [["2010-01-01", 1.0], ["2024-01-01", 2.0], ["2025-12-01", 3.5], ["2026-01-01", 4.0], ["2026-02-01", 5.0]], m
assert info == {"kept": 2, "added": 1, "revised": 1}, info
m2, _ = ms.merge_fred_points(old, [], ws)                        # nguồn trả rỗng → không mất gì
assert m2 == old
m3, _ = ms.merge_fred_points(None, new, "2010-01-01")            # lần đầu
assert m3 == new
m4, _ = ms.merge_fred_points(m, new, ws)                         # chạy lại cùng dữ liệu → không đổi (idempotent)
assert m4 == m

# Rổ chỉ số
def item(s, p, pct=0.5, q=100):
    return {"stockSymbol": s, "matchedPrice": p, "priceChangePercent": pct, "nmTotalTradedQty": q}
b1 = {"VN30": [item("AAA", 10), item("BBB", 20)], "VN100": [item("AAA", 10), item("BBB", 20), item("CCC", 30)]}
h, r = ms.merge_basket_history(None, "2026-12-15", b1)
assert r == "added" and h["days"]["2026-12-15"]["px"]["AAA"] == [10, 0.5, 100]
assert h["days"]["2026-12-15"]["members"]["VN30"] == ["AAA", "BBB"]
h, r = ms.merge_basket_history(h, "2026-12-16", b1)              # cuối tuần/ngày nghỉ: giá y hệt → bỏ qua
assert r == "skipped" and list(h["days"]) == ["2026-12-15"]
b2 = {"VN30": [item("AAA", 11), item("BBB", 21)], "VN100": [item("AAA", 11), item("BBB", 21), item("CCC", 31)]}
h, r = ms.merge_basket_history(h, "2026-12-17", b2)              # phiên mới: thêm; thành phần không đổi → không lưu lại
assert r == "added" and "members" not in h["days"]["2026-12-17"] and h["days"]["2026-12-15"]["px"]["AAA"][0] == 10
b3 = {"VN30": [item("AAA", 12), item("CCC", 32)], "VN100": [item("AAA", 12), item("BBB", 22), item("CCC", 32)]}
h, r = ms.merge_basket_history(h, "2026-12-17", b3)              # chạy lại cùng ngày: ghi đè dòng ngày đó; rổ đổi thành viên → lưu
assert r == "updated" and h["days"]["2026-12-17"]["members"]["VN30"] == ["AAA", "CCC"] and len(h["days"]) == 2
assert ms.merge_basket_history(h, "2026-12-18", {})[1] == "skipped"
print("ALL MARKET STORE TESTS PASSED")

# WiChart
import datetime as _dt
ms_ = lambda y, m, d: int(_dt.datetime(y, m, d, 0, 0, tzinfo=_dt.timezone(_dt.timedelta(hours=7))).timestamp() * 1000)
assert ms.epoch_ms_to_vn_date(ms_(2026, 12, 17)) == "2026-12-17"                       # nửa đêm giờ VN = 17:00 UTC hôm trước, vẫn ra đúng ngày VN
assert ms.epoch_ms_to_vn_date("x") is None
pts = ms.wichart_points({"data": [[ms_(2026, 1, 1), 1.5], [ms_(2026, 2, 1), None], [ms_(2026, 3, 1), 2], [ms_(2026, 3, 1), 3], "bad"]})
assert pts == [["2026-01-01", 1.5], ["2026-03-01", 3.0]], pts
old_ = [["2025-01-01", 1.0], ["2026-01-01", 1.5], ["2026-03-01", 2.0]]
new_ = [["2026-01-01", 1.5], ["2026-03-01", 3.0], ["2026-04-01", 4.0]]                   # nguồn đã cắt bớt 2025
m_, i_ = ms.merge_wichart_points(old_, new_)
assert m_ == [["2025-01-01", 1.0], ["2026-01-01", 1.5], ["2026-03-01", 3.0], ["2026-04-01", 4.0]], m_
assert i_ == {"added": 1, "revised": 1, "kept_only_old": 1}, i_
assert ms.merge_wichart_points(old_, [])[0] == old_ and ms.merge_wichart_points(None, new_)[0] == new_
assert ms.merge_wichart_points(m_, new_)[0] == m_                                        # chạy lại → không đổi
print("WICHART STORE TESTS PASSED")
