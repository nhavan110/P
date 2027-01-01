#!/usr/bin/env python3
"""Test offline: crawl/web_search.py (giả agent và việc tải bài). Chạy: python tests/test_web_search.py"""
import json, os, sys, tempfile
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "crawl"))
import article_text
import gemini_router as G
import web_search as W

os.environ["GEMINI_API_KEY"] = "test-key"
os.environ.pop("AGY_SEARCH", None)
article_text.read_many = lambda lists, max_chars=0: [(u[0], "" if "bia" in u[0] else "tin AAA BBB") for u in lists]
today = str(date.today())
answer = json.dumps([{"ticker": t, "title": "x", "url": u, "date": d} for t, u, d in (
    ("AAA", "https://bao.vn/a", today), ("AAA", "https://bao.vn/bia", today), ("AAA", "https://bao.vn/cu", "2001-01-01"),
    ("BBB", "https://bao.vn/b", today), ("CCC", "https://bao.vn/nham", today), ("ZZZ", "https://bao.vn/z", today))])
used, calls = True, []


async def fake(prompt):
    calls.append(prompt)
    return answer, used

W._ask = fake
waits = []
W.time.sleep = waits.append
tmp = Path(tempfile.mkdtemp())
W.CACHE = tmp / "news.json"
router = G.GeminiRouter(G.MODEL_CHAIN, G.MODEL_LIMITS, tmp / "u.json")
rss = lambda t: ["rss " + t]

got = W.search_tickers(["AAA", "BBB", "CCC"], router, rss)
assert [r["url"] for r in got["AAA"]] == ["https://bao.vn/a"] and got["BBB"][0]["url"] == "https://bao.vn/b"
assert got["CCC"] == ["rss CCC"]                                   # bài không nhắc đúng mã -> bỏ
assert len(calls) == 1 and router.st["used"][W.MODEL] == W.MODEL_CALLS and waits == [W.INTERVAL]
W.search_tickers(["AAA", "BBB"], router, rss)
assert len(calls) == 1                                             # dùng lại tin đã lưu

os.environ["AGY_SEARCH"] = "0"
assert W.search_tickers(["AAA"], router, rss) == {"AAA": ["rss AAA"]}
del os.environ["AGY_SEARCH"]

used = False                                                       # không gọi search_web -> RSS, thôi thử
many = [f"M{i:02}" for i in range(9)]
assert W.search_tickers(many, router, rss)["M08"] == ["rss M08"] and len(calls) == 2
async def no_sdk(prompt):                                           # thiếu SDK -> không trừ hạn mức
    raise ImportError("google.antigravity")

W._ask, W._broken = no_sdk, False
before = router.st["used"][W.MODEL]
assert W.search_tickers(["NEW"], router, rss) == {"NEW": ["rss NEW"]}
assert router.st["used"][W.MODEL] == before
print("ALL WEB SEARCH TESTS PASSED")
