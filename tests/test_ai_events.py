import json, sys, tempfile
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "market"))
import ai_events as A

def iss(i, title, r, pub, ex=None):
    return {"id": i, "tk": "AAA", "c": "ISS", "t": title, "r": r, "pub": pub, "ex": ex}
EV = [iss("old", "Cổ phiếu thưởng", 0.6, "2026-05-14"), iss("new", "Trả Cổ tức bằng Cổ phiếu", 0.5, "2026-10-23", "2026-10-29"),
      iss("e1", "Phát hành cho CBCNV", 0.002, "2026-04-20"), iss("e2", "Phát hành cho CBCNV", 0.005, "2026-07-13", "2026-07-10")]
ok = {"confidence": "high", "sources": ["https://x.vn/a"]}
dropped = lambda out: {e["id"]: e["dup_of"] for e in out if e.get("dup_of")}
run = lambda v: dropped(A.apply_verdicts(EV, v))

assert run(None) == {"old": "new"}                                                    # chỉ quy tắc
assert run({"e1": {**ok, "action": "duplicate", "dup_of": "e2"}}) == {"old": "new", "e1": "e2"}   # AI bắt thêm ca quy tắc sót
assert run({"old": {**ok, "action": "keep"}}) == {}                                   # AI phủ quyết quy tắc
assert run({"e1": {**ok, "action": "cancelled"}})["e1"] == "cancelled"
for bad in ({"e1": {**ok, "action": "cancelled", "confidence": "low"}},               # không chắc
            {"e1": {**ok, "action": "cancelled", "sources": []}},                     # không nguồn
            {"e2": {**ok, "action": "cancelled"}},                                    # đã có ngày GDKHQ
            {"e1": {**ok, "action": "duplicate", "dup_of": "zzz"}},                   # id bịa
            {"e1": {**ok, "action": "duplicate", "dup_of": "new"}}):                  # khác loại
    assert run(bad) == {"old": "new"}, bad

class Fake:
    n = 0
    def call(self, *a, **k):
        Fake.n += 1
        v = {"verdicts": {"e1": {**ok, "action": "duplicate", "dup_of": "e2"}}}
        return json.dumps({"tickers": {"AAA": v, "BBB": v}}), "fake"

with tempfile.TemporaryDirectory() as d:
    d = Path(d); stocks = d / "stocks"; stocks.mkdir()
    (stocks / "AAA.json").write_text(json.dumps({"ev": EV}), encoding="utf-8")
    (stocks / "BBB.json").write_text(json.dumps({"ev": EV}), encoding="utf-8")
    before = (stocks / "AAA.json").read_text(encoding="utf-8")
    for _ in range(2):
        A.ask(Fake(), date(2026, 12, 22), stocks, d / "v.json", news_for=lambda t: [{"url": "https://x.vn/a"}])
    assert Fake.n == 1                                                                # 2 mã = 1 request; lần 2 dùng bản đã lưu
    assert (stocks / "AAA.json").read_text(encoding="utf-8") == before                # hỏi AI không sửa data/stocks
    A.apply(stocks, d / "v.json")
    for t in ("AAA", "BBB"):
        assert dropped(json.loads((stocks / f"{t}.json").read_text(encoding="utf-8"))["ev"]) == {"old": "new", "e1": "e2"}
print("ALL AI EVENTS TESTS PASSED")
