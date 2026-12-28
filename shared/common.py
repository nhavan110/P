"""Helper dùng chung tối thiểu: múi giờ Việt Nam và đọc/ghi JSON an toàn."""
from __future__ import annotations

import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def read_json(path: str | Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def write_json_atomic(
    path: str | Path,
    obj,
    *,
    indent: int | None = None,
    separators: tuple[str, str] | None = (",", ":"),
) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    kw: dict = {"ensure_ascii": False}
    if indent is not None:
        kw["indent"] = indent
    elif separators is not None:
        kw["separators"] = separators
    tmp.write_text(json.dumps(obj, **kw), encoding="utf-8")
    os.replace(tmp, p)
