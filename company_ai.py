"""
Đánh giá doanh nghiệp bằng Gemini AI cho tab "Doanh nghiệp".

Đọc sheet `chi_so_tai_chinh` của TẤT CẢ mã trong data/companies.json, gộp vào MỘT prompt
duy nhất (1 request Gemini cho cả danh sách mã), rồi ghi kết quả ra data/company_ai.json
để trang web đọc tĩnh (mỗi mã hiện thành 1 HÀNG kèm đánh giá 6 nhóm tiêu chí).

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
  COMPANY_AI_FORCE=1   bỏ qua kiểm tra hash, buộc đánh giá lại tất cả mã
  (Sửa prompt: tăng PROMPT_VERSION bên dưới là đủ, hash của mọi mã sẽ đổi và tự đánh giá lại.)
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
PROMPT_VERSION = "v2-6nhom"   # đổi chuỗi này khi sửa prompt/schema -> tất cả mã tự được đánh giá lại
RATINGS = ["Tốt", "Ổn", "Cảnh báo"]
GROUP_RATINGS = RATINGS + ["Không áp dụng"]
GROUPS = ["ROE", "Tăng trưởng", "Biên lợi nhuận", "Đòn bẩy & lãi vay", "Chi phí", "Vốn lưu động & dòng tiền"]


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
    return f"""Bạn là chuyên viên phân tích cổ phiếu Việt Nam, viết cho một nhà đầu tư cá nhân dài hạn. Hôm nay {today}.

DỮ LIỆU: sheet "chi_so_tai_chinh" của {len(tables)} mã: {tickers}. Mỗi mã là một bảng, mỗi dòng dạng `Chỉ tiêu|2018|...|2025|2026`. Dòng "(không có số liệu)" là tiêu đề nhóm hoặc chỉ tiêu trống; "-" hoặc "n/a" = không có số liệu.
Đơn vị: tỷ số/biên/tăng trưởng/ROE/ROA dạng thập phân (0.2 = 20%); DPO/DSO/DIO là số ngày; số tuyệt đối lớn (doanh thu, lợi nhuận, tài sản, CFO, Capex...) đã đổi sang TỶ ĐỒNG. Cột 2026 là ước tính/dự phóng, không phải thực tế: không dùng nó để chấm, chỉ nhắc như tham chiếu. Viết % theo kiểu Việt Nam (22,9%), tối đa 1 số thập phân.

TIÊU CHÍ (áp cho doanh nghiệp sản xuất/bán lẻ/dịch vụ):
1. ROE: tốt nếu >15% duy trì nhiều năm; xuất sắc nếu >20% ổn định. Chỉ ra NĂM ĐỨT GÃY (nếu có) và nguyên nhân: lợi nhuận giảm hay vốn chủ sở hữu phình (tăng vốn/giữ lại lợi nhuận).
2. Tăng trưởng DT & LN: ngưỡng 15% (khá) / 20% (tốt). Nếu DT và LN lệch nhau (DT thấp–LN cao hoặc ngược lại) thì nhận định nguyên nhân: cấu trúc chi phí, đòn bẩy hoạt động, mở rộng thị trường hay yếu tố bất thường (thoái vốn, hoàn nhập dự phòng, lãi tỷ giá...).
3. Biên LN gộp: <10% thấp | 10–15% trung bình | >15% khá | >30% cao. Kết hợp biên LN ròng để đánh giá mức "hao hụt" do chi phí bán hàng, QLDN, lãi vay.
4. Đòn bẩy: D/E (nợ vay/VCSH), Nợ phải trả/VCSH, tỷ trọng vay ngắn hạn trong tổng vay, chi phí lãi vay/LN HĐKD (>30% = rủi ro).
5. Chi phí: (CP bán hàng + QLDN)/LN gộp và xu hướng tăng/giảm nhiều năm.
6. Vốn lưu động & dòng tiền (nếu có): DIO, DSO, DPO, tồn kho/tài sản, CFO so với LNST (CFO < LNST kéo dài là dấu hiệu chất lượng lợi nhuận thấp), Capex và FCF.

NGÂN HÀNG / CHỨNG KHOÁN: KHÔNG áp tiêu chí đòn bẩy/biên gộp/vốn lưu động của doanh nghiệp thường (đừng dùng D/E để chê ngân hàng). Giữ nguyên 6 nhóm nhưng đọc theo chỉ tiêu ngành:
- Biên lợi nhuận -> NIM, COF, thu nhập ngoài lãi/thu nhập hoạt động, ROA.
- Đòn bẩy & lãi vay -> chất lượng tài sản và an toàn vốn: NPL, LLR (bao phủ nợ xấu), CAR, LDR, VCSH/Tổng tài sản.
- Chi phí -> CIR.
- Vốn lưu động & dòng tiền -> CASA (nguồn vốn giá rẻ) nếu có; không có dữ liệu phù hợp thì rating "Không áp dụng".
Chỉ tiêu nào không có trong bảng thì không bịa, nói "chưa có số liệu".

NHIỆM VỤ với MỖI mã, chỉ dựa vào số liệu được cung cấp (không dùng tin tức, giá cổ phiếu, P/E; không khuyến nghị mua/bán):
- ticker: đúng như trong dữ liệu. Mỗi mã xuất hiện đúng 1 lần.
- summary: 2-3 câu kết luận, có số liệu.
- overall: "Tốt" | "Ổn" | "Cảnh báo".
- scores: ĐÚNG 6 phần tử theo thứ tự và tên nhóm sau: {", ".join(GROUPS)}. Mỗi phần tử gồm:
  group; rating ("Tốt" | "Ổn" | "Cảnh báo", hoặc "Không áp dụng" nếu hoàn toàn thiếu dữ liệu); comment = 1-2 câu nhận định NGẮN có dẫn chứng; evidence = chuỗi số liệu theo năm, vd "2023: 14,5% -> 2025: 22,9%" (tối đa ~15 từ).
- strengths: 2-3 điểm mạnh nổi bật nhất, mỗi điểm tối đa 18 từ, có số.
- weaknesses: 2-3 điểm yếu ĐÃ thể hiện trong số liệu (vd biên mỏng, ROE đứt gãy, lãi vay cao), mỗi điểm tối đa 18 từ, có số.
- risks: 1-2 rủi ro có thể xảy ra phía trước suy ra từ xu hướng số liệu (không lặp weaknesses), mỗi điểm tối đa 18 từ.
- watch: 2-3 chỉ tiêu cần theo dõi kỳ tới, kèm ngưỡng cảnh báo cụ thể (vd "Biên gộp: dưới 17% là xấu đi").

Cách chấm: Tốt = đạt/vượt ngưỡng và ổn định; Ổn = đạt một phần hoặc biến động; Cảnh báo = dưới ngưỡng hoặc xấu đi rõ. Overall phản ánh tổng thể, ưu tiên ROE bền vững, đòn bẩy an toàn và chất lượng dòng tiền. Ngắn gọn, không lan man, trung lập.

Dữ liệu:

{blocks}
"""


def make_schema():
    from typing import Literal
    from pydantic import BaseModel

    class Score(BaseModel):
        group: str
        rating: Literal["Tốt", "Ổn", "Cảnh báo", "Không áp dụng"]
        comment: str
        evidence: str

    class Review(BaseModel):
        ticker: str
        summary: str
        overall: Literal["Tốt", "Ổn", "Cảnh báo"]
        scores: list[Score]
        strengths: list[str]
        weaknesses: list[str]
        risks: list[str]
        watch: list[str]

    class Out(BaseModel):
        reviews: list[Review]

    return Out


def _strs(v, n):
    return [str(x).strip() for x in (v or []) if str(x).strip()][:n]


def clean_review(rv):
    """Chuẩn hoá 1 đánh giá từ model -> dict lưu file. Trả None nếu thiếu phần cốt lõi."""
    if rv.get("overall") not in RATINGS or not str(rv.get("summary", "")).strip():
        return None
    by_group = {}
    for sc in rv.get("scores") or []:
        g = str(sc.get("group", "")).strip()
        if g in GROUPS and sc.get("rating") in GROUP_RATINGS:
            by_group[g] = {"group": g, "rating": sc["rating"],
                           "comment": str(sc.get("comment", "")).strip(),
                           "evidence": str(sc.get("evidence", "")).strip()}
    if len(by_group) < len(GROUPS):
        return None      # thiếu nhóm -> coi như lỗi để thử model kế
    return {
        "overall": rv["overall"],
        "summary": str(rv["summary"]).strip(),
        "scores": [by_group[g] for g in GROUPS],
        "strengths": _strs(rv.get("strengths"), 3),
        "weaknesses": _strs(rv.get("weaknesses"), 3),
        "risks": _strs(rv.get("risks"), 2),
        "watch": _strs(rv.get("watch"), 3),
    }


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
                t = str(rv.get("ticker", "")).strip().upper()
                cleaned = clean_review(rv) if t in expected else None
                if cleaned:
                    by_t[t] = cleaned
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
    """Hash nội dung đã rút gọn của sheet chi_so_tai_chinh + PROMPT_VERSION (đổi prompt -> tự đánh giá lại)."""
    return hashlib.sha256((PROMPT_VERSION + "\n" + text).encode("utf-8")).hexdigest()[:16]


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
