#!/usr/bin/env python3
"""
Bước 2 của "AI gợi ý" (tab Thị trường → Vĩ mô & hàng hoá): AI đọc BẢNG THỐNG KÊ do market/ai_stats.py tính,
trả nhận định bối cảnh + danh sách biểu đồ nổi bật. Script kiểm tra id và số liệu TRƯỚC khi ghi file.

Đọc  data/market/ai_stats.json, data/market/ai_outlook_history.json, data/stocks/*, data/companies.json
Ghi  data/market/ai_outlook.json          (nhận định đã lọc — web đọc tĩnh)
     data/market/ai_outlook_history.json  (tối đa 24 bản rút gọn để AI tham khảo bối cảnh + UI xem lại)
     data/news/gemini_usage.json          (sổ hạn mức DÙNG CHUNG với news_pipeline — qua shared/gemini_router.py)

Prompt = đúng nội dung market/ai_outlook_prompt.md (bản sao của "Prompt 1"): SYSTEM + SCHEMA + USER (code điền {…}).

Không bao giờ làm lỗi workflow: thiếu GEMINI_API_KEY / hết hạn mức / output hỏng / quá nhiều ý bị loại
-> giữ nguyên file cũ, thoát mã 0.

Biến môi trường:
  GEMINI_API_KEY      bắt buộc để gọi Gemini (thiếu thì bỏ qua)
  AI_OUTLOOK_FORCE=1  bỏ qua cổng tiết kiệm, buộc gọi
  AI_OUTLOOK_DRY=1    chỉ in prompt đầy đủ, không gọi, không ghi file
  (Sửa prompt/schema: tăng PROMPT_VERSION -> lần chạy sau tự gọi lại.)

Cổng tiết kiệm hạn mức (model mạnh free tier chỉ 20 request/ngày): gọi API khi bảng thống kê/cờ đã đổi VÀ
  (a) chuỗi tháng/quý/năm có điểm dữ liệu MỚI so với lần trước, hoặc
  (b) đã ≥ 7 ngày từ lần gần nhất, hoặc
  (c) chuỗi nhóm rủi ro lệch ≥ 2 độ lệch chuẩn (biến động 3 tháng lịch sử của chính nó) so với lần trước, hoặc
  (d) AI_OUTLOOK_FORCE=1 (hoặc PROMPT_VERSION đổi, hoặc chưa có nhận định nào).
Ngược lại 0 request.
"""
import ast
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT, ROOT / "market"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import ai_stats as S  # noqa: E402
from shared import gemini_router as G  # noqa: E402
from shared.common import VN_TZ, read_json as _read, write_json_atomic  # noqa: E402

MARKET_DIR = ROOT / "data" / "market"
STATS_FILE = MARKET_DIR / "ai_stats.json"
OUTPUT_FILE = MARKET_DIR / "ai_outlook.json"
HISTORY_FILE = MARKET_DIR / "ai_outlook_history.json"
USAGE_FILE = ROOT / "data" / "news" / "gemini_usage.json"
PROMPT_FILE = ROOT / "market" / "ai_outlook_prompt.md"

PROMPT_VERSION = "ao-v1"          # đổi chuỗi này khi sửa prompt/schema -> tự gọi lại
HISTORY_MAX = 24
PREVIOUS_COUNT = 3
PREVIOUS_MAX_TOKENS = 600
REFRESH_DAYS = 7                  # (b)
RISK_SD_MULT = 2.0                # (c)
MAX_DROP_RATIO = 0.30             # > 30% mục bị loại -> coi cả lần chạy là hỏng
EVIDENCE_REL_TOL, EVIDENCE_ABS_TOL = 0.01, 0.01
CHARTS_MAX, HIGHLIGHTS_MAX, EVIDENCE_MAX, SERIES_PER_CHART_MAX, TITLE_MAX = 12, 8, 4, 4, 60
AREAS = ["Mỹ & toàn cầu", "Việt Nam", "Hàng hoá"]
STANCES = ["Thuận lợi", "Trung tính", "Thận trọng", "Cảnh báo"]
TFS = ["raw", "yoy", "diff"]
RANGES = ["1Y", "3Y", "5Y", "ALL"]
FIELDS = ["last", "chg_3m", "chg_1y", "pctile", "min", "max"]

# Cụm nhân quả / dự báo không được lọt vào observation / summary / headline
INFER_RE = re.compile(r"(?<!\w)(vì|do|bởi|nhờ|dẫn tới|khiến|sẽ|có thể|nhiều khả năng|dự kiến)(?!\w)", re.I)
FIVE_YEAR_RE = re.compile(r"(?<!\d)5\s*năm|năm\s+năm|\b5Y\b", re.I)


# ───────────────────────── Prompt ─────────────────────────

def load_prompt_parts(text=None):
    """market/ai_outlook_prompt.md -> (system, user_template, schema_text)."""
    text = PROMPT_FILE.read_text(encoding="utf-8") if text is None else text
    parts = {}
    marks = list(re.finditer(r"^## ([ABC])\. .*$", text, re.M))
    for i, m in enumerate(marks):
        body = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        body = re.sub(r"^-{5,}\s*$", "", body, flags=re.M).strip()
        parts[m.group(1)] = body
    if set(parts) != {"A", "B", "C"}:
        raise ValueError("Không tách được 3 phần A/B/C trong ai_outlook_prompt.md")
    return parts["A"], parts["B"], parts["C"]


def build_prompt(parts, as_of, latest, watchlist_text, catalog_text, stats_table, quality_flags, previous):
    system, user, schema = parts
    for k, v in {"{AS_OF}": as_of, "{LATEST_DATA_DATE}": latest, "{WATCHLIST_WITH_SECTORS}": watchlist_text,
                 "{CATALOG}": catalog_text, "{STATS_TABLE}": stats_table, "{QUALITY_FLAGS}": quality_flags,
                 "{PREVIOUS}": previous}.items():
        user = user.replace(k, v)
    left = re.findall(r"\{[A-Z_]+\}", user)
    if left:
        raise ValueError(f"Còn placeholder chưa điền: {left}")
    return f"{system}\n\n{schema}\n\n{user}\n"


# ───────────────────────── Danh sách theo dõi + ngành ─────────────────────────

def _sector_map():
    """Map mã -> ngành từ SECTOR_MAP trong update_portfolio.py (đọc bằng ast, không import thư viện nặng)."""
    try:
        tree = ast.parse((ROOT / "portfolio" / "update_portfolio.py").read_text(encoding="utf-8"))
        for n in tree.body:
            if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "SECTOR_MAP" for t in n.targets):
                return dict(ast.literal_eval(n.value))
            if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "SECTOR_MAP" and n.value is not None:
                return dict(ast.literal_eval(n.value))
    except Exception:  # noqa: BLE001
        pass
    return {}


def load_watchlist(root=ROOT):
    """-> {mã: ngành | None}. Nguồn mã: data/stocks/tickers.txt, data/companies.json, data/stocks/*.json.
    Ngành chỉ khi dữ liệu có (vị thế trong data/data.json, hoặc SECTOR_MAP); không đoán."""
    tickers = set()
    tf = root / "data" / "stocks" / "tickers.txt"
    if tf.exists():
        for line in tf.read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip().upper()
            if re.fullmatch(r"[A-Z0-9]{1,10}", line):
                tickers.add(line)
    cf = root / "data" / "companies.json"
    if cf.exists():
        try:
            tickers |= {k.upper() for k in (json.loads(cf.read_text(encoding="utf-8")).get("companies") or {})}
        except Exception:  # noqa: BLE001
            pass
    for f in (root / "data" / "stocks").glob("*.json") if (root / "data" / "stocks").exists() else []:
        if f.stem not in ("index", "VNINDEX") and re.fullmatch(r"[A-Z0-9]{1,10}", f.stem):
            tickers.add(f.stem)
    sectors = {}
    smap = _sector_map() if root == ROOT else {}
    for t, s in smap.items():
        if s and s != "Khác":
            sectors[t.upper()] = s
    df = root / "data" / "data.json"
    if df.exists():
        try:
            for it in ((json.loads(df.read_text(encoding="utf-8")).get("positions") or {}).get("items") or []):
                sym = it.get("symbol") or it.get("code")
                if sym and it.get("sector") and it["sector"] != "Khác":
                    sectors[sym.upper()] = it["sector"]
        except Exception:  # noqa: BLE001
            pass
    return {t: sectors.get(t) for t in sorted(tickers)}


def render_watchlist(wl):
    return "\n".join(f"{t} — {s if s else 'ngành chưa rõ'}" for t, s in wl.items()) or "(chưa có mã nào)"


# ───────────────────────── Lịch sử nhận định ─────────────────────────

def history_entry(out):
    """Bản rút gọn của một nhận định hợp lệ."""
    return {"as_of": out["as_of"], "generated_at": out["generated_at"], "headline": out.get("headline", ""),
            "regimes": [{"area": r["area"], "stance": r["stance"]} for r in out.get("regimes", [])],
            "chart_titles": [c["title"] for c in out.get("charts", [])],
            "top_highlights": [h["observation"][:160] for h in sorted(out.get("highlights", []), key=lambda h: h["priority"])[:3]]}


def update_history(hist, entry, max_items=HISTORY_MAX):
    """Nối bản mới; cùng ngày (as_of) thì ghi đè; giữ tối đa max_items bản mới nhất."""
    items = [i for i in (hist or {}).get("items", []) if i.get("as_of") != entry["as_of"]]
    items.append(entry)
    items.sort(key=lambda i: (i.get("as_of", ""), i.get("generated_at", "")))
    return {"items": items[-max_items:]}


def render_previous(items, as_of=None, n=PREVIOUS_COUNT, max_tokens=PREVIOUS_MAX_TOKENS):
    """3 bản gần nhất (không tính bản cùng ngày đang tạo), rút gọn ≤ max_tokens (ước lượng 3 ký tự/token)."""
    prev = [i for i in (items or []) if i.get("as_of") != as_of][-n:]
    if not prev:
        return "(chưa có nhận định trước)"
    budget = max_tokens * 3

    def render(level):
        out = []
        for i in prev:
            line = f"[{i['as_of']}] {i.get('headline', '')[:200 if level < 2 else 120]}"
            line += " | " + "; ".join(f"{r['area']}={r['stance']}" for r in i.get("regimes", []))
            if level < 2 and i.get("top_highlights"):
                line += " | nổi bật: " + " / ".join(h[:100 if level == 1 else 140] for h in i["top_highlights"][:3 - level])
            if level < 1 and i.get("chart_titles"):
                line += " | biểu đồ: " + "; ".join(i["chart_titles"][:6])
            out.append(line)
        return "\n".join(out)

    for level in (0, 1, 2):
        txt = render(level)
        if len(txt) <= budget:
            return txt
    return txt[:budget]


# ───────────────────────── Cổng tiết kiệm hạn mức ─────────────────────────

def input_hash(table, flags_text):
    return hashlib.sha256((PROMPT_VERSION + "\n" + table + "\n--\n" + flags_text).encode("utf-8")).hexdigest()[:16]


def snapshot_of(stats, ids):
    return {sid: [stats[sid]["last_date"], stats[sid]["last"]] for sid in ids}


def _measure(kind, old, new):
    if kind == "rate":
        return new - old
    return None if not old or old <= 0 else (new / old - 1) * 100


def decide_call(old, stats, catalog, ids, h, now, force=False):
    """-> (gọi?, lý do)."""
    if force:
        return True, "AI_OUTLOOK_FORCE=1"
    if not old:
        return True, "chưa có nhận định nào"
    if old.get("prompt_version") != PROMPT_VERSION:
        return True, "PROMPT_VERSION đã đổi"
    if old.get("input_hash") == h:
        return False, "bảng thống kê và cờ chất lượng không đổi"
    snap = old.get("input_snapshot") or {}
    kinds = {c["id"]: (c["kind"], c["freq"]) for c in catalog}
    # (a) điểm dữ liệu mới của chuỗi tháng/quý/năm
    for sid in ids:
        kind, freq = kinds[sid]
        if freq in ("m", "q", "y") and sid in snap and (stats[sid]["last_date"] or "") > (snap[sid][0] or ""):
            return True, f"(a) có điểm dữ liệu mới của chuỗi {freq}: {sid} ({snap[sid][0]} → {stats[sid]['last_date']})"
    # (b) đã đủ ngày
    try:
        prev_dt = datetime.fromisoformat(old["generated_at"])
        if prev_dt.tzinfo is None:
            prev_dt = prev_dt.replace(tzinfo=VN_TZ)
        now_dt = now if now.tzinfo is not None else now.replace(tzinfo=VN_TZ)
        age = now_dt - prev_dt
        if age >= timedelta(days=REFRESH_DAYS):
            return True, f"(b) đã {age.days} ngày từ lần gần nhất (≥ {REFRESH_DAYS})"
    except Exception:  # noqa: BLE001
        return True, "(b) không đọc được thời điểm lần trước"
    # (c) chuỗi rủi ro lệch lớn so với lần trước
    for sid in ids:
        if not S._match(sid, S.RISK_IDS) or sid not in snap:
            continue
        sd = stats[sid].get("sd_3m")
        prev_last, now_last = snap[sid][1], stats[sid]["last"]
        if not sd or prev_last is None or now_last is None:
            continue
        m = _measure(kinds[sid][0], prev_last, now_last)
        if m is not None and abs(m) >= RISK_SD_MULT * sd:
            return True, f"(c) chuỗi rủi ro {sid} lệch {m:+.2f} so với lần trước (≥ {RISK_SD_MULT:g} × độ lệch chuẩn 3 tháng {sd:.2f})"
    return False, "dữ liệu đổi nhẹ: chưa có điểm mới tháng/quý, chưa đủ 7 ngày, không chuỗi rủi ro lệch lớn"


# ───────────────────────── Kiểm tra đầu ra của AI ─────────────────────────

def _s(v):
    return v.strip() if isinstance(v, str) else ""


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def split_inference(text):
    """-> (phần giữ lại, các câu có cụm nhân quả/dự báo). Tách theo câu."""
    sents = [x for x in re.split(r"(?<=[.!?;])\s+", _s(text)) if x]
    keep = [x for x in sents if not INFER_RE.search(x)]
    moved = [x for x in sents if INFER_RE.search(x)]
    return " ".join(keep), moved


def _check_text(item, field, label, report, can_move=True):
    """Chống suy đoán lọt vào quan sát. Tách được -> chuyển câu sang `inference`; không thì gắn flag."""
    keep, moved = split_inference(item.get(field, ""))
    if not moved:
        return
    if can_move and keep:
        item[field] = keep
        item["inference"] = (_s(item.get("inference")) + " " + " ".join(moved)).strip()
        report["fixed"].append(f"{label}.{field}: chuyển {len(moved)} câu có cụm nhân quả/dự báo sang inference")
    else:
        item["flag"] = "observation_has_inference"
        report["warnings"].append(f"{label}.{field}: có cụm nhân quả/dự báo, không tách được -> gắn flag observation_has_inference")


def _check_window(item, label, ids, stats, report):
    """Không viết "5 năm" khi chuỗi được trích có window_years < 4."""
    short = [sid for sid in ids if (stats.get(sid) or {}).get("window_years", 99) < S.SHORT_WINDOW_YEARS]
    if not short:
        return
    blob = " ".join(_s(item.get(k)) for k in ("title", "observation", "summary", "inference"))
    if FIVE_YEAR_RE.search(blob):
        report["warnings"].append(f"{label}: nhắc \"5 năm\" nhưng chuỗi {', '.join(short)} chỉ có window_years < {S.SHORT_WINDOW_YEARS:g}")


def check_evidence(evs, stats, catalog_ids):
    """-> (evidence hợp lệ ≤ EVIDENCE_MAX, số evidence sai). Sai = id lạ, field lạ, chuỗi không ok, hoặc số lệch > dung sai."""
    good, bad = [], 0
    for e in evs if isinstance(evs, list) else []:
        if not isinstance(e, dict):
            bad += 1
            continue
        sid, field, val = e.get("series_id"), e.get("field"), _num(e.get("value"))
        st = stats.get(sid) if sid in catalog_ids else None
        ref = st.get(field) if (st and field in FIELDS) else None
        if st is None or st.get("quality") != "ok" or ref is None or val is None \
                or abs(val - ref) > max(EVIDENCE_ABS_TOL, EVIDENCE_REL_TOL * abs(ref)):
            bad += 1
            continue
        good.append({"series_id": sid, "field": field, "value": val})
    return good[:EVIDENCE_MAX], bad


def validate_outlook(raw, catalog, stats, watchlist=None):
    """Hàm thuần. raw: dict AI trả; catalog: list/dict chuỗi được phép; stats: {id: thống kê}; watchlist: tập mã (None = không lọc).
    -> (cleaned, report). report["ok"] False khi > 30% mục (regimes+highlights+charts) bị loại hoặc thiếu phần cốt lõi
    -> nơi gọi phải GIỮ FILE CŨ."""
    cat = S._cat_index(catalog)
    ids = set(cat)
    report = {"ok": True, "reason": "", "total_items": 0, "dropped_items": 0, "dropped": [], "evidence_dropped": 0,
              "warnings": [], "fixed": []}
    raw = raw if isinstance(raw, dict) else {}
    wl = None if watchlist is None else {t.upper() for t in watchlist}

    def drop(kind, i, why):
        report["dropped_items"] += 1
        report["dropped"].append({"kind": kind, "index": i, "why": why})

    out = {"headline": _s(raw.get("headline"))}
    if split_inference(out["headline"])[1]:
        out["headline_flag"] = "observation_has_inference"
        report["warnings"].append("headline: có cụm nhân quả/dự báo -> gắn headline_flag")

    # --- regimes ---
    regimes, seen = [], set()
    for i, r in enumerate(raw.get("regimes") if isinstance(raw.get("regimes"), list) else []):
        report["total_items"] += 1
        if not isinstance(r, dict) or r.get("area") not in AREAS or r.get("stance") not in STANCES or not _s(r.get("summary")):
            drop("regimes", i, "area/stance/summary không hợp lệ"); continue
        if r["area"] in seen:
            drop("regimes", i, "trùng area"); continue
        ev, bad = check_evidence(r.get("evidence"), stats, ids)
        report["evidence_dropped"] += bad
        if not ev:
            drop("regimes", i, "mất hết evidence hợp lệ"); continue
        seen.add(r["area"])
        item = {"area": r["area"], "stance": r["stance"], "summary": _s(r["summary"]), "evidence": ev}
        label = f"regimes[{r['area']}]"
        _check_text(item, "summary", label, report)
        _check_window(item, label, [e["series_id"] for e in ev], stats, report)
        regimes.append(item)
    out["regimes"] = sorted(regimes, key=lambda r: AREAS.index(r["area"]))

    # --- highlights ---
    hls = []
    for i, h in enumerate(raw.get("highlights") if isinstance(raw.get("highlights"), list) else []):
        report["total_items"] += 1
        if not isinstance(h, dict) or not _s(h.get("observation")):
            drop("highlights", i, "thiếu observation"); continue
        ev, bad = check_evidence(h.get("evidence"), stats, ids)
        report["evidence_dropped"] += bad
        if not ev:
            drop("highlights", i, "mất hết evidence hợp lệ"); continue
        series = [s for s in (h.get("series") or []) if s in ids and stats[s].get("quality") == "ok"][:SERIES_PER_CHART_MAX]
        pri = _num(h.get("priority"))
        item = {"priority": 99 if pri is None else pri, "observation": _s(h["observation"]), "inference": _s(h.get("inference")),
                "series": series, "evidence": ev}
        label = f"highlights[{i}]"
        _check_text(item, "observation", label, report)
        _check_window(item, label, series + [e["series_id"] for e in ev], stats, report)
        hls.append(item)
    hls.sort(key=lambda h: h["priority"])
    out["highlights"] = hls[:HIGHLIGHTS_MAX]

    # --- charts ---
    charts = []
    for i, c in enumerate(raw.get("charts") if isinstance(raw.get("charts"), list) else []):
        report["total_items"] += 1
        if not isinstance(c, dict):
            drop("charts", i, "không phải object"); continue
        series, seen_ids = [], set()
        for s in c.get("series") if isinstance(c.get("series"), list) else []:
            sid = s.get("id") if isinstance(s, dict) else None
            if sid not in ids:
                report["warnings"].append(f"charts[{i}]: bỏ series_id không có trong catalog: {sid!r}"); continue
            if stats[sid].get("quality") != "ok":
                report["warnings"].append(f"charts[{i}]: bỏ chuỗi {sid} (quality={stats[sid].get('quality')})"); continue
            if sid in seen_ids:
                continue
            tf = s.get("tf")
            if tf not in TFS:
                report["warnings"].append(f"charts[{i}]: tf {tf!r} không hợp lệ cho {sid} -> raw"); tf = "raw"
            if tf == "yoy" and cat[sid].get("kind") == "rate":
                report["warnings"].append(f"charts[{i}]: {sid} là chuỗi tỷ lệ % nên không dùng yoy -> raw"); tf = "raw"
            seen_ids.add(sid)
            series.append({"id": sid, "tf": tf})
        if len(series) > SERIES_PER_CHART_MAX:
            report["warnings"].append(f"charts[{i}]: {len(series)} chuỗi > {SERIES_PER_CHART_MAX}, cắt bớt")
            series = series[:SERIES_PER_CHART_MAX]
        if not series:
            drop("charts", i, "hết chuỗi hợp lệ"); continue
        ev, bad = check_evidence(c.get("evidence"), stats, ids)
        report["evidence_dropped"] += bad
        if not ev:
            drop("charts", i, "mất hết evidence hợp lệ"); continue
        rng = c.get("range")
        if rng not in RANGES:
            report["warnings"].append(f"charts[{i}]: range {rng!r} không hợp lệ -> 3Y"); rng = "3Y"
        title = _s(c.get("title")) or "Biểu đồ"
        if len(title) > TITLE_MAX:
            title = title[: TITLE_MAX - 1].rstrip() + "…"
        tickers = []
        for t in c.get("tickers") if isinstance(c.get("tickers"), list) else []:
            t = _s(t).upper()
            if t and t not in tickers and (wl is None or t in wl):
                tickers.append(t)
        pri = _num(c.get("priority"))
        item = {"priority": 99 if pri is None else pri, "title": title, "series": series, "range": rng,
                "rebase": bool(c.get("rebase")), "observation": _s(c.get("observation")), "inference": _s(c.get("inference")),
                "tickers": tickers, "evidence": ev}
        label = f"charts[{i}]"
        _check_text(item, "observation", label, report)
        _check_window(item, label, [s["id"] for s in series], stats, report)
        charts.append(item)
    charts.sort(key=lambda c: c["priority"])
    if len(charts) > CHARTS_MAX:
        report["warnings"].append(f"{len(charts)} biểu đồ > {CHARTS_MAX}: cắt theo priority")
    out["charts"] = charts[:CHARTS_MAX]

    out["changes_vs_previous"] = [_s(x) for x in (raw.get("changes_vs_previous") or []) if _s(x)][:8]
    out["data_caveats"] = [_s(x) for x in (raw.get("data_caveats") or []) if _s(x)][:10]

    # --- kết luận ---
    total = report["total_items"]
    report["dropped_ratio"] = round(report["dropped_items"] / total, 3) if total else 1.0
    if total == 0:
        report.update(ok=False, reason="output không có regimes/highlights/charts")
    elif report["dropped_items"] / total > MAX_DROP_RATIO:
        report.update(ok=False, reason=f"{report['dropped_items']}/{total} mục bị loại (> {MAX_DROP_RATIO:.0%}) — coi là lần chạy hỏng")
    elif not out["headline"] or not out["charts"]:
        report.update(ok=False, reason="thiếu headline hoặc không còn biểu đồ nào")
    return out, report


# ───────────────────────── Gọi Gemini (qua router có sổ hạn mức dùng chung) ─────────────────────────

def make_schema():
    from typing import Literal
    from pydantic import BaseModel

    class Evidence(BaseModel):
        series_id: str
        field: Literal["last", "chg_3m", "chg_1y", "pctile", "min", "max"]
        value: float

    class Regime(BaseModel):
        area: Literal["Mỹ & toàn cầu", "Việt Nam", "Hàng hoá"]
        stance: Literal["Thuận lợi", "Trung tính", "Thận trọng", "Cảnh báo"]
        summary: str
        evidence: list[Evidence]

    class Highlight(BaseModel):
        priority: int
        observation: str
        inference: str
        series: list[str]
        evidence: list[Evidence]

    class ChartSeries(BaseModel):
        id: str
        tf: Literal["raw", "yoy", "diff"]

    class Chart(BaseModel):
        priority: int
        title: str
        series: list[ChartSeries]
        range: Literal["1Y", "3Y", "5Y", "ALL"]
        rebase: bool
        observation: str
        inference: str
        tickers: list[str]
        evidence: list[Evidence]

    class Out(BaseModel):
        as_of: str
        headline: str
        regimes: list[Regime]
        highlights: list[Highlight]
        charts: list[Chart]
        changes_vs_previous: list[str]
        data_caveats: list[str]

    return Out


def _to_dict(d):
    return d.model_dump() if hasattr(d, "model_dump") else d


def make_router():
    return G.GeminiRouter(G.MODEL_CHAIN, G.MODEL_LIMITS, USAGE_FILE)


def call_gemini(prompt, router):
    """1 request (router tự thử model kế khi lỗi, mỗi request đều ghi vào sổ dùng chung). -> (dict, model)."""
    ok = lambda d: bool(isinstance(_to_dict(d), dict) and _to_dict(d).get("charts") and _to_dict(d).get("headline"))  # noqa: E731
    data, model = router.call(prompt, schema=make_schema(), temperature=0.2, max_output_tokens=16384,
                              thinking="low", validate=ok, tag="ai_outlook")
    return _to_dict(data), model


# ───────────────────────── main ─────────────────────────

def main(now=None):
    now = now or datetime.now(VN_TZ)
    force, dry = bool(os.environ.get("AI_OUTLOOK_FORCE")), bool(os.environ.get("AI_OUTLOOK_DRY"))
    st = _read(STATS_FILE)
    if not st or not st.get("stats"):
        print("ℹ️  Chưa có data/market/ai_stats.json — bỏ qua AI gợi ý vĩ mô (chạy market/ai_stats.py trước).")
        return 0
    stats, flags = st["stats"], st.get("flags", [])
    catalog = S.prompt_catalog(st["catalog"], stats)
    ids = [c["id"] for c in catalog]
    table = S.render_stats_table(stats, st["catalog"])
    flags_text = S.render_quality_flags(flags, stats, st["catalog"])
    h = input_hash(table, flags_text)
    latest = max((stats[i]["last_date"] for i in ids), default="")
    as_of = now.date().isoformat()
    wl = load_watchlist()
    hist = _read(HISTORY_FILE, {"items": []})
    try:
        prompt = build_prompt(load_prompt_parts(), as_of, latest, render_watchlist(wl), S.render_catalog(st["catalog"], stats),
                              table, flags_text, render_previous(hist.get("items"), as_of))
    except Exception as e:  # noqa: BLE001
        print(f"⚠️  Không dựng được prompt ({e}) — bỏ qua.", file=sys.stderr)
        return 0

    if dry:
        print(prompt)
        print(f"\n--- DRY RUN: hash {h}, bảng thống kê ~{S.estimate_tokens(table)} token, cả prompt ~{S.estimate_tokens(prompt)} token "
              f"ước tính, {len(ids)} chuỗi, không gọi Gemini, không ghi file ---")
        return 0

    old = _read(OUTPUT_FILE)
    go, why = decide_call(old, stats, catalog, ids, h, now, force)
    if not go:
        print(f"ℹ️  Không gọi Gemini (0 request): {why}.")
        return 0
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        print("ℹ️  Chưa có GEMINI_API_KEY — bỏ qua AI gợi ý vĩ mô, giữ file cũ.")
        return 0

    print(f"ℹ️  Gọi Gemini cho AI gợi ý vĩ mô: {why} (~{S.estimate_tokens(prompt)} token ước tính)")
    try:
        raw, model = call_gemini(prompt, make_router())
    except Exception as e:  # noqa: BLE001 - không làm sập workflow
        print(f"⚠️  Bỏ qua lượt này, giữ file cũ (sẽ thử lại lượt sau): {e}", file=sys.stderr)
        return 0

    cleaned, report = validate_outlook(raw, catalog, stats, set(wl))
    for w in report["warnings"]:
        print(f"   ⚠ {w}")
    if not report["ok"]:
        print(f"⚠️  Nhận định không đạt kiểm tra ({report['reason']}) — giữ file cũ.", file=sys.stderr)
        return 0

    out = {"generated_at": now.isoformat(timespec="minutes"), "as_of": as_of, "data_as_of": latest, "model": model,
           "prompt_version": PROMPT_VERSION, "input_hash": h, "report": report,
           "quality_lines": [l[2:] for l in flags_text.split("\n") if l.startswith("- ")],
           "input_snapshot": snapshot_of(stats, ids), **cleaned}
    out["as_of"] = as_of
    write_json_atomic(OUTPUT_FILE, out, indent=1)
    write_json_atomic(HISTORY_FILE, update_history(hist, history_entry(out)), indent=1)
    print(f"✅ Đã ghi {OUTPUT_FILE.name}: {len(cleaned['regimes'])} regime, {len(cleaned['highlights'])} điểm nổi bật, "
          f"{len(cleaned['charts'])} biểu đồ (loại {report['dropped_items']}/{report['total_items']} mục, "
          f"{report['evidence_dropped']} evidence sai), model {model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
