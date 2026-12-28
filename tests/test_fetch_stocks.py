"""Kiểm thử offline lớp gọi API sự kiện quyền + process():  python market/test_fetch_stocks.py  (không gọi mạng)."""
import json
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "market"))
import fetch_stocks as fs

ROOT = Path(__file__).resolve().parent.parent


def item(i, tk, code="DIV", **kw):
    return {"id": f"id{i}", "ticker": tk, "eventCode": code, "eventTitleVi": "Trả cổ tức bằng tiền mặt - Đợt 1 2026 - 1,000 VND",
            "exrightDate": "2026-11-27T00:00:00", "valuePerShare": 1000.0, **kw}


real_events_page = fs._events_page

# 1. fetch_events: tải theo từng NĂM, phân trang đến trang cuối, gọi đủ DIV + ISS, chỉ giữ mã theo dõi
calls = []


def fake_page(code, page, d0, d1):
    calls.append((code, page, d0, d1))
    if d0 != "2026-01-01":                                               # các năm khác: không có sự kiện
        return {"content": [], "totalPages": 0, "totalElements": 0, "last": True}
    if code == "DIV":
        pages = [[item(1, "FPT"), item(2, "ZZZ")], [item(3, "HPG")]]          # ZZZ không theo dõi
        return {"content": pages[page], "totalPages": 2, "totalElements": 3, "last": page == 1}
    return {"content": [item(4, "FPT", "ISS", eventTitleVi="Cổ phiếu thưởng", exerciseRatio=0.1)], "totalPages": 1, "totalElements": 1, "last": True}


fs._events_page = fake_page
out = fs.fetch_events({"FPT", "HPG", "MBB"}, "2025-01-01", "2026-12-15")
assert [(c, p, a, b) for c, p, a, b in calls if c == "DIV"] == [("DIV", 0, "2025-01-01", "2025-12-31"), ("DIV", 0, "2026-01-01", "2026-12-15"), ("DIV", 1, "2026-01-01", "2026-12-15")], calls
assert [c for c, *_ in calls].count("ISS") == 2                         # mỗi loại duyệt đủ 2 năm
assert {t: [e["id"] for e in v] for t, v in out.items()} == {"FPT": ["id1", "id4"], "HPG": ["id3"], "MBB": []}, out
assert out["FPT"][1]["r"] == 0.1 and out["FPT"][0]["vps"] == 1000.0

# 1b. cửa sổ báo quá nhiều bản ghi (> EV_MAX_ELEMENTS) hoặc trang hỏng → tự CHIA ĐÔI rồi gộp đủ; không bỏ sót, không trùng
fs.EV_MAX_ELEMENTS = 2
calls.clear()


def big_page(code, page, d0, d1):
    calls.append((code, page, d0, d1))
    lo, hi = date.fromisoformat(d0), date.fromisoformat(d1)
    evs = [("a", date(2026, 2, 1)), ("b", date(2026, 5, 1)), ("c", date(2026, 8, 1)), ("d", date(2026, 11, 1))]
    inside = [item(k, "FPT", exrightDate=f"{d.isoformat()}T00:00:00") for k, d in evs if lo <= d <= hi]
    return {"content": inside, "totalPages": 1, "totalElements": len(inside), "last": True}


fs._events_page = big_page
out = fs.fetch_events({"FPT"}, "2026-01-01", "2026-12-31")
div_ids = sorted(e["id"] for e in out["FPT"] if e["c"] == "DIV")
assert div_ids == ["ida", "idb", "idc", "idd"] and len(out["FPT"]) == 4, out                      # đủ 4 sự kiện, không trùng (hàm giả dùng chung cho DIV và ISS → cùng id, được loại trùng)
fs.EV_MAX_ELEMENTS = 9000

# 1c. thiếu trang (nhận < totalElements) là LỖI, không ghi nửa vời — kể cả khi đã chia tới cửa sổ nhỏ nhất
def short_page(code, page, d0, d1):
    return {"content": [item(1, "FPT")], "totalPages": 1, "totalElements": 5, "last": True}


fs._events_page = short_page
try:
    fs.fetch_events({"FPT"}, "2026-12-01", "2026-12-15")
    raise SystemExit("phải ném lỗi vì thiếu trang")
except RuntimeError as e:
    assert "thiếu trang" in str(e) or "cửa sổ nhỏ nhất" in str(e), e

# 2. trang hỏng sau mọi lần thử → ném lỗi (không trả dữ liệu nửa vời)
class R:
    status_code = 500
    def json(self): return {}
fs.requests.get = lambda *a, **k: R()
fs.time.sleep = lambda s: None
fs._last_vci = 0.0
fs.VCI_GAP_S = 0
fs.EV_GAP_S = 0
fs.EV_RETRIES = (0, 0)
fs._events_page = real_events_page
try:
    fs._events_page("DIV", 0, "2026-01-01", "2026-12-31")
    raise SystemExit("phải ném lỗi")
except RuntimeError as e:
    assert "hỏng sau" in str(e), e

# 2b. nguồn từ chối cửa sổ rộng (HTTP lỗi) nhưng nhận cửa sổ hẹp → chia đôi tới khi được
def picky_page(code, page, d0, d1):
    if (date.fromisoformat(d1) - date.fromisoformat(d0)).days > 100:
        raise RuntimeError("v1/events hỏng sau 3 lần (HTTP 400)")
    return {"content": [item(f"{d0}", "FPT", exrightDate=f"{d0}T00:00:00")], "totalPages": 1, "totalElements": 1, "last": True}


fs._events_page = picky_page
got = fs.fetch_events({"FPT"}, "2026-01-01", "2026-12-31")["FPT"]
assert [e["id"] for e in got] == ["id2026-01-01", "id2026-04-03", "id2026-07-03", "id2026-10-02"], got   # 365 ngày → 4 cửa sổ ≤ 100 ngày, liền nhau, không hở/không trùng

# 2c. fetch_prices: VNDirect cắt trang im lặng (nhận ít hơn totalElements) → lỗi, không ghi
class P:
    status_code = 200
    def raise_for_status(self): pass
    def json(self): return {"data": [{"date": "2026-12-01", "close": 1, "adClose": 1}], "totalPages": 1, "totalElements": 3}
fs.requests.get = lambda *a, **k: P()
try:
    fs.fetch_prices("FPT", "2026-12-01")
    raise SystemExit("phải ném lỗi vì thiếu dòng giá")
except RuntimeError as e:
    assert "thiếu trang" in str(e), e

# 3. process() đầu-cuối trên fixture dựng từ giá/BCTC FPT trong repo NHƯNG đã gỡ sạch sự kiện quyền (`ev`, `dy_events`,
#    meta.ev_*): test không phụ thuộc việc FPT.json thật đã có `ev` hay chưa. Cố định session_not_final=False để kết quả
#    không đổi theo giờ chạy (trước giờ chốt phiên, process() bỏ nến hôm nay nên px sẽ lệch).
fs.session_not_final = lambda: False


def make_fixture(dst: Path) -> None:
    d = json.loads((ROOT / "data" / "stocks" / "FPT.json").read_text(encoding="utf-8"))
    d.pop("ev", None)
    d["dy_events"] = []
    for k in ("ev_status", "ev_check", "annual_np"):   # annual_np cũng do chính code ghi vào FPT.json thật -> phải loại, nếu không test phụ thuộc dữ liệu
        d["meta"].pop(k, None)
    dst.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


tmp = Path(tempfile.mkdtemp())
try:
    make_fixture(tmp / "FPT.json")
    fs.OUT_DIR = tmp
    fs.fetch_prices = lambda t, start: []
    fs.fetch_fundamentals = lambda t: ([], {})
    old = json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))
    ev = [fs.parse_event(item(1, "FPT", exrightDate="2026-11-27T00:00:00", recordDate="2026-11-30T00:00:00", payoutDate="2026-12-10T00:00:00")),
          fs.parse_event(item(2, "FPT", "ISS", eventTitleVi="Cổ phiếu thưởng", exerciseRatio=0.1, exrightDate="2026-09-21T00:00:00", valuePerShare=None))]
    r = fs.process("FPT", "2026-12-15", {}, ev)
    new = json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))
    assert new["px"] == old["px"] and [{k: v for k, v in x.items() if k not in ("seen", "src")} for x in new["fin"]] == [{k: v for k, v in x.items() if k not in ("seen", "src")} for x in old["fin"]]
    assert [e["id"] for e in new["ev"]] == ["id2", "id1"] and r["ev"] == {"added": 2, "changed": 0} and r["ev_src"] == "nguồn"
    assert new["meta"]["ev_status"] == "source" and new["meta"]["ev_check"]["checked"] >= 1 and r["ev_check"] == new["meta"]["ev_check"]
    i = new["px"]["d"].index("2026-11-27")
    assert len(new["dy_events"]) == 1 and new["dy_events"][0]["d"] == "2026-11-27", new["dy_events"]
    assert abs(new["dy_events"][0]["y"] - 1000 / new["px"]["r"][i - 1] * 100) < 1e-3          # cổ tức/cp ÷ giá thô phiên liền trước
    # đối chiếu độc lập với giá: mức giảm hệ số điều chỉnh ngày đó ≈ tỷ suất (dữ liệu FPT thật: ρ = 0.9775)
    k = lambda j: new["px"]["c"][j] / new["px"]["r"][j]
    assert abs((1 - k(i - 1) / k(i)) * 100 - new["dy_events"][0]["y"]) < 0.05, (k(i - 1) / k(i), new["dy_events"][0])
    # tải sự kiện hỏng (None) → giữ bản đã lưu, không mất dy_events
    fs.process("FPT", "2026-12-16", {}, None)
    again = json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))
    assert again["ev"] == new["ev"] and again["dy_events"] == new["dy_events"]
    # mã chưa từng có sự kiện + tải hỏng → KHÔNG suy đoán: không có `ev`, không có điểm cổ tức, val.dy = null, meta báo thiếu
    make_fixture(tmp / "FPT.json")
    r = fs.process("FPT", "2026-12-15", {}, None)
    miss = json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))
    assert "ev" not in miss and r["ev_src"].startswith("CHƯA CÓ") and r["ev_check"] is None
    assert miss["dy_events"] == [] and set(miss["val"]["dy"]) == {None} and miss["meta"]["ev_status"] == "missing" and "ev_check" not in miss["meta"]
    assert miss["px"] == old["px"] and any(v is not None for v in miss["val"]["pe"])               # định giá khác vẫn tính được
    # BCTC: nguồn trả publicDate → ngày áp dụng của quý đã lưu ở dạng ước lượng được nâng lên ngày công bố thật
    make_fixture(tmp / "FPT.json")
    base_fin = {f: None for f in fs.FIN_FIELDS}
    q = old["fin"][-1]
    fs.fetch_fundamentals = lambda t: ([{**{f: q[f] for f in fs.FIN_FIELDS}, "y": q["y"], "q": q["q"], "pub": f"{q['end'][:4]}-12-31"}], {})
    fs.process("FPT", "2026-12-15", {}, ev)
    # (ngày hợp lệ nằm trong [cuối quý, cuối quý + 200]; ở đây chỉ kiểm không lỗi và không đổi số liệu)
    assert json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))["fin"][-1]["np"] == q["np"]
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# 4. BCTC NĂM + lý do kích hoạt repo BCTC (BCTC_TRIGGER_FILE)
sec = {"years": [{"yearReport": 2024, "lengthReport": 5, "isa22": 100.0}, {"yearReport": 2025, "lengthReport": 5, "isa22": 150.0},
                 {"yearReport": 2025, "lengthReport": 1, "isa22": 9.0}, {"yearReport": 2026, "lengthReport": 5, "isa22": None}]}
assert fs.annual_np(sec) == {"2024": 100.0, "2025": 150.0}, fs.annual_np(sec)       # chỉ lấy lengthReport = 5 và năm có số
assert fs.annual_changes(None, {"2025": 1.0}) == []                                 # chưa có mốc → chỉ ghi mốc, không kích hoạt
assert fs.annual_changes({"2024": 100.0}, {"2024": 100.0}) == []                    # không đổi
assert fs.annual_changes({"2024": 100.0}, {"2024": 100.0, "2025": 150.0}) == ["2025"]   # năm mới
assert fs.annual_changes({"2024": 100.0, "2025": 150.0}, {"2024": 101.0, "2025": 150.0}) == ["2024"]   # năm cũ bị sửa

tmp = Path(tempfile.mkdtemp())
try:
    make_fixture(tmp / "FPT.json")
    fs.OUT_DIR = tmp
    fs.fetch_prices = lambda t, start: []
    fs.fetch_fundamentals = lambda t: ([], {})
    section = {"years": [{"yearReport": 2025, "lengthReport": 5, "isa22": 150.0}], "quarters": []}
    fs.vci_get = lambda path: section
    r = fs.process("FPT", "2026-12-15", {}, None)                                    # lần đầu: ghi mốc năm, KHÔNG kích hoạt
    assert r["bctc"] == [] and json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))["meta"]["annual_np"] == {"2025": 150.0}
    section = {"years": [{"yearReport": 2025, "lengthReport": 5, "isa22": 150.0}, {"yearReport": 2026, "lengthReport": 5, "isa22": 200.0}], "quarters": []}
    r = fs.process("FPT", "2026-12-16", {}, None)                                    # năm 2026 mới xuất hiện
    assert r["bctc"] == ["năm 2026"], r["bctc"]
    assert json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))["meta"]["annual_np"] == {"2025": 150.0, "2026": 200.0}
    r = fs.process("FPT", "2026-12-17", {}, None)                                    # chạy lại: không còn thay đổi
    assert r["bctc"] == [], r["bctc"]
    # quý mới (mã đã có BCTC) → kích hoạt; probe lỗi (vci_get ném lỗi) → không vỡ, không kích hoạt năm
    q = json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))["fin"][-1]
    newq = {**{f: q[f] for f in fs.FIN_FIELDS}, "y": q["y"] + 1, "q": 1, "pub": None}
    fs.fetch_fundamentals = lambda t: ([newq], {})
    r = fs.process("FPT", "2026-12-18", {}, None)
    assert r["bctc"] == [f"quý Q1/{q['y'] + 1} mới"], r["bctc"]
    def boom(path): raise RuntimeError("mạng lỗi")
    fs.vci_get = boom
    fs.fetch_fundamentals = lambda t: ([], {})
    r = fs.process("FPT", "2026-12-19", {}, None)
    assert r["bctc"] == [], r["bctc"]
    assert json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))["meta"]["annual_np"] == {"2025": 150.0, "2026": 200.0}   # mốc cũ được giữ
    # mã mới thêm lần đầu (chưa có fin) không kích hoạt BCTC dù có quý "mới"
    (tmp / "FPT.json").unlink()
    fs.vci_get = lambda path: section
    fs.fetch_fundamentals = lambda t: ([newq], {})
    fs.fetch_prices = lambda t, start: [["2026-12-01", 1, 1, 1, 1, 1, 1.0]]
    r = fs.process("FPT", "2026-12-15", {}, None)
    assert r["bctc"] == [] or all(not x.startswith("quý") for x in r["bctc"]), r["bctc"]
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("ALL FETCH STOCKS TESTS PASSED")
