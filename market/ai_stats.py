#!/usr/bin/env python3
"""
Bước 1 của "AI gợi ý" (tab Thị trường → Vĩ mô & hàng hoá): CODE tính bảng thống kê, AI chỉ ĐỌC bảng này.

Đọc  data/market/fred.json + wichart.json + market/wichart_keys.json (tên, đơn vị, scale)  — KHÔNG gọi mạng.
Ghi  data/market/ai_stats.json  (catalog + stats + flags chất lượng)
     data/market/derived.json   (vài chuỗi phái sinh: chênh lệch, tỷ lệ — web vẽ như chuỗi thường)

Mọi hàm tính toán là hàm thuần (không I/O) để test offline: xem market/test_ai_stats.py.
Lỗi đầu vào / đầu ra -> in cảnh báo, giữ file cũ, thoát mã 0 (không làm hỏng workflow).

Quy ước (đọc kỹ — AI và validate_outlook dựa vào đúng các định nghĩa này):
  id          fred:<ID>  |  wc:<key>:<idx>  (khớp uid trong index.html)  |  derived:<tên>
  giá trị     WiChart = giá trị gốc × scale của chuỗi (đúng như web đang vẽ)
  kind        "rate" nếu đơn vị là "%" sau khi nhân scale (lãi suất, thất nghiệp, tăng trưởng); ngược lại "level"
  chg_3m/1y   lấy điểm gần nhất TRƯỚC hoặc TẠI ngày (last_date − 92 / 365 ngày); level -> % thay đổi,
              rate -> chênh lệch điểm phần trăm. Không có điểm gốc trong dung sai -> null.
              Dung sai = max(7 ngày, 1,5 × khoảng cách trung vị giữa các điểm) (quý/năm: 1,5 chu kỳ).
  pctile      100 × (số điểm trong cửa sổ có giá trị ≤ giá trị mới nhất) / (số điểm trong cửa sổ)  → 0..100
              (giá trị cao nhất cửa sổ = 100). Cửa sổ = 5 năm gần nhất, ít hơn thì dùng toàn bộ.
  min/max     trong cùng cửa sổ với pctile
  window_years  số năm THỰC SỰ có trong cửa sổ (làm tròn 0,1)
"""
import bisect
import fnmatch
import json
import math
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.common import VN_TZ, write_json_atomic as _write_json  # noqa: E402

MARKET_DIR = ROOT / "data" / "market"
FRED_FILE = MARKET_DIR / "fred.json"
WICHART_FILE = MARKET_DIR / "wichart.json"
WKEYS_FILE = ROOT / "market" / "wichart_keys.json"
STATS_FILE = MARKET_DIR / "ai_stats.json"
DERIVED_FILE = MARKET_DIR / "derived.json"

# ───────────────────────── Hằng số (chỉnh ngưỡng ở đây) ─────────────────────────
WINDOW_YEARS = 5                    # cửa sổ tính pctile/min/max
WINDOW_DAYS = 1826
CHG_DAYS = {"chg_3m": 92, "chg_1y": 365}
TOL_MIN_DAYS = 7                    # dung sai tối thiểu khi tìm điểm gốc (chuỗi ngày có cuối tuần/lễ)
TOL_GAP_FACTOR = 1.5                # dung sai = 1,5 × khoảng cách trung vị giữa các điểm

# quality: chậm cập nhật ≠ ngừng cập nhật. Điểm cuối cũ hơn STALE_DAYS -> chỉ cờ `info/stale` (có thể do nguồn công bố chậm,
# chuỗi VẪN được dùng, AI thấy last_date và phải nói rõ mốc). Cũ hơn DEAD_DAYS -> `dead` (loại khỏi bảng prompt).
STALE_DAYS = {"d": 15, "w": 30, "m": 100, "q": 200, "y": 450}
DEAD_DAYS = {"d": 30, "w": 60, "m": 200, "q": 300, "y": 550}
# quality: gap — thiếu liên tục > GAP_MISSING_CYCLES chu kỳ trong GAP_LOOKBACK_DAYS gần nhất
PERIOD_DAYS = {"d": 4.0, "w": 7.0, "m": 30.4, "q": 91.3, "y": 365.25}   # chu kỳ danh nghĩa (d=4: gồm cuối tuần dài)
GAP_MISSING_CYCLES = 3
GAP_LOOKBACK_DAYS = 730
# quality: jump — bước nhảy > JUMP_Z độ lệch chuẩn của các bước trước, mà không chuỗi liên quan nào cùng nhảy
JUMP_Z = 6.0
JUMP_LOOKBACK_DAYS = 730
JUMP_PRIOR_STEPS = 120              # dùng tối đa chừng này bước trước để tính độ lệch chuẩn
JUMP_MIN_PRIOR = 12
JUMP_RELATED_Z = 3.0                # chuỗi liên quan "cùng nhảy" nếu có bước ≥ ngưỡng này …
JUMP_RELATED_DAYS = 7               # … trong ±chừng này ngày (cùng nhóm)
MARKET_WIDE_MIN = 2                 # cú sốc toàn thị trường: ≥ chừng này chuỗi KHÁC (bất kể nhóm) cùng nhảy > JUMP_Z …
MARKET_WIDE_DAYS = 3                # … trong ±chừng này ngày -> không coi là lỗi dữ liệu
JUMP_STD_FLOOR = {"rate": 0.05, "level": 0.005}   # sàn độ lệch chuẩn (điểm % / tỉ lệ) để chuỗi phẳng không báo nhảy giả
JUMP_IGNORE = ["fred:VIXCLS", "fred:DCOIL*", "fred:DHHNGSP", "wc:dau_wti:*", "wc:khi_thien_nhien:*"]   # vốn thất thường
# quality: contradiction — tăng trưởng công bố lệch tăng trưởng tự tính từ mức > ngưỡng (điểm %)
GROWTH_MISMATCH_PP = 5.0
CLUSTER_GAP_PP = 5.0                # cụm cung tiền/tiền gửi/tín dụng: một chuỗi lệch trung vị cụm > ngưỡng -> chuỗi đó unreliable, cả cụm info
MONEY_CLUSTER = ["wc:ctt:1", "wc:hd:1", "wc:td:1"]
GROWTH_PAIR_OVERRIDES = {("gdp", 2): 1, ("fdi", 2): 1, ("fdi", 3): 0}   # (key, idx tăng trưởng) -> idx chuỗi mức đối chiếu
# quality: info
SHORT_WINDOW_YEARS = 4.0
MISSING_LATEST_PERIODS = 2          # null trong chừng này điểm cuối, hoặc 2 điểm cuối cách nhau > 1,5 chu kỳ

# Chuỗi liên quan (cùng nhảy thì không coi là lỗi dữ liệu)
FRED_GROUPS = {
    "rates": ["DFF", "FEDFUNDS", "SOFR", "DGS*", "T10Y*", "DFII10", "T5YIE", "MORTGAGE30US"],
    "fx": ["DEX*", "DTWEXBGS"],
    "energy": ["DCOIL*", "DHHNGSP", "PCOALAUUSDM"],
    "prices": ["CPIAUCSL", "CPILFESL", "PCEPI", "PCEPILFE", "PPIACO"],
}
# Chuỗi đưa vào prompt: loại bớt chuỗi không liên quan tới nhận định đầu tư dài hạn
EXCLUDE_FROM_PROMPT = ["wc:ds:*"]   # dân số

# Rủi ro hệ thống: dùng cho cổng gọi API (ai_outlook.py)
RISK_IDS = ["fred:VIXCLS", "fred:BAMLH0A0HYM2", "fred:DEX*", "fred:DTWEXBGS", "fred:DCOIL*", "fred:DGS*",
            "fred:T10Y*", "wc:dhtg:*", "wc:dau_wti:*"]

# Chuỗi phái sinh: id -> (chuỗi A, chuỗi B, phép toán, đơn vị, kind, tên hiển thị)
DERIVED_DEFS = {
    "hrc_over_coking": ("wc:hrc_trung_quoc:0", "wc:than_coc:0", "div", "lần", "level", "Tỷ lệ giá HRC / than cốc"),
    "us_2y_minus_ff": ("fred:DGS2", "fred:DFF", "sub", "%", "rate", "Lợi suất 2 năm Mỹ − Fed Funds"),
    "vn_credit_minus_deposit_growth": ("wc:td:1", "wc:hd:1", "sub", "điểm %", "rate", "Tăng trưởng tín dụng − tăng trưởng tiền gửi (VN)"),
    "vn_real_deposit_13m": ("wc:lshd:2", "wc:cpi:0", "sub", "%", "rate", "Lãi suất tiền gửi 13 tháng − CPI (VN)"),
    "sofr_minus_vn_overnight": ("fred:SOFR", "wc:lslnh:0", "sub", "%", "rate", "SOFR − lãi suất qua đêm liên ngân hàng VN"),
}


def _match(sid, patterns):
    return any(fnmatch.fnmatch(sid, p) for p in patterns)


# ───────────────────────── Tiện ích điểm dữ liệu ─────────────────────────

def _d(s):
    return date.fromisoformat(s[:10])


def clean_points(raw):
    """[[ngày, giá trị], ...] (có thể có null) -> [(date, float)] tăng dần, bỏ null/NaN/inf, trùng ngày giữ điểm sau."""
    m = {}
    for p in raw or []:
        try:
            if p[1] is None:
                continue
            v = float(p[1])
            if math.isnan(v) or math.isinf(v):
                continue
            m[_d(p[0])] = v
        except (TypeError, ValueError, IndexError):
            continue
    return sorted(m.items())


def median_gap_days(pts):
    if len(pts) < 2:
        return None
    gaps = sorted((pts[i][0] - pts[i - 1][0]).days for i in range(1, len(pts)))
    return gaps[len(gaps) // 2]


def tolerance_days(pts):
    g = median_gap_days(pts)
    return TOL_MIN_DAYS if g is None else max(TOL_MIN_DAYS, TOL_GAP_FACTOR * g)


def change_at(pts, kind, at, days, tol=None, dates=None):
    """Thay đổi của chuỗi tại ngày `at` so với điểm gần nhất TRƯỚC hoặc TẠI (at − days).
    level -> %, rate -> điểm %. Không có điểm gốc trong dung sai (hoặc gốc ≤ 0 với level) -> None."""
    if not pts:
        return None
    tol = tolerance_days(pts) if tol is None else tol
    if dates is None:
        dates = [p[0] for p in pts]
    i_at = bisect.bisect_right(dates, at) - 1
    if i_at < 0:
        return None
    cur = pts[i_at][1]
    target = at - timedelta(days=days)
    j = bisect.bisect_right(dates, target) - 1
    if j < 0:
        return None
    if (target - dates[j]).days > tol:
        return None
    base = pts[j][1]
    if kind == "rate":
        return cur - base
    if not base > 0:
        return None
    return (cur / base - 1) * 100


def sig(x, n=3):
    """Làm tròn n chữ số có nghĩa (giữ float)."""
    if x is None:
        return None
    if x == 0 or math.isnan(x) or math.isinf(x):
        return x
    return float(f"{x:.{n}g}")


def fmt(x, n=3):
    """Chuỗi cho bảng prompt: n chữ số có nghĩa, không dùng ký hiệu khoa học trừ số rất lớn/nhỏ."""
    if x is None:
        return "null"
    x = sig(x, n)
    if x == 0:
        return "0"
    a = abs(x)
    if a >= 1e9 or a < 1e-4:
        s = f"{x:.{n - 1}e}"
        mant, exp = s.split("e")
        mant = mant.rstrip("0").rstrip(".") if "." in mant else mant
        return f"{mant}e{int(exp)}"
    if a >= 1000:
        return str(int(round(x)))
    dec = max(0, n - 1 - int(math.floor(math.log10(a))))
    s = f"{x:.{dec}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


# ───────────────────────── Thống kê một chuỗi ─────────────────────────

def compute_stats(pts, kind, quality="ok"):
    """pts: [(date, value)] đã làm sạch -> dict thống kê (hoặc None nếu rỗng)."""
    if not pts:
        return None
    last_d, last_v = pts[-1]
    cut = last_d - timedelta(days=WINDOW_DAYS)
    win = [p for p in pts if p[0] >= cut] or pts
    vals = [p[1] for p in win]
    window_years = round((last_d - win[0][0]).days / 365.25, 1)
    tol = tolerance_days(pts)
    less = sum(1 for v in vals if v < last_v)
    equal = sum(1 for v in vals if v == last_v)
    # Không có giá trị trùng (equal == 1) thì trùng khớp công thức cũ (≤); khi chuỗi đi ngang có nhiều điểm trùng
    # thì chỉ cộng 0.5 cho các điểm trùng trước đó để phân vị không bị dồn vọt lên 100%.
    pctile = 100.0 * (less + 1 + 0.5 * (equal - 1)) / len(vals)
    return {
        "last_date": last_d.isoformat(),
        "last": sig(last_v, 6),
        "chg_3m": sig(change_at(pts, kind, last_d, CHG_DAYS["chg_3m"], tol), 6),
        "chg_1y": sig(change_at(pts, kind, last_d, CHG_DAYS["chg_1y"], tol), 6),
        "pctile": round(pctile, 1),
        "min": sig(min(vals), 6),
        "max": sig(max(vals), 6),
        "window_years": window_years,
        "sd_3m": sig(sd_3m(pts, kind, tol), 6),
        "quality": quality,
    }


def sd_3m(pts, kind, tol=None, max_samples=600):
    """Độ lệch chuẩn của biến động 3 tháng LỊCH SỬ của chính chuỗi (dùng cho cổng gọi API). <12 mẫu -> None."""
    if len(pts) < 14:
        return None
    tol = tolerance_days(pts) if tol is None else tol
    dates = [p[0] for p in pts]
    step = max(1, len(pts) // max_samples)
    out = []
    for i in range(0, len(pts), step):
        c = change_at(pts, kind, pts[i][0], CHG_DAYS["chg_3m"], tol, dates=dates)
        if c is not None:
            out.append(c)
    return statistics.pstdev(out) if len(out) >= 12 else None


# ───────────────────────── Dựng catalog + chuỗi thô từ fred/wichart ─────────────────────────

def _kind(unit):
    return "rate" if (unit or "").strip() == "%" else "level"


def build_series(fred, wichart, wkeys):
    """-> (raw, catalog, meta)
    raw:     {id: [[ngày, giá trị đã nhân scale hoặc None], ...]}  (gồm cả chuỗi KHÔNG tên, để quality_checks báo `unnamed`)
    catalog: list[{id,name,unit,freq,kind}] (chỉ chuỗi có tên)   — thêm trường nội bộ src/key/idx/role
    """
    raw, catalog = {}, []
    for s in ((fred or {}).get("series") or {}).values():
        sid = f"fred:{s['id']}"
        raw[sid] = [[p[0], p[1]] for p in s.get("data") or []]
        catalog.append({"id": sid, "name": s.get("name") or s["id"], "unit": s.get("unit") or "",
                        "freq": s.get("freq") or "d", "kind": _kind(s.get("unit")), "src": "fred"})
    wdocs = (wichart or {}).get("keys") or {}
    for group in ("vi_mo", "tien_te", "hang_hoa"):
        for item in (wkeys or {}).get(group) or []:
            doc = wdocs.get(f"{item['key']}:{item.get('api_group', group)}")
            if not doc:
                continue
            named = {s["idx"]: s for s in item.get("series") or []}
            first_data = next((s["name"] for s in item.get("series") or [] if s.get("role") == "data"), item["key"])
            for s in doc.get("series") or []:
                idx = s.get("idx")
                sid = f"wc:{item['key']}:{idx}"
                meta = named.get(idx)
                scale = (meta or {}).get("scale", 1.0) or 1.0
                raw[sid] = [[p[0], (None if p[1] is None else float(p[1]) * scale)] for p in s.get("data") or []]
                if not meta:
                    continue          # chuỗi không có tên -> không vào catalog (quality_checks báo `unnamed`)
                name = meta["name"]
                if name.strip().lower() == "tăng trưởng":
                    name = f"{first_data} – tăng trưởng"
                catalog.append({"id": sid, "name": name, "unit": meta.get("unit") or "", "freq": item.get("freq") or "m",
                                "kind": _kind(meta.get("unit")), "src": "wc", "key": item["key"], "idx": idx,
                                "role": meta.get("role") or "data"})
    return raw, catalog


def _cat_index(catalog):
    return catalog if isinstance(catalog, dict) else {c["id"]: c for c in catalog}


# ───────────────────────── Kiểm tra chất lượng dữ liệu ─────────────────────────

WC_GROUPS = {   # key WiChart -> nhóm liên quan (cùng nhóm cùng nhảy = biến động thật, không phải lỗi)
    "metals": ["vang", "vang_the_gioi", "bac", "dong", "nhom", "niken", "kem", "chi", "quang_sat"],
    "energy": ["dau_wti", "khi_thien_nhien", "than_newcastle", "khi_lpg_trung_quoc", "xang_dau"],
    "steel": ["hrc_trung_quoc", "thep_phe_anh", "thep_thanh_anh", "ton_lanh_hoa_sen_045mm", "ton_lanh_mau_hoa_sen_045mm", "than_coc"],
    "plastics": ["nhua_pvc_trung_quoc", "nhua_pp_trung_quoc", "pet_trung_quoc", "cao_su_nhat_ban"],
    "fertilizer": ["ure_trung_dong", "phan_ure", "phan_urea_trung_quoc", "luu_huynh", "phot_pho"],
    "agri": ["ca_phe", "tieu", "duong", "dau_co_malaysia", "lua", "gao_nguyen_lieu", "phu_pham_lua_gao", "tom_the", "tom_su", "ca_tra", "heo_hoi"],
    "textile": ["soi_coton", "vai_cotton_my", "vai_coton", "giay_gon_song_trung_quoc"],
}


def _group_of(sid):
    if sid.startswith("wc:"):
        key = sid.split(":")[1]
        for g, keys in WC_GROUPS.items():
            if key in keys:
                return g
        return "wc:" + key
    if sid.startswith("fred:"):
        name = sid[5:]
        for g, pats in FRED_GROUPS.items():
            if any(fnmatch.fnmatch(name, p) for p in pats):
                return g
    return sid


def _steps(pts, kind):
    """[(ngày, bước)] — bước chuẩn hoá theo độ dài khoảng trống: chia √(số chu kỳ trôi qua), để một chỗ đứt dữ liệu
    (cuối kỳ mới có số) không bị tính là một bước nhảy khổng lồ."""
    mg = median_gap_days(pts) or 1
    out = []
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        if kind == "rate":
            st = v1 - v0
        elif v0 != 0:
            st = (v1 - v0) / abs(v0)
        else:
            continue
        out.append((d1, st / math.sqrt(max(1.0, (d1 - d0).days / mg))))
    return out


def jump_events(pts, kind, today, z_min=None):
    """-> [(ngày, z)] các bước nhảy trong JUMP_LOOKBACK_DAYS gần nhất có z > z_min (mặc định JUMP_Z)."""
    z_min = JUMP_Z if z_min is None else z_min
    steps = _steps(pts, kind)
    floor = JUMP_STD_FLOOR[kind]
    ev = []
    for i, (d, s) in enumerate(steps):
        if (today - d).days > JUMP_LOOKBACK_DAYS or i < JUMP_MIN_PRIOR:
            continue
        prior = [x[1] for x in steps[max(0, i - JUMP_PRIOR_STEPS): i]]
        sd = max(statistics.pstdev(prior), floor)
        z = abs(s - statistics.fmean(prior)) / sd
        if z > z_min:
            ev.append((d, z))
    return ev


def _explained(sid, d, ev_soft, ev_hard, cat):
    """Bước nhảy của `sid` ngày d có được giải thích bởi chuỗi khác không?
    (a) chuỗi CÙNG NHÓM có bước ≥ JUMP_RELATED_Z trong ±JUMP_RELATED_DAYS; hoặc
    (b) ≥ MARKET_WIDE_MIN chuỗi khác (bất kể nhóm) cùng nhảy > JUMP_Z trong ±MARKET_WIDE_DAYS (cú sốc toàn thị trường)."""
    grp = _group_of(sid)
    for o, evs in ev_soft.items():
        if o != sid and _group_of(o) == grp and any(abs((e[0] - d).days) <= JUMP_RELATED_DAYS for e in evs):
            return True
    n = sum(1 for o, evs in ev_hard.items() if o != sid and any(abs((e[0] - d).days) <= MARKET_WIDE_DAYS for e in evs))
    return n >= MARKET_WIDE_MIN


def quality_checks(series_map, catalog, today):
    """Hàm thuần. series_map {id: [[ngày, giá trị|None], ...]} (thô, có thể có null); catalog list|dict; today: date.
    -> list[{series_id, level: dead|unreliable|info, code, message}]"""
    cat = _cat_index(catalog)
    flags = []

    def add(sid, level, code, msg):
        flags.append({"series_id": sid, "level": level, "code": code, "message": msg})

    cleaned = {sid: clean_points(raw) for sid, raw in series_map.items()}
    # Bước nhảy của mọi chuỗi (tính một lần): mềm (≥ JUMP_RELATED_Z) để xét "cùng nhóm cùng nhảy", cứng (> JUMP_Z) để xét cú sốc chung
    ev_soft, ev_hard = {}, {}
    for sid, pts in cleaned.items():
        c = cat.get(sid)
        if c is None or len(pts) <= JUMP_MIN_PRIOR + 2:
            continue
        soft = jump_events(pts, c.get("kind", "level"), today, JUMP_RELATED_Z)
        ev_soft[sid] = soft
        ev_hard[sid] = [e for e in soft if e[1] > JUMP_Z]

    for sid, raw in series_map.items():
        pts = cleaned[sid]
        c = cat.get(sid)
        if c is None:                                                    # info/unnamed
            add(sid, "info", "unnamed", "Chuỗi không có tên trong danh sách khoá -> loại khỏi catalog")
            continue
        freq, kind = c.get("freq", "d"), c.get("kind", "level")
        if not pts:
            add(sid, "dead", "no_data", "Không có điểm dữ liệu nào")
            continue
        age = (today - pts[-1][0]).days
        limit = DEAD_DAYS.get(freq, 200)
        if age > limit:                                                  # dead: cũ hơn nhiều so với chu kỳ công bố thông thường
            add(sid, "dead", "dead_stale", f"Điểm cuối {pts[-1][0].isoformat()} cũ hơn {limit} ngày (tần suất {freq}) -> coi là ngừng cập nhật")
            continue
        if age > STALE_DAYS.get(freq, 100):                              # info/stale: chậm, chưa chắc ngừng
            add(sid, "info", "stale", f"Điểm cuối {pts[-1][0].isoformat()} ({age} ngày trước, tần suất {freq}): có thể chậm công bố/cập nhật, chưa chắc ngừng")

        period = PERIOD_DAYS.get(freq, 30.4)
        # unreliable/gap: thiếu liên tục > GAP_MISSING_CYCLES chu kỳ trong 24 tháng gần nhất
        since = today - timedelta(days=GAP_LOOKBACK_DAYS)
        inwin = [p[0] for p in pts if p[0] >= since]
        before = [p[0] for p in pts if p[0] < since]
        seq = ([since] if before and inwin else []) + inwin
        worst = max(((seq[i] - seq[i - 1]).days for i in range(1, len(seq))), default=0)
        if worst > (GAP_MISSING_CYCLES + 1) * period:
            k = next(i for i in range(1, len(seq)) if (seq[i] - seq[i - 1]).days == worst)
            add(sid, "unreliable", "gap", f"Thiếu dữ liệu liên tục {worst} ngày (~{worst / period - 1:.0f} chu kỳ) "
                                          f"từ {seq[k - 1].isoformat()} đến {seq[k].isoformat()}")

        # unreliable/jump: bước nhảy > JUMP_Z độ lệch chuẩn, không chuỗi liên quan cùng nhảy
        if not _match(sid, JUMP_IGNORE) and ev_hard.get(sid):
            real = [(d, z) for d, z in ev_hard[sid] if not _explained(sid, d, ev_soft, ev_hard, cat)]
            if real:
                d, z = max(real, key=lambda e: e[1])
                add(sid, "unreliable", "jump", f"Bước nhảy bất thường ngày {d.isoformat()} (~{z:.0f} độ lệch chuẩn), không chuỗi liên quan nào cùng nhảy")

        # info/missing_latest: null ở các điểm cuối, hoặc thiếu kỳ ngay trước điểm mới nhất
        sorted_raw = sorted((p for p in raw if p and p[0]), key=lambda p: p[0])
        tail = sorted_raw[-MISSING_LATEST_PERIODS:] if sorted_raw else []
        if tail and any(p[1] is None for p in tail):
            add(sid, "info", "missing_latest", f"Điểm gần nhất bị null ({[p[0] for p in tail if p[1] is None][-1]}) — kỳ mới nhất chưa có số")
        elif freq in ("m", "q", "y") and len(pts) >= 3:
            gap = (pts[-1][0] - pts[-2][0]).days
            if gap > TOL_GAP_FACTOR * period:
                add(sid, "info", "missing_latest", f"Thiếu kỳ ngay trước điểm mới nhất ({pts[-2][0].isoformat()} → {pts[-1][0].isoformat()})")

        # info/short_window
        st = compute_stats(pts, kind)
        if st and st["window_years"] < SHORT_WINDOW_YEARS:
            add(sid, "info", "short_window", f"Lịch sử chỉ ~{st['window_years']} năm: không viết \"5 năm\" cho chuỗi này")

    dead_ids = {f["series_id"] for f in flags if f["level"] == "dead"}
    flags += contradiction_checks(cleaned, cat, skip=dead_ids)
    return flags


def contradiction_checks(cleaned, cat, skip=()):
    """Tăng trưởng công bố vs tự tính từ mức; cụm cung tiền/tiền gửi/tín dụng. Bỏ qua chuỗi đã `dead` (không còn dùng)."""
    flags = []
    groups = {}
    for c in cat.values():
        if c.get("src") == "wc":
            groups.setdefault(c["key"], []).append(c)
    latest_growth = {}
    for key, items in groups.items():
        data = [c for c in items if c.get("role") == "data"]
        for g in [c for c in items if c.get("role") == "growth_ref"]:
            ref_idx = GROWTH_PAIR_OVERRIDES.get((key, g["idx"]))
            if ref_idx is None and len(data) == 1:
                ref_idx = data[0]["idx"]
            lvl = cat.get(f"wc:{key}:{ref_idx}") if ref_idx is not None else None
            gp, lp = cleaned.get(g["id"]) or [], cleaned.get(lvl["id"]) if lvl else None
            if not gp or g["id"] in skip:
                continue
            latest_growth[g["id"]] = gp[-1][1]
            if not lp:
                continue
            calc = change_at(lp, "level", gp[-1][0], 365)
            if calc is None:
                continue
            diff = gp[-1][1] - calc
            if abs(diff) > GROWTH_MISMATCH_PP:
                flags.append({"series_id": g["id"], "level": "unreliable", "code": "contradiction",
                              "message": f"Tăng trưởng công bố {gp[-1][1]:.1f}% lệch {diff:+.1f} điểm % so với tự tính từ mức ({calc:.1f}%) ở {gp[-1][0].isoformat()}"})
    # cụm tiền tệ: so với trung vị cụm
    vals = {s: latest_growth[s] for s in MONEY_CLUSTER if s in latest_growth}
    if len(vals) >= 3:
        med = statistics.median(vals.values())
        far = max(vals, key=lambda s: abs(vals[s] - med))
        if abs(vals[far] - med) > CLUSTER_GAP_PP:
            for s in vals:
                flags.append({"series_id": s, "level": "unreliable" if s == far else "info", "code": "contradiction_cluster",
                              "message": "Tăng trưởng cung tiền/tiền gửi/tín dụng mâu thuẫn nhau ("
                                         + ", ".join(f"{k.split(':')[1]} {v:.1f}%" for k, v in vals.items()) + ")"})
    return flags


def quality_of(flags):
    """-> {id: "dead"|"unreliable"} (id không có trong dict = ok)."""
    q = {}
    for f in flags:
        if f["level"] == "dead":
            q[f["series_id"]] = "dead"
        elif f["level"] == "unreliable" and q.get(f["series_id"]) != "dead":
            q[f["series_id"]] = "unreliable"
    return q


# ───────────────────────── Chuỗi phái sinh ─────────────────────────

def _align(a_pts, b_pts):
    """Căn theo ngày của chuỗi THƯA hơn; với chuỗi dày hơn lấy giá trị gần nhất trước (hoặc tại) ngày đó.
    Quá cũ (> max(7 ngày, 3 × khoảng cách trung vị) — vd chuỗi dày bị đứt) thì bỏ điểm. -> [(date, a, b)]"""
    ga, gb = median_gap_days(a_pts) or 1, median_gap_days(b_pts) or 1
    sparse_is_a = ga >= gb
    sparse, dense = (a_pts, b_pts) if sparse_is_a else (b_pts, a_pts)
    dg = median_gap_days(dense) or 1
    lag_max = max(7, 3 * dg)
    dd = [p[0] for p in dense]
    out = []
    for d, v in sparse:
        j = bisect.bisect_right(dd, d) - 1
        if j < 0 or (d - dd[j]).days > lag_max:
            continue
        dv = dense[j][1]
        out.append((d, v, dv) if sparse_is_a else (d, dv, v))
    return out


def compute_derived(cleaned, catalog_index):
    """cleaned {id: [(date,val)]} -> {tên: {id,name,unit,freq,kind,data:[[ngày,giá trị]], sources:[...]}} (thiếu nguồn -> bỏ)."""
    out = {}
    for name, (a, b, op, unit, kind, title) in DERIVED_DEFS.items():
        if not cleaned.get(a) or not cleaned.get(b):
            continue
        rows = []
        for d, x, y in _align(cleaned[a], cleaned[b]):
            if op == "div":
                if y == 0:
                    continue
                rows.append([d.isoformat(), round(x / y, 6)])
            else:
                rows.append([d.isoformat(), round(x - y, 6)])
        if not rows:
            continue
        fa, fb = catalog_index.get(a, {}).get("freq", "d"), catalog_index.get(b, {}).get("freq", "d")
        order = "dwmqy"
        freq = max(fa, fb, key=lambda f: order.index(f) if f in order else 0)
        out[name] = {"id": name, "name": title, "unit": unit, "freq": freq, "kind": kind, "data": rows, "sources": [a, b]}
    return out


# ───────────────────────── Dựng toàn bộ ai_stats ─────────────────────────

def build_all(fred, wichart, wkeys, today):
    """-> {catalog, stats, flags, derived}. Hàm thuần."""
    raw, catalog = build_series(fred, wichart, wkeys)
    cat = {c["id"]: c for c in catalog}
    flags = quality_checks(raw, cat, today)
    qual = quality_of(flags)
    cleaned = {sid: clean_points(raw[sid]) for sid in cat}

    derived = compute_derived(cleaned, cat)
    d_series = {}
    for name, dv in derived.items():
        sid = f"derived:{name}"
        c = {"id": sid, "name": dv["name"], "unit": dv["unit"], "freq": dv["freq"], "kind": dv["kind"], "src": "derived"}
        catalog.append(c)
        cat[sid] = c
        d_series[sid] = dv["data"]
        cleaned[sid] = clean_points(dv["data"])
    own = quality_checks(d_series, {k: cat[k] for k in d_series}, today)
    flags += [f for f in own if f["code"] != "jump"]   # phái sinh nhảy theo chuỗi nguồn (vd Fed đổi lãi suất) — không tự báo
    for name, dv in derived.items():                       # phái sinh thừa hưởng chất lượng nguồn
        sid = f"derived:{name}"
        worst = "ok"
        for s in dv["sources"]:
            if qual.get(s) == "dead":
                worst = "dead"; break
            if qual.get(s) == "unreliable":
                worst = "unreliable"
        if worst != "ok":
            flags.append({"series_id": sid, "level": worst, "code": "derived_inherit",
                          "message": f"Chuỗi nguồn {', '.join(s for s in dv['sources'] if qual.get(s))} bị gắn cờ {worst}"})
    qual = quality_of(flags)

    stats = {}
    for sid, c in cat.items():
        st = compute_stats(cleaned.get(sid) or [], c["kind"], qual.get(sid, "ok"))
        if st is None:
            st = {"last_date": None, "last": None, "chg_3m": None, "chg_1y": None, "pctile": None, "min": None, "max": None,
                  "window_years": 0.0, "sd_3m": None, "quality": "dead"}
        stats[sid] = st
    public = [{k: c[k] for k in ("id", "name", "unit", "freq", "kind")} for c in catalog]
    return {"catalog": public, "stats": stats, "flags": flags, "derived": derived}


# ───────────────────────── Render cho prompt ─────────────────────────

def prompt_ids(catalog, stats):
    """Thứ tự id đưa vào prompt: bỏ dead, bỏ chuỗi loại trừ, bỏ chuỗi không có dữ liệu."""
    return [c["id"] for c in catalog
            if stats.get(c["id"], {}).get("quality") != "dead"
            and stats[c["id"]].get("last") is not None
            and not _match(c["id"], EXCLUDE_FROM_PROMPT)]


def prompt_catalog(catalog, stats):
    ids = set(prompt_ids(catalog, stats))
    return [c for c in catalog if c["id"] in ids]


def render_catalog(catalog, stats=None):
    """id | tên | đơn vị | tần suất | loại — một dòng/chuỗi."""
    cs = prompt_catalog(catalog, stats) if stats is not None else catalog
    return "\n".join(f"{c['id']} | {c['name']} | {c['unit']} | {c['freq']} | {c['kind']}" for c in cs)


def render_stats_table(stats, catalog):
    """Bảng thống kê GỌN: 1 dòng/chuỗi, số 3 chữ số có nghĩa, không có chuỗi dead/không liên quan.
    cột: series_id | last_date | last | chg_3m | chg_1y | pctile | min | max | window_years | quality"""
    rows = []
    for sid in prompt_ids(catalog, stats):
        s = stats[sid]
        rows.append(" | ".join([sid, s["last_date"], fmt(s["last"]), fmt(s["chg_3m"]), fmt(s["chg_1y"]),
                                fmt(s["pctile"]), fmt(s["min"]), fmt(s["max"]), f"{s['window_years']:g}", s["quality"]]))
    return "\n".join(rows)


def render_quality_flags(flags, stats=None, catalog=None):
    """Rút gọn cờ thành vài dòng cho {QUALITY_FLAGS}. dead gộp một dòng; info gộp theo mã."""
    names = {c["id"]: c["name"] for c in (catalog or [])}
    lines = []
    dead = sorted({f["series_id"] for f in flags if f["level"] == "dead"})
    if dead:
        lines.append(f"- [dead] {len(dead)} chuỗi ngừng cập nhật, đã loại khỏi bảng: " + ", ".join(dead))
    for f in flags:
        if f["level"] == "unreliable":
            lines.append(f"- [unreliable] {f['series_id']} ({names.get(f['series_id'], '')}): {f['message']}")
    by_code = {}
    for f in flags:
        if f["level"] == "info":
            by_code.setdefault(f["code"], []).append(f)
    for code, items in sorted(by_code.items()):
        if code == "unnamed":
            continue                                           # đã loại khỏi catalog, AI không thấy
        if code == "stale":
            ids = [f"{f['series_id']} ({(stats or {}).get(f['series_id'], {}).get('last_date', '?')})" for f in items]
            lines.append("- [info] dữ liệu chậm (có thể do nguồn công bố chậm, chưa chắc ngừng) — chuỗi vẫn dùng được, nêu rõ mốc last_date khi trích: " + ", ".join(ids))
        elif code == "short_window":
            ids = [f["series_id"] for f in items if stats is None or stats.get(f["series_id"], {}).get("quality") != "dead"]
            if ids:
                lines.append("- [info] window_years < 4 (đừng viết \"5 năm\" cho các chuỗi này, xem cột window_years): " + ", ".join(ids))
        else:
            for f in items:
                lines.append(f"- [info] {f['series_id']}: {f['message']}")
    return "\n".join(lines) if lines else "(không có cờ nào)"


def estimate_tokens(text):
    """Ước lượng thô (tiếng Việt + số): ~3 ký tự/token — cùng cách overview_ai.py."""
    return len(text) // 3


# ───────────────────────── I/O ─────────────────────────

def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    try:
        fred, wichart, wkeys = _read_json(FRED_FILE), _read_json(WICHART_FILE), _read_json(WKEYS_FILE)
    except Exception as e:  # noqa: BLE001 - không làm sập workflow
        print(f"⚠️  Không đọc được dữ liệu đầu vào ({e}) — giữ nguyên ai_stats.json/derived.json cũ.", file=sys.stderr)
        return 0
    now = datetime.now(VN_TZ)
    try:
        res = build_all(fred, wichart, wkeys, now.date())
    except Exception as e:  # noqa: BLE001
        print(f"⚠️  Tính thống kê lỗi ({type(e).__name__}: {e}) — giữ file cũ.", file=sys.stderr)
        return 0
    stats = res["stats"]
    dates = [s["last_date"] for s in stats.values() if s["last_date"]]
    out = {"generated_at": now.isoformat(timespec="minutes"), "as_of": now.date().isoformat(),
           "data_as_of": max(dates) if dates else None,
           "catalog": res["catalog"], "stats": stats, "flags": res["flags"]}
    _write_json(STATS_FILE, out)
    _write_json(DERIVED_FILE, {"updated_at": now.isoformat(timespec="minutes"),
                               "series": {k: {kk: vv for kk, vv in v.items() if kk != "sources"} for k, v in res["derived"].items()}})
    q = {}
    for s in stats.values():
        q[s["quality"]] = q.get(s["quality"], 0) + 1
    print(f"✅ ai_stats: {len(res['catalog'])} chuỗi ({q}), {len(res['flags'])} cờ, {len(res['derived'])} chuỗi phái sinh")
    table = render_stats_table(stats, res["catalog"])
    print(f"   bảng prompt ~{estimate_tokens(table)} token ước tính ({table.count(chr(10)) + 1} dòng)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
