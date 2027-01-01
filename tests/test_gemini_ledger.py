#!/usr/bin/env python3
"""Test offline: sổ hạn mức Gemini DÙNG CHUNG (crawl/gemini_router.py) — ai_outlook.py và overview_ai.py đều ghi vào sổ;
merge driver gộp sổ khi news.yml và market.yml cùng ghi. Chạy: python market/test_gemini_ledger.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "crawl"), str(ROOT / "market"), str(ROOT / "portfolio")]
import gemini_router as G
import ai_outlook as AO
import overview_ai as OV

# ── merge_ledgers: cộng dồn request của 2 workflow chạy song song, không mất request nào ───────────
base = {"day": "2026-12-17", "used": {"m1": 3}, "dead": {}, "flags": {}}
a = {"day": "2026-12-17", "used": {"m1": 4, "m2": 1}, "dead": {}, "flags": {}}                 # news: +1 m1, +1 m2
b = {"day": "2026-12-17", "used": {"m1": 5}, "dead": {"m3": "hết quota"}, "flags": {"m1": {"no_thinking": True}}}   # market: +2 m1
m = G.merge_ledgers(base, a, b)
assert m["used"] == {"m1": 6, "m2": 1} and m["dead"] == {"m3": "hết quota"} and m["flags"]["m1"]["no_thinking"] is True, m
new_day = {"day": "2026-12-18", "used": {"m1": 1}, "dead": {}, "flags": {}}
assert G.merge_ledgers(base, a, new_day) == new_day and G.merge_ledgers(base, new_day, a) == new_day      # khác ngày: lấy sổ ngày mới
assert G.merge_ledgers({}, a, b)["used"] == {"m1": 5, "m2": 1}                                           # base rỗng/lỗi: lấy max, không đếm đúp
assert G.merge_ledgers({"day": "2026-12-16", "used": {"m1": 99}}, a, b)["used"] == {"m1": 9, "m2": 1}    # base ngày cũ: 2 bên đếm từ 0 -> cộng
assert G.merge_ledgers({}, {}, {})["used"] == {}
with tempfile.TemporaryDirectory() as td:                                                                # CLI đúng giao thức merge driver của git
    fs = {}
    for k, v in (("O", base), ("A", a), ("B", b)):
        fs[k] = os.path.join(td, k)
        json.dump(v, open(fs[k], "w"))
    r = subprocess.run([sys.executable, str(ROOT / "crawl" / "gemini_router.py"), "merge-driver", fs["O"], fs["A"], fs["B"]])
    assert r.returncode == 0 and json.load(open(fs["A"]))["used"] == {"m1": 6, "m2": 1}
assert "merge=geminiusage" in (ROOT / ".gitattributes").read_text(encoding="utf-8")

# ── mỗi request của ai_outlook / overview_ai được ghi vào sổ ────────────────────────────────
os.environ["GEMINI_API_KEY"] = "test-key"
PAYLOAD = {"as_of": "2026-12-17", "headline": "h", "charts": [{"x": 1}]}


def patch_generate(payload):
    calls = []

    def fake(self, m, contents, schema, temperature, max_out, thinking):
        calls.append(m)
        return SimpleNamespace(parsed=payload, text="", usage_metadata=None)
    G.GeminiRouter._generate = fake
    return calls


with tempfile.TemporaryDirectory() as td:
    ledger = Path(td) / "gemini_usage.json"
    calls = patch_generate(PAYLOAD)
    router = G.GeminiRouter(G.MODEL_CHAIN, G.MODEL_LIMITS, ledger)
    data, model = AO.call_gemini("prompt", router)
    assert data["headline"] == "h" and len(calls) == 1
    st = json.loads(ledger.read_text(encoding="utf-8"))
    assert sum(st["used"].values()) == 1 and st["used"][calls[0]] == 1, st        # request được ghi vào sổ TRƯỚC khi gọi

    # overview_ai không còn tự gọi genai riêng: đi qua cùng router -> cùng sổ
    review = {"tone": "Ổn", "headline": "H", "summary": "S", "points": [{"label": "a", "tone": "Ổn", "text": "t"}, {"label": "b", "tone": "Tốt", "text": "u"}], "watch": ["w"]}
    calls2 = patch_generate(review)
    old_root = OV.ROOT
    OV.ROOT = Path(td)
    try:
        out, model = OV.call_gemini("prompt")
    finally:
        OV.ROOT = old_root
    assert out["tone"] == "Ổn" and len(out["points"]) == 2 and len(calls2) == 1
    st2 = json.loads((Path(td) / "data" / "news" / "gemini_usage.json").read_text(encoding="utf-8"))
    assert sum(st2["used"].values()) == 1, st2
    # thiếu key -> ném lỗi để main() bỏ qua, không gọi gì
    del os.environ["GEMINI_API_KEY"]
    try:
        OV.call_gemini("p")
        raise AssertionError("phải ném lỗi khi thiếu key")
    except RuntimeError:
        pass

# news_pipeline vẫn import được tên cũ từ module chung (không đổi hành vi)
sys.path.insert(0, str(ROOT / "crawl"))
try:
    import news_pipeline as NP
    from datetime import timedelta
    with tempfile.TemporaryDirectory() as td:          # không có AI -> giữ bản tin AI còn mới
        p = Path(td) / "feed.json"
        p.write_text(json.dumps({"generated_at": NP.NOW.isoformat(), "stats": {"ai": True}}), encoding="utf-8")
        no_ai, has_ai = {"stats": {"ai": False}}, {"stats": {"ai": True}}
        assert NP.keep_old_feed(no_ai, p) and not NP.keep_old_feed(has_ai, p)
        assert not NP.keep_old_feed(no_ai, p, NP.NOW + timedelta(hours=37))
        assert not NP.keep_old_feed(no_ai, Path(td) / "khong-co.json")
    assert NP.GeminiRouter is G.GeminiRouter and NP.MODEL_CHAIN == G.MODEL_CHAIN and NP.parse_json_response is G.parse_json_response
except ImportError as e:      # runner không cài feedparser (requirements gốc) -> bỏ qua phần này
    print("(bỏ qua kiểm tra news_pipeline:", e, ")")
print("PASSED")
