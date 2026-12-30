"""Kiểm tra cấu trúc data/company_ai.json theo docs/company-ai-prompt.md."""
import json
from pathlib import Path

GROUPS = ["ROE", "Tăng trưởng", "Chất lượng tăng trưởng", "Biên lợi nhuận",
          "Đòn bẩy & lãi vay", "Chi phí", "Vốn lưu động & dòng tiền"]


def test_scores():
    data = json.loads((Path(__file__).resolve().parents[1] / "data" / "company_ai.json").read_text(encoding="utf-8"))
    for ticker, co in data["companies"].items():
        scores = co["financials"]["scores"]
        assert [s["group"] for s in scores] == GROUPS, ticker
        for s in scores:
            assert s.get("rating") in ("Tốt", "Ổn", "Cảnh báo", "Không áp dụng"), (ticker, s["group"])
            assert s.get("comment") and s.get("evidence"), (ticker, s["group"])


if __name__ == "__main__":
    test_scores()
    print("PASSED")
