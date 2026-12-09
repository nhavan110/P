"""
Đánh giá doanh nghiệp bằng Gemini AI cho tab "Doanh nghiệp".

Đọc sheet `chi_so_tai_chinh` của TẤT CẢ mã trong data/companies.json, gộp vào MỘT prompt
duy nhất (1 request Gemini cho cả danh sách mã), rồi ghi kết quả ra data/company_ai.json
để trang web đọc tĩnh (mỗi mã hiện thành 1 ô kèm đánh giá).

Tiết kiệm hạn mức:
  - Mỗi mã có hash riêng của sheet chi_so_tai_chinh, lưu trong company_ai.json. Chỉ mã MỚI
    hoặc có dữ liệu THAY ĐỔI so với lần đánh giá trước mới được gửi đi; mã không đổi giữ
    nguyên đánh giá cũ. Không mã nào đổi -> 0 request.
  - Các mã cần đánh giá lại được gộp vào 1 request. Chỉ khi model lỗi mới thử model kế tiếp
    trong MODEL_CHAIN.

Không bao giờ làm lỗi workflow: thiếu key / hết hạn mức / output hỏng -> giữ nguyên
company_ai.json cũ và thoát mã 0.

Biến môi trường:
  GEMINI_API_KEY   (bắt buộc để gọi Gemini; thiếu thì bỏ qua)
  COMPANY_AI_FORCE=1   bỏ qua kiểm tra hash, buộc đánh giá lại tất cả mã (vd sau khi sửa prompt)
"""

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COMPANIES_FILE = ROOT / "data" / "companies.json"
OUTPUT_FILE = ROOT / "data" / "company_ai.json"
RATIO_SHEET = "chi_so_tai_chinh"

# Cùng chuỗi model với crawl/news_pipeline.py (mạnh -> yếu)
MODEL_CHAIN = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]

VN_TZ = timezone(timedelta(hours=7))
RATINGS = ["Tích cực", "Trung lập", "Thận trọng"]


# ───────────────────────── Đọc & rút gọn sheet chi_so_tai_chinh ─────────────────────────

def _fmt(v):
    """Số -> chuỗi gọn cho prompt. Tỷ số giữ dạng thập phân (0.2 = 20%); số tuyệt đối lớn đổi sang tỷ đồng."""
    if v is None or v == "":
        return "-"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)):
        if abs(v) >= 1e6:
            return f"{v / 1e9:.0f}"          # tỷ đồng
        if abs(v) >= 100:
            return f"{v:.0f}"
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return str(v).strip()


def ratio_sheet_to_text(rows):
    """Chuyển toàn bộ sheet thành bảng text phân tách bằng '|', bỏ hàng trống."""
    lines = []
    for r in rows:
        if not r or all(c is None or c == "" for c in r):
            continue
        label = str(r[0] if r[0] is not None else "").strip()
        vals = [_fmt(c) for c in r[1:]]
        if all(v == "-" for v in vals):
            lines.append(f"{label}|(không có số liệu)")   # tiêu đề nhóm hoặc chỉ tiêu trống
        else:
            lines.append(f"{label}|" + "|".join(vals))
    return "\n".join(lines)


def load_ratio_tables():
    """-> {ticker: text}. Bỏ qua mã không có sheet chi_so_tai_chinh."""
    if not COMPANIES_FILE.exists():
        return {}
    companies = json.loads(COMPANIES_FILE.read_text(encoding="utf-8")).get("companies", {})
    out = {}
    for ticker in sorted(companies):
        sheet = next((s for s in companies[ticker].get("sheets", []) if s.get("name") == RATIO_SHEET), None)
        if not sheet or not sheet.get("rows"):
            print(f"⚠️  {ticker}: không có sheet {RATIO_SHEET}, bỏ qua.")
            continue
        out[ticker] = ratio_sheet_to_text(sheet["rows"])
    return out


# ───────────────────────── Prompt & schema ─────────────────────────

def build_prompt(tables):
    today = datetime.now(VN_TZ).strftime("%d/%m/%Y")
    blocks = "\n\n".join(f"=== {t} ===\n{txt}" for t, txt in tables.items())
    tickers = ", ".join(tables)
    return f"""Bạn là chuyên viên phân tích cổ phiếu Việt Nam, viết đánh giá ngắn gọn cho một nhà đầu tư cá nhân. Hôm nay {today}.

Dưới đây là sheet "chi_so_tai_chinh" của {len(tables)} mã: {tickers}. Mỗi mã là một bảng, mỗi dòng dạng `Chỉ tiêu|2018|2019|...|2025|2026`. Dòng chỉ ghi "(không có số liệu)" là tiêu đề nhóm hoặc chỉ tiêu bị trống. "-" hoặc "n/a" = không có số liệu.
Quy ước đơn vị: tỷ số/biên/tăng trưởng/ROE/ROA ở dạng thập phân (0.2 = 20%); số ngày (DPO, DSO, DIO) là ngày; số tuyệt đối lớn (doanh thu, lợi nhuận, tài sản, EBIT, FCF, Capex...) đã đổi sang TỶ ĐỒNG. Cột 2026 là số ước tính/dự phóng, không phải số thực tế. Ngân hàng và chứng khoán có cấu trúc chỉ tiêu khác doanh nghiệp sản xuất/bán lẻ: đánh giá theo đúng đặc thù ngành, không áp tiêu chí của ngành khác (vd không dùng D/E để chê ngân hàng).

Với MỖI mã, chỉ dựa vào số liệu được cung cấp (không bịa số, không dùng tin tức hay giá cổ phiếu, không nhắc định giá/P/E vì không có dữ liệu), trả về:
- t: mã đúng như trong dữ liệu.
- r: xếp loại sức khỏe tài chính, đúng 1 trong: "Tích cực", "Trung lập", "Thận trọng".
- h: tiêu đề nhận định, tối đa 14 từ.
- s: tóm tắt 2-3 câu tiếng Việt về chất lượng sinh lời, đòn bẩy/thanh khoản, dòng tiền và xu hướng nhiều năm; trích số cụ thể từ bảng (vd ROE 23,6%).
- p: 2 điểm mạnh, mỗi điểm tối đa 14 từ.
- k: 2 rủi ro/điểm cần theo dõi, mỗi điểm tối đa 14 từ.
Viết trung lập, không khuyến nghị mua/bán. Mọi mã phải xuất hiện đúng 1 lần.

Dữ liệu:

{blocks}
"""


def make_schema():
    from typing import Literal
    from pydantic import BaseModel

    class Review(BaseModel):
        t: str
        r: Literal["Tích cực", "Trung lập", "Thận trọng"]
        h: str
        s: str
        p: list[str]
        k: list[str]

    class Out(BaseModel):
        reviews: list[Review]

    return Out


def parse_response(resp):
    parsed = getattr(resp, "parsed", None)
    if parsed is not None:
        data = parsed.model_dump() if hasattr(parsed, "model_dump") else parsed
    else:
        txt = (resp.text or "").strip()
        if not txt:
            raise ValueError("Gemini trả rỗng")
        txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
        data = json.loads(txt)
    return data["reviews"] if isinstance(data, dict) else data


# ───────────────────────── Gọi Gemini (1 request cho tất cả mã) ─────────────────────────

def call_gemini(prompt, expected):
    """-> (reviews_by_ticker, model). Thử lần lượt MODEL_CHAIN, dừng ở lần đầu cho kết quả đủ mã."""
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
            "max_output_tokens": 16384,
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
            reviews = parse_response(resp)
            by_t = {}
            for rv in reviews:
                t = str(rv.get("t", "")).strip().upper()
                if t in expected and rv.get("r") in RATINGS and rv.get("s"):
                    by_t[t] = {
                        "rating": rv["r"],
                        "headline": str(rv.get("h", "")).strip(),
                        "summary": str(rv["s"]).strip(),
                        "strengths": [str(x).strip() for x in (rv.get("p") or [])][:3],
                        "risks": [str(x).strip() for x in (rv.get("k") or [])][:3],
                    }
            missing = [t for t in expected if t not in by_t]
            if missing:
                raise ValueError(f"thiếu đánh giá cho: {', '.join(missing)}")
            u = getattr(resp, "usage_metadata", None)
            print(f"✅ {model}: token vào {getattr(u, 'prompt_token_count', '?')}, "
                  f"ra {getattr(u, 'candidates_token_count', '?')}")
            return by_t, model
        except Exception as e:  # noqa: BLE001 - thử model kế
            last = e
            print(f"⚠️  {model} lỗi: {type(e).__name__}: {str(e)[:200]}")
    raise RuntimeError(f"Mọi model đều lỗi. Lỗi cuối: {last}")


# ───────────────────────── main ─────────────────────────

def table_hash(text):
    """Hash nội dung đã rút gọn/làm tròn của sheet chi_so_tai_chinh (không dính dấu thời gian hay nhiễu số thực)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def main():
    tables = load_ratio_tables()
    if not tables:
        print("ℹ️  Không có dữ liệu chi_so_tai_chinh trong data/companies.json — bỏ qua đánh giá AI.")
        return 0

    old = {}
    if OUTPUT_FILE.exists():
        try:
            old = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            old = {}
    old_cos = old.get("companies", {})

    # Chỉ đánh giá lại mã MỚI hoặc có sheet chi_so_tai_chinh THAY ĐỔI so với lần đánh giá gần nhất.
    hashes = {t: table_hash(txt) for t, txt in tables.items()}
    force = bool(os.environ.get("COMPANY_AI_FORCE"))
    changed = [t for t in tables if force or old_cos.get(t, {}).get("hash") != hashes[t]]

    if not changed:
        print(f"ℹ️  Không mã nào thay đổi ({len(tables)} mã) — giữ nguyên đánh giá cũ, 0 request Gemini.")
        return 0

    kept = [t for t in tables if t not in changed]
    print(f"ℹ️  Thay đổi/mới: {', '.join(changed)}" + (f" · giữ nguyên: {', '.join(kept)}" if kept else ""))
    subset = {t: tables[t] for t in changed}
    prompt = build_prompt(subset)
    print(f"ℹ️  Gửi 1 request Gemini cho {len(subset)} mã (~{len(prompt) // 3} token ước tính)")
    try:
        reviews, model = call_gemini(prompt, changed)
    except Exception as e:  # noqa: BLE001 - không làm sập workflow
        print(f"⚠️  Bỏ qua đánh giá AI lượt này, giữ file cũ (mã thay đổi sẽ được thử lại lượt sau): {e}", file=sys.stderr)
        return 0

    now = datetime.now(VN_TZ).isoformat(timespec="minutes")
    companies = {}
    for t in tables:
        if t in reviews:
            companies[t] = {**reviews[t], "hash": hashes[t], "updated_at": now, "model": model}
        elif t in old_cos:
            companies[t] = old_cos[t]          # giữ nguyên đánh giá lần trước (cả hash cũ)
    payload = {"generated_at": now, "companies": companies}
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"✅ Đã ghi {OUTPUT_FILE.relative_to(ROOT)}: đánh giá mới {len(reviews)} mã, giữ nguyên {len(companies) - len(reviews)} mã")
    return 0


if __name__ == "__main__":
    sys.exit(main())
