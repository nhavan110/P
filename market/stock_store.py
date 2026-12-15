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
      "meta": {...}
    }

Nguyên tắc:
- Giá THÔ (r) là bất biến → chỉ nối thêm. Giá điều chỉnh (o/h/l/c) bị nguồn điều chỉnh lại mỗi khi có cổ tức/chia
  tách mới, nên mỗi lần chạy ghi đè phần trùng ngày và nhân hệ số cho phần cũ nằm ngoài cửa sổ nguồn trả về.
- `val` luôn được TÍNH LẠI từ dữ liệu gốc (px + fin), không nối chắp vào chuỗi cũ → sửa công thức là áp dụng cho cả lịch sử.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

REPORT_LAG_DAYS = 45          # chỉ dùng để ƯỚC LƯỢNG ngày công bố cho các quý có sẵn lúc bắt đầu theo dõi
FIN_FIELDS = ("np", "eq", "mi", "cap", "rev", "pbt", "int", "da", "debt", "cash", "div")
VAL_KEYS = ("pe", "pb", "ps", "eveb", "evs", "dy")
PAR_VALUE = 10000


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
    - Ngày chỉ có trong bản cũ và CŨ HƠN cửa sổ mới: nhân o/h/l/c với k = c_mới / c_cũ tại ngày trùng đầu tiên,
      vì hệ số điều chỉnh mang tính nhân → phần lịch sử đã rời khỏi cửa sổ vẫn khớp hệ điều chỉnh mới.
    Trả về (px_mới, info).
    """
    rows = px_to_rows(old)
    new = {r[0]: r[1:] for r in new_rows if r and r[0]}
    info = {"added": 0, "updated": 0, "rescaled": 0, "k": 1.0}
    if not new:
        return old, info

    first_new = min(new)
    overlap = sorted(d for d in new if d in rows)
    k = 1.0
    for d in overlap:
        c_old, c_new = rows[d][3], new[d][3]
        if c_old and c_new and c_old > 0:
            k = c_new / c_old
            break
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


def merge_fin(old: list[dict], fresh: list[dict], today: str, overrides: dict | None = None,
              bootstrap_lag: int = REPORT_LAG_DAYS) -> tuple[list[dict], dict]:
    """Nối số liệu quý mới lấy được (`fresh`) vào các phiên bản đã lưu (`old`).

    - Quý chưa từng có / số liệu khác phiên bản gần nhất → thêm phiên bản mới, seen = hôm nay (src='observed').
    - Lần đầu theo dõi mã (old rỗng): chưa biết ngày công bố thật → ước lượng = cuối quý + bootstrap_lag, nhưng không
      muộn hơn hôm nay (src='estimated'). overrides {(y,q): 'YYYY-MM-DD'} ghi đè ngày công bố lần đầu (src='manual').
    """
    overrides = overrides or {}
    out = [dict(r) for r in old]
    latest: dict[tuple, dict] = {}
    for r in out:
        key = (r["y"], r["q"])
        if key not in latest or r["seen"] >= latest[key]["seen"]:
            latest[key] = r
    bootstrap = not old
    info = {"new_quarters": [], "revised": []}
    for rec in sorted(fresh, key=lambda r: (r["y"], r["q"])):
        key = (rec["y"], rec["q"])
        prev = latest.get(key)
        if prev is not None and _vals(prev) == _vals(rec):
            continue
        end = quarter_end(*key)
        if bootstrap:
            seen, src = min(add_days(end, bootstrap_lag), today), "estimated"
        else:
            seen, src = today, "observed"
        row = {"y": rec["y"], "q": rec["q"], "end": end, "seen": seen, "src": src,
               **{f: rec.get(f) for f in FIN_FIELDS}}
        out.append(row)
        latest[key] = row
        (info["revised"] if prev is not None else info["new_quarters"]).append(f"Q{key[1]}/{key[0]}")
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
    về số riêng từng quý. Nhận diện bằng tỷ lệ Q4/Q1 trung vị: ≈4 → cộng dồn, ≈1 → đã là số riêng quý.
    Trả về (series_riêng_quý, 'ytd' | 'quarter' | 'unknown')."""
    ratios = []
    for (y, q), v in series.items():
        if q == 1 and v:
            q4 = series.get((y, 4))
            if q4 and (q4 > 0) == (v > 0):      # khoản chi (âm) vẫn xét được: chỉ cần cùng dấu
                ratios.append(q4 / v)
    if len(ratios) < 2:
        return series, "unknown"
    ratios.sort()
    med = ratios[len(ratios) // 2]
    if med < 2.2:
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


# ───────────────────────── 3. ĐỊNH GIÁ THEO NGÀY ─────────────────────────
def _round(x, n=2):
    return None if x is None else round(x, n)


def compute_valuation(px: dict, fin: list[dict], par: int = PAR_VALUE) -> dict:
    """Tính 6 chuỗi định giá cho từng ngày trong px.d.

    Tại ngày t:
      - Mỗi quý lấy phiên bản mới nhất có seen ≤ t (số liệu đã công bố ở thời điểm đó).
      - Quý mới nhất đã công bố = L. TTM = tổng 4 quý liên tiếp kết thúc ở L (thiếu 1 quý → None).
      - Bảng cân đối (VCSH, CĐKKS, nợ vay, tiền) lấy ở L.
      - Số cổ phiếu = vốn góp / mệnh giá của quý gần nhất ĐÃ KẾT THÚC (end ≤ t) — để bắt kịp chia tách/cổ phiếu thưởng
        sớm hơn ngày công bố BCTC (số cổ phiếu là thông tin công khai trước đó).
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
    last_ver = {k: by_q[k][-1] for k in qkeys}   # bản mới nhất, chỉ dùng cho số cổ phiếu

    def version_at(key, t):
        ver = None
        for r in by_q[key]:
            if r["seen"] <= t:
                ver = r
            else:
                break
        return ver

    cache_t = None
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

    shares_keys = [k for k in qkeys if (last_ver[k].get("cap") or 0) > 0]

    for i, t in enumerate(px["d"]):
        raw = px["r"][i]
        if not raw or raw <= 0:
            continue
        if t != cache_t:
            snap = snapshot(t)
            cache_t = t
        if snap is None:
            continue
        L, ttm, bs = snap
        sh = None
        for k in reversed(shares_keys):
            if quarter_end(*k) <= t:
                sh = last_ver[k]["cap"] / par
                break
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
        if ttm["div"] is not None:
            val["dy"][i] = _round(abs(ttm["div"]) / mcap * 100, 3)
    return val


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
