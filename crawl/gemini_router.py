"""Shim tương thích ngược — logic cốt lõi đã chuyển sang `shared/gemini_router.py`.

Giữ lại để lệnh `python3 crawl/gemini_router.py merge-driver %O %A %B` trong
`.github/workflows/{market,news,update}.yml` và `import gemini_router` cũ tiếp tục chạy.
Khi được import, tên `gemini_router` trỏ THẲNG tới module `shared.gemini_router` (cùng một object):
đủ mọi symbol cũ, và việc gán/patch `gemini_router.<tên>` vẫn tác động lên code đang chạy.
"""
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared import gemini_router as _impl  # noqa: E402

if __name__ == "__main__":
    sys.exit(_impl.main())
sys.modules[__name__] = _impl
