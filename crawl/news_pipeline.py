#!/usr/bin/env python3
"""
Crawl tin tức → chấm điểm regex → Gemini lọc 2 tầng → data/news_feed.json (tab "Tin tức").

Đây là bản chạy tự động (headless) của notebook `news_preview_v6.ipynb` — logic lọc/chấm điểm/
router Gemini giữ nguyên, chỉ bỏ phần hiển thị notebook. Chạy bởi .github/workflows/news.yml
(8:00 và 17:00 giờ VN), cũng chạy tay được:

    GEMINI_API_KEY=... python crawl/news_pipeline.py

Biến môi trường:
  GEMINI_API_KEY        bắt buộc để có sao/bối cảnh do AI chấm. Thiếu hoặc hết hạn mức -> vẫn ra bản tin
                        bằng sao ước lượng từ regex (stats.ai = false), không làm hỏng workflow.
  NEWS_LOAD_FROM_JSON   (tuỳ chọn) đường dẫn news_raw.json: bỏ qua crawl, dùng dữ liệu đã lưu để thử bộ lọc.

Đầu ra:
  data/news_feed.json                 -> trang web đọc (được deploy lên Pages)
  data/news/*.json                    -> "bộ nhớ" giữa các lượt chạy (cache chấm sao, sổ hạn mức Gemini)
                                         PHẢI commit lại để lượt sau nhớ, vì runner GitHub bị xoá sau mỗi lần chạy
  crawl/_out/*                        -> file gỡ lỗi (news_raw.json, digest .md, run_log.md); không commit,
                                         workflow đưa lên Artifacts
"""
import os, re, html, time, json, hashlib, random, sys, platform
from collections import deque, Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus, urlsplit, urlunsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo

import requests, feedparser
from pydantic import BaseModel

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
PT = ZoneInfo("America/Los_Angeles")
NOW = datetime.now(timezone.utc)
TAKEAWAY_HOURS = 24        # 'Điều cần chú ý hôm nay' chỉ dựa trên tin mới ra trong khoảng này tính từ lúc chạy

# ---- Đường dẫn (tính từ thư mục gốc repo, chạy từ đâu cũng được) ----
ROOT = Path(__file__).resolve().parent.parent
FEED_FILE = ROOT / "data" / "news_feed.json"
STATE_DIR = ROOT / "data" / "news"
DEBUG_DIR = ROOT / "crawl" / "_out"
TRIAGE_CACHE_FILE = STATE_DIR / "triage_cache.json"
ENRICH_CACHE_FILE = STATE_DIR / "enrich_cache.json"
USAGE_FILE        = STATE_DIR / "gemini_usage.json"

# ---- Khoảng thời gian (ngày) ----
DAYS_DEFAULT = 3    # vĩ mô, toàn cầu, hàng hóa
DAYS_COMPANY = 7    # tin doanh nghiệp / mã theo dõi

# ---- Ngân sách gửi cho AI (tính bằng TOKEN ước lượng, không phải số bài) ----
TOKEN_BUDGET  = 25_000   # token ước lượng của phần ứng viên CHƯA có trong cache (tin đã chấm không tốn ngân sách)
EXPLORE_RATIO = 0.15     # phần ngân sách dành cho tin điểm thấp (chủ đề mới/lạ) -> để AI phán đoán

LOAD_FROM_JSON = os.environ.get("NEWS_LOAD_FROM_JSON") or None
WORKERS   = 6            # số luồng crawl (Google News có thể trả 429 nếu để quá cao)
TIMEOUT = 15
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PortfolioNewsBot/0.2)",
           "Accept": "application/rss+xml, application/xml, text/xml, */*"}

# ---- Danh mục theo dõi: mã -> các tên gọi khác ----
WATCHLIST = {
    "HPG": ["Hòa Phát", "Hoa Phat"],
    "TCB": ["Techcombank"],
    "FPT": ["FPT Corp", "Tập đoàn FPT", "FPT Software", "FPT Telecom"],
    "PNJ": ["Phú Nhuận Jewelry", "Vàng bạc Đá quý Phú Nhuận"],
    "MWG": ["Thế Giới Di Động", "Bách Hóa Xanh", "Điện Máy Xanh", "Mobile World"],
    "FRT": ["FPT Retail", "Long Châu", "FPT Long Châu"],
    "MBB": ["MB Bank", "MBBank", "Ngân hàng Quân đội", "Military Bank"],
    "TCX": ["Techcom Securities", "Chứng khoán Kỹ Thương", "Chứng khoán Techcombank", "TCBS"],
}

SECTIONS = {
    "ma_theo_doi": "II. Doanh nghiệp theo dõi (HPG/TCB/FPT/MWG/PNJ/FRT/TCX/MBB)",
    "vn_vi_mo":    "III. Vĩ mô Việt Nam & ngành liên quan",
    "us_macro":    "III. Vĩ mô Mỹ",
    "toan_cau":    "IV. Tin nóng toàn cầu",
    "hang_hoa":    "IV. Hàng hóa (vàng/dầu)",
    "crypto":      "IV. Crypto",
}
# ---- Cache kết quả chấm sao (v6) ----
def load_triage_cache():
    try: return json.load(open(TRIAGE_CACHE_FILE, encoding="utf-8")) if TRIAGE_CACHE_FILE.exists() else {}
    except Exception: return {}


# ================= Bộ lọc dạng chấm điểm (notebook ô 2) =================
# ================= Chủ đề / ngành (giữ nguyên kiến thức miền của bạn) =================
TOPICS = {
    "Fed/FOMC":     r"(?-i:\bFed\b)|FOMC|Federal Reserve|Powell|dot plot|lãi suất Mỹ",
    "Lạm phát/CPI": r"(?-i:\bCPI\b|\bPPI\b|\bPCE\b)|inflation|lạm phát",
    "Việc làm/NFP": r"(?-i:\bNFP\b)|nonfarm|payrolls|jobless claims|việc làm phi nông nghiệp|bảng lương phi nông nghiệp",
    "NHNN/Tỷ giá":  r"NHNN|Ngân hàng Nhà nước|tỷ giá|USD/VND|lãi suất liên ngân hàng|room tín dụng|tăng trưởng tín dụng|lãi suất huy động",
    "Dầu/OPEC":     r"(?-i:\bBrent\b|\bWTI\b|\bOPEC\+?\b)|\boil\b|crude|giá dầu",
    "Vàng":         r"\bgold\b(?!\s+(?:mine|mining|miner|medal|rush|fields|corp|bet))|bullion|giá vàng|vàng miếng|vàng nhẫn|(?-i:\bSJC\b)",
    "USD/DXY/TPCP": r"dollar index|(?-i:\bDXY\b)|Treasury yield|bond yield|lợi suất trái phiếu",
    "Thuế quan/TM": r"tariff|thuế quan|trade war|export control|hạn chế xuất khẩu|chiến tranh thương mại|chống bán phá giá",
    "Chip/AI":      r"semiconductor|(?-i:\bchip\b|\bchips\b|\bNvidia\b|\bTSMC\b|\bAI\b)|bán dẫn|trí tuệ nhân tạo|đất hiếm|rare earth",
    "Địa chính trị": r"Ukraine|Russia|nước Nga|Nga (?:tấn công|trừng phạt|-|–)|(?-i:\bIran\b|\bIsrael\b)|Gaza|Taiwan|Đài Loan|Biển Đông|South China Sea|Hormuz|Suez|sanction|trừng phạt|North Korea|Triều Tiên",
    "Crypto":       r"(?-i:\bBitcoin\b|\bBTC\b|\bEthereum\b|\bETH\b|\bSolana\b|\bXRP\b|\bBNB\b|\bDogecoin\b)|\bcrypto\b|cryptocurrency|stablecoin|tiền số|tiền mã hóa|tiền điện tử|tiền ảo|\bBinance\b|\bCoinbase\b|\bTether\b|\bUSDT\b|\bUSDC\b",
}
SECTORS = {
    "Thép (HPG)":          r"\bHRC\b|thép|quặng sắt|iron ore|steel|chống bán phá giá",
    "Ngân hàng (TCB/MBB/TCX)": r"nợ xấu|room tín dụng|tăng trưởng tín dụng|lãi suất huy động|NIM\b|Thông tư.{0,30}ngân hàng|Basel|trái phiếu doanh nghiệp|chứng khoán.{0,20}(?:margin|IPO|phí giao dịch)",
    "Bán lẻ (MWG/FRT/PNJ)": r"bán lẻ|VAT.{0,20}(?:giảm|tăng)|nhà thuốc|chuỗi nhà thuốc|điện thoại|iPhone|vàng trang sức|Nghị định 24",
    "Công nghệ (FPT)":      r"chuyển đổi số|outsourcing|dịch vụ phần mềm|trung tâm dữ liệu|data center|bán dẫn|Nhật Bản.{0,15}(?:IT|công nghệ)",
}

# ================= (A) LOẠI THẲNG: chỉ rác CẤU TRÚC =================
JUNK_WORDS = re.compile(r"^(undefined|reuters|commodities news|international relations|[\W\d]*)$", re.I)
JUNK_CODE  = re.compile(r"^[A-Z0-9.:_/\- ]{1,24}(?: News)?$")          # 'CDNS.A', 'NEWS News', 'MINING:::MINING News'
QUOTE_PAGE = re.compile(r"Stock Price & Latest News|\bPrice in [A-Z]{3}\b|Real[- ]Time .{0,25}Chart|"
                        r"\bLive (?:gold|silver|bitcoin|xrp|ethereum)\b|\bCOT data\b|\bprices? canada\b", re.I)

# ================= (B) TÍN HIỆU TRỪ ĐIỂM (KHÔNG loại) =================
LOW_VALUE = re.compile(r"showbiz|sao Việt|hoa hậu|ca sĩ|diễn viên|bóng đá|Ngoại hạng|World Cup|SEA Games|\bNBA\b|football|soccer|"
                       r"celebrity|horoscope|tử vi|xổ số|Golden Globes|Tom Cruise|marathon|giải chạy|giải golf|Deal Awards|"
                       r"gửi \d+ triệu|lãi suất tiết kiệm|PODCAST|Đón đọc|Tạp chí .{0,30} số \d+", re.I)

MARKET_MOVE = (
    r"VN-?Index|VN30-?Index|(?:VN-?Index|VN30|HNX-?Index|UPCoM|HoSE|Dow Jones|S&P ?500|Nasdaq|Nikkei 225|Wall Street|Asian stocks|US stocks|stocks? (?:fall|rise|slip|gain|edge|drop)|chứng khoán Mỹ|thị trường chứng khoán).{0,60}"
    r"(?:tăng|giảm|đóng cửa|điểm|phiên|sắc xanh|sắc đỏ|đảo chiều|bứt phá|hồi phục|rise|fall|drop|slip|gain|edge|close|retreat|rally|slide|tumble)"
    r"|khối ngoại|vốn ngoại|tự doanh|mua ròng|bán ròng|thanh khoản|dòng tiền|margin call|net (?:buy|sell)"
    r"|phiên (?:sáng|chiều|đầu tuần|cuối tuần|đầu tháng|\d{1,2}/\d{1,2})|đọc gì trước giờ giao dịch|trước giờ giao dịch|nhận định (?:phiên|thị trường)|điểm tin|markets? wrap|stock market today"
)
PRICE_MOVE = (
    r"(?:\bgold\b|silver|platinum|palladium|copper|\boil\b|crude|Brent|WTI|bitcoin|ethereum|\bBTC\b|\bETH\b|\bXRP\b|\bSOL\b|crypto|dollar(?: index)?|yuan|yen|Treasury yields?|yields?|giá vàng|vàng|giá dầu|dầu thô|tiền số|tiền mã hóa|tỷ giá|USD|DXY).{0,60}"
    r"(?:rise|rises|fall|falls|slip|slips|ease|eases|edge|edges|gain|gains|drop|drops|retreat|retreats|steady|steadies|firm|firms|climb|climbs|slide|slides|dip|dips|tick|rebound|"
    r"tăng|giảm|đi ngang|hạ nhiệt|nhích|lùi|phục hồi|suy yếu|trượt|đi lên|đi xuống|biến động)"
    r"|giá vàng.{0,50}(?:ngày \d|sáng|chiều|tối|hôm nay|\d{1,2}/\d{1,2})|giá vàng (?:miếng|nhẫn|hôm nay)"
)
EXTREME = (
    r"kịch trần|kịch sàn|giảm sàn|tăng trần|trần\b.{0,10}liên tiếp|"
    r"cao nhất (?:mọi thời đại|lịch sử|\d+ (?:năm|tháng))|thấp nhất (?:mọi thời đại|lịch sử|\d+ (?:năm|tháng))|đỉnh lịch sử|đáy lịch sử|kỷ lục|"
    r"all-time|record (?:high|low)|(?:highest|lowest|biggest|worst|best|steepest|sharpest) .{0,25}(?:since|in \d+|ever|on record)|"
    r"near-?\d-year (?:low|high)|\d-year (?:low|high)|"
    r"crash|plunge|plummet|soar|surge|skyrocket|spike|collapse|flash crash|circuit breaker|trading halt|"
    r"sụp đổ|lao dốc|bốc hơi|bán tháo|tăng vọt|vọt|đột biến|hoảng loạn|thảm sát|"
    r"mất (?:gần |hơn |khoảng )?\d+ ?%|giảm (?:gần |hơn |khoảng |sâu )?\d+[,.]?\d* ?%|tăng (?:gần |hơn |khoảng )?\d+[,.]?\d* ?%"
)
PCT_THRESHOLD = {"stock": 3.0, "index": 2.5, "commodity": 3.0, "crypto": 7.0}
PCT_RE = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s?(?:%|phần trăm|percent)", re.I)

# Bài tổng hợp nhiều mã -> mã chỉ là 'đi kèm'
ROUNDUP = r"cổ phiếu đáng chú ý|top cổ phiếu|điểm danh|nhóm cổ phiếu|loạt cổ phiếu|cổ phiếu nào|\d+ cổ phiếu|khuyến nghị.{0,20}cổ phiếu|danh mục.{0,15}cổ phiếu"

# 'TCBS: ...', 'TCBS dự báo/nêu/chỉ tên ...' -> TCBS đóng vai bên NHẬN ĐỊNH, không phải chủ thể tin của TCX
ANALYST_RE = re.compile(r"\bTCBS\b(?=\s*[:,]|\s+(?:dự báo|dự phóng|nhận định|khuyến nghị|chỉ tên|nêu|cho rằng|đưa ra|kỳ vọng|đánh giá|nhìn nhận|lạc quan|thận trọng)\b)")

TICKER_RE = {tk: re.compile(rf"(?<![A-Za-z0-9]){tk}(?![A-Za-z0-9])") for tk in WATCHLIST}
ALIAS_RE  = {tk: re.compile("|".join(re.escape(a) for a in al), re.I) for tk, al in WATCHLIST.items()}
TOPIC_RE  = {k: re.compile(v, re.I) for k, v in TOPICS.items()}
SECTOR_RE = {k: re.compile(v, re.I) for k, v in SECTORS.items()}
MARKET_RE, PRICE_RE = re.compile(MARKET_MOVE, re.I), re.compile(PRICE_MOVE, re.I)
EXTREME_RE, ROUNDUP_RE = re.compile(EXTREME, re.I), re.compile(ROUNDUP, re.I)

# Nguồn uy tín (so khớp chuỗi con) - dùng để chọn bản đại diện khi gộp trùng & cho suất khám phá
GOOD_SRC = ("Reuters", "Bloomberg", "Federal Reserve", "BLS", "FT", "Nikkei", "Kitco", "CoinDesk", "Cointelegraph",
            "CNBC", "Al Jazeera", "CafeF", "Vietstock", "VnEconomy", "VnExpress", "Báo Đầu tư")

def is_trusted(source): return any(g in source for g in GOOD_SRC)

# ---------------- hàm tín hiệu ----------------
def find_tickers(text):
    return [tk for tk in WATCHLIST if TICKER_RE[tk].search(text) or ALIAS_RE[tk].search(text)]

def asset_kind(topics, text):
    if "Crypto" in topics: return "crypto"
    if any(t in topics for t in ("Vàng", "Dầu/OPEC")): return "commodity"
    if re.search(r"VN-?Index|VN30|S&P|Nasdaq|Dow|Nikkei", text, re.I): return "index"
    return "stock"

def is_extreme(text, kind):
    if EXTREME_RE.search(text): return True
    pcts = [float(p.replace(",", ".")) for p in PCT_RE.findall(text)]
    return bool(pcts) and max(pcts) >= PCT_THRESHOLD[kind]

def extreme_near_ticker(title, kind):
    """Cực đoan phải nằm CÙNG VẾ CÂU với mã (tránh 'KLB tăng trần, FPT hút vốn ngoại' bị tính là đặc biệt của FPT)."""
    for clause in re.split(r"[,;:|–—]|\s-\s", title):
        if find_tickers(clause) and is_extreme(clause, kind):
            return True
    return False

def informative_snippet(title, snippet, source):
    """Bỏ snippet chỉ lặp lại tiêu đề (+ tên nguồn) - đặc trưng của Google News."""
    norm = lambda x: re.sub(r"\W+", " ", (x or "").lower()).strip()
    s, t = norm(snippet), norm(title)
    if not s: return ""
    if t[:50] in s and len(s.replace(t, "").strip()) <= len(norm(source)) + 5: return ""
    return snippet.strip()[:300]

def structural_junk(title, source=""):
    t = title.strip()
    if len(t.split()) < 3 or JUNK_WORDS.match(t) or JUNK_CODE.match(t): return "tiêu đề rỗng/rác"
    if _tokens(t) <= _tokens(source): return "tiêu đề chỉ là tên nguồn"
    if QUOTE_PAGE.search(t): return "trang báo giá"
    return None

def analyze(it):
    """Trích đặc trưng (KHÔNG quyết định giữ/bỏ). it: dict có title, snippet, source, group."""
    title, snip = it["title"], it["snippet"]
    t_clean, full = ANALYST_RE.sub(" ", title), ANALYST_RE.sub(" ", f"{title} {snip}")
    tk_title, tk_all = find_tickers(t_clean), find_tickers(full)
    topics_t = [k for k, rx in TOPIC_RE.items() if rx.search(title)]
    topics_b = [k for k, rx in TOPIC_RE.items() if rx.search(full)]
    kind = asset_kind(topics_b, full)
    routine = bool(MARKET_RE.search(title) or PRICE_RE.search(title))
    extreme = extreme_near_ticker(t_clean, kind) if tk_title else is_extreme(full, kind)
    it.update(
        tk_title=tk_title, tk_body=[t for t in tk_all if t not in tk_title],
        topics_t=topics_t, topics_b=[t for t in topics_b if t not in topics_t],
        sectors=[k for k, rx in SECTOR_RE.items() if rx.search(full)],
        routine=routine, extreme=extreme, low_value=bool(LOW_VALUE.search(title)),
        roundup=bool(ROUNDUP_RE.search(title)),
    )
    return it

# ---------------- gộp trùng chuyện (chạy TRƯỚC khi chọn) ----------------
_STOP = set("và của cho các một những được trong với là có không này đã khi sau từ tại về the a an of to in on for and as at by with is are from after over amid says say said".split())
def _tokens(t):
    t = re.sub(r"[^0-9a-zA-ZÀ-ỹ]+", " ", t.lower())
    return {w for w in t.split() if w not in _STOP and len(w) > 1}

def cluster_dupes(items, thr=0.5):
    """Bài có tập từ giống >= thr (Jaccard) bài đã giữ -> gộp. Bản đại diện = nguồn uy tín nhất, rồi mới nhất.
       Đặc trưng của các bản gộp được HỢP NHẤT vào bản đại diện (vd bản khác có mã trong tiêu đề)."""
    order = sorted(items, key=lambda i: (is_trusted(i["source"]), i["published_utc"]), reverse=True)
    kept, sigs = [], []
    for it in order:
        sg = _tokens(it["title"])
        hit = None
        for k, ks in zip(kept, sigs):
            inter = len(sg & ks)
            if inter and inter / len(sg | ks) >= thr:
                hit = k; break
        if hit is None:
            it["n_sources"], it["also"], it["also_urls"] = 1, [], []
            kept.append(it); sigs.append(sg)
        else:
            hit["n_sources"] += 1
            if it["source"] != hit["source"] and it["source"] not in hit["also"]: hit["also"].append(it["source"])
            hit["also_urls"].append(it["url"])
            for f in ("tk_title", "topics_t", "sectors"):
                hit[f] = list(dict.fromkeys(hit[f] + it[f]))
            hit["tk_body"] = [t for t in dict.fromkeys(hit["tk_body"] + it["tk_body"]) if t not in hit["tk_title"]]
            hit["extreme"] = hit["extreme"] or it["extreme"]
    return kept

# ---------------- chấm điểm ----------------
def score_item(it):
    s, why = 0, []
    def add(v, msg): 
        nonlocal s; s += v; why.append(f"{v:+d} {msg}")
    if it["tk_title"]:                add(100, "mã/tên trong tiêu đề: " + ",".join(it["tk_title"]))
    elif it["tk_body"]:               add(55,  "mã trong nội dung: " + ",".join(it["tk_body"]))
    if it["sectors"]:                 add(35,  "ngành liên quan")
    if it["topics_t"]:                add(30 + 5 * min(len(it["topics_t"]) - 1, 2), "chủ đề trong tiêu đề: " + ",".join(it["topics_t"]))
    elif it["topics_b"]:              add(12,  "chủ đề trong nội dung")
    if it["extreme"]:                 add(25,  "biến động/sự kiện cực đoan")
    if it["routine"] and not it["extreme"]:
        add(-70 if it["tk_title"] else -35, "biến động giá/thanh khoản thường ngày")
    if it["roundup"] and len(it["tk_title"]) < 2: add(-25, "bài tổng hợp nhiều mã")
    if it["low_value"]:               add(-50, "giải trí/thể thao/quảng bá")
    if it["n_sources"] > 1:           add(min(15, 5 * (it["n_sources"] - 1)), f"{it['n_sources']} nguồn cùng đưa")
    if it["group"] in ("vn_vi_mo", "ma_theo_doi"): add(10, "kênh tin Việt Nam")
    if is_trusted(it["source"]):      add(8, "nguồn uy tín")
    window = DAYS_COMPANY if it["group"] == "ma_theo_doi" else DAYS_DEFAULT
    age_d = max((NOW - it["published_utc"]).total_seconds() / 86400, 0)
    add(round(10 * (1 - min(age_d / window, 1))), "độ mới")
    it["score"], it["score_why"] = s, "; ".join(why)
    return it

# ---------------- Dòng gọn gửi cho Gemini & chọn theo ngân sách ----------------
def triage_flags(it):
    f = list(dict.fromkeys(it["tk_title"] + it["tk_body"]))
    if it["n_sources"] > 1: f.append(f"x{it['n_sources']}")
    if it["extreme"]: f.append("E")
    elif it["routine"]: f.append("R")
    return ",".join(f)

def triage_line(it, n):
    """n|giờ VN|nguồn|tiêu đề|cờ  — không JSON, không URL, không snippet (đỡ token)."""
    t = it["published_utc"].astimezone(VN_TZ).strftime("%d/%m %H:%M")
    return f"{n}|{t}|{it['source'].replace('|', '/')}|{it['title'].replace('|', '/')}|{triage_flags(it)}"

def est_tokens(line):
    # Tiếng Việt có dấu tốn token hơn tiếng Anh: ước lượng thận trọng ~2.8 ký tự/token (số thật có ở usage_metadata, xem log)
    return int(len(line) / 2.8) + 1

def select_candidates(items, cached_ids, budget=TOKEN_BUDGET, explore_ratio=EXPLORE_RATIO, seed=7):
    rank = lambda i: (i["score"], i["published_utc"])
    for i in items: i["pick"] = None; i["tokens"] = 0 if i["id"] in cached_ids else est_tokens(triage_line(i, 999))   # tin đã chấm: miễn phí
    used = 0
    # 1) mã theo dõi trong tiêu đề: luôn vào
    for i in items:
        if i["tk_title"] and not (i["routine"] and not i["extreme"]) and not i["roundup"]:
            i["pick"] = "bắt buộc: mã trong tiêu đề"; used += i["tokens"]
    # 2) điền theo điểm đến hết (1 - explore_ratio) ngân sách
    main_cap = budget * (1 - explore_ratio)
    for i in sorted((x for x in items if not x["pick"]), key=rank, reverse=True):
        if i["score"] <= 0 or used + i["tokens"] > main_cap: continue
        i["pick"] = "theo điểm"; used += i["tokens"]
    # 3) suất khám phá: tin điểm thấp nhưng không bị trừ điểm; ưu tiên nhiều nguồn/nguồn uy tín, xoay vòng theo nguồn để đa dạng
    pool = [i for i in items if not i["pick"] and not i["low_value"] and not i["routine"]]
    rnd = random.Random(seed); rnd.shuffle(pool)                     # hòa điểm -> ngẫu nhiên, tránh thiên lệch cố định
    pool.sort(key=lambda i: (-i["n_sources"], not is_trusted(i["source"])))
    by_src = {}
    for i in pool: by_src.setdefault(i["source"], []).append(i)
    queues = list(by_src.values())
    while queues and used < budget:
        for q in list(queues):
            i = q.pop(0)
            if used + i["tokens"] <= budget: i["pick"] = "khám phá"; used += i["tokens"]
            if not q: queues.remove(q)
            if used >= budget: break
    return used

# ================= Danh sách nguồn (notebook ô 3) =================
def gnews(query, lang="en"):
    q = quote_plus(query)
    if lang == "vi":
        return f"https://news.google.com/rss/search?q={q}&hl=vi&gl=VN&ceid=VN:vi"
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"

SOURCES = [
    # ---------- Việt Nam ----------
    {"name": "CafeF - Chứng khoán",  "url": "https://cafef.vn/thi-truong-chung-khoan.rss", "group": "vn_vi_mo"},
    {"name": "CafeF - Doanh nghiệp", "url": "https://cafef.vn/doanh-nghiep.rss",           "group": "ma_theo_doi"},
    {"name": "CafeF - Vĩ mô",        "url": "https://cafef.vn/vi-mo-dau-tu.rss",           "group": "vn_vi_mo"},
    {"name": "Vietstock - Cổ phiếu", "url": "https://vietstock.vn/830/chung-khoan/co-phieu.rss", "group": "ma_theo_doi"},
    {"name": "Vietstock - Vĩ mô",    "url": "https://vietstock.vn/761/kinh-te/vi-mo.rss",  "group": "vn_vi_mo"},
    {"name": "VnEconomy - Chứng khoán", "url": "https://vneconomy.vn/chung-khoan.rss",     "group": "vn_vi_mo"},
    {"name": "VnEconomy - Tài chính",   "url": "https://vneconomy.vn/tai-chinh.rss",       "group": "vn_vi_mo"},
    {"name": "Báo Đầu tư - Chứng khoán","url": "https://baodautu.vn/tai-chinh-chung-khoan.rss", "group": "vn_vi_mo"},
    {"name": "VnExpress - Kinh doanh",  "url": "https://vnexpress.net/rss/kinh-doanh.rss", "group": "vn_vi_mo"},

    # ---------- Vĩ mô Mỹ ----------
    {"name": "Federal Reserve (press)", "url": "https://www.federalreserve.gov/feeds/press_all.xml", "group": "us_macro"},
    {"name": "BLS (số liệu mới)",       "url": "https://www.bls.gov/feed/bls_latest.rss",            "group": "us_macro"},
    {"name": "CNBC - Economy",          "url": "https://www.cnbc.com/id/20910258/device/rss/rss.html", "group": "us_macro"},
    {"name": "Reuters - US macro (GNews)",
     "url": gnews("site:reuters.com (Fed OR FOMC OR inflation OR CPI OR payrolls OR Treasury) when:3d"), "group": "us_macro"},
    {"name": "Bloomberg - US macro (GNews)",
     "url": gnews("site:bloomberg.com (Fed OR inflation OR payrolls OR Treasury yields) when:3d"), "group": "us_macro"},

    # ---------- Địa chính trị & chính sách công nghiệp ----------
    {"name": "Al Jazeera",              "url": "https://www.aljazeera.com/xml/rss/all.xml", "group": "toan_cau"},
    {"name": "Reuters - Địa chính trị (GNews)",
     "url": gnews("site:reuters.com (Iran OR Israel OR Ukraine OR Taiwan OR sanctions OR tariffs OR China) when:2d"), "group": "toan_cau"},
    {"name": "Reuters - Chip/AI/thuế quan (GNews)",
     "url": gnews("site:reuters.com (semiconductor OR chips OR AI OR tariffs OR rare earths OR EV) when:3d"), "group": "toan_cau"},
    {"name": "FT - Home",               "url": "https://www.ft.com/rss/home", "group": "toan_cau"},
    {"name": "Nikkei Asia (GNews)",
     "url": gnews("site:asia.nikkei.com (China OR chips OR tariffs OR Vietnam) when:3d"), "group": "toan_cau"},

    # ---------- Hàng hóa ----------
    {"name": "OilPrice.com",            "url": "https://oilprice.com/rss/main", "group": "hang_hoa"},
    {"name": "Reuters - Dầu/vàng/DXY (GNews)",
     "url": gnews("site:reuters.com (oil OR Brent OR gold OR copper OR \"dollar index\") when:2d"), "group": "hang_hoa"},
    {"name": "Kitco - Vàng (GNews)",
     "url": gnews("site:kitco.com gold when:3d"), "group": "hang_hoa"},

    # ---------- Crypto ----------
    {"name": "CoinDesk",      "url": "https://www.coindesk.com/arc/outboundfeeds/rss/", "group": "crypto"},
    {"name": "Cointelegraph", "url": "https://cointelegraph.com/rss",                  "group": "crypto"},
    {"name": "Reuters - Crypto (GNews)",
     "url": gnews("site:reuters.com (bitcoin OR crypto OR stablecoin OR \"crypto ETF\" OR Binance OR Coinbase) when:3d"), "group": "crypto"},
    {"name": "Bloomberg - Crypto (GNews)",
     "url": gnews("site:bloomberg.com (bitcoin OR crypto OR stablecoin OR ether) when:3d"), "group": "crypto"},
    {"name": "Crypto VN (GNews)",
     "url": gnews("(bitcoin OR \"tiền mã hóa\" OR \"tiền số\" OR \"tiền điện tử\") when:3d", lang="vi"), "group": "crypto"},
]
# ---------- Tin riêng từng mã (Google News tiếng Việt) ----------
for _tk, _aliases in WATCHLIST.items():
    _terms = " OR ".join([f'"{a}"' for a in _aliases] + [f"{_tk} cổ phiếu"])
    SOURCES.append({"name": f"GNews - {_tk}", "url": gnews(f"({_terms}) when:7d", lang="vi"),
                    "group": "ma_theo_doi", "max_age_days": DAYS_COMPANY})



# ================= Crawl & chuẩn hóa (notebook ô 4) =================
def canon_url(u):
    """Bỏ tham số theo dõi để dedupe; link Google News giữ nguyên."""
    p = urlsplit(u)
    if "news.google.com" in p.netloc: return u
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref"))]
    return urlunsplit((p.scheme, p.netloc.lower(), p.path.rstrip("/"), urlencode(q), ""))

def norm_title(t):
    t = re.sub(r"\s+-\s+[^-]{2,40}$", "", t)
    return re.sub(r"[^0-9a-zA-ZÀ-ỹ]+", " ", t.lower()).strip()[:90]

def clean_text(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()

def entry_time(e):
    for k in ("published_parsed", "updated_parsed"):
        t = e.get(k)
        if t: return datetime(*t[:6], tzinfo=timezone.utc)
    return None

def http_get(url, tries=2):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=TIMEOUT); r.raise_for_status(); return r
        except Exception as ex:
            last = ex; time.sleep(1.5)
    raise last

def fetch_source(src):
    """Trả về (rows, trạng thái). Một nguồn lỗi không làm hỏng cả lượt chạy."""
    t0 = time.time()
    status = {"Nguồn": src["name"], "Nhóm": src["group"], "Trạng thái": "OK",
              "Tổng bài": 0, "Trong khoảng ngày": 0, "Thiếu giờ": 0, "Bài mới nhất (VN)": "-", "Giây": 0}
    rows = []
    try:
        feed = feedparser.parse(http_get(src["url"]).content)
        if not feed.entries: status["Trạng thái"] = "RỖNG (0 bài - có thể sai URL/bị chặn)"
        max_age = src.get("max_age_days", DAYS_COMPANY if src["group"] == "ma_theo_doi" else DAYS_DEFAULT)
        cutoff = NOW - timedelta(days=max_age)
        status["Tổng bài"] = len(feed.entries)
        newest = None
        for e in feed.entries:
            title, link = clean_text(e.get("title", "")), e.get("link", "")
            if not title or not link: continue
            ts = entry_time(e)
            if ts is None: status["Thiếu giờ"] += 1; continue
            if newest is None or ts > newest: newest = ts
            if ts < cutoff or ts > NOW + timedelta(hours=1): continue
            src_title = (e.get("source") or {}).get("title") if isinstance(e.get("source"), dict) else None
            rows.append({
                "published_utc": ts,
                "title": re.sub(r"\s+-\s+" + re.escape(src_title) + r"$", "", title) if src_title else title,
                "url": link, "source": src_title or src["name"], "group": src["group"],
                "snippet": clean_text(e.get("summary", ""))[:300],
            })
        status["Trong khoảng ngày"] = len(rows)
        if newest: status["Bài mới nhất (VN)"] = newest.astimezone(VN_TZ).strftime("%d/%m %H:%M")
    except Exception as ex:
        status["Trạng thái"] = f"LỖI: {type(ex).__name__}: {str(ex)[:70]}"
    status["Giây"] = round(time.time() - t0, 1)
    return rows, status

def dedupe_exact(rows):
    """Bỏ trùng tuyệt đối (cùng URL hoặc cùng tiêu đề chuẩn hóa). Trùng 'cùng chuyện' xử lý ở cluster_dupes."""
    seen_url, seen_title, out = set(), set(), []
    for r in rows:
        ku, kt = canon_url(r["url"]), norm_title(r["title"])
        if ku in seen_url or (kt and kt in seen_title): continue
        seen_url.add(ku); seen_title.add(kt); out.append(r)
    return out

def load_rows_from_json(path):
    """Dựng lại dữ liệu từ news_raw.json (để chỉnh bộ lọc mà không phải crawl lại)."""
    data = json.load(open(path, encoding="utf-8"))
    data = data["items"] if isinstance(data, dict) else data
    return [{"published_utc": datetime.fromisoformat(r["published_at"]), "title": r["title"], "url": r["url"],
             "source": r["source"], "group": r["group"], "snippet": r.get("snippet", "")} for r in data]

# ================= Chạy: crawl → loại rác → gộp trùng → chấm điểm → chọn theo ngân sách (notebook ô 5) =================
def section_of(it):
    tk, tp = it["tk_title"] + it["tk_body"], set(it["topics_t"])
    if tk: return "ma_theo_doi"
    if "Crypto" in tp: return "crypto"
    if tp & {"Vàng", "Dầu/OPEC"}: return "hang_hoa"
    if it["group"] in ("vn_vi_mo", "ma_theo_doi") or "NHNN/Tỷ giá" in tp: return "vn_vi_mo"
    if it["group"] == "us_macro" or tp & {"Fed/FOMC", "Lạm phát/CPI", "Việc làm/NFP", "USD/DXY/TPCP"}: return "us_macro"
    return "toan_cau"


def collect():
    """Trả về dict: items (đã chấm điểm + chọn), junk, statuses, số liệu từng bước."""
    if LOAD_FROM_JSON:
        rows, statuses = load_rows_from_json(LOAD_FROM_JSON), []
        print(f"[offline] nạp {len(rows)} bài từ {LOAD_FROM_JSON}")
    else:
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            results = list(ex.map(fetch_source, SOURCES))       # map giữ nguyên thứ tự nguồn
        rows = [r for rs, _ in results for r in rs]
        statuses = [st for _, st in results]
    n_crawled = len(rows)
    if not rows:
        return None
    rows = dedupe_exact(rows)
    n_exact = len(rows)

    all_items, junk = [], []
    for r in rows:
        r["id"] = hashlib.sha1(canon_url(r["url"]).encode()).hexdigest()[:12]
        r["snippet"] = informative_snippet(r["title"], r["snippet"], r["source"])
        why = structural_junk(r["title"], r["source"])
        (junk if why else all_items).append({**r, "junk_reason": why} if why else r)

    for it in all_items: analyze(it)
    items = cluster_dupes(all_items)                              # gộp cùng chuyện -> n_sources, also
    n_clusters = len(items)
    for it in items: score_item(it)

    cached_ids = {k for k, v in load_triage_cache().items() if v.get("s")}   # tin đã chấm ở lượt trước -> miễn phí ngân sách
    used = select_candidates(items, cached_ids)
    for it in items: it["section"] = section_of(it)
    picked = [it for it in items if it.get("pick")]

    print(f"Thu {n_crawled} bài → bỏ trùng tuyệt đối {n_exact} → rác cấu trúc {len(junk)} → gộp cùng chuyện còn {n_clusters} nhóm")
    print(f"Chọn {len(picked)} ứng viên (≈{used:,} / {TOKEN_BUDGET:,} token chưa chấm) — "
          f"bắt buộc {sum(i['pick'].startswith('bắt buộc') for i in picked)}, "
          f"theo điểm {sum(i['pick']=='theo điểm' for i in picked)}, khám phá {sum(i['pick']=='khám phá' for i in picked)}")
    return {"items": items, "picked": picked, "junk": junk, "statuses": statuses, "cached_ids": cached_ids,
            "n_crawled": n_crawled, "n_exact": n_exact, "n_clusters": n_clusters, "used": used}


# ================= Gemini — router có sổ hạn mức (notebook ô 10) =================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

# ---- Chuỗi model: mạnh -> yếu ----
MODEL_CHAIN = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
MODEL_LIMITS = {                       # (RPM, RPD) free tier — đối chiếu với https://aistudio.google.com/rate-limit
    "gemini-4-hydrogen":     (5, 20),
    "gemini-3.8-flash":      (5, 20),
    "gemini-3.6-flash":      (5, 20),
    "gemini-3.5-flash-lite": (15, 500),
}
RPD_RESERVE   = 1      # chừa lại mỗi model 1 request/ngày cho việc thử tay trong AI Studio
MAX_WAIT_SEC  = 25     # sẵn sàng đợi tối đa chừng này giây để dùng model mạnh hơn (RPM 5 = 12s/request)
MAX_ATTEMPTS_PER_CALL = 6   # trần cứng: một lệnh gọi không bao giờ đốt quá 6 request

SectionKey = Literal["ma_theo_doi", "vn_vi_mo", "us_macro", "toan_cau", "hang_hoa", "crypto"]
assert set(SectionKey.__args__) == set(SECTIONS), "SectionKey phải khớp SECTIONS ở phần cấu hình"


def parse_json_response(resp):
    """Ưu tiên resp.parsed (pydantic); không có thì đọc resp.text. JSON bị cắt giữa chừng -> giữ phần tử đã hoàn chỉnh."""
    if getattr(resp, "parsed", None) is not None: return resp.parsed
    txt = (resp.text or "").strip()
    if not txt: raise ValueError("Gemini trả rỗng (bị lọc an toàn hoặc hết max_output_tokens)")
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    try: return json.loads(txt)
    except json.JSONDecodeError:
        cut = txt.rfind("},")
        if cut < 0: raise
        print("  (JSON bị cắt giữa chừng - giữ phần đã hoàn chỉnh)")
        return json.loads(txt[:cut + 1] + "]")


class GeminiRouter:
    def __init__(self, chain, limits, path):
        self.chain, self.limits, self.path = chain, limits, Path(path)
        self.events = []                                    # mỗi request (kể cả lỗi) -> dùng cho file log
        self.recent = {m: deque() for m in chain}           # thời điểm các request trong 60s qua (RPM)
        self.cool, self.err_n, self._client, self.fatal = {}, {}, None, None
        st = {}
        if self.path.exists():
            try: st = json.load(open(self.path, encoding="utf-8"))
            except Exception: st = {}
        if st.get("day") != self.today_pt():                # qua mốc reset -> sổ mới (giữ cờ khả năng của model)
            st = {"day": self.today_pt(), "used": {}, "dead": {}, "flags": st.get("flags", {})}
        for k in ("used", "dead", "flags"): st.setdefault(k, {})
        self.st = st; self._save()

    @staticmethod
    def today_pt(): return datetime.now(PT).strftime("%Y-%m-%d")
    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        json.dump(self.st, open(self.path, "w", encoding="utf-8"), ensure_ascii=False)
    def left(self, m): return self.limits[m][1] - RPD_RESERVE - self.st["used"].get(m, 0)
    def usable(self, m): return m not in self.st["dead"] and self.left(m) > 0

    def _rpm_wait(self, m):
        now, q = time.time(), self.recent[m]
        while q and now - q[0] >= 61: q.popleft()
        w = (61 - (now - q[0])) if len(q) >= self.limits[m][0] else 0
        return max(w, self.cool.get(m, 0) - now, 0)

    def _pick(self, exclude):
        alive = [m for m in self.chain if self.usable(m) and m not in exclude]
        if not alive: return None, 0
        waits = {m: self._rpm_wait(m) for m in alive}
        for m in alive:                                      # mạnh -> yếu: lấy model mạnh nhất chờ được trong MAX_WAIT_SEC
            if waits[m] <= MAX_WAIT_SEC: return m, waits[m]
        m = min(alive, key=waits.get); return m, waits[m]

    def _count(self, m):                                     # tính request TRƯỚC khi gọi: request lỗi vẫn bị Google tính vào RPD
        self.st["used"][m] = self.st["used"].get(m, 0) + 1
        self.recent[m].append(time.time()); self._save()

    def _kill(self, m, why):
        self.st["dead"][m] = why; self._save()

    def _ev(self, m, ok, tag, err="", resp=None, sec=0):
        u = getattr(resp, "usage_metadata", None)
        self.events.append({"ok": ok, "model": m, "tag": tag, "err": err, "sec": round(sec, 1),
                            "in": getattr(u, "prompt_token_count", None), "out": getattr(u, "candidates_token_count", None),
                            "think": getattr(u, "thoughts_token_count", None)})

    def _generate(self, m, contents, schema, temperature, max_out, thinking):
        from google import genai
        from google.genai import types
        if self._client is None: self._client = genai.Client(api_key=GEMINI_API_KEY)
        cfg = {"temperature": temperature, "max_output_tokens": max_out}
        if schema is not None: cfg.update(response_mime_type="application/json", response_schema=schema)
        if thinking and not self.st["flags"].get(m, {}).get("no_thinking"):
            try: cfg["thinking_config"] = types.ThinkingConfig(thinking_level=thinking)
            except Exception: pass                           # SDK không có thinking_level -> gọi không kèm cấu hình thinking
        return self._client.models.generate_content(model=m, contents=contents, config=types.GenerateContentConfig(**cfg))

    def _on_error(self, m, e, tag):
        """True = đã xử lý, thử lại (có thể ở model khác); False = lỗi không xử lý được (vd key sai) -> dừng."""
        code, msg = getattr(e, "code", None), str(e)
        self._ev(m, False, tag, f"{code}: {msg[:300]}")
        if code == 404: self._kill(m, "404 - model không tồn tại (kiểm tra tên model)"); return True
        if code == 429:
            if re.search(r"PerDay|per day|daily|limit: 0", msg, re.I):
                self.st["used"][m] = self.limits[m][1]; self._kill(m, "hết quota ngày / không có free tier"); return True
            d = re.search(r"retry\s*(?:in|Delay)?\W{0,6}([\d.]+)\s*s", msg, re.I)
            self.err_n[m] = self.err_n.get(m, 0) + 1
            self.cool[m] = time.time() + (300 if self.err_n[m] >= 2 else (float(d.group(1)) if d else 20) + 1)
            return True
        if code in (500, 503, 504):
            self.err_n[m] = self.err_n.get(m, 0) + 1
            self.cool[m] = time.time() + (300 if self.err_n[m] >= 2 else 15 * self.err_n[m]); return True
        if code == 400 and re.search(r"thinking", msg, re.I) and not self.st["flags"].get(m, {}).get("no_thinking"):
            self.st["flags"].setdefault(m, {})["no_thinking"] = True; self._save(); return True
        return False

    def call(self, contents, schema=None, temperature=0.1, max_output_tokens=16384, thinking="low", validate=None, tag=""):
        """-> (dữ liệu đã parse, model đã dùng). Tối đa MAX_ATTEMPTS_PER_CALL request.
        Mọi lỗi không cứu được đều ném RuntimeError để nơi gọi chuyển sang phương án dự phòng (không làm sập cả lượt chạy)."""
        if self.fatal: raise RuntimeError(self.fatal)
        if not GEMINI_API_KEY: raise RuntimeError("Chưa có GEMINI_API_KEY — bỏ qua Gemini")
        try: from google.genai import errors
        except ImportError as e: raise RuntimeError(f"Chưa cài google-genai: {e}")
        exclude = set()
        for _ in range(MAX_ATTEMPTS_PER_CALL):
            m, wait = self._pick(exclude)
            if m is None: raise RuntimeError("Không còn model nào dùng được lúc này. " + self.brief())
            if wait > 0.5: print(f"  … đợi {wait:.0f}s để dùng {m}"); time.sleep(wait)
            self._count(m); t0 = time.time()
            try:
                resp = self._generate(m, contents, schema, temperature, max_output_tokens, thinking)
            except errors.APIError as e:
                if self._on_error(m, e, tag): continue
                self.fatal = f"Gemini lỗi không xử lý được ({getattr(e, 'code', '?')}): {str(e)[:200]}"
                raise RuntimeError(self.fatal) from e
            except Exception as e:                           # lỗi mạng / SDK: bỏ model này cho lệnh gọi này, thử model kế
                self._ev(m, False, tag, f"{type(e).__name__}: {str(e)[:200]}")
                exclude.add(m); continue
            try:
                data = parse_json_response(resp) if schema is not None else (resp.text or "")
                ok = bool(data) if validate is None else bool(validate(data))
                why = "" if ok else "output không đạt kiểm tra (quá ít/rỗng)"
            except Exception as ex:
                data, ok, why = None, False, f"output hỏng: {type(ex).__name__}: {str(ex)[:100]}"
            self._ev(m, ok, tag, why, resp, time.time() - t0)
            if not ok: exclude.add(m); continue
            self.err_n[m] = 0
            return data, m
        raise RuntimeError(f"Đã thử {MAX_ATTEMPTS_PER_CALL} request mà không có kết quả hợp lệ. " + self.brief())

    def brief(self):
        return "; ".join(f"{m.replace('gemini-', '')}: còn {max(self.left(m), 0)}" + (" (cạn)" if m in self.st["dead"] else "") for m in self.chain)

    def show(self):
        nxt = (datetime.now(PT) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        print("Sổ hạn mức Gemini: " + self.brief())
        print(f"  (hạn mức ngày reset lúc {nxt.astimezone(VN_TZ):%H:%M %d/%m} giờ VN)")


# ================= Prompt & schema (notebook ô 11) =================
PORTFOLIO = ("HPG (Hòa Phát), TCB (Techcombank), FPT, MWG (Thế Giới Di Động/Bách Hóa Xanh/Điện Máy Xanh), PNJ, "
             "FRT (FPT Retail/Long Châu), TCX (Techcom Securities/TCBS), MBB (MB Bank)")

TRIAGE_PROMPT = f"""Bạn lọc và chấm sao tin tài chính cho một nhà đầu tư cá nhân Việt Nam. Danh mục theo dõi: {PORTFOLIO}.

Mỗi dòng dữ liệu: n|giờ VN|nguồn|tiêu đề|cờ. Cờ do regex gợi ý, có thể SAI hoặc THIẾU: mã cổ phiếu; xN = N nguồn cùng đưa (tín hiệu quan trọng); E = nghi biến động cực đoan; R = nghi biến động giá thường ngày.

Chấm sao s (1-5) theo mức tác động tới danh mục/thị trường. Đánh giá theo NỘI DUNG, không theo từ khóa:
5 = sự kiện lớn/bước ngoặt tác động trực tiếp tới các mã trên, hoặc cú sốc thị trường thực sự mạnh (quyết định Fed, thuế quan, trừng phạt, xung đột leo thang, sập/vọt giá dầu-vàng-crypto, pháp lý/ETF/hack lớn).
4 = quan trọng, có tính định hướng: KQKD, huy động vốn/trái phiếu, M&A, nhân sự cấp cao, kiện tụng, định giá/khuyến nghị của CTCK về chính các mã trên; chính sách/số liệu đáng kể về thép, ngân hàng (nợ xấu, tín dụng, lãi suất, thông tư), bán lẻ/vàng trang sức/dược, công nghệ-outsourcing, chứng khoán (margin, IPO, phí); NHNN, tỷ giá, số liệu vĩ mô VN; CPI/NFP bất ngờ.
3 = cập nhật/nhận định hữu ích, tin ngành tác động gián tiếp, tin tổng hợp.
2 = tham khảo nhẹ: bình luận kỹ thuật ngắn hạn, tiêu đề giật gân; biến động giá/chỉ số/thanh khoản/khối ngoại thường ngày, giá vàng hằng ngày (tối đa 2 sao trừ khi biến động thực sự đặc biệt).
1 = không liên quan, giải trí/thể thao/quảng bá, trang hồ sơ không có sự kiện mới.
Tin lạ không chứa từ khóa nhưng có tác động thực tế (đối tác/đối thủ/khách hàng lớn, chủ đề mới) vẫn cho điểm theo tác động.

CHỈ trả về các tin có s >= 2 (tin không liệt kê coi như 1 sao). Mỗi phần tử: i = số n của tin; s = sao; c = mục: ma_theo_doi (tin về chính các mã trên), vn_vi_mo (vĩ mô/ngành/chính sách Việt Nam), us_macro (Fed, CPI, việc làm, lợi suất Mỹ), toan_cau (địa chính trị, thương mại, công nghệ toàn cầu), hang_hoa (CHỈ giá/tin về dầu và vàng; tin thép, kim loại của doanh nghiệp Việt Nam xếp vn_vi_mo hoặc ma_theo_doi), crypto; e = nhãn sự kiện 2-4 từ viết thường không dấu — các tin cùng MỘT sự kiện phải dùng cùng nhãn.

Dữ liệu:
"""

class Rate(BaseModel):
    i: int                 # số n của tin
    s: int                 # 1-5 sao
    c: SectionKey          # mục
    e: str = ""            # nhãn sự kiện (gộp tin cùng chuyện)

ENRICH_PROMPT = f"""Bạn viết bản tin ngắn cho nhà đầu tư cá nhân Việt Nam (danh mục: {PORTFOLIO}). Hôm nay {NOW.astimezone(VN_TZ):%d/%m/%Y}.
Dữ liệu là mảng JSON các tin đã chọn: i = số thứ tự, s = sao, c = mục, t = tiêu đề, src = nguồn, k = đoạn trích (nếu có), h = số giờ kể từ lúc tin được đăng.
Với MỖI tin viết x = đúng 1 câu tiếng Việt (<= 25 từ) nêu bối cảnh/ý nghĩa của tin; nếu tin có thể tác động tới mã trong danh mục thì nói rõ bằng chữ "có thể". Chỉ dựa vào tiêu đề/đoạn trích: KHÔNG bịa số liệu, tên, URL; tiêu đề mơ hồ thì chỉ nêu đúng điều tiêu đề nói.
takeaways = tối đa 3 câu (<= 25 từ mỗi câu) về điều đáng chú ý nhất cho danh mục hôm nay. CHỈ dùng các tin có h <= {TAKEAWAY_HOURS} (tin mới trong {TAKEAWAY_HOURS} giờ qua), tuyệt đối không dùng tin có h lớn hơn. Nếu không có tin nào như vậy thì takeaways = [].
Dữ liệu:
"""

class Ctx(BaseModel):
    i: int
    x: str

class EnrichOut(BaseModel):
    takeaways: list[str]
    items: list[Ctx]


# ================= Tầng 1 — Triage theo tiêu đề (notebook ô 12) =================
TRIAGE_BATCH_TOKENS = 60_000     # vượt mức này mới chia lô
CACHE_DAYS = 14

def save_triage_cache(cache):
    cut = (NOW.astimezone(VN_TZ) - timedelta(days=CACHE_DAYS)).strftime("%Y-%m-%d")
    cache = {k: v for k, v in cache.items() if v.get("d", "9999") >= cut}
    TRIAGE_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    json.dump(cache, open(TRIAGE_CACHE_FILE, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

def regex_stars(it):
    """Sao dự phòng khi Gemini không dùng được: chỉ từ tín hiệu regex."""
    s = 2
    if (it["tk_title"] or it["topics_t"] or it["sectors"]) and not (it["routine"] and not it["extreme"]): s = 3
    if it["tk_title"] and not it["routine"] and not it["roundup"]: s = 4
    if it["extreme"] or it["n_sources"] >= 3: s = min(s + 1, 5)
    return s

_dump = lambda r: r.model_dump() if hasattr(r, "model_dump") else r

def run_triage(items, router):
    cache = load_triage_cache()
    tri = {it["id"]: cache[it["id"]] for it in items if cache.get(it["id"], {}).get("s")}
    todo = sorted((it for it in items if it["id"] not in tri), key=lambda i: i["published_utc"], reverse=True)
    print(f"Triage: {len(items)} tin, {len(tri)} đã có trong cache, cần chấm {len(todo)}")
    if not todo: return tri
    batches, cur, tok = [], [], 0
    for n, it in enumerate(todo, 1):
        ln = triage_line(it, n); t = est_tokens(ln)
        if cur and tok + t > TRIAGE_BATCH_TOKENS: batches.append(cur); cur, tok = [], 0
        cur.append((n, it, ln)); tok += t
    if cur: batches.append(cur)
    today = NOW.astimezone(VN_TZ).strftime("%Y-%m-%d")
    for bi, batch in enumerate(batches, 1):
        idx = {n: it for n, it, _ in batch}
        prompt = TRIAGE_PROMPT + "\n".join(ln for _, _, ln in batch)
        try:
            data, model = router.call(prompt, schema=list[Rate], max_output_tokens=16384, thinking="low", tag="triage",
                                      validate=lambda d: len(idx) < 10 or len(d) >= len(idx) // 25)
        except RuntimeError as e:
            print(f"  ⚠️ lô {bi}: {e}\n     → dùng sao ước lượng từ regex cho {len(idx)} tin (không lưu cache)")
            for it in idx.values(): tri[it["id"]] = {"s": regex_stars(it), "c": it["section"], "e": "", "m": "regex"}
            continue
        got = set()
        for r in map(_dump, data):
            it = idx.get(r.get("i"))
            if it is None or it["id"] in got: continue                      # bỏ số lạ do model bịa / trùng
            got.add(it["id"])
            cache[it["id"]] = {"s": min(max(int(r.get("s") or 1), 1), 5), "c": r.get("c") or it["section"],
                               "e": (r.get("e") or "").strip().lower()[:40], "m": model, "d": today}
        for it in idx.values():                                              # không được nêu = 1 sao
            if it["id"] not in got: cache[it["id"]] = {"s": 1, "c": it["section"], "e": "", "m": model, "d": today}
            tri[it["id"]] = cache[it["id"]]
        print(f"  lô {bi}/{len(batches)}: {len(got)}/{len(idx)} tin ≥ 2 sao ({model})")
        save_triage_cache(cache)                                             # lưu sau mỗi lô
    return tri


# ================= Chọn tin hiển thị: Nổi bật + các mục (notebook ô 13) =================
SECTION_ORDER = ["ma_theo_doi", "vn_vi_mo", "us_macro", "toan_cau", "hang_hoa", "crypto"]
SECTION_TITLE = {"ma_theo_doi": "Cổ phiếu theo dõi", "vn_vi_mo": "Vĩ mô Việt Nam & ngành", "us_macro": "Vĩ mô Mỹ",
                 "toan_cau": "Toàn cầu", "hang_hoa": "Hàng hóa (vàng/dầu)", "crypto": "Crypto"}
PER_SECTION = {"ma_theo_doi": 6, "vn_vi_mo": 4, "us_macro": 3, "toan_cau": 3, "hang_hoa": 3, "crypto": 3}
HIGHLIGHT_N, HIGHLIGHT_MIN_STARS, HL_MAX_PER_SECTION = 6, 4, 3
SECTION_MIN_STARS, SECTION_FLOOR = 3, 2      # ngưỡng sao; hạ xuống SECTION_FLOOR nếu mục có < 2 tin
MAX_PER_TICKER = 2
DEDUP_HIGHLIGHTS = True

def build_feed(tri, meta):
    def rank_key(k):
        it = meta[k]
        return (-tri[k]["s"], -(it.get("n_sources") or 1), -(it.get("score") or 0), -it["published_utc"].timestamp())
    ev = lambda k: (tri[k].get("e") or "").strip().lower() or k
    ranked = sorted((k for k in tri if k in meta), key=rank_key)
    hl, hl_ev, per_sec = [], set(), Counter()
    for k in ranked:
        if len(hl) >= HIGHLIGHT_N or tri[k]["s"] < HIGHLIGHT_MIN_STARS: break      # đã xếp theo sao giảm dần
        c = tri[k]["c"]
        if ev(k) in hl_ev or per_sec[c] >= HL_MAX_PER_SECTION: continue
        hl.append(k); hl_ev.add(ev(k)); per_sec[c] += 1
    taken = set(hl) if DEDUP_HIGHLIGHTS else set()
    seen_ev = set(hl_ev) if DEDUP_HIGHLIGHTS else set()
    sections = {}
    for sec in SECTION_ORDER:
        rows, tcount = [], Counter()
        for min_s in (SECTION_MIN_STARS, SECTION_FLOOR):
            if min_s < SECTION_MIN_STARS and len(rows) >= 2: break
            for k in ranked:
                if len(rows) >= (PER_SECTION[sec] if min_s == SECTION_MIN_STARS else 2): break
                if tri[k]["c"] != sec or tri[k]["s"] < min_s or k in taken or k in rows or ev(k) in seen_ev: continue
                if sec == "ma_theo_doi":
                    tk = (meta[k]["tk_title"] or meta[k]["tk_body"] or ["-"])[0]
                    if tcount[tk] >= MAX_PER_TICKER: continue
                    tcount[tk] += 1
                rows.append(k); seen_ev.add(ev(k)); taken.add(k)
        sections[sec] = rows
    # Thứ tự hiển thị cuối cùng: nhiều sao trước, cùng sao thì tin mới hơn trước (khớp với index.html)
    show_key = lambda k: (-tri[k]["s"], -meta[k]["published_utc"].timestamp())
    hl.sort(key=show_key)
    for sec in sections: sections[sec].sort(key=show_key)
    return hl, sections


# ================= Tầng 2 — Viết bối cảnh cho tin đã chọn (notebook ô 14) =================
SNIPPET_CHARS = 160

def run_enrich(keys, tri, meta, router):
    age_h = lambda k: (NOW - meta[k]["published_utc"]).total_seconds() / 3600
    recent = sorted(k for k in keys if age_h(k) <= TAKEAWAY_HOURS)       # tin trong 24 giờ qua (mốc = lúc chạy code)
    ck = hashlib.sha1(("|".join(sorted(keys)) + "#" + "|".join(recent)).encode()).hexdigest()[:16]
    p = ENRICH_CACHE_FILE
    if p.exists():
        try:
            c = json.load(open(p, encoding="utf-8"))
            if c.get("key") == ck: print("Tầng 2: dùng cache (cùng bộ tin) — 0 request"); return c["ctx"], c["takeaways"], c.get("model", "cache")
        except Exception: pass
    rows = []
    for n, k in enumerate(keys, 1):
        it = meta[k]
        r = {"i": n, "s": tri[k]["s"], "c": tri[k]["c"], "t": it["title"], "src": it["source"], "h": round(age_h(k), 1)}
        if it.get("snippet"): r["k"] = it["snippet"][:SNIPPET_CHARS]
        rows.append(r)
    prompt = ENRICH_PROMPT + json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    try:
        data, model = router.call(prompt, schema=EnrichOut, temperature=0.2, max_output_tokens=8192, thinking="low", tag="enrich",
                                  validate=lambda d: len(_dump(d)["items"]) >= max(1, int(len(keys) * 0.6)))
    except RuntimeError as e:
        print(f"  ⚠️ {e}\n     → hiển thị không có câu bối cảnh"); return {}, [], None
    d = _dump(data)
    ctx = {keys[x["i"] - 1]: x["x"].strip() for x in map(_dump, d["items"]) if 1 <= x["i"] <= len(keys)}
    take = [t.strip() for t in d["takeaways"] if t.strip()][:3] if recent else []   # không có tin 24h qua -> không hiện ô
    p.parent.mkdir(parents=True, exist_ok=True)
    json.dump({"key": ck, "ctx": ctx, "takeaways": take, "model": model}, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"Tầng 2: {len(ctx)}/{len(keys)} tin có bối cảnh ({model})")
    return ctx, take, model


# ================= Bản tin: news_feed.json + digest .md (notebook ô 15) =================
def make_item(k, tri, meta, ctx):
    it, t = meta[k], tri[k]
    return {"id": k, "stars": t["s"], "section": t["c"], "title": it["title"], "source": it["source"],
            "time": it["published_utc"].astimezone(VN_TZ).isoformat(timespec="minutes"), "url": it["url"],
            "ctx": ctx.get(k, ""), "tickers": it["tk_title"] + it["tk_body"], "n_sources": it.get("n_sources") or 1}

def build_payload(tri, meta, hl, sections, ctx, takeaways, enrich_model):
    mods = Counter(v.get("m", "?") for v in tri.values() if v.get("s"))
    return {"generated_at": NOW.astimezone(VN_TZ).isoformat(timespec="minutes"), "timezone": "Asia/Ho_Chi_Minh",
            "takeaways": takeaways,
            "highlights": [make_item(k, tri, meta, ctx) for k in hl],
            "sections": [{"key": s, "title": SECTION_TITLE[s], "items": [make_item(k, tri, meta, ctx) for k in sections[s]]} for s in SECTION_ORDER],
            "stats": {"candidates": len(tri), "models_used_for_ratings": dict(mods), "enrich_model": enrich_model,
                      "regex_rated": mods.get("regex", 0),
                      "ai": enrich_model is not None}}   # False = lượt này không có tóm tắt AI (Gemini hết hạn mức/lỗi/thiếu key)

def _md(s): return re.sub(r"\s+", " ", str(s)).replace("[", "\\[").replace("]", "\\]").strip()

def feed_markdown(f):
    L = [f"# Bản tin đầu tư — {NOW.astimezone(VN_TZ):%d/%m/%Y}", ""]
    if f["takeaways"]: L += ["## Điều cần chú ý", *[f"- **{t}**" for t in f["takeaways"]], ""]
    def row(r):
        t = datetime.fromisoformat(r["time"]).strftime("%d/%m %H:%M")
        return f"- {'⭐' * r['stars']} [{_md(r['title'])}]({r['url'].replace(' ', '%20').replace(')', '%29')}) — {r['source']}, {t}" + (f"  \n  {r['ctx']}" if r["ctx"] else "")
    L += ["## 🔥 Tin nổi bật", *[row(r) for r in f["highlights"]], ""]
    for s in f["sections"]:
        L += [f"## {s['title']}", *([row(r) for r in s["items"]] or ["_Không có tin nổi bật._"]), ""]
    return "\n".join(L)

def write_json_atomic(path, obj, **kw):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, **kw)
    os.replace(tmp, path)


# ================= Log chạy (rút gọn từ notebook ô 15b; Actions tự có log console) =================
def build_run_log(t0, c, router, tri, feed):
    def tbl(headers, rows):
        esc = lambda x: str(x).replace("|", "\\|").replace("\n", " ")
        return (["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)] + ["| " + " | ".join(esc(x) for x in r) + " |" for r in rows] + [""])
    L = [f"## Bản tin {NOW.astimezone(VN_TZ):%d/%m/%Y %H:%M} (giờ VN)", "",
         f"- Tổng thời gian **{time.time() - t0:.0f}s** · Python {platform.python_version()}",
         f"- Thu **{c['n_crawled']}** bài → bỏ trùng **{c['n_exact']}** → rác **{len(c['junk'])}** → gộp còn **{c['n_clusters']}** nhóm → chọn **{len(c['picked'])}** ứng viên", ""]
    sts = c["statuses"]
    if sts:
        bad = [s for s in sts if s["Trạng thái"] != "OK"]
        L += [f"### Nguồn: OK {len(sts) - len(bad)}/{len(sts)}", ""]
        if bad: L += ["Lỗi/rỗng:"] + [f"- {s['Nguồn']}: {s['Trạng thái']}" for s in bad] + [""]
    ev = router.events
    L += ["### Gemini", ""]
    if ev:
        agg = {}
        for e in ev:
            a = agg.setdefault((e["model"], e["tag"]), {"ok": 0, "err": 0, "in": 0, "out": 0, "think": 0, "sec": 0})
            a["ok" if e["ok"] else "err"] += 1
            for k in ("in", "out", "think"): a[k] += e.get(k) or 0
            a["sec"] += e["sec"]
        L += tbl(["Model", "Bước", "OK", "Lỗi", "Token vào", "Token ra", "Thinking", "Giây"],
                 [(m, t, a["ok"], a["err"], a["in"], a["out"], a["think"], round(a["sec"])) for (m, t), a in agg.items()])
        errs = list(dict.fromkeys(e["err"] for e in ev if e["err"]))
        if errs: L += ["Lỗi gặp phải:"] + [f"- `{x}`" for x in errs[:10]] + [""]
    else: L += ["_Không gọi Gemini lượt này (dùng cache hoặc không có key)._", ""]
    L += ["Sổ hạn mức: " + router.brief(), "",
          "Phân bố sao: " + ", ".join(f"{s}⭐={n}" for s, n in sorted(Counter(v["s"] for v in tri.values()).items(), reverse=True)), "",
          f"Bản tin: {len(feed['highlights'])} nổi bật; " + ", ".join(f"{s['title']} {len(s['items'])}" for s in feed["sections"]),
          f"Tóm tắt AI: {'có' if feed['stats']['ai'] else 'KHÔNG (Gemini lỗi/hết hạn mức/thiếu key)'} · tin chấm sao bằng regex dự phòng: {feed['stats']['regex_rated']}", ""]
    return "\n".join(L)


# ================= main =================
def main():
    t0 = time.time()
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    c = collect()
    if c is None:
        print("❌ Không crawl được bài nào (mạng bị chặn hoặc mọi nguồn lỗi) → giữ nguyên news_feed.json cũ.")
        return 1
    picked = sorted(c["picked"], key=lambda i: i["published_utc"], reverse=True)
    if not picked:
        print("❌ Không có ứng viên nào sau khi lọc → giữ nguyên news_feed.json cũ.")
        return 1
    meta = {i["id"]: i for i in picked}                               # id -> tin đầy đủ

    def raw_record(it, status):
        return {"id": it["id"], "title": it["title"], "url": it["url"], "source": it["source"],
                "published_at": it["published_utc"].isoformat(), "group": it["group"], "snippet": it.get("snippet", ""),
                "status": status, "score": it.get("score"), "score_why": it.get("score_why"),
                "n_sources": it.get("n_sources", 1), "also": it.get("also", [])}
    raw_out = ([raw_record(i, i.get("pick") or "không chọn (hết ngân sách/điểm thấp)") for i in c["items"]] +
               [raw_record(j, "rác: " + j["junk_reason"]) for j in c["junk"]])
    write_json_atomic(DEBUG_DIR / "news_raw.json", {"items": raw_out}, indent=1)   # dùng với NEWS_LOAD_FROM_JSON để thử bộ lọc

    router = GeminiRouter(MODEL_CHAIN, MODEL_LIMITS, USAGE_FILE)
    router.show()
    tri = run_triage(picked, router)
    print("Phân bố sao:", dict(sorted(Counter(v["s"] for v in tri.values()).items(), reverse=True)))

    hl, sections = build_feed(tri, meta)
    show_keys = list(dict.fromkeys(hl + [k for s in SECTION_ORDER for k in sections[s]]))
    print(f"Nổi bật: {len(hl)} tin · " + " · ".join(f"{SECTION_TITLE[s]}: {len(sections[s])}" for s in SECTION_ORDER) + f" → {len(show_keys)} tin cần viết bối cảnh")
    if not show_keys:
        print("❌ Không chọn được tin nào để hiển thị → giữ nguyên news_feed.json cũ.")
        return 1

    ctx, takeaways, enrich_model = run_enrich(show_keys, tri, meta, router)
    feed = build_payload(tri, meta, hl, sections, ctx, takeaways, enrich_model)
    write_json_atomic(FEED_FILE, feed, indent=1)
    (DEBUG_DIR / f"digest_{NOW.astimezone(VN_TZ):%Y%m%d}.md").write_text(feed_markdown(feed), encoding="utf-8")
    router.show()
    log = build_run_log(t0, c, router, tri, feed)
    (DEBUG_DIR / "run_log.md").write_text(log, encoding="utf-8")
    print(f"✅ Đã lưu {FEED_FILE.relative_to(ROOT)} ({FEED_FILE.stat().st_size / 1024:.0f} KB) trong {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
