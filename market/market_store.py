"""Lõi NỐI dữ liệu cho tab Thị trường → Vĩ mô & hàng hoá / Thành phần chỉ số. Không gọi mạng (kiểm thử offline được).

Nguyên tắc giống data/stocks/: dữ liệu cũ KHÔNG bị ghi đè cả file; mỗi lần chạy chỉ nối thêm điểm mới.
- FRED: chỉ tải lại "cửa sổ gần đây" (FRED_LOOKBACK_DAYS ngày tính từ điểm cuối đã lưu) để bắt số liệu mới + số liệu bị nguồn
  hiệu chỉnh; mọi điểm cũ hơn cửa sổ giữ nguyên. Điểm trong cửa sổ lấy theo bản MỚI (GDP, việc làm... hay bị sửa).
- Rổ chỉ số (SSI): baskets.json vẫn là ảnh chụp mới nhất (web đọc file này); lịch sử nối vào baskets_history.json,
  mỗi phiên giao dịch 1 dòng (ngày không có phiên mới thì không thêm).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

FRED_START = "2010-01-01"
FRED_LOOKBACK_DAYS = 730


def _add_days(ds: str, n: int) -> str:
    return (datetime.strptime(ds, "%Y-%m-%d").date() + timedelta(days=n)).isoformat()


# ───────────────────────── FRED ─────────────────────────
def fred_window_start(old_points: list | None, lookback: int = FRED_LOOKBACK_DAYS, full: bool = False) -> str:
    """Ngày bắt đầu tải. Chưa có dữ liệu cũ (hoặc ép tải đủ) → FRED_START; ngược lại lùi `lookback` ngày từ điểm cuối đã lưu."""
    if full or not old_points:
        return FRED_START
    last = max((p[0] for p in old_points if p and p[0]), default=None)
    if not last:
        return FRED_START
    return max(FRED_START, _add_days(last, -lookback))


def merge_fred_points(old_points: list | None, new_points: list, window_start: str) -> tuple[list, dict]:
    """Nối `new_points` (tải từ window_start trở đi) vào `old_points`.

    - Điểm cũ có ngày < window_start: giữ nguyên.
    - Từ window_start trở đi: thay bằng bản mới (nguồn có thể đã hiệu chỉnh), trừ điểm cũ nằm NGOÀI khoảng ngày
      [đầu, cuối] của bản mới (nguồn trả thiếu đầu/đuôi) → giữ lại.
    - new_points rỗng mà đã có dữ liệu cũ → giữ nguyên cũ (không xoá vì nguồn trả rỗng).
    """
    old_points = [p for p in (old_points or []) if p and p[0]]
    info = {"kept": 0, "added": 0, "revised": 0}
    if not new_points:
        info["kept"] = len(old_points)
        return old_points, info
    kept_map = {p[0]: p[1] for p in old_points if p[0] < window_start}
    old_win = {p[0]: p[1] for p in old_points if p[0] >= window_start}
    new_win = {}
    for p in new_points:
        d, v = p[0], p[1]
        if d < window_start:
            kept_map[d] = v
            continue
        if d not in old_win and d not in new_win:
            info["added"] += 1
        elif d in old_win and old_win[d] != v:
            info["revised"] += 1
        new_win[d] = v
    first_new, last_new = min(p[0] for p in new_points), max(p[0] for p in new_points)
    kept_map.update({d: v for d, v in old_win.items() if d < first_new or d > last_new})
    info["kept"] = len(kept_map)
    merged_map = {**kept_map, **new_win}
    merged = [[d, merged_map[d]] for d in sorted(merged_map)]
    return merged, info


# ───────────────────────── Rổ chỉ số ─────────────────────────
def basket_day_snapshot(baskets: dict) -> dict:
    """baskets = {rổ: [item SSI]} → {"px": {mã: [giá khớp, % thay đổi, KL khớp]}, "members": {rổ: [mã...]}} (mã trùng giữa các rổ chỉ lưu giá 1 lần)."""
    px: dict[str, list] = {}
    members: dict[str, list] = {}
    for name, items in baskets.items():
        syms = []
        for it in items:
            s = it.get("stockSymbol")
            if not s:
                continue
            syms.append(s)
            px.setdefault(s, [it.get("matchedPrice"), it.get("priceChangePercent"), it.get("nmTotalTradedQty")])
        members[name] = sorted(set(syms))
    return {"px": px, "members": members}


FIXED_HOLIDAYS = {"01-01", "04-30", "05-01", "09-02"}   # lễ Âm lịch / nghỉ bù: dựa vào bước bỏ qua khi giá y hệt


def session_date(now: datetime) -> str | None:
    """Ngày PHIÊN mà ảnh chụp SSI lấy lúc `now` (giờ VN) đang phản ánh; None = đang trong phiên (số chưa chốt).
    Trước 08:45, cuối tuần, ngày lễ cố định → phiên liền trước; từ 15:15 ngày giao dịch → hôm nay."""
    def trading(d):
        return d.weekday() < 5 and d.strftime("%m-%d") not in FIXED_HOLIDAYS

    d, hm = now.date(), (now.hour, now.minute)
    if trading(d):
        if hm >= (15, 15):
            return d.isoformat()
        if hm >= (8, 45):
            return None
    d -= timedelta(days=1)
    while not trading(d):
        d -= timedelta(days=1)
    return d.isoformat()


def merge_basket_history(hist: dict | None, today: str, baskets: dict, stale: tuple = ()) -> tuple[dict, str]:
    """Nối ảnh chụp hôm nay vào lịch sử. Trả về (hist_mới, kết quả: 'added' | 'updated' | 'skipped').

    - `today` = ngày phiên (session_date). `stale` = tên rổ tải lỗi: không ghi giá cũ của rổ đó, thành phần giữ như lần trước.
    - Giá giống hệt phiên đã lưu gần nhất (cuối tuần/ngày lễ SSI trả lại số cũ) → bỏ qua, không thêm dòng trùng.
    - Cùng ngày chạy lại → ghi đè dòng của ngày đó.
    - Thành phần rổ chỉ ghi khi KHÁC dòng trước ("members" vắng = giữ nguyên như lần trước), để file nhỏ.
    """
    hist = hist if isinstance(hist, dict) and isinstance(hist.get("days"), dict) else {"days": {}}
    days = hist["days"]
    snap = basket_day_snapshot({k: v for k, v in baskets.items() if k not in stale})
    if not snap["px"]:
        return hist, "skipped"
    prev_dates = sorted(d for d in days if d < today)
    prev = days[prev_dates[-1]] if prev_dates else None
    old_px = (prev or {}).get("px") or {}
    same = all(old_px.get(s) == v for s, v in snap["px"].items()) if stale else old_px == snap["px"]
    if prev is not None and same:
        return hist, "skipped"
    last_members = None
    for d in reversed(prev_dates):
        if "members" in days[d]:
            last_members = days[d]["members"]
            break
    if stale:
        known = days.get(today, {}).get("members") or last_members or {}
        snap["members"].update({k: known[k] for k in stale if k in known})
        snap["members"] = {k: snap["members"][k] for k in baskets if k in snap["members"]}
        snap["px"] = {**days.get(today, {}).get("px", {}), **snap["px"]}   # chạy lại cùng phiên: không mất mã đã ghi
    entry = {"px": snap["px"]}
    if snap["members"] != last_members:
        entry["members"] = snap["members"]
    existed = today in days
    days[today] = entry
    hist["days"] = dict(sorted(days.items()))
    return hist, "updated" if existed else "added"


# ───────────────────────── WiChart (vĩ mô VN, tiền tệ, hàng hoá) ─────────────────────────
VN_UTC_OFFSET_HOURS = 7


def epoch_ms_to_vn_date(ms) -> str | None:
    """epoch mili-giây -> 'YYYY-MM-DD' theo giờ Việt Nam (giống mktEpochToVnDate trong index.html)."""
    try:
        t = datetime.fromtimestamp(float(ms) / 1000.0, tz=timezone.utc) + timedelta(hours=VN_UTC_OFFSET_HOURS)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return t.strftime("%Y-%m-%d")


def wichart_points(raw_series: dict | None) -> list:
    """series[i] của WiChart ({"data": [[epoch_ms, value], ...]}) -> [[ngày VN, giá trị GỐC (chưa nhân scale)], ...].
    Cùng ngày trùng thì lấy điểm sau (khớp cách web đang vẽ); bỏ điểm null."""
    by_date: dict[str, float] = {}
    for pt in (raw_series or {}).get("data") or []:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2 or pt[1] is None:
            continue
        d = epoch_ms_to_vn_date(pt[0])
        if d:
            try:
                v = float(pt[1])
            except (TypeError, ValueError):
                continue
            if math.isfinite(v):
                by_date[d] = v
    return sorted(([d, v] for d, v in by_date.items()), key=lambda p: p[0])


def merge_wichart_points(old_points: list | None, new_points: list) -> tuple[list, dict]:
    """HỢP của cũ và mới theo ngày: điểm có ở cả hai lấy bản MỚI (nguồn sửa số), điểm chỉ có ở bản cũ GIỮ LẠI
    (nguồn cắt bớt lịch sử / đổi cửa sổ thì dữ liệu đã lưu không mất). Nguồn trả rỗng → giữ nguyên cũ."""
    merged = {p[0]: p[1] for p in (old_points or []) if p and p[0]}
    info = {"added": 0, "revised": 0, "kept_only_old": 0}
    new = {p[0]: p[1] for p in new_points or [] if p and p[0]}
    for d, v in new.items():
        if d not in merged:
            info["added"] += 1
        elif merged[d] != v:
            info["revised"] += 1
        merged[d] = v
    info["kept_only_old"] = sum(1 for d in merged if d not in new)
    return sorted(([d, v] for d, v in merged.items()), key=lambda p: p[0]), info
