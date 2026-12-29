"""Test offline phần điểm cần chú ý của portfolio/overview_ai.py."""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "portfolio")]

import overview_ai as O  # noqa: E402

today = date(2026, 12, 29)
feed = {"generated_at": "2026-12-29T08:00+07:00", "highlights": [
    {"id": "a", "stars": 5, "time": "2026-12-29T00:00", "title": "Tin mới", "ctx": "x"},
    {"id": "b", "stars": 5, "time": "2026-12-01T00:00", "title": "Tin cũ", "ctx": "x"}]}
news = O.build_news_context(feed, today)
assert "Tin mới" in news and "Tin cũ" not in news
assert O.build_news_context({"generated_at": "2026-12-01"}, today) == ""
stats = {"catalog": [{"id": "s", "name": "Lãi suất X", "unit": "%"}],
         "stats": {"s": {"quality": "ok", "last": 5, "chg_3m": 2, "sd_3m": 0.5, "last_date": "2026-12-28"}}}
assert "Lãi suất X" in O.build_macro_context({}, stats, today)

rv = {"tone": "Ổn", "headline": "h", "summary": "s",
      "points": [{"label": "a", "tone": "Ổn", "text": "t"}] * 2,
      "alerts": [{"tab": "news", "title": "T", "text": "nội dung"}, {"tab": "khac", "title": "T", "text": "x"}]}
assert [a["tab"] for a in O.clean_review(rv)["alerts"]] == ["news"]
assert O.clean_review({**rv, "alerts": None})["alerts"] == []
print("PASSED")
