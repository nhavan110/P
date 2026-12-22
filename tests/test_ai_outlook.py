#!/usr/bin/env python3
"""Test offline cho market/ai_outlook.py (Gemini được mock) — chạy: python market/test_ai_outlook.py  (in PASSED nếu đạt)."""
import copy
import io
import json
import os
import re
import sys
import tempfile
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "market"
sys.path.insert(0, str(HERE))
import ai_stats as S
import ai_outlook as AO

TODAY = date(2026, 12, 17)
NOW = datetime(2026, 12, 17, 8, 0, tzinfo=AO.VN_TZ)


# ── dữ liệu giả: build_all -> stats/catalog thật của ai_stats ────────────────
def daily(n, end=TODAY, f=lambda i: 100.0):
    return [[(end - timedelta(days=n - 1 - i)).isoformat(), f(i)] for i in range(n)]


def monthly(n, end=date(2026, 11, 1), f=lambda i: 100.0):
    out, y, m = [], end.year, end.month
    for i in range(n):
        out.append([date(y, m, 1).isoformat(), f(n - 1 - i)])
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


def fake_inputs(dgs10_last=4.6):
    fred = {"series": {
        "DGS10": {"id": "DGS10", "name": "Lợi suất 10Y", "unit": "%", "freq": "d", "data": daily(1500, f=lambda i: 4.5 + 0.1 * __import__('math').sin(i / 5) if i < 1499 else dgs10_last)},
        "DFF": {"id": "DFF", "name": "Fed Funds", "unit": "%", "freq": "d", "data": daily(1500, f=lambda i: 4.0 + (i % 7) * 0.01)},
        "VIXCLS": {"id": "VIXCLS", "name": "VIX", "unit": "điểm", "freq": "d", "data": daily(1500, f=lambda i: 15 + (i % 30))},
        "CPIAUCSL": {"id": "CPIAUCSL", "name": "CPI Mỹ", "unit": "điểm", "freq": "m", "data": monthly(80, f=lambda i: 250 + i)}}}
    wich = {"keys": {
        "cpi:vi_mo": {"key": "cpi", "api_group": "vi_mo", "series": [{"idx": 0, "data": monthly(80, f=lambda i: 3 + (i % 5) * 0.1)}]},
        "dau_wti:hang_hoa": {"key": "dau_wti", "api_group": "hang_hoa", "series": [{"idx": 0, "data": daily(731, f=lambda i: 70 + (i % 40) * 0.5)}]}}}
    wk = {"vi_mo": [{"key": "cpi", "api_group": "vi_mo", "freq": "m", "series": [{"idx": 0, "name": "CPI", "unit": "%", "scale": 1.0, "role": "data"}]}],
          "hang_hoa": [{"key": "dau_wti", "api_group": "hang_hoa", "freq": "d", "series": [{"idx": 0, "name": "Giá dầu WTI", "unit": "USD/thùng", "scale": 1.0, "role": "data"}]}]}
    return fred, wich, wk


def make_stats(**kw):
    res = S.build_all(*fake_inputs(**kw), TODAY)
    return res["catalog"], res["stats"], res["flags"]


CATALOG, STATS, FLAGS = make_stats()
PCAT = S.prompt_catalog(CATALOG, STATS)
assert STATS["wc:dau_wti:0"]["window_years"] < 4 and STATS["fred:DGS10"]["quality"] == "ok"


def ev(sid, field="last", mult=1.0):
    return {"series_id": sid, "field": field, "value": STATS[sid][field] * mult}


def good_raw():
    return {
        "as_of": "2026-12-17", "headline": "Lợi suất 10 năm Mỹ ở 4,8%, cao so với lịch sử.",
        "regimes": [{"area": a, "stance": "Trung tính", "summary": "Lợi suất ở mức cao.", "evidence": [ev("fred:DGS10")]} for a in AO.AREAS],
        "highlights": [{"priority": i, "observation": f"Điểm nổi bật {i}.", "inference": "", "series": ["fred:DGS10"], "evidence": [ev("fred:DGS10", "pctile")]}
                       for i in range(1, 6)],
        "charts": [{"priority": i, "title": f"Biểu đồ {i}", "series": [{"id": "fred:DGS10", "tf": "raw"}, {"id": "fred:CPIAUCSL", "tf": "yoy"}],
                    "range": "3Y", "rebase": False, "observation": "DGS10 đang cao.", "inference": "", "tickers": ["MBB"],
                    "evidence": [ev("fred:DGS10")]} for i in range(1, 9)],
        "changes_vs_previous": ["Không đổi."], "data_caveats": [],
    }


WL = {"MBB", "TCB"}


def validate(raw, stats=None, cat=None, wl=WL):
    return AO.validate_outlook(raw, PCAT if cat is None else cat, STATS if stats is None else stats, wl)


# ── 1. đầu vào đúng schema -> giữ nguyên ──────────────────────────────────────
out, rep = validate(good_raw())
assert rep["ok"] and rep["dropped_items"] == 0 and len(out["regimes"]) == 3 and len(out["charts"]) == 8 and len(out["highlights"]) == 5, rep
assert [r["area"] for r in out["regimes"]] == AO.AREAS and out["charts"][0]["tickers"] == ["MBB"]

# ── 2. id không tồn tại bị loại ───────────────────────────────────────────────
raw = good_raw()
raw["charts"][0]["series"] = [{"id": "fred:BIA_DAT", "tf": "raw"}, {"id": "fred:DGS10", "tf": "raw"}]
out, rep = validate(raw)
assert [s["id"] for s in out["charts"][0]["series"]] == ["fred:DGS10"] and rep["ok"]
raw = good_raw(); raw["charts"][1]["series"] = [{"id": "fred:BIA_DAT", "tf": "raw"}]           # hết chuỗi -> bỏ biểu đồ
out, rep = validate(raw)
assert len(out["charts"]) == 7 and rep["dropped_items"] == 1 and rep["ok"]
raw = good_raw(); raw["highlights"][0]["evidence"] = [{"series_id": "fred:BIA_DAT", "field": "last", "value": 1}]   # evidence id lạ -> mất hết -> bỏ
out, rep = validate(raw)
assert len(out["highlights"]) == 4 and rep["evidence_dropped"] == 1

# ── 3. chuỗi unreliable / dead bị loại khỏi chart ──────────────────────────────
stats_u = copy.deepcopy(STATS); stats_u["fred:CPIAUCSL"]["quality"] = "unreliable"
out, rep = validate(good_raw(), stats=stats_u)
assert all(all(s["id"] != "fred:CPIAUCSL" for s in c["series"]) for c in out["charts"]) and out["charts"][0]["series"] == [{"id": "fred:DGS10", "tf": "raw"}]
raw = good_raw(); raw["charts"][0]["series"] = [{"id": "fred:CPIAUCSL", "tf": "yoy"}]        # chỉ còn chuỗi unreliable -> bỏ biểu đồ
out, rep = validate(raw, stats=stats_u)
assert len(out["charts"]) == 7 and any(d["kind"] == "charts" and "hết chuỗi" in d["why"] for d in rep["dropped"])
# evidence trích chuỗi unreliable cũng không được tính
raw = good_raw(); raw["highlights"][0]["evidence"] = [ev("fred:CPIAUCSL")]
out, rep = validate(raw, stats=stats_u)
assert len(out["highlights"]) == 4

# ── 4. evidence sai số bị loại; dung sai 1% tương đối hoặc 0,01 tuyệt đối (lấy cái lớn hơn) ─────
last = STATS["fred:DGS10"]["last"]
for mult, expect_ok in ((1.0, True), (1.009, True), (1.02, False), (0.97, False)):
    raw = good_raw(); raw["regimes"][0]["evidence"] = [ev("fred:DGS10", "last", mult)]
    out, rep = validate(raw)
    assert (len(out["regimes"]) == 3) == expect_ok, (mult, rep)
cpi = STATS["wc:cpi:0"]["last"]        # giá trị nhỏ: sai ≤ 0,01 tuyệt đối vẫn được (tolerance abs lớn hơn 1%)
raw = good_raw(); raw["regimes"][0]["evidence"] = [{"series_id": "wc:cpi:0", "field": "last", "value": cpi + 0.009}]
assert len(validate(raw)[0]["regimes"]) == 3
raw["regimes"][0]["evidence"] = [{"series_id": "wc:cpi:0", "field": "last", "value": cpi + 0.2}]
assert len(validate(raw)[0]["regimes"]) == 2
raw = good_raw(); raw["regimes"][0]["evidence"] = [{"series_id": "fred:DGS10", "field": "median", "value": 1}]   # field lạ
assert len(validate(raw)[0]["regimes"]) == 2
raw = good_raw(); raw["regimes"][0]["evidence"] = [{"series_id": "fred:DGS10", "field": "last", "value": "4.8"}]   # value không phải số
assert len(validate(raw)[0]["regimes"]) == 2
# một evidence sai nhưng còn evidence đúng -> chỉ bỏ evidence sai, giữ mục
raw = good_raw(); raw["regimes"][0]["evidence"] = [ev("fred:DGS10", "last", 5.0), ev("fred:DGS10", "pctile")]
out, rep = validate(raw)
assert len(out["regimes"]) == 3 and len(out["regimes"][0]["evidence"]) == 1 and rep["evidence_dropped"] == 1
# evidence ≤ 4 phần tử
raw = good_raw(); raw["regimes"][0]["evidence"] = [ev("fred:DGS10", f) for f in ("last", "chg_3m", "chg_1y", "pctile", "min", "max")]
assert len(validate(raw)[0]["regimes"][0]["evidence"]) == 4

# ── 5. > 30% mục bị loại -> cả lần chạy hỏng ───────────────────────────────────
raw = good_raw()
for i in range(0, 5):                                     # 5/16 = 31% mục mất hết evidence
    raw["charts"][i]["evidence"] = [ev("fred:DGS10", "last", 2.0)]
out, rep = validate(raw)
assert rep["ok"] is False and "30%" in rep["reason"] and rep["dropped_items"] == 5, rep
raw = good_raw()
for i in range(0, 4):                                     # 4/16 = 25% -> vẫn ổn
    raw["charts"][i]["evidence"] = [ev("fred:DGS10", "last", 2.0)]
assert validate(raw)[1]["ok"] is True
assert validate({})[1]["ok"] is False and validate("rác")[1]["ok"] is False

# ── 6. suy đoán lọt vào observation: chuyển sang inference nếu tách được, nếu không gắn flag ──
raw = good_raw()
raw["charts"][0]["observation"] = "Lợi suất 10 năm ở 4,8%. Có thể Fed sẽ giữ lãi suất lâu hơn."
raw["charts"][1]["observation"] = "Giá giảm vì nhu cầu yếu."                                     # một câu duy nhất -> không tách được
raw["highlights"][0]["observation"] = "CPI tăng. Giá dầu giảm do nhu cầu suy yếu."
raw["regimes"][0]["summary"] = "Mức cao. Nhiều khả năng còn kéo dài."
raw["headline"] = "Lợi suất cao khiến định giá chịu áp lực."
out, rep = validate(raw)
c0, c1 = out["charts"][0], out["charts"][1]
assert c0["observation"] == "Lợi suất 10 năm ở 4,8%." and c0["inference"].startswith("Có thể Fed") and "flag" not in c0
assert c1["observation"] == "Giá giảm vì nhu cầu yếu." and c1["flag"] == "observation_has_inference" and c1["inference"] == ""
assert out["highlights"][0]["observation"] == "CPI tăng." and "do nhu cầu" in out["highlights"][0]["inference"]
assert out["regimes"][0]["summary"] == "Mức cao." and out["regimes"][0]["inference"].startswith("Nhiều khả năng")
assert out["headline_flag"] == "observation_has_inference"
assert any("observation_has_inference" in w or "headline" in w for w in rep["warnings"]) and rep["fixed"]
# không kích hoạt nhầm: "do" nằm trong từ khác; "dong" là tên chuỗi
raw = good_raw(); raw["charts"][0]["observation"] = "Giá dong đứng yên; độ dốc đường cong không đổi."
out, rep = validate(raw)
assert "flag" not in out["charts"][0] and out["charts"][0]["inference"] == ""
for phrase in ("vì", "do", "bởi", "nhờ", "dẫn tới", "khiến", "sẽ", "có thể", "nhiều khả năng", "dự kiến"):
    raw = good_raw(); raw["charts"][0]["observation"] = f"Lợi suất {phrase} tăng."
    assert validate(raw)[0]["charts"][0].get("flag") == "observation_has_inference", phrase
# trường inference của AI KHÔNG bị coi là lẫn suy đoán
raw = good_raw(); raw["charts"][0]["inference"] = "Có thể do Fed giữ lãi suất."
out, rep = validate(raw)
assert out["charts"][0]["inference"] == "Có thể do Fed giữ lãi suất." and "flag" not in out["charts"][0]

# ── 7. không viết "5 năm" khi window_years < 4 ──────────────────────────────────
raw = good_raw()
raw["charts"][0] = {"priority": 1, "title": "Dầu WTI", "series": [{"id": "wc:dau_wti:0", "tf": "raw"}], "range": "ALL", "rebase": False,
                    "observation": "Giá dầu thấp nhất 5 năm.", "inference": "", "tickers": [], "evidence": [ev("wc:dau_wti:0")]}
out, rep = validate(raw)
assert any("5 năm" in w and "wc:dau_wti:0" in w for w in rep["warnings"]), rep["warnings"]
raw["charts"][0]["observation"] = "Giá dầu thấp nhất trong ~2,0 năm dữ liệu."
assert not any("5 năm" in w for w in validate(raw)[1]["warnings"])
raw = good_raw(); raw["charts"][0]["observation"] = "Lợi suất cao nhất 5 năm."      # DGS10 có ≥ 4 năm -> không cảnh báo
assert not any("5 năm" in w for w in validate(raw)[1]["warnings"])

# ── 8. ràng buộc khác: tf/range/title/tickers/số chuỗi/số biểu đồ ───────────────────
raw = good_raw()
raw["charts"][0].update(title="x" * 100, range="10Y", tickers=["mbb", "VNM", "MBB", "TCB"])
raw["charts"][0]["series"] = [{"id": "fred:DGS10", "tf": "log"}, {"id": "fred:DFF", "tf": "yoy"}, {"id": "fred:VIXCLS", "tf": "diff"}, {"id": "fred:CPIAUCSL", "tf": "yoy"},
                              {"id": "wc:cpi:0", "tf": "raw"}]
out, rep = validate(raw)
c = out["charts"][0]
assert len(c["title"]) <= 60 and c["range"] == "3Y" and c["tickers"] == ["MBB", "TCB"]
assert [s["tf"] for s in c["series"]] == ["raw", "raw", "diff", "yoy"] and len(c["series"]) == 4     # tf lạ -> raw; yoy cho rate -> raw; cắt còn 4
raw = good_raw(); raw["charts"] = raw["charts"] + copy.deepcopy(raw["charts"])                                                # 16 biểu đồ -> cắt còn 12 theo priority
for i, ch in enumerate(raw["charts"]):
    ch["priority"] = 16 - i
out, rep = validate(raw)
assert len(out["charts"]) == 12 and [c["priority"] for c in out["charts"]] == list(range(1, 13)) and rep["ok"]
assert validate(good_raw(), wl=None)[0]["charts"][0]["tickers"] == ["MBB"]

# ── 9. lịch sử: ≤ 24 bản, cùng ngày ghi đè ─────────────────────────────────────
out, rep = validate(good_raw()); out.update(as_of="2026-12-17", generated_at="2026-12-17T08:00+07:00")
e = AO.history_entry(out)
assert set(e) == {"as_of", "generated_at", "headline", "regimes", "chart_titles", "top_highlights"} and len(e["top_highlights"]) == 3
hist = {"items": []}
for i in range(30):
    hist = AO.update_history(hist, dict(e, as_of=(date(2026, 1, 1) + timedelta(days=i)).isoformat(), generated_at=f"g{i}"))
assert len(hist["items"]) == 24 and hist["items"][-1]["as_of"] == "2026-01-30" and hist["items"][0]["as_of"] == "2026-01-07"
hist = AO.update_history(hist, dict(e, as_of="2026-01-30", headline="GHI ĐÈ", generated_at="gz"))
assert len(hist["items"]) == 24 and hist["items"][-1]["headline"] == "GHI ĐÈ"
# {PREVIOUS}: 3 bản gần nhất, bỏ bản cùng ngày, ≤ 600 token
big = {"items": [dict(e, as_of=f"2026-02-{i:02d}", headline="H" * 400, top_highlights=["t" * 200] * 3, chart_titles=["c" * 50] * 12) for i in range(1, 9)]}
prev = AO.render_previous(big["items"], as_of="2026-02-08")
assert len(prev) <= 600 * 3 and prev.count("[2026-") == 3 and "2026-02-08" not in prev and "[2026-02-07]" in prev
assert AO.render_previous([], "2026-01-01").startswith("(chưa có")

# ── 10. prompt = đúng nội dung Prompt 1: SYSTEM + SCHEMA + USER, đã điền hết placeholder ─────────────
parts = AO.load_prompt_parts()
src = (HERE / "ai_outlook_prompt.md").read_text(encoding="utf-8")
assert src.strip() == open("/mnt/user-data/uploads/Prompt_1_API_nhan_dinh_vi_mo.md", encoding="utf-8").read().strip() \
    if os.path.exists("/mnt/user-data/uploads/Prompt_1_API_nhan_dinh_vi_mo.md") else True
assert "TÁCH QUAN SÁT và SUY ĐOÁN" in parts[0] and "NGÀY PHÂN TÍCH: {AS_OF}" in parts[1] and '"as_of": "YYYY-MM-DD"' in parts[2]
pr = AO.build_prompt(parts, "2026-12-17", "2026-12-16", "MBB — Ngân hàng", "CATALOG_X", "TABLE_X", "FLAGS_X", "PREV_X")
assert not re.search(r"\{[A-Z_]+\}", pr) and all(x in pr for x in ("2026-12-16", "MBB — Ngân hàng", "CATALOG_X", "TABLE_X", "FLAGS_X", "PREV_X"))
assert pr.index("NGUYÊN TẮC BẮT BUỘC") < pr.index('"as_of": "YYYY-MM-DD"') < pr.index("NGÀY PHÂN TÍCH")
wl = AO.load_watchlist()
assert wl.get("MBB") == "Ngân hàng" and "TCX" in wl and wl["TCX"] is None and "ngành chưa rõ" in AO.render_watchlist(wl)


# ── 11. cổng tiết kiệm hạn mức + main() với Gemini giả ───────────────────────────
class FakeRouter:
    def __init__(self, payload):
        self.payload, self.calls, self.prompts = payload, 0, []

    def call(self, prompt, schema=None, validate=None, **kw):
        self.calls += 1
        self.prompts.append(prompt)
        assert schema is not None and kw.get("temperature") == 0.2
        assert validate(self.payload)
        return copy.deepcopy(self.payload), "fake-model"


def run_main(tmp, router, env, now=NOW):
    AO.STATS_FILE, AO.OUTPUT_FILE, AO.HISTORY_FILE = tmp / "ai_stats.json", tmp / "ai_outlook.json", tmp / "ai_outlook_history.json"
    AO.make_router = lambda: router
    for k in ("GEMINI_API_KEY", "AI_OUTLOOK_FORCE", "AI_OUTLOOK_DRY"):
        os.environ.pop(k, None)
    os.environ.update(env)
    buf = io.StringIO()
    with redirect_stdout(buf), redirect_stderr(buf):
        code = AO.main(now)
    return code, buf.getvalue()


def write_stats(tmp, **kw):
    cat, st, fl = make_stats(**kw)
    (tmp / "ai_stats.json").write_text(json.dumps({"catalog": cat, "stats": st, "flags": fl}), encoding="utf-8")
    return cat, st


with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    cat, st = write_stats(tmp)
    payload = good_raw()
    R = FakeRouter(payload)

    # thiếu key -> thoát 0, không gọi, không tạo file
    code, log = run_main(tmp, R, {})
    assert code == 0 and R.calls == 0 and not AO.OUTPUT_FILE.exists() and "GEMINI_API_KEY" in log

    # DRY: in prompt đầy đủ, không gọi, không ghi
    code, log = run_main(tmp, R, {"AI_OUTLOOK_DRY": "1"})
    assert code == 0 and R.calls == 0 and not AO.OUTPUT_FILE.exists() and "NGUYÊN TẮC BẮT BUỘC" in log and "DRY RUN" in log
    assert "fred:DGS10 | " in log and not re.search(r"\{[A-Z_]+\}", log.split("DRY RUN")[0].split("NGÀY PHÂN TÍCH")[1])

    # lần đầu: gọi 1 request và ghi file + lịch sử
    code, log = run_main(tmp, R, {"GEMINI_API_KEY": "k"})
    assert code == 0 and R.calls == 1, log
    o = json.loads(AO.OUTPUT_FILE.read_text(encoding="utf-8"))
    assert {"generated_at", "as_of", "data_as_of", "model", "prompt_version", "input_hash", "report"} <= set(o)
    assert o["model"] == "fake-model" and o["as_of"] == "2026-12-17" and len(o["charts"]) == 8 and o["quality_lines"] is not None
    h1 = json.loads(AO.HISTORY_FILE.read_text(encoding="utf-8"))
    assert len(h1["items"]) == 1 and h1["items"][0]["as_of"] == "2026-12-17"

    # hash không đổi -> 0 request
    code, log = run_main(tmp, R, {"GEMINI_API_KEY": "k"})
    assert R.calls == 1 and "0 request" in log
    # FORCE=1 -> gọi lại (cùng ngày -> ghi đè lịch sử, vẫn 1 bản)
    code, log = run_main(tmp, R, {"GEMINI_API_KEY": "k", "AI_OUTLOOK_FORCE": "1"})
    assert R.calls == 2 and len(json.loads(AO.HISTORY_FILE.read_text(encoding="utf-8"))["items"]) == 1

    # hash đổi nhưng chỉ nhích nhẹ (chưa 7 ngày, không điểm tháng mới, rủi ro không lệch lớn) -> 0 request
    write_stats(tmp, dgs10_last=4.61)
    code, log = run_main(tmp, R, {"GEMINI_API_KEY": "k"})
    assert R.calls == 2 and "0 request" in log, log
    # (c) chuỗi rủi ro lệch ≥ 2σ so với lần trước -> gọi
    write_stats(tmp, dgs10_last=9.0)
    code, log = run_main(tmp, R, {"GEMINI_API_KEY": "k"})
    assert R.calls == 3 and "(c)" in log, log
    # (b) đã ≥ 7 ngày
    write_stats(tmp, dgs10_last=9.01)
    code, log = run_main(tmp, R, {"GEMINI_API_KEY": "k"}, now=NOW + timedelta(days=7, minutes=1))
    assert R.calls == 4 and "(b)" in log, log
    # (a) điểm dữ liệu mới của chuỗi tháng
    old = json.loads(AO.OUTPUT_FILE.read_text(encoding="utf-8"))
    old["input_snapshot"]["fred:CPIAUCSL"][0] = "2026-09-01"
    old["input_hash"] = "x"
    AO.OUTPUT_FILE.write_text(json.dumps(old), encoding="utf-8")
    code, log = run_main(tmp, R, {"GEMINI_API_KEY": "k"}, now=NOW + timedelta(days=7, minutes=1, hours=-1000))
    assert R.calls == 5 and "(a)" in log, log

    # output hỏng (> 30% bị loại) -> giữ file cũ, thoát 0
    before = AO.OUTPUT_FILE.read_text(encoding="utf-8")
    bad = good_raw()
    for ch in bad["charts"]:
        ch["evidence"] = [ev("fred:DGS10", "last", 3.0)]
    RB = FakeRouter(bad)
    code, log = run_main(tmp, RB, {"GEMINI_API_KEY": "k", "AI_OUTLOOK_FORCE": "1"})
    assert code == 0 and RB.calls == 1 and AO.OUTPUT_FILE.read_text(encoding="utf-8") == before and "giữ file cũ" in log

    # router ném lỗi (hết hạn mức…) -> giữ file cũ, thoát 0
    class Boom:
        def call(self, *a, **k):
            raise RuntimeError("hết hạn mức")
    code, log = run_main(tmp, Boom(), {"GEMINI_API_KEY": "k", "AI_OUTLOOK_FORCE": "1"})
    assert code == 0 and AO.OUTPUT_FILE.read_text(encoding="utf-8") == before

    # chưa có ai_stats.json -> thoát 0
    (tmp / "ai_stats.json").unlink()
    assert run_main(tmp, R, {"GEMINI_API_KEY": "k", "AI_OUTLOOK_FORCE": "1"})[0] == 0

# ── 12. quyết định gọi (hàm thuần) ────────────────────────────────────────────────
ids = [c["id"] for c in PCAT]
h = AO.input_hash(S.render_stats_table(STATS, CATALOG), "f")
snap = AO.snapshot_of(STATS, ids)
oldf = {"generated_at": NOW.isoformat(), "prompt_version": AO.PROMPT_VERSION, "input_hash": "khac", "input_snapshot": snap}
assert AO.decide_call(None, STATS, PCAT, ids, h, NOW)[0] is True
assert AO.decide_call(oldf, STATS, PCAT, ids, h, NOW) == (False, AO.decide_call(oldf, STATS, PCAT, ids, h, NOW)[1])
assert AO.decide_call(dict(oldf, input_hash=h), STATS, PCAT, ids, h, NOW + timedelta(days=30))[0] is False     # hash không đổi -> không gọi, kể cả quá 7 ngày
assert AO.decide_call(dict(oldf, prompt_version="cũ"), STATS, PCAT, ids, h, NOW)[0] is True
assert AO.decide_call(oldf, STATS, PCAT, ids, h, NOW, force=True)[0] is True
# trong test_ai_stats đã kiểm sd_3m; ở đây sd_3m có và đủ để (c) chạy
assert STATS["fred:DGS10"]["sd_3m"] and AO.S._match("fred:DGS10", S.RISK_IDS)

# ── 13. kiểm tra tĩnh hợp đồng bất biến của index.html (mục 3) ───────────────────────────
def js_functions(src, prefix):
    out = {}
    for m in re.finditer(r"(?:async\s+)?function\s+(" + prefix + r"\w*)\s*\(", src):
        i = src.index("{", m.end())
        depth, j = 0, i
        while j < len(src):
            c = src[j]
            if c == "{": depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out[m.group(1)] = src[i: j + 1]
    return out


html = "\n".join(p.read_text(encoding="utf-8") for p in [HERE.parent / "index.html", *sorted((HERE.parent / "assets" / "js").glob("*.js"))])
fns = js_functions(html, "renderMktAi")
assert "renderMktAi" in fns, "index.html chưa có hàm renderMktAi*"
FORBIDDEN = [r"savePref\(", r"localStorage\.setItem\(", r"mktSaveMacroCharts\(", r"mktState\.macroCharts\b", r"sessionStorage\.setItem\("]
for name, body in fns.items():
    for pat in FORBIDDEN:
        assert not re.search(pat, body), f"{name} vi phạm hợp đồng bất biến: {pat}"
assert len(fns) >= 3, fns.keys()
# chỉ duy nhất hàm "Thêm vào biểu đồ của tôi" được đụng tới macroCharts, và nó nằm NGOÀI renderMktAi*
adders = js_functions(html, "mktAiAddToMine")
assert len(adders) == 1 and "mktState.macroCharts" in list(adders.values())[0]
assert "mktAiAddToMine(" in "".join(fns.values())                       # chỉ gọi khi bấm nút
print("PASSED")
