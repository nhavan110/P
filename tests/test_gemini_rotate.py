"""Model dính 429 thì lệnh gọi chuyển sang model khác. Chạy: python tests/test_gemini_rotate.py"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "crawl"))
import gemini_router as G

with tempfile.TemporaryDirectory() as d:
    r = G.GeminiRouter(["a", "b"], {"a": (5, 20), "b": (5, 20)}, Path(d) / "u.json")
    r.cool["a"] = 0
    assert r._pick(set())[0] == "a"
    assert r._pick(set(), {"a"})[0] == "b"          # tránh model vừa 429
    assert r._pick(set(), {"a", "b"})[0] == "a"     # hết lựa chọn thì quay lại
print("PASSED")
