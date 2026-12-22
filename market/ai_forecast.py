#!/usr/bin/env python3
"""Gemini tra tin (Google Search) rồi dự phóng LNST mẹ cả năm + đợt phát hành chưa vào BCTC -> data/forecast_ai.json.
Không có tin mới thì AI tự ước lượng. Lỗi / hết quota: giữ số cũ."""
import json, sys
from datetime import date, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "crawl"))
import gemini_router as G

OUT = ROOT / "data" / "forecast_ai.json"
YEAR, MAX_CALLS, FRESH_DAYS = 2026, 6, 7

def parse(text):
    try:
        d = json.loads(text[text.index("{"):text.rindex("}") + 1])
        float(d["np_ty"]); assert d["basis"] in ("news", "estimate")
        return d
    except Exception:
        return None

def main():
    from google.genai import types
    out = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    router = G.GeminiRouter(G.MODEL_CHAIN, G.MODEL_LIMITS, ROOT / "data" / "news" / "gemini_usage.json")
    router.tools = [types.Tool(google_search=types.GoogleSearch())]
    today, calls = date.today(), 0
    files = [f for f in (ROOT / "data" / "stocks").glob("*.json") if f.stem != "index"]
    for f in sorted(files, key=lambda f: out.get(f.stem, {}).get("updated", "")):   # cũ nhất trước
        t, doc = f.stem, json.loads(f.read_text(encoding="utf-8"))
        fin = sorted(doc.get("fin", []), key=lambda r: (r["y"], r["q"]))[-6:]
        if not fin: continue
        last = f"{fin[-1]['y']}Q{fin[-1]['q']}"
        old = out.get(t, {})
        if old.get("last_q") == last and old.get("updated", "") > str(today - timedelta(days=FRESH_DAYS)): continue
        if calls >= MAX_CALLS: break
        calls += 1
        q = [{k: r.get(k) for k in ("y", "q", "np", "eq", "cap")} for r in fin]
        ev = [{k: e.get(k) for k in ("id", "t", "r", "ex")} for e in doc.get("ev", [])
              if e.get("c") == "ISS" and not e.get("dup_of") and str(YEAR) in f"{e.get('t')} {e.get('ex')} {e.get('pub')}"]
        prompt = f"""Hôm nay {today}. Mã {t} (Việt Nam). Tìm tin mới nhất về ước lãi {YEAR}, điều chỉnh kế hoạch, phát hành cổ phiếu.
BCTC quý (VND): {json.dumps(q)}
Sự kiện vốn: {json.dumps(ev, ensure_ascii=False)}
Kế hoạch {YEAR}: {json.dumps([r for r in doc.get("forecast", []) if r.get("y") == YEAR])}
Giá phát hành chưa công bố thì ước lượng theo tỷ lệ giá phát hành/thị giá các đợt trước.
Chỉ trả JSON: {{"np_ty": LNST cổ đông mẹ cả năm {YEAR} (tỷ, lỗ là số âm), "basis": "news" nếu dựa trên tin công bố, "estimate" nếu tự ước lượng,
"note": "1-2 câu lý do", "compare": "2-3 câu đánh giá nên tin cách nào cho mã này: theo đà quý, kế hoạch công ty hay AI, vì sao", "sources": [url], "events": {{"<id>": {{"price": đồng/cp, "in_year": hoàn tất trong {YEAR} hay không, "basis": "news"|"estimate"}}}}}}
Không có tin thì vẫn ước lượng từ đà các quý và mùa vụ. Không bịa nguồn."""
        try:
            text, model = router.call(prompt, thinking="low", validate=parse, tag="ai_forecast")
        except RuntimeError as e:
            print(f"{t}: {e}"); break
        out[t] = {**parse(text), "updated": str(today), "last_q": last, "model": model}
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{t}: {out[t]['np_ty']} tỷ ({out[t]['basis']})")

if __name__ == "__main__":
    main()
