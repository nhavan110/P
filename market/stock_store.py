"""Lõi lưu trữ + tính định giá theo ngày cho tab Thị trường → Cổ phiếu → Biểu đồ.

Không gọi mạng ở file này (để kiểm thử offline được). Việc gọi API nằm ở fetch_stocks.py.

Mỗi mã lưu 1 file data/stocks/<MÃ>.json:

    {
      "ticker": "FPT", "updated": "2026-12-15",
      "px":  {"d": [...ngày], "o": [], "h": [], "l": [], "c": [], "r": [], "v": []},
             # c = giá đóng cửa ĐIỀU CHỈNH, r = giá đóng cửa THÔ (dùng tính vốn hoá), o/h/l/c cùng hệ điều chỉnh
      "fin": [ {y,q,end,seen,src,np,eq,mi,cap,rev,pbt,int,da,debt,cash,div}, ... ],
             # mỗi dòng là 1 PHIÊN BẢN số liệu của 1 quý; seen = ngày bot lần đầu thấy số liệu đó
      "val": {"pe": [], "pb": [], "ps": [], "eveb": [], "evs": [], "dy": []},
             # cùng độ dài với px.d; null = không tính được. Giá trị ÂM được giữ nguyên.
      "dy_events": [ {d, y, q, amt, rec, pay}, ... ],
             # tỷ suất cổ tức TỪNG LẦN chia, d = ngày không hưởng quyền, y = cổ tức ÷ vốn hoá phiên liền trước (xem compute_dividend_events)
      "ev":  [ {id, tk, c, t, ex, rec, pay, pub, vps, r}, ... ],
             # sự kiện quyền từ nguồn (Vietcap IQ v1/events: DIV cổ tức tiền, ISS phát hành cp) — NGUỒN DUY NHẤT của ngày GDKHQ và cổ tức;
             # vắng khoá này = chưa tải được → KHÔNG suy đoán: dy_events rỗng, val.dy = null, số cp áp từ cuối quý có vốn góp mới
      "meta": {...}
    }

Nguyên tắc:
- Giá THÔ (r) là bất biến → chỉ nối thêm. Giá điều chỉnh (o/h/l/c) bị nguồn điều chỉnh lại mỗi khi có cổ tức/chia
  tách mới, nên mỗi lần chạy ghi đè phần trùng ngày và nhân hệ số cho phần cũ nằm ngoài cửa sổ nguồn trả về.
- `val` luôn được TÍNH LẠI từ dữ liệu gốc (px + fin), không nối chắp vào chuỗi cũ → sửa công thức là áp dụng cho cả lịch sử.
"""
from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from itertools import combinations
from statistics import median
from datetime import date, datetime, timedelta

REPORT_LAG_DAYS = 45          # CHỈ dùng khi nguồn không có ngày công bố hợp lệ (publicDate): cuối quý + 45 ngày, ghi src = 'estimated'
PUB_MAX_LAG_DAYS = 200        # publicDate của Vietcap hợp lệ nếu nằm trong [cuối quý, cuối quý + 200 ngày] và không ở tương lai (nguồn có thể cập nhật lại khi sửa BCTC)
QUARTER_DEADLINE_DAYS = 30    # hạn công bố BCTC quý hợp nhất (TT 96/2020/TT-BTC); publicDate của Vietcap ở Q2/Q4 thường là ngày bản soát xét/kiểm toán (45–90 ngày)
MISSING_CONFIRM_DAYS = 14     # chỉ tiêu đã có mà nguồn trả trống liên tục ngần này ngày → coi là nguồn xoá thật
FIN_FIELDS = ("np", "npt", "eq", "mi", "cap", "rev", "pbt", "int", "da", "debt", "cash", "div")
VAL_KEYS = ("pe", "pb", "ps", "eveb", "evs", "dy")
PAR_VALUE = 10000
EV_SHARE_TOL = 0.05           # nguồn sự kiện: |(1+tỷ lệ)/s − 1| tối đa khi ghép thay đổi vốn góp với (các) đợt chia thưởng (phần lệch là ESOP/phát hành lẻ)
EV_MAX_GAP_DAYS = 10          # ngày không hưởng quyền cách phiên giao dịch gần nhất > 10 ngày (thiếu giá) thì bỏ, không đoán
EX_STEP_MIN = 0.0015          # bước nhảy tối thiểu của hệ số điều chỉnh c/r (0,15%) để coi là ngày giao dịch không hưởng quyền; nhiễu làm tròn ≤ ~0,08%
SHARE_STEP_MIN = 0.03         # số cổ phiếu đổi ≥ 3% mới đi tìm ngày không hưởng quyền tương ứng (nhỏ hơn: ESOP/phát hành lẻ, không điều chỉnh giá)
EX_LOOKBACK_DAYS = 150        # ngày không hưởng quyền của cổ phiếu thưởng/chia tách có thể sớm hơn quý ghi nhận vốn góp mới tới ~5 tháng
CHECK_TOL_SESSIONS = 2        # đối chiếu sự kiện ↔ bước điều chỉnh giá: cho lệch tối đa ±2 phiên
CHECK_MIN_STEP = 0.003        # chỉ đối chiếu sự kiện làm giá tụt ≥ 0,3% (nhỏ hơn thì lẫn trong nhiễu làm tròn của hệ số điều chỉnh)


# ───────────────────────── tiện ích ngày ─────────────────────────
def quarter_end(y: int, q: int) -> str:
    m = q * 3
    d = 31 if m in (3, 12) else 30
    return f"{y}-{m:02d}-{d:02d}"


def add_days(ds: str, n: int) -> str:
    return (datetime.strptime(ds, "%Y-%m-%d").date() + timedelta(days=n)).isoformat()


# ───────────────────────── 1. GIÁ ─────────────────────────
def empty_px() -> dict:
    return {k: [] for k in ("d", "o", "h", "l", "c", "r", "v")}


def px_to_rows(px: dict) -> dict:
    return {d: [px["o"][i], px["h"][i], px["l"][i], px["c"][i], px["r"][i], px["v"][i]]
            for i, d in enumerate(px["d"])}


def rows_to_px(rows: dict) -> dict:
    px = empty_px()
    for d in sorted(rows):
        o, h, l, c, r, v = rows[d]
        px["d"].append(d)
        for key, val in zip(("o", "h", "l", "c", "r", "v"), (o, h, l, c, r, v)):
            px[key].append(val)
    return px


def merge_prices(old: dict, new_rows: list[list]) -> tuple[dict, dict]:
    """Nối giá mới vào giá cũ.

    new_rows: [[date, o, h, l, c_adj, r_raw, vol], ...] (cửa sổ nguồn trả về lần này).
    - Ngày có trong cả hai: lấy bản MỚI (nguồn đã điều chỉnh lại).
    - Ngày chỉ có trong bản cũ và CŨ HƠN cửa sổ mới: nhân o/h/l/c với hệ số k = median(c_mới / c_cũ)
      trên dải ngày trùng liên tiếp đầu cửa sổ (bỏ qua nếu riêng phiên đầu bị nhiễu đơn lẻ, dừng trước
      bước nhảy cổ tức/chia tách trong cửa sổ overlap). Tránh tích luỹ sai số làm tròn hoặc lệch 1 phiên.
    Trả về (px_mới, info).
    """
    rows = px_to_rows(old)
    new = {r[0]: r[1:] for r in new_rows if r and r[0]}
    info = {"added": 0, "updated": 0, "rescaled": 0, "k": 1.0}
    if not new:
        return old, info

    first_new = min(new)
    overlap = sorted(d for d in new if d in rows)
    ratios = []
    for d in overlap:
        c_old, c_new = rows[d][3], new[d][3]
        if c_old and c_new and c_old > 0:
            ratios.append(c_new / c_old)

    k = 1.0
    if ratios:
        tol = 0.005  # 0,5%: đủ chứa nhiễu làm tròn cổ phiếu thị giá thấp, đủ hẹp để chặn bước nhảy quyền
        start_i = 0
        if len(ratios) >= 3 and abs(ratios[0] / ratios[1] - 1) > tol and abs(ratios[1] / ratios[2] - 1) <= tol:
            start_i = 1
        ref = ratios[start_i]
        plateau = [ref]
        for r in ratios[start_i + 1:]:
            if abs(r / ref - 1) <= tol:
                plateau.append(r)
            else:
                break
        k = float(median(plateau))
    if abs(k - 1.0) > 1e-6:
        for d in list(rows):
            if d < first_new:
                o, h, l, c, r, v = rows[d]
                rows[d] = [round(o * k, 2), round(h * k, 2), round(l * k, 2), round(c * k, 2), r, v]
                info["rescaled"] += 1
        info["k"] = k
    for d, vals in new.items():
        info["updated" if d in rows else "added"] += 1
        rows[d] = vals
    return rows_to_px(rows), info


# ───────────────────────── 2. BCTC theo thời điểm công bố ─────────────────────────
def _vals(rec: dict) -> tuple:
    return tuple(rec.get(f) for f in FIN_FIELDS)


def valid_pub(key: tuple, pub: str | None, today: str) -> str | None:
    """Ngày công bố từ nguồn (publicDate) nếu hợp lý: trong [cuối quý, cuối quý + PUB_MAX_LAG_DAYS] và không ở tương lai.
    Nguồn có thể cập nhật lại publicDate khi BCTC được sửa → ngày ngoài khoảng đó không dùng, quay về ước lượng (ghi rõ)."""
    if not isinstance(pub, str) or len(pub) < 10:
        return None
    pub = pub[:10]
    end = quarter_end(*key)
    try:
        datetime.strptime(pub, "%Y-%m-%d")
    except ValueError:
        return None
    return pub if end <= pub <= min(add_days(end, PUB_MAX_LAG_DAYS), today) else None


def _cap_pub(key: tuple, pub: str) -> tuple[str, str]:
    """Giới hạn ngày công bố nguồn ở hạn BCTC quý (cuối quý + QUARTER_DEADLINE_DAYS).
    Vietcap thường ghi ngày bản soát xét bán niên (Q2) / kiểm toán năm (Q4) vào publicDate thay vì ngày công bố quý đầu tiên;
    nếu muộn hơn hạn → lấy mốc hạn và đánh dấu src = 'estimated'."""
    deadline = add_days(quarter_end(*key), QUARTER_DEADLINE_DAYS)
    if pub > deadline:
        return deadline, "estimated"
    return pub, "source"


def _repair_zero_cap(fin: list[dict]) -> list[dict]:
    """Sửa dữ liệu đã lưu: phiên bản sau bị ghi vốn góp 0 đè lên số đúng → bù số cũ; nếu khi đó trùng hệt bản trước thì bỏ."""
    out, last = [], {}
    for r in sorted((dict(x) for x in fin), key=lambda x: (x["y"], x["q"], x["seen"])):
        prev = last.get((r["y"], r["q"]))
        if prev is not None and prev.get("cap") and not r.get("cap"):
            r["cap"] = prev["cap"]
            if _vals(r) == _vals(prev):
                continue
        last[(r["y"], r["q"])] = r
        out.append(r)
    return out


def merge_fin(old: list[dict], fresh: list[dict], today: str, overrides: dict | None = None,
              bootstrap_lag: int = REPORT_LAG_DAYS, missing: dict | None = None) -> tuple[list[dict], dict]:
    """Nối số liệu quý mới lấy được (`fresh`) vào các phiên bản đã lưu (`old`).

    Ngày bắt đầu áp dụng (`seen`) của LẦN CÔNG BỐ ĐẦU mỗi quý, theo thứ tự ưu tiên:
      1. overrides {(y,q): 'YYYY-MM-DD'} nhập tay                                      → src = 'manual'
      2. `pub` trong bản ghi `fresh` (publicDate của Vietcap, qua valid_pub & _cap_pub) → src = 'source' (hoặc 'estimated' nếu muộn hơn hạn quý)
      3. quý mới xuất hiện khi đã theo dõi: ngày bot thấy lần đầu (hôm nay)              → src = 'observed'
      4. quý có sẵn lúc bắt đầu theo dõi, nguồn không có ngày hợp lệ: cuối quý + 45 ngày → src = 'estimated'
    Quý đã lưu ở mức 3/4 mà nay nguồn có ngày hợp lệ thì được nâng lên mức 2 (không tính lại số liệu).
    Dữ liệu đã lưu với src = 'source' nhưng muộn hơn hạn quý cũng được cắt về mốc hạn (src = 'estimated').
    Số liệu sửa đổi (khác phiên bản gần nhất) luôn thêm phiên bản mới với seen = hôm nay (src = 'observed').
    """
    overrides = overrides or {}
    out = _repair_zero_cap(old)
    latest: dict[tuple, dict] = {}
    for r in out:
        key = (r["y"], r["q"])
        if key not in latest or r["seen"] >= latest[key]["seen"]:
            latest[key] = r
    pubs = {(r["y"], r["q"]): valid_pub((r["y"], r["q"]), r.get("pub"), today) for r in fresh}
    bootstrap = not old
    missing = dict(missing or {})            # {"2026Q1:np": ngày đầu tiên thấy nguồn trả trống}
    info = {"new_quarters": [], "revised": [], "dated_from_source": [], "missing": missing}
    for rec in sorted(fresh, key=lambda r: (r["y"], r["q"])):
        key = (rec["y"], rec["q"])
        prev = latest.get(key)
        # Nguồn trả vốn góp 0/thiếu cho quý đã có số → là lỗi nguồn, giữ số cũ (không tạo phiên bản "sửa đổi" làm mất P/E, P/B)
        if prev is not None and prev.get("cap") and not rec.get("cap"):
            rec = {**rec, "cap": prev["cap"]}
        # Nguồn trả trống chỉ tiêu mà quý này đã có: giữ số cũ (lỗi nhất thời); trống đủ MISSING_CONFIRM_DAYS ngày → nhận là đã xoá
        if prev is not None:
            for f in FIN_FIELDS:
                mk = f"{key[0]}Q{key[1]}:{f}"
                if f != "cap" and rec.get(f) is None and prev.get(f) is not None:
                    since = missing.setdefault(mk, today)
                    if today < add_days(since, MISSING_CONFIRM_DAYS):
                        rec = {**rec, f: prev[f]}
                        continue
                missing.pop(mk, None)
        # Vốn góp từng bị lưu 0 (ngân hàng: bsa175 = 0) rồi nay đọc được → bù vào mọi phiên bản cũ của quý, không tính là BCTC sửa đổi
        if prev is not None and not prev.get("cap") and rec.get("cap"):
            for r in out:
                if (r["y"], r["q"]) == key and not r.get("cap"):
                    r["cap"] = rec["cap"]
        # Bù pbt / npt còn thiếu (chưa trích xuất ở bản cũ) vào các phiên bản cũ của quý, không tính là BCTC sửa đổi
        if prev is not None:
            for _bf in ("pbt", "npt"):
                if prev.get(_bf) is None and rec.get(_bf) is not None:
                    for r in out:
                        if (r["y"], r["q"]) == key and r.get(_bf) is None:
                            r[_bf] = rec[_bf]
        if prev is not None and _vals(prev) == _vals(rec):
            continue
        end = quarter_end(*key)
        if prev is None and pubs.get(key):
            seen, src = _cap_pub(key, pubs[key])
        elif bootstrap:
            seen, src = min(add_days(end, bootstrap_lag), today), "estimated"
        else:
            seen, src = today, "observed"
        row = {"y": rec["y"], "q": rec["q"], "end": end, "seen": seen, "src": src,
               **{f: rec.get(f) for f in FIN_FIELDS}}
        out.append(row)
        latest[key] = row
        (info["revised"] if prev is not None else info["new_quarters"]).append(f"Q{key[1]}/{key[0]}")
    # Nâng cấp ngày của lần công bố đầu đã lưu bằng ước lượng / ngày bot thấy → ngày công bố thật của nguồn (giới hạn ở hạn quý)
    for key, pub in pubs.items():
        vers = sorted((r for r in out if (r["y"], r["q"]) == key), key=lambda r: r["seen"])
        if not pub or not vers or vers[0]["src"] in ("manual", "source"):
            continue
        capped, src = _cap_pub(key, pub)
        first = vers[0]
        if first["src"] == "estimated" and capped == first["seen"]:
            continue
        if first["src"] == "observed" and capped >= first["seen"]:
            continue                                   # ngày bot thấy đã sớm hơn/bằng ngày nguồn → giữ
        first["seen"], first["src"] = capped, src
        for r in vers[1:]:
            r["seen"] = max(r["seen"], capped)
        info["dated_from_source"].append(f"Q{key[1]}/{key[0]}")
    # Sửa dữ liệu đã lưu có src = 'source' nhưng muộn hơn hạn quý (Q2 soát xét bán niên / Q4 kiểm toán năm)
    for key in {(r["y"], r["q"]) for r in out}:
        vers = sorted((r for r in out if (r["y"], r["q"]) == key), key=lambda r: r["seen"])
        if not vers or vers[0]["src"] != "source":
            continue
        capped, src = _cap_pub(key, vers[0]["seen"])
        if src == "estimated":
            vers[0]["seen"], vers[0]["src"] = capped, src
    # Ngày công bố nhập tay áp cho LẦN CÔNG BỐ ĐẦU của quý (các bản sửa về sau không được sớm hơn ngày đó)
    for key, ds in overrides.items():
        vers = sorted((r for r in out if (r["y"], r["q"]) == key), key=lambda r: r["seen"])
        if vers:
            vers[0]["seen"], vers[0]["src"] = ds, "manual"
            for r in vers[1:]:
                r["seen"] = max(r["seen"], ds)
    out.sort(key=lambda r: (r["y"], r["q"], r["seen"]))
    return out, info


def deaccumulate(series: dict[tuple, float | None]) -> tuple[dict, str]:
    """Số liệu lưu chuyển tiền tệ của VN thường CỘNG DỒN từ đầu năm (Q2 = 6 tháng...). Nếu nguồn trả dạng đó thì đổi
    về số riêng từng quý. Kết hợp tỷ lệ chuẩn hoá (v_q / v_1 - 1) / (q - 1) cho Q2/Q3/Q4 (≈1 → cộng dồn, ≈0 → riêng quý)
    và kiểm tra tính đơn điệu giữa các quý liền kề để tránh nhận nhầm doanh nghiệp mùa vụ mạnh (chỉ Q4 cao) hoặc
    bỏ sót chuỗi ngắn/lỗ xen kẽ. Trả về (series_riêng_quý, 'ytd' | 'quarter' | 'unknown')."""
    slopes = []
    step_ratios = []
    for y in sorted({yk for yk, _ in series}):
        v1 = series.get((y, 1))
        if v1:
            for q in (2, 3, 4):
                vq = series.get((y, q))
                if vq and (vq > 0) == (v1 > 0):      # khoản chi (âm) vẫn xét được: chỉ cần cùng dấu
                    slopes.append((vq / v1 - 1.0) / (q - 1))
        for q in (2, 3, 4):
            prev_v, cur_v = series.get((y, q - 1)), series.get((y, q))
            if prev_v and cur_v and (cur_v > 0) == (prev_v > 0):
                step_ratios.append(cur_v / prev_v)
    if len(slopes) < 2:
        return series, "unknown"
    slopes.sort()
    med = slopes[len(slopes) // 2]
    if med < 0.5:
        return series, "quarter"
    # Chặn nhầm doanh nghiệp mùa vụ mạnh: với chuỗi lũy kế thực sự, giá trị cùng dấu hiếm khi tụt mạnh giữa các quý liên tiếp.
    if len(step_ratios) >= 2 and sum(1 for r in step_ratios if r < 0.85) > len(step_ratios) / 2:
        return series, "quarter"
    out = {}
    for (y, q), v in series.items():
        if v is None:
            out[(y, q)] = None
        elif q == 1:
            out[(y, q)] = v
        else:
            prev = series.get((y, q - 1))
            out[(y, q)] = None if prev is None else v - prev
    return out, "ytd"


# ───────────────────────── 2c. SỰ KIỆN QUYỀN TỪ NGUỒN (Vietcap IQ `v1/events`) ─────────────────────────
_STAGE_RE = re.compile(r"-\s*(Đợt\s+\d+|Cả năm|Tạm ứng(?:\s+đợt\s+\d+)?)\s+(\d{4})\b", re.IGNORECASE)
_FREE_RE = re.compile(r"cổ tức bằng cổ phiếu|cổ phiếu thưởng|thưởng|chia tách|tách cổ phiếu|stock dividend|bonus|split", re.IGNORECASE)
_PAID_RE = re.compile(r"quyền mua|riêng lẻ|esop|người lao động|chào bán|rights|private|chuyển đổi|trái phiếu", re.IGNORECASE)


def _iso(v) -> str | None:
    return v[:10] if isinstance(v, str) and len(v) >= 10 and v[4] == "-" else None


def _flt(v):
    try:
        x = None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None
    return x if x is None or math.isfinite(x) else None


def parse_event(item: dict) -> dict | None:
    """1 phần tử của `GET iq.vietcap.com.vn/api/iq-insight-service/v1/events` (eventCode DIV | ISS) → bản ghi gọn lưu trong file mã:
      {id, tk, c: 'DIV'|'ISS', t: tiêu đề, ex: ngày GDKHQ, rec: ngày chốt, pay: ngày thanh toán, pub: ngày công bố,
       vps: cổ tức tiền (đồng/cp, chỉ DIV), r: số cp MỚI trên 1 cp cũ (chỉ ISS; DIV là tỷ lệ trên mệnh giá, không lưu)}
    Loại khác (ĐHCĐ, niêm yết...) hoặc thiếu id/mã → None."""
    if not isinstance(item, dict):
        return None
    code = str(item.get("eventCode") or "").upper()
    tk = str(item.get("ticker") or "").strip().upper()
    eid = item.get("id")
    if code not in ("DIV", "ISS") or not tk or not eid:
        return None
    return {"id": str(eid), "tk": tk, "c": code, "t": str(item.get("eventTitleVi") or ""),
            "ex": _iso(item.get("exrightDate")), "rec": _iso(item.get("recordDate")), "pay": _iso(item.get("payoutDate")),
            "pub": _iso(item.get("publicDate")),
            "vps": _flt(item.get("valuePerShare")) if code == "DIV" else None,
            "r": _flt(item.get("exerciseRatio")) if code == "ISS" else None}


MEETING_CODES = ("AGME", "EGME")        # ĐHCĐ thường niên / bất thường


def parse_meeting(item: dict) -> dict | None:
    """1 sự kiện ĐHCĐ của `v1/events` → {id, tk, c, t, ex: ngày GDKHQ, rec: ngày chốt, meet: ngày họp (issueDate), pub}.
    Lưu ở khoá `mt` của file mã, tách khỏi `ev` để không lẫn vào tính cổ tức / số cổ phiếu."""
    if not isinstance(item, dict):
        return None
    code = str(item.get("eventCode") or "").upper()
    tk = str(item.get("ticker") or "").strip().upper()
    eid = item.get("id")
    if code not in MEETING_CODES or not tk or not eid:
        return None
    return {"id": str(eid), "tk": tk, "c": code, "t": str(item.get("eventTitleVi") or ""),
            "ex": _iso(item.get("exrightDate")), "rec": _iso(item.get("recordDate")),
            "meet": _iso(item.get("issueDate")), "pub": _iso(item.get("publicDate"))}


def merge_events(old: list[dict] | None, fresh: list[dict]) -> tuple[list[dict], dict]:
    """Nối sự kiện mới lấy được vào danh sách đã lưu, khoá theo `id` của nguồn (nguồn dời ngày thì cùng id, bản mới ghi đè).
    Không xoá sự kiện nào nằm ngoài cửa sổ vừa tải — lịch sử luôn được giữ."""
    by_id = {e["id"]: e for e in (old or [])}
    info = {"added": 0, "changed": 0}
    for e in fresh:
        prev = by_id.get(e["id"])
        if prev is None:
            info["added"] += 1
        elif {k: v for k, v in prev.items() if k not in DUP_KEYS} != e:
            info["changed"] += 1
        by_id[e["id"]] = e
    out = sorted(by_id.values(), key=lambda e: (e.get("ex") or e.get("pub") or "", e["id"]))
    return mark_superseded(out), info


# Nguồn hay giữ cả bản KẾ HOẠCH (chưa có ngày GDKHQ) sau khi đã có bản điều chỉnh / bản chính thức của cùng đợt phát hành.
SUPERSEDE_DAYS = 365                                                       # bản mới phải công bố trong vòng này
SUPERSEDE_TOL = {"free": 0.25, "esop": 0.20, "rights": 0.01, "private": 0.01}  # lệch tỷ lệ tối đa so với bản mới


DUP_KEYS = ("dup_of", "dup_by", "dup_why", "dup_src")


def _issue_kind(title: str) -> str | None:
    t = (title or "").lower()
    if re.search(r"esop|cbcnv|người lao động", t):
        return "esop"
    if "quyền mua" in t:
        return "rights"
    if "riêng lẻ" in t:
        return "private"
    return "free" if is_free_issue(t) else None


def mark_superseded(events: list[dict]) -> list[dict]:
    """Gắn `dup_of` = id bản thay thế cho dòng ISS CHƯA có ngày GDKHQ khi có bản cùng loại công bố SAU nó (≤ SUPERSEDE_DAYS),
    tỷ lệ lệch ≤ SUPERSEDE_TOL (cổ tức bằng cổ phiếu và cổ phiếu thưởng tính cùng loại). Dòng đã có ngày GDKHQ không bao giờ bị bỏ.
    Mỗi bản mới chỉ thay được một bản cũ. Không xoá dữ liệu; tính lại từ đầu mỗi lần chạy."""
    out = [{k: v for k, v in e.items() if k not in DUP_KEYS} for e in events]
    day = lambda s: datetime.strptime(s, "%Y-%m-%d")
    used = set()
    for old in sorted(out, key=lambda e: e.get("pub") or "", reverse=True):
        kind, r = _issue_kind(old.get("t")), old.get("r") or 0
        if old.get("c") != "ISS" or old.get("ex") or not old.get("pub") or r <= 0 or not kind:
            continue
        cands = [n for n in out
                 if n is not old and n.get("c") == "ISS" and n["id"] not in used and not n.get("dup_of")
                 and (n.get("r") or 0) > 0 and n.get("tk") == old.get("tk") and _issue_kind(n.get("t")) == kind and n.get("pub")
                 and 0 < (day(n["pub"]) - day(old["pub"])).days <= SUPERSEDE_DAYS
                 and abs(r / n["r"] - 1) <= SUPERSEDE_TOL[kind] + 1e-9]
        if cands:
            new = min(cands, key=lambda n: (abs(r / n["r"] - 1), n["pub"]))
            old["dup_of"] = new["id"]
            used.add(new["id"])
    return out


def is_free_issue(title: str) -> bool:
    """ISS là phát hành MIỄN PHÍ cho cổ đông hiện hữu (cổ tức bằng cổ phiếu, cổ phiếu thưởng, chia tách) → giá thô tụt và số cp tăng
    đúng ngày GDKHQ. Quyền mua, chào bán riêng lẻ, ESOP... thì số cp chỉ tăng khi cổ đông nộp tiền/phát hành xong → KHÔNG tính ở đây."""
    return bool(_FREE_RE.search(title or "")) and not _PAID_RE.search(title or "")


def dividend_label(title: str) -> str:
    m = _STAGE_RE.search(title or "")
    return f"{m.group(1).strip()} {m.group(2)}" if m else "Cổ tức tiền"


def _ex_index(dates: list[str], ex: str) -> int | None:
    """Chỉ số phiên giao dịch đầu tiên ≥ ngày GDKHQ; None nếu chưa tới (sự kiện tương lai) hoặc thiếu giá quanh ngày đó."""
    i = bisect_left(dates, ex)
    if i >= len(dates) or (datetime.strptime(dates[i], "%Y-%m-%d") - datetime.strptime(ex, "%Y-%m-%d")).days > EV_MAX_GAP_DAYS:
        return None
    return i


def free_issue_candidates(px: dict, events: list[dict]) -> list[dict]:
    """Các đợt phát hành miễn phí có ngày GDKHQ trong dữ liệu giá, dạng giống detect_adjustments: [{i, d, rho = 1/(1+r)}].
    Một đợt chia cổ phiếu có thể bị nguồn ghi 2 lần (cùng ngày, cùng tỷ lệ) → gộp."""
    dates = px.get("d") or []
    out, seen = [], set()
    for e in events or []:
        if e.get("c") != "ISS" or not e.get("ex") or not (e.get("r") or 0) > 0 or not is_free_issue(e.get("t")):
            continue
        key = (e["ex"], round(e["r"], 6))
        i = _ex_index(dates, e["ex"])
        if key in seen or i is None:
            continue
        seen.add(key)
        out.append({"i": i, "d": dates[i], "rho": 1 / (1 + e["r"])})
    out.sort(key=lambda c: c["i"])
    return out


# ───────────────────────── 2b. NGÀY KHÔNG HƯỞNG QUYỀN + SỐ CỔ PHIẾU THEO NGÀY ─────────────────────────
def detect_adjustments(px: dict, min_step: float = EX_STEP_MIN) -> list[dict]:
    """Tìm các ngày giao dịch KHÔNG HƯỞNG QUYỀN từ hệ số điều chỉnh k = c/r.

    c (giá điều chỉnh) và r (giá thô) chỉ khác nhau bởi một hệ số k KHÔNG ĐỔI giữa hai ngày không hưởng quyền liên tiếp, và k
    nhảy bậc đúng vào ngày không hưởng quyền. Với ngày i có bước nhảy: ρ = k[i-1] / k[i]
      - cổ tức tiền mặt D:            ρ ≈ 1 − D / giá_đóng_cửa_hôm_trước
      - cổ phiếu thưởng / chia tách:  ρ ≈ 1 / (1 + b)   (tỷ lệ b = số cp mới trên 1 cp cũ)
      - cả hai:                        ρ ≈ (1 − D/P) / (1 + b)
    Trả về [{"i": chỉ số ngày, "d": ngày, "rho": ρ}] theo thứ tự thời gian.
    """
    d, c, r = px.get("d") or [], px.get("c") or [], px.get("r") or []
    out, prev_k = [], None
    for i in range(len(d)):
        if not r[i] or r[i] <= 0 or not c[i] or c[i] <= 0:
            continue
        k = c[i] / r[i]
        if prev_k is not None and abs(prev_k / k - 1) >= min_step:
            out.append({"i": i, "d": d[i], "rho": prev_k / k})
        prev_k = k
    return out


def _cap_by_quarter(fin: list[dict]) -> list[tuple]:
    """[(quý_key, vốn góp)] theo thứ tự thời gian, dùng bản BCTC mới nhất của mỗi quý, chỉ quý có vốn góp > 0."""
    latest: dict[tuple, dict] = {}
    for r in fin:
        key = (r["y"], r["q"])
        if key not in latest or r["seen"] >= latest[key]["seen"]:
            latest[key] = r
    return [(k, latest[k]["cap"]) for k in sorted(latest) if (latest[k].get("cap") or 0) > 0]


def _shares_by_quarter(fin: list[dict], par: int = PAR_VALUE) -> list[tuple]:
    """[(quý_key, số cp)] theo thứ tự thời gian, dùng bản BCTC mới nhất của mỗi quý.
    Ưu tiên trường `sh` (số cp lưu hành thực tế nếu bản ghi có); thiếu thì quy đổi vốn góp / mệnh giá."""
    latest: dict[tuple, dict] = {}
    for r in fin:
        key = (r["y"], r["q"])
        if key not in latest or r["seen"] >= latest[key]["seen"]:
            latest[key] = r
    out = []
    for k in sorted(latest):
        rec = latest[k]
        if (rec.get("sh") or 0) > 0:
            out.append((k, float(rec["sh"])))
        elif (rec.get("cap") or 0) > 0:
            out.append((k, rec["cap"] / par))
    return out


def share_schedule(px: dict, fin: list[dict], par: int = PAR_VALUE, events: list[dict] | None = None) -> list[dict]:
    """Số cổ phiếu lưu hành theo NGÀY, dạng bậc thang: [{"d": từ ngày, "sh": số cp, "ex": đã khớp ngày không hưởng quyền?, ...}].

    Vốn góp (BCTC) / mệnh giá (hoặc trường `sh` nếu có) chỉ biết ở cuối quý, nhưng giá thô tụt ngay ngày không hưởng quyền
    của cổ phiếu thưởng/chia tách (và vốn góp mới thường được ghi nhận sau đó vài tuần). Nếu số cp đổi ≥ SHARE_STEP_MIN
    giữa hai quý a → b (s = sh_b / sh_a), ghép với 1..6 đợt phát hành miễn phí CỦA NGUỒN (free_issue_candidates, Vietcap `v1/events`)
    có ngày GDKHQ trong [cuối_quý_a − EX_LOOKBACK_DAYS, cuối_quý_b] sao cho Π(1 + tỷ lệ) ≈ s (sai ≤ EV_SHARE_TOL, phần lệch là
    ESOP/phát hành lẻ). Số cp nhân đúng tỷ lệ TỪ ngày GDKHQ của từng đợt, rồi chốt về số cp cuối quý b.

    Không có sự kiện nguồn (`events` None/rỗng) hoặc không ghép được → áp số cp mới từ cuối quý b. KHÔNG suy ngày GDKHQ từ giá.
    """
    q_shares = _shares_by_quarter(fin, par)
    if not q_shares:
        return []
    cands = free_issue_candidates(px, events or [])
    first_end = quarter_end(*q_shares[0][0])
    steps = [{"d": first_end, "sh": q_shares[0][1], "ex": False, "s": 1.0, "i": None}]
    used: set[int] = set()

    def add(d: str, sh: float, **kw):
        # Không tự dời ngày sang add_days(..., 1): trùng ngày thì gộp tại chỗ; ngày sớm hơn thì chèn đúng thứ tự.
        if d == steps[-1]["d"]:
            cur = steps[-1]
            cur["sh"] = sh
            cur["ex"] = cur["ex"] or bool(kw.get("ex"))
            if "s" in kw:
                cur["s"] = cur.get("s", 1.0) * kw["s"]
            if kw.get("i") is not None:
                cur["i"] = kw["i"]
            return
        if d < steps[-1]["d"]:
            steps.append({"d": d, "sh": sh, "ex": False, "s": 1.0, "i": None, **kw})
            steps.sort(key=lambda st: st["d"])
            return
        steps.append({"d": d, "sh": sh, "ex": False, "s": 1.0, "i": None, **kw})

    for (ka, sa), (kb, sb) in zip(q_shares, q_shares[1:]):
        if sb == sa:
            continue
        s = sb / sa
        end_b = quarter_end(*kb)
        chosen: list[dict] = []
        if abs(s - 1) >= SHARE_STEP_MIN:
            lo = add_days(quarter_end(*ka), -EX_LOOKBACK_DAYS)
            pool = [e for e in cands if e["i"] not in used and lo <= e["d"] <= end_b and e["d"] > steps[-1]["d"]]
            best_err = EV_SHARE_TOL
            for n in range(1, min(len(pool), 6) + 1):        # ghép 1..6 đợt giữa hai quý (thưởng + cổ tức CP + chia tách...)
                for combo in combinations(pool, n):
                    prod = 1.0
                    for e in combo:
                        prod /= e["rho"]
                    err = abs(prod / s - 1)
                    if err < best_err:
                        best_err, chosen = err, list(combo)
                if chosen:
                    break
        if not chosen:
            add(end_b, sb)
            continue
        for e in chosen:
            used.add(e["i"])
        sh = steps[-1]["sh"]
        for e in sorted(chosen, key=lambda e: e["i"]):
            sh /= e["rho"]
            add(e["d"], sh, ex=True, s=1 / e["rho"], i=e["i"])
        if abs(sb / sh - 1) > 1e-3:                              # chốt về số cp cuối quý (ESOP/phát hành lẻ cùng kỳ)
            add(end_b, sb)
    _apply_pending_free_issues(steps, q_shares, cands, used)
    return steps


def _apply_pending_free_issues(steps: list[dict], caps: list[tuple], cands: list[dict], used: set[int]) -> None:
    """Đợt cổ phiếu thưởng/cổ tức bằng cổ phiếu ĐÃ qua ngày GDKHQ (giá thô đã tụt) nhưng vốn góp trong BCTC mới nhất CHƯA phản ánh
    (cổ phiếu mới chưa phát hành xong / chưa ghi nhận): vẫn nhân số cổ phiếu từ ngày GDKHQ, nếu không vốn hoá = giá đã tụt × số cp cũ
    sẽ thấp hơn thực tế (P/B, P/E lệch). Khi BCTC quý sau có vốn góp mới, vòng ghép ở trên tự nhận đợt này (used) nên không đếm đôi.
    Điều kiện 'chưa phản ánh': GDKHQ sau cuối quý mới nhất, hoặc trong quý đó mà vốn góp quý mới nhất không nhảy ≥ SHARE_STEP_MIN."""
    end_last = quarter_end(*caps[-1][0])
    prev_end = quarter_end(*caps[-2][0]) if len(caps) > 1 else None
    last_stepped = len(caps) > 1 and abs(caps[-1][1] / caps[-2][1] - 1) >= SHARE_STEP_MIN
    pending = [e for e in cands if e["i"] not in used
               and (e["d"] > end_last or (prev_end is not None and not last_stepped and e["d"] > prev_end))]
    for e in sorted(pending, key=lambda e: e["i"]):
        f = 1 / e["rho"]
        prior = [st for st in steps if st["d"] < e["d"]]
        base = (prior[-1] if prior else steps[0])["sh"]
        for st in steps:
            if st["d"] >= e["d"]:
                st["sh"] *= f
        existing = next((st for st in steps if st["d"] == e["d"]), None)
        if existing is not None:
            existing["ex"] = True
            existing["s"] = existing.get("s", 1.0) * f
        else:
            steps.append({"d": e["d"], "sh": base * f, "ex": True, "s": f, "i": e["i"]})
            steps.sort(key=lambda st: st["d"])


def shares_at(steps: list[dict], t: str):
    """Số cổ phiếu có hiệu lực tại ngày t (None nếu t trước quý đầu tiên có vốn góp)."""
    lo, hi = 0, len(steps)
    while lo < hi:                       # bisect_right trên steps[*]["d"]
        mid = (lo + hi) // 2
        if steps[mid]["d"] <= t:
            lo = mid + 1
        else:
            hi = mid
    return steps[lo - 1]["sh"] if lo else None


# ───────────────────────── 3. ĐỊNH GIÁ THEO NGÀY ─────────────────────────
def _round(x, n=2):
    return None if x is None else round(x, n)


def compute_valuation(px: dict, fin: list[dict], par: int = PAR_VALUE, events: list[dict] | None = None) -> dict:
    """Tính 6 chuỗi định giá cho từng ngày trong px.d.

    Tại ngày t:
      - Mỗi quý lấy phiên bản mới nhất có seen ≤ t (số liệu đã công bố ở thời điểm đó).
      - Quý mới nhất đã công bố = L. TTM = tổng 4 quý liên tiếp kết thúc ở L (thiếu 1 quý → None).
      - Bảng cân đối (VCSH, CĐKKS, nợ vay, tiền) lấy ở L.
      - Số cổ phiếu = vốn góp / mệnh giá (xem share_schedule): đổi vào đúng NGÀY GIAO DỊCH KHÔNG HƯỞNG QUYỀN của cổ phiếu
        thưởng/chia tách THEO LỊCH SỰ KIỆN CỦA NGUỒN — để vốn hoá = giá thô × số cp không bị lệch giữa ngày đó và
        cuối quý; thay đổi nhỏ không điều chỉnh giá (ESOP, phát hành lẻ) hoặc không có sự kiện nguồn: áp từ cuối quý ghi nhận.
      - Tỷ suất cổ tức (dy) chỉ tính từ lịch cổ tức của nguồn; chưa có lịch (`events` None) → null, không suy từ BCTC.
      - Vốn hoá = giá đóng cửa THÔ × số cổ phiếu.
    Giá trị âm (lỗ, VCSH âm, EBITDA âm...) được GIỮ NGUYÊN; chỉ để None khi mẫu số = 0 hoặc thiếu dữ liệu.
    """
    n = len(px["d"])
    val = {k: [None] * n for k in VAL_KEYS}
    if not n or not fin:
        return val

    by_q: dict[tuple, list[dict]] = {}
    for r in fin:
        by_q.setdefault((r["y"], r["q"]), []).append(r)
    for v in by_q.values():
        v.sort(key=lambda r: r["seen"])
    qkeys = sorted(by_q)
    qidx = lambda y, q: y * 4 + q - 1

    def version_at(key, t):
        ver = None
        for r in by_q[key]:
            if r["seen"] <= t:
                ver = r
            else:
                break
        return ver

    change_dates = sorted({r["seen"] for r in fin if r.get("seen")})
    cache_bucket = -1
    snap = None   # (L, ttm dict, bs record)

    def snapshot(t):
        avail = {}
        for key in qkeys:
            v = version_at(key, t)
            if v is not None:
                avail[key] = v
        if not avail:
            return None
        L = max(avail, key=lambda k: qidx(*k))
        recs = []
        for i in range(4):
            idx = qidx(*L) - i
            key = (idx // 4, idx % 4 + 1)
            recs.append(avail.get(key))
        ttm = {}
        for f in ("np", "rev", "pbt", "int", "da", "div"):
            vals = [r.get(f) if r else None for r in recs]
            ttm[f] = None if any(v is None for v in vals) else sum(vals)
        return L, ttm, avail[L]

    steps = share_schedule(px, fin, par, events=events)
    # Tỷ suất 12 tháng = tổng cổ tức/cp (ĐÃ điều chỉnh theo các đợt chia tách/thưởng cổ phiếu xảy ra trong [ex, t]) ÷ giá thô t
    div_ex = sorted((e["ex"], e["vps"]) for e in (events or []) if e.get("c") == "DIV" and e.get("ex") and (e.get("vps") or 0) > 0) \
        if events is not None else None
    div_keys = [x[0] for x in div_ex or []]
    split_ex = sorted((st["d"], float(st["s"])) for st in steps if st.get("ex") and (st.get("s") or 1.0) != 1.0)
    split_keys = [x[0] for x in split_ex]
    split_cum, sp_acc = [], 1.0
    for _, sf in split_ex:
        sp_acc *= sf
        split_cum.append(sp_acc)

    def _split_cum_at(d: str) -> float:
        j = bisect_right(split_keys, d)
        return split_cum[j - 1] if j else 1.0

    def _split_cum_before(d: str) -> float:
        lo, hi = 0, len(split_keys)
        while lo < hi:
            mid = (lo + hi) // 2
            if split_keys[mid] < d:
                lo = mid + 1
            else:
                hi = mid
        return split_cum[lo - 1] if lo else 1.0

    def dps_12m(t: str) -> float:
        hi = bisect_right(div_keys, t)
        lo = bisect_right(div_keys, add_days(t, -365))
        if hi <= lo:
            return 0.0
        cum_t = _split_cum_at(t)
        total = 0.0
        for idx in range(lo, hi):
            ex_d, vps = div_ex[idx]
            sf = cum_t / _split_cum_before(ex_d)
            total += vps / sf if sf > 0 else vps
        return total

    for i, t in enumerate(px["d"]):
        raw = px["r"][i]
        if not raw or raw <= 0:
            continue
        bucket = bisect_right(change_dates, t)
        if bucket != cache_bucket:
            snap = snapshot(t)
            cache_bucket = bucket
        if snap is None:
            continue
        L, ttm, bs = snap
        sh = shares_at(steps, t)
        if not sh:
            continue
        mcap = raw * sh

        if ttm["np"]:
            val["pe"][i] = _round(mcap / ttm["np"])
        bv = None if bs.get("eq") is None else bs["eq"] - (bs.get("mi") or 0)
        if bv:
            val["pb"][i] = _round(mcap / bv)
        if ttm["rev"]:
            val["ps"][i] = _round(mcap / ttm["rev"])
        if bs.get("debt") is not None and bs.get("cash") is not None:
            ev = mcap + bs["debt"] + (bs.get("mi") or 0) - bs["cash"]
            ebitda = None if ttm["pbt"] is None or ttm["int"] is None or ttm["da"] is None \
                else ttm["pbt"] + ttm["int"] + ttm["da"]
            if ebitda:
                val["eveb"][i] = _round(ev / ebitda)
            if ttm["rev"]:
                val["evs"][i] = _round(ev / ttm["rev"])
        if div_ex is not None:
            val["dy"][i] = _round(dps_12m(t) / raw * 100, 3)
    return val


def dividend_events_from_source(px: dict, events: list[dict]) -> list[dict]:
    """Tỷ suất cổ tức TỪNG LẦN chia, lấy thẳng từ lịch cổ tức của nguồn (Vietcap IQ `v1/events`, eventCode DIV).

    Mỗi sự kiện DIV có ngày GDKHQ (`ex`) và cổ tức tiền mặt trên 1 cổ phiếu (`vps`, đồng):
      d = phiên giao dịch đầu tiên ≥ ngày GDKHQ;  y = vps ÷ giá đóng cửa THÔ của phiên liền trước d × 100
    (= tổng cổ tức ÷ vốn hoá phiên liền trước, vì cùng số cổ phiếu — không cần BCTC hay số cp). Bỏ sự kiện thiếu ngày GDKHQ/cổ tức,
    sự kiện chưa tới ngày (tương lai), và ngày GDKHQ không có giá quanh đó. Không còn ngưỡng 0,1%: mỗi dòng là một đợt chia có thật.
    """
    dates, raw = px.get("d") or [], px.get("r") or []
    out, seen = [], set()
    for e in events or []:
        vps, ex = e.get("vps"), e.get("ex")
        if e.get("c") != "DIV" or not ex or not vps or vps <= 0:
            continue
        i = _ex_index(dates, ex)
        if i is None or i < 1 or not raw[i - 1] or raw[i - 1] <= 0 or (dates[i], vps) in seen:
            continue
        seen.add((dates[i], vps))
        out.append({"d": dates[i], "y": round(vps / raw[i - 1] * 100, 3), "q": dividend_label(e.get("t")), "amt": vps,
                    "rec": e.get("rec"), "pay": e.get("pay")})
    out.sort(key=lambda x: (x["d"], x["amt"]))
    return out


def compute_dividend_events(px: dict, fin: list[dict] | None = None, par: int = PAR_VALUE,
                            events: list[dict] | None = None) -> list[dict]:
    """Tỷ suất cổ tức TỪNG LẦN chia (không cộng dồn 4 quý, khác val['dy']), đặt đúng NGÀY KHÔNG HƯỞNG QUYỀN.

    CHỈ lấy từ lịch cổ tức của nguồn (dividend_events_from_source). Chưa có lịch (`events` None) → danh sách rỗng:
    BCTC chỉ cho biết quý chi trả và giá điều chỉnh chỉ cho biết có bước nhảy, không đủ để biết đợt chia nào → không suy đoán.
    (`fin`, `par` giữ trong chữ ký cho tương thích với nơi gọi cũ.)
    """
    return dividend_events_from_source(px, events) if events is not None else []


def check_events_vs_prices(px: dict, events: list[dict] | None) -> dict:
    """ĐỐI CHIẾU (chỉ để kiểm, không sinh dữ liệu): lịch sự kiện của nguồn ↔ bước nhảy hệ số điều chỉnh c/r của giá VNDirect.

    - no_adjustment: đợt cổ tức tiền / phát hành có ngày GDKHQ trong dữ liệu giá, đủ lớn (≥ CHECK_MIN_STEP) mà giá điều chỉnh KHÔNG nhảy
      quanh ngày đó (± CHECK_TOL_SESSIONS phiên) → nghi sự kiện sai/đã huỷ hoặc nguồn giá chưa điều chỉnh.
    - adjustment_no_event: ngày giá điều chỉnh nhảy bậc mà nguồn không có sự kiện nào quanh đó → nghi thiếu sự kiện (lịch bị sót).
    """
    dates, raw = px.get("d") or [], px.get("r") or []
    adjs = detect_adjustments(px)
    ev_idx: list[int] = []
    no_adj: list[str] = []
    checked = 0
    for e in events or []:
        ex = e.get("ex")
        if not ex:
            continue
        i = _ex_index(dates, ex)
        if i is None or i < 1:
            continue
        ev_idx.append(i)
        prev = raw[i - 1] if raw[i - 1] and raw[i - 1] > 0 else None
        if e.get("c") == "DIV":
            step = (e.get("vps") or 0) / prev if prev else 0
        else:
            r = e.get("r") or 0
            step = r / (1 + r)
        if step < CHECK_MIN_STEP:
            continue
        checked += 1
        if not any(abs(a["i"] - i) <= CHECK_TOL_SESSIONS for a in adjs):
            no_adj.append(dates[i])
    adj_no_ev = [a["d"] for a in adjs if not any(abs(a["i"] - i) <= CHECK_TOL_SESSIONS for i in ev_idx)]
    return {"checked": checked, "no_adjustment": sorted(set(no_adj)), "adjustment_no_event": adj_no_ev}


# ───────────────────────── 4. TÌM CHỈ TIÊU THEO TÊN (dùng ở fetch_stocks.py) ─────────────────────────
def pick_fields(metrics: list[dict], pattern: str, exclude: str | None = None, section_name: str = "") -> list[str]:
    """Trả về danh sách mã chỉ tiêu (field) có titleVi khớp regex. Nếu một dòng là con của dòng khác cũng khớp thì chỉ giữ
    dòng cha, tránh cộng trùng."""
    rx = re.compile(pattern, re.I)
    ex = re.compile(exclude, re.I) if exclude else None
    cand = []
    for m in metrics or []:
        t = str(m.get("titleVi") or "")
        if m.get("field") and rx.search(t) and not (ex and ex.search(t)):
            cand.append(m)
    names = {str(m["field"]).lower() for m in cand}
    return [str(m["field"]) for m in cand if str(m.get("parent") or "").lower() not in names]
