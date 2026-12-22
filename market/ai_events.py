#!/usr/bin/env python3
"""Lớp 2 lọc sự kiện phát hành trùng: quy tắc (stock_store.mark_superseded) chạy trước, Gemini (Google Search) phân xử phần còn mơ hồ.

Mã được hỏi: còn dòng ISS CHƯA có ngày GDKHQ công bố trong RECENT_DAYS. Phán quyết lưu ở data/events_ai.json (chỉ hỏi lại khi
danh sách đổi hoặc quá FRESH_DAYS) rồi áp lên data/stocks/<MÃ>.json. Thiếu key / lỗi: áp phán quyết đã lưu, còn lại theo quy tắc.
Chốt chặn: AI không bao giờ bỏ dòng đã có ngày GDKHQ; mọi thay đổi cần confidence=high và có link nguồn."""
import hashlib, json, sys
from datetime import date, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "crawl"))
sys.path.insert(0, str(ROOT / "market"))
import stock_store as ss

OUT = ROOT / "data" / "events_ai.json"
STOCKS = ROOT / "data" / "stocks"
MAX_CALLS, FRESH_DAYS, RECENT_DAYS = 4, 14, 540
ACTIONS = ("keep", "duplicate", "cancelled")


def recent_issues(events, today):
    since = str(today - timedelta(days=RECENT_DAYS))
    return [e for e in events if e.get("c") == "ISS" and (e.get("pub") or "") >= since]


def needs_ai(events, today):
    return any(not e.get("ex") and (e.get("r") or 0) > 0 for e in recent_issues(events, today))


def fingerprint(events, today):
    rows = sorted([e["id"], e.get("r"), e.get("ex"), e.get("pub")] for e in recent_issues(events, today))
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:12]


def parse(text):
    try:
        v = json.loads(text[text.index("{"):text.rindex("}") + 1])["verdicts"]
        assert isinstance(v, dict) and all(x.get("action") in ACTIONS for x in v.values())
        return v
    except Exception:
        return None


def apply_verdicts(events, verdicts):
    """Quy tắc trước, sau đó phán quyết AI đè lên nếu qua được chốt chặn."""
    out = ss.mark_superseded(events)
    by_id = {e["id"]: e for e in out}
    for eid, v in (verdicts or {}).items():
        e = by_id.get(eid)
        src = [u for u in (v.get("sources") or []) if str(u).startswith("http")]
        if not e or e.get("c") != "ISS" or e.get("ex") or v.get("confidence") != "high" or not src:
            continue
        if v.get("action") == "keep":
            e.pop("dup_of", None)
            continue
        if v.get("action") == "duplicate":
            new = by_id.get(v.get("dup_of"))
            if (not new or new is e or new.get("dup_of") or new.get("c") != "ISS"
                    or ss._issue_kind(new.get("t")) != ss._issue_kind(e.get("t"))):
                continue
            target = new["id"]
        elif v.get("action") == "cancelled":
            target = "cancelled"
        else:
            continue
        e.update(dup_of=target, dup_by="ai", dup_why=str(v.get("reason") or "")[:200], dup_src=src[0])
    return out


def prompt(ticker, events, today):
    rows = [{k: e.get(k) for k in ("id", "t", "r", "ex", "pub", "dup_of")} for e in recent_issues(events, today)]
    return f"""Hôm nay {today}. Mã {ticker} (Việt Nam). Dưới đây là các sự kiện phát hành cổ phiếu từ một nguồn dữ liệu có thể giữ cả bản kế hoạch cũ.
r = số cp mới / cp cũ; ex = ngày GDKHQ (null = chưa có); pub = ngày công bố; dup_of = quy tắc tự động đang coi là bị thay thế.
{json.dumps(rows, ensure_ascii=False)}
Tra tin công bố và phán quyết CHO TỪNG dòng có ex = null:
- "duplicate": cùng một đợt với một dòng khác trong danh sách (ghi id dòng được giữ vào dup_of).
- "cancelled": đợt đã bị huỷ hoặc thay bằng phương án không có trong danh sách.
- "keep": đợt riêng, còn hiệu lực hoặc đã thực hiện.
Chỉ đặt confidence "high" khi tìm được nguồn nói rõ. Không chắc thì "keep" với "low". Không bịa link.
Chỉ trả JSON: {{"verdicts": {{"<id>": {{"action": "keep|duplicate|cancelled", "dup_of": "<id hoặc null>", "confidence": "high|low", "reason": "1 câu", "sources": [url]}}}}}}"""


def make_router():
    import gemini_router as G
    from google.genai import types
    router = G.GeminiRouter(G.MODEL_CHAIN, G.MODEL_LIMITS, ROOT / "data" / "news" / "gemini_usage.json")
    router.tools = [types.Tool(google_search=types.GoogleSearch())]
    return router


def run(router, today=None, stocks=STOCKS, out_path=OUT):
    today = today or date.today()
    cache = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    docs = {f: json.loads(f.read_text(encoding="utf-8")) for f in sorted(stocks.glob("*.json")) if f.stem != "index"}
    calls = 0
    for f, doc in sorted(docs.items(), key=lambda x: cache.get(x[0].stem, {}).get("updated", "")):   # cũ nhất trước
        t, ev = f.stem, doc.get("ev") or []
        if router is None or calls >= MAX_CALLS or not needs_ai(ev, today):
            continue
        old, fp = cache.get(t, {}), fingerprint(ev, today)
        if old.get("fp") == fp and old.get("updated", "") > str(today - timedelta(days=FRESH_DAYS)):
            continue
        calls += 1
        try:
            text, model = router.call(prompt(t, ss.mark_superseded(ev), today), thinking="low", validate=parse, tag="ai_events")
        except RuntimeError as exc:
            print(f"[ai_events] {t}: {exc}")
            break
        cache[t] = {"fp": fp, "updated": str(today), "model": model, "verdicts": parse(text)}
        out_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    for f, doc in docs.items():
        ev = doc.get("ev")
        if not ev:
            continue
        new = apply_verdicts(ev, cache.get(f.stem, {}).get("verdicts"))
        for e in new:
            if e.get("dup_of"):
                print(f"[ai_events] {f.stem}: bỏ ({e.get('dup_by', 'quy tắc')}) {e.get('pub')} {e.get('t')}")
        if new != ev:
            doc["ev"] = new
            f.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    router = None
    try:
        import gemini_router as G
        if G.api_key():
            router = make_router()
        else:
            print("[ai_events] chưa có GEMINI_API_KEY — chỉ áp quy tắc + phán quyết đã lưu")
    except ImportError as exc:
        print(f"[ai_events] thiếu thư viện: {exc}")
    run(router)


if __name__ == "__main__":
    main()
