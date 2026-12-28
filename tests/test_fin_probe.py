"""Kiểm thử offline thăm dò BCTC / bỏ qua / dự phòng của process():  python market/test_fin_probe.py  (không gọi mạng)."""
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "market"))
import fetch_stocks as fs

ROOT = Path(__file__).resolve().parent.parent

# 4. BCTC thăm dò / bỏ qua / dự phòng
tmp = Path(tempfile.mkdtemp())
try:
    shutil.copy(ROOT / "data" / "stocks" / "FPT.json", tmp / "FPT.json")
    fs.OUT_DIR = tmp
    fs.fetch_prices = lambda t, start: []
    base = json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))
    base["meta"]["fields"] = base["meta"].get("fields") or {"rev": "isa1"}
    (tmp / "FPT.json").write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    fin0 = base["fin"]
    latest = {}
    for r in fin0:
        latest[(r["y"], r["q"])] = r
    probe_doc = lambda np_over=None, extra=None: {"quarters": [
        {"yearReport": y, "lengthReport": q, "isa22": (np_over[(y, q)] if np_over and (y, q) in np_over else r["np"])}
        for (y, q), r in sorted(latest.items())] + (extra or [])}
    calls = []
    full_calls = []
    fs.fetch_fundamentals = lambda t: (full_calls.append(t) or ([], {"x": "y"}))

    def run(doc=None, boom=None, full=False):
        calls.clear(); full_calls.clear()
        def vg(path):
            calls.append(path)
            if boom:
                raise boom
            return doc
        fs.vci_get = vg
        return fs.process("FPT", "2026-12-15", {}, [], full)

    # không đổi → chỉ 1 request thăm dò, không tải đủ 4 request, fields giữ bản đã lưu
    r = run(probe_doc())
    assert r["fin_mode"] == "skip" and len(calls) == 1 and "INCOME_STATEMENT" in calls[0] and not full_calls
    assert json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))["meta"]["fields"] == base["meta"]["fields"]
    # quý mới chưa lưu → tải đủ
    r = run(probe_doc(extra=[{"yearReport": 2099, "lengthReport": 1, "isa22": 5.0}]))
    assert r["fin_mode"] == "full" and full_calls == ["FPT"]
    # quý mới nhưng chưa có lợi nhuận → bỏ qua
    assert run(probe_doc(extra=[{"yearReport": 2099, "lengthReport": 1}]))["fin_mode"] == "skip"
    # lợi nhuận quý cũ bị sửa → tải đủ
    k = sorted(latest)[-1]
    assert run(probe_doc({k: (latest[k]["np"] or 1e9) * 1.01}))["fin_mode"] == "full"
    # thăm dò lỗi → tải đủ (không đoán là không đổi)
    r = run(boom=RuntimeError("x"))
    assert r["fin_mode"] == "full" and full_calls == ["FPT"]
    # full_fin=True (thứ Hai) → không thăm dò
    r = run(probe_doc(), full=True)
    # process() luôn gọi 1 request INCOME_STATEMENT dùng chung (thăm dò quý + BCTC năm) kể cả full_fin; không có request thăm dò thứ hai
    assert r["fin_mode"] == "full" and len(calls) == 1 and "INCOME_STATEMENT" in calls[0]
    # tải đủ lỗi + đã có BCTC lưu → dùng bản lưu, vẫn ghi giá/không ném lỗi
    def bad_fund(t): raise RuntimeError("Vietcap down")
    fs.fetch_fundamentals = bad_fund
    r = run(full=True)
    assert r["fin_mode"] == "fallback"
    assert [{k: v for k, v in x.items() if k not in ("seen", "src")} for x in json.loads((tmp / "FPT.json").read_text(encoding="utf-8"))["fin"]] == [{k: v for k, v in x.items() if k not in ("seen", "src")} for x in fin0]
    # chưa có BCTC lưu mà tải lỗi → vẫn ném lỗi như trước
    (tmp / "FPT.json").unlink()
    try:
        fs.process("FPT", "2026-12-15", {}, [], True)
        raise SystemExit("phải ném lỗi")
    except RuntimeError as e:
        assert "Vietcap down" in str(e) or "giá" in str(e), e
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("ALL FIN PROBE TESTS PASSED")
