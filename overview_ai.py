"""
Đánh giá AI cho tab "Tổng quan" (thay cho company_ai.py cũ của tab Doanh nghiệp).

Đọc data/data.json (do update_portfolio.py tạo), rút gọn các chỉ số + biến động của danh mục
thành MỘT prompt, gọi Gemini ĐÚNG 1 REQUEST, ghi kết quả ra data/overview_ai.json để trang web
đọc tĩnh (dự kiến hiện trên cùng khối "Tổng giá trị danh mục / Tích lũy / % Tích lũy").

Tiết kiệm hạn mức:
  - Hash toàn bộ dữ liệu đầu vào (không gồm last_updated) lưu trong overview_ai.json. Dữ liệu
    không đổi so với lần đánh giá trước -> 0 request. Có phiên giao dịch mới -> 1 request.
  - Chỉ khi model lỗi mới thử model kế tiếp trong MODEL_CHAIN.

Không bao giờ làm lỗi workflow: thiếu key / hết hạn mức / output hỏng -> giữ nguyên
overview_ai.json cũ và thoát mã 0.

Biến môi trường:
  GEMINI_API_KEY      (bắt buộc để gọi Gemini; thiếu thì bỏ qua)
  OVERVIEW_AI_FORCE=1 bỏ qua kiểm tra hash, buộc đánh giá lại
  OVERVIEW_AI_DRY=1   chỉ in prompt ra màn hình, không gọi Gemini, không ghi file (để kiểm tra)
  (Sửa prompt/schema: tăng PROMPT_VERSION bên dưới là đủ, hash đổi nên tự đánh giá lại.)

Schema overview_ai.json:
  {
    "generated_at": "...", "as_of_date": "YYYY-MM-DD", "model": "...", "hash": "...",
    "tone": "Tốt|Ổn|Cảnh báo",
    "headline": "1 câu kết luận ngắn",
    "summary": "2-3 câu",
    "points":  [{"label": "...", "tone": "Tốt|Ổn|Cảnh báo", "text": "..."}],   # 3-5 phần tử
    "watch":   ["..."]                                                         # 2-3 phần tử
  }
"""

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_FILE = ROOT / "data" / "data.json"
OUTPUT_FILE = ROOT / "data" / "overview_ai.json"

# Cùng chuỗi model với crawl/news_pipeline.py (mạnh -> yếu)
MODEL_CHAIN = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]

VN_TZ = timezone(timedelta(hours=7))
PROMPT_VERSION = "ov-v1"          # đổi chuỗi này khi sửa prompt/schema -> tự đánh giá lại
TONES = ["Tốt", "Ổn", "Cảnh báo"]
RECENT_SESSIONS = 20              # số phiên gần nhất đưa vào prompt


# ───────────────────────── Rút gọn data.json thành text cho prompt ─────────────────────────

def _pct(v, d=2, sign=True):
    """Tỉ lệ thập phân -> '+1,23%' kiểu Việt Nam. None -> 'n/a'."""
    if v is None:
        return "n/a"
    s = f"{v * 100:{'+' if sign else ''}.{d}f}".replace(".", ",")
    return s + "%"


def _num(v, d=2):
    if v is None:
        return "n/a"
    return f"{v:.{d}f}".replace(".", ",")


def _vnd(v):
    if v is None:
        return "n/a"
    return f"{v:,.0f}".replace(",", ".") + "đ"


def _year_stats(history):
    """Mỗi năm: % tích lũy cuối năm của danh mục và VNINDEX (YR, YR(VNI) ở dòng cuối năm đó), lãi/lỗ tuyệt đối."""
    last = {}
    for r in history:
        last[(r.get("date") or "")[:4]] = r      # dòng cuối cùng của mỗi năm (history tăng dần theo ngày)
    return {y: r for y, r in last.items() if y}


def build_digest(data):
    """-> text mô tả danh mục: chỉ số tổng, theo năm, phiên gần nhất, vị thế, sự kiện. Không chứa last_updated."""
    s = data.get("summary") or {}
    hist = data.get("history") or []
    pos = data.get("positions") or {}
    events = data.get("events") or []
    L = []

    L.append("## CHỈ SỐ TỔNG (từ ngày đầu theo dõi" + (f" {s['base_date']}" if s.get("base_date") else "") + ")")
    L.append(f"- Giá trị danh mục hiện tại: {_vnd(s.get('portfolio_value'))}")
    L.append(f"- Tích lũy (lãi/lỗ tuyệt đối, đã gồm phí): {_vnd(s.get('profit_total'))}")
    L.append(f"- % Tích lũy danh mục: {_pct(s.get('cumulative_return'))} | VNINDEX cùng kỳ: {_pct(s.get('cumulative_return_vni'))}")
    L.append(f"- Max drawdown: {_pct(s.get('max_drawdown_total'))}")
    L.append(f"- Sharpe: {_num(s.get('sharpe_total'))} | Beta: {_num(s.get('beta_total'))} | Alpha: {_pct(s.get('alpha_total'))}"
             f" | Volatility: {_pct(s.get('volatility_total'), sign=False)} | Correlation với VNINDEX: {_num(s.get('correlation_total'))}"
             f" | XIRR: {_pct(s.get('xirr_total'))}")
    L.append(f"- Tổng phí đã trả: {_vnd(s.get('fees_total'))}")
    L.append(f"- Số phiên có dữ liệu: {len(hist)}" + (f" ({hist[0]['date']} -> {hist[-1]['date']})" if hist else ""))
    L.append("(n/a = chưa đủ số phiên để tính chỉ số đó, KHÔNG suy diễn giá trị.)")

    years = _year_stats(hist)
    if years:
        L.append("\n## THEO NĂM (% tích lũy trong năm: danh mục | VNINDEX | lãi/lỗ năm)")
        for y in sorted(years):
            r = years[y]
            L.append(f"- {y}: {_pct(r.get('YR'))} | {_pct(r.get('YR(VNI)'))} | {_vnd(r.get('ProfitYear'))}")

    recent = hist[-RECENT_SESSIONS:]
    if recent:
        codes = [c for c in (data.get("stock_codes") or []) if c in recent[-1]]
        L.append(f"\n## {len(recent)} PHIÊN GẦN NHẤT (ngày | giá trị DM | DR ngày DM | DR ngày VNINDEX | CR DM | CR VNINDEX | VNINDEX)")
        for r in recent:
            L.append(f"{r['date']} | {_vnd(r.get('E1'))} | {_pct(r.get('DR'))} | {_pct(r.get('DR(VNI)'))}"
                     f" | {_pct(r.get('CR'))} | {_pct(r.get('CR(VNI)'))} | {_num(r.get('VNINDEX'))}")
        L.append("(DR = lợi suất ngày; CR = % tích lũy từ đầu; DR = 0 và E1 = 0 nghĩa là ngày không nắm giữ cổ phiếu.)")

    items = pos.get("items") or []
    L.append(f"\n## VỊ THẾ ĐANG NẮM GIỮ" + (f" (tính đến {pos['as_of_date']})" if pos.get("as_of_date") else ""))
    if not items:
        L.append("(Hiện không nắm giữ cổ phiếu nào — danh mục đang toàn tiền mặt/đã bán hết.)")
    else:
        L.append("mã | ngành | tỷ trọng | giá trị | lãi/lỗ vs giá vốn | LN năm nay | LN từ đầu | đóng góp năm | đóng góp từ đầu")
        sector_w = {}
        for it in items:
            sector_w[it.get("sector") or "Khác"] = sector_w.get(it.get("sector") or "Khác", 0) + (it.get("weight") or 0)
            L.append(f"{it['symbol']} | {it.get('sector') or 'Khác'} | {_pct(it.get('weight'), 1, False)} | {_vnd(it.get('value'))}"
                     f" | {_pct(it.get('pnl_pct'))} | {_pct(it.get('return_year'))} | {_pct(it.get('return_total'))}"
                     f" | {_pct(it.get('contribution_year'))} | {_pct(it.get('contribution_total'))}")
        L.append("Tỷ trọng theo ngành: " + ", ".join(f"{k} {_pct(v, 1, False)}" for k, v in sorted(sector_w.items(), key=lambda kv: -kv[1])))

    if events:
        L.append("\n## SỰ KIỆN GẦN ĐÂY (mua/bán/cổ phiếu thưởng)")
        for ev in events[-8:]:
            st = ", ".join(f"{k} {v:+,.0f}".replace(",", ".") for k, v in (ev.get("stocks") or {}).items())
            L.append(f"- {ev.get('date')}: {ev.get('category')} {st} (tiền vào {_vnd(ev.get('cash_in'))}, tiền ra {_vnd(ev.get('cash_out'))})")
    return "\n".join(L)


# ───────────────────────── Prompt & schema ─────────────────────────

def build_prompt(digest, as_of):
    today = datetime.now(VN_TZ).strftime("%d/%m/%Y")
    return f"""Bạn là chuyên viên phân tích danh mục cổ phiếu Việt Nam, viết nhận định ngắn cho CHÍNH CHỦ danh mục (một nhà đầu tư cá nhân dài hạn). Hôm nay {today}; dữ liệu đến phiên {as_of}.

DỮ LIỆU: các chỉ số và biến động của danh mục ở tab Tổng quan, đã rút gọn bên dưới. Lợi suất/tỷ trọng là % (đã định dạng sẵn); tiền là đồng (đ). Đọc kỹ chú thích "n/a" và các dòng trong ngoặc đơn.

NHIỆM VỤ: đánh giá tình hình danh mục, chỉ dựa vào số liệu được cung cấp (không dùng tin tức, không dự đoán giá, không khuyến nghị mua/bán/tăng/giảm tỷ trọng, không bịa số). Cần chú ý:
- Hiệu suất so với VNINDEX: danh mục hơn/kém bao nhiêu điểm %, trong năm và từ đầu; biến động gần đây (vài phiên cuối) so với thị trường.
- Rủi ro: max drawdown, Sharpe, volatility, beta, alpha. Nếu số phiên còn ít (nhiều chỉ số n/a, lịch sử ngắn) thì nói rõ CHƯA ĐỦ DỮ LIỆU để kết luận, đừng diễn giải quá mức từ vài phiên.
- Cấu trúc danh mục: mức tập trung theo mã/ngành, mã kéo hiệu suất lên hoặc xuống (dựa vào đóng góp), mã đang lãi/lỗ so với giá vốn.
- Chi phí & dòng tiền: phí đã trả so với lãi/lỗ; hoạt động mua/bán gần đây nếu đáng chú ý.
- Nếu hiện không nắm giữ cổ phiếu, nhận định theo kết quả các giao dịch đã đóng và nêu rõ đang đứng ngoài thị trường.
Viết % kiểu Việt Nam (22,9%), tối đa 1-2 số thập phân; tiền dùng dấu chấm ngăn cách hàng nghìn.

ĐẦU RA (JSON đúng schema):
- tone: "Tốt" | "Ổn" | "Cảnh báo" — tổng thể. Tốt = hơn VNINDEX và rủi ro trong tầm kiểm soát; Ổn = hỗn hợp hoặc chưa đủ dữ liệu; Cảnh báo = kém thị trường rõ rệt, drawdown sâu hoặc quá tập trung.
- headline: 1 câu kết luận, tối đa 25 từ, có số liệu chính.
- summary: 2-3 câu, có số liệu, nêu điều quan trọng nhất cho người xem mở trang hôm nay.
- points: 3-5 phần tử, mỗi phần tử {{label (vd "Hiệu suất vs VNINDEX", "Rủi ro", "Cơ cấu danh mục", "Đóng góp theo mã", "Chi phí & giao dịch"), tone ("Tốt"|"Ổn"|"Cảnh báo"), text (1-2 câu ngắn, có dẫn chứng số)}}. Không lặp ý giữa các phần tử.
- watch: 2-3 điều cần theo dõi tiếp, kèm ngưỡng cụ thể suy ra từ số liệu (vd "Drawdown: sâu hơn -5% là xấu đi").
Ngắn gọn, trung lập, không lan man, không khuyến nghị đầu tư.

Dữ liệu:

{digest}
"""


def make_schema():
    from typing import Literal
    from pydantic import BaseModel

    class Point(BaseModel):
        label: str
        tone: Literal["Tốt", "Ổn", "Cảnh báo"]
        text: str

    class Out(BaseModel):
        tone: Literal["Tốt", "Ổn", "Cảnh báo"]
        headline: str
        summary: str
        points: list[Point]
        watch: list[str]

    return Out


def _strs(v, n):
    return [str(x).strip() for x in (v or []) if str(x).strip()][:n]


def clean_review(rv):
    """Chuẩn hoá đánh giá từ model -> dict lưu file. Trả None nếu thiếu phần cốt lõi."""
    if not isinstance(rv, dict) or rv.get("tone") not in TONES:
        return None
    headline, summary = str(rv.get("headline", "")).strip(), str(rv.get("summary", "")).strip()
    if not headline or not summary:
        return None
    points = []
    for p in rv.get("points") or []:
        if not isinstance(p, dict) or p.get("tone") not in TONES:
            continue
        label, text = str(p.get("label", "")).strip(), str(p.get("text", "")).strip()
        if label and text:
            points.append({"label": label, "tone": p["tone"], "text": text})
    if len(points) < 2:
        return None
    return {"tone": rv["tone"], "headline": headline, "summary": summary,
            "points": points[:5], "watch": _strs(rv.get("watch"), 3)}


def parse_response(resp):
    parsed = getattr(resp, "parsed", None)
    if parsed is not None:
        return parsed.model_dump() if hasattr(parsed, "model_dump") else parsed
    txt = (resp.text or "").strip()
    if not txt:
        raise ValueError("Gemini trả rỗng")
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    return json.loads(txt)


# ───────────────────────── Gọi Gemini (1 request) ─────────────────────────

def call_gemini(prompt):
    """-> (review_đã_chuẩn_hoá, model). Thử lần lượt MODEL_CHAIN, dừng ở lần đầu cho kết quả hợp lệ."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Chưa có GEMINI_API_KEY")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=key)
    schema = make_schema()
    last = None
    for model in MODEL_CHAIN:
        cfg = {
            "temperature": 0.2,
            "max_output_tokens": 4096,
            "response_mime_type": "application/json",
            "response_schema": schema,
        }
        try:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_level="low")
        except Exception:  # noqa: BLE001 - SDK cũ không có thinking_level
            pass
        try:
            resp = client.models.generate_content(
                model=model, contents=prompt, config=types.GenerateContentConfig(**cfg))
            cleaned = clean_review(parse_response(resp))
            if not cleaned:
                raise ValueError("output thiếu phần cốt lõi (tone/headline/summary/points)")
            u = getattr(resp, "usage_metadata", None)
            print(f"✅ {model}: token vào {getattr(u, 'prompt_token_count', '?')}, "
                  f"ra {getattr(u, 'candidates_token_count', '?')}")
            return cleaned, model
        except Exception as e:  # noqa: BLE001 - thử model kế
            last = e
            print(f"⚠️  {model} lỗi: {type(e).__name__}: {str(e)[:200]}")
    raise RuntimeError(f"Mọi model đều lỗi. Lỗi cuối: {last}")


# ───────────────────────── main ─────────────────────────

def digest_hash(text):
    return hashlib.sha256((PROMPT_VERSION + "\n" + text).encode("utf-8")).hexdigest()[:16]


def main():
    if not DATA_FILE.exists():
        print("ℹ️  Chưa có data/data.json — bỏ qua đánh giá AI tab Tổng quan.")
        return 0
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"⚠️  Không đọc được data/data.json ({e}) — bỏ qua.", file=sys.stderr)
        return 0
    if not (data.get("history") or []):
        print("ℹ️  data.json chưa có lịch sử — bỏ qua đánh giá AI tab Tổng quan.")
        return 0

    as_of = data["history"][-1]["date"]
    digest = build_digest(data)
    h = digest_hash(digest)
    prompt = build_prompt(digest, as_of)

    if os.environ.get("OVERVIEW_AI_DRY"):
        print(prompt)
        print(f"\n--- DRY RUN: hash {h}, ~{len(prompt) // 3} token ước tính, không gọi Gemini ---")
        return 0

    old = {}
    if OUTPUT_FILE.exists():
        try:
            old = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            old = {}
    if not os.environ.get("OVERVIEW_AI_FORCE") and old.get("hash") == h:
        print(f"ℹ️  Dữ liệu tab Tổng quan không đổi (đến {as_of}) — giữ nguyên đánh giá cũ, 0 request Gemini.")
        return 0

    print(f"ℹ️  Gửi 1 request Gemini đánh giá tab Tổng quan (đến {as_of}, ~{len(prompt) // 3} token ước tính)")
    try:
        review, model = call_gemini(prompt)
    except Exception as e:  # noqa: BLE001 - không làm sập workflow
        print(f"⚠️  Bỏ qua đánh giá AI lượt này, giữ file cũ (sẽ thử lại lượt sau): {e}", file=sys.stderr)
        return 0

    now = datetime.now(VN_TZ).isoformat(timespec="minutes")
    payload = {"generated_at": now, "as_of_date": as_of, "model": model, "hash": h, **review}
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"✅ Đã ghi {OUTPUT_FILE.relative_to(ROOT)} (đến phiên {as_of}, model {model})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
