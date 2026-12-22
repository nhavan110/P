"""Kiểm thử offline fetch_company_financials.main():  python market/test_company_financials.py  (không gọi mạng / Google).

Kiểm: (1) lần đầu ghi đủ mã; (2) số liệu không đổi -> KHÔNG ghi lại file; (3) 1 mã lỗi tạm thời -> giữ bản cũ của mã đó,
các mã khác vẫn cập nhật; (4) mọi mã lỗi hoặc folder trống -> giữ nguyên file cũ; (5) mã bị xoá khỏi Drive (liệt kê thành công) -> được bỏ."""
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "portfolio"))


def _stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


try:                                    # có thư viện Google thật thì dùng, không thì thay bằng stub rỗng (test không cần mạng)
    import googleapiclient.http  # noqa: F401
    import google.oauth2.service_account  # noqa: F401
except ImportError:
    class _HttpError(Exception):
        pass
    _stub("google"); _stub("google.oauth2")
    _stub("google.oauth2.service_account", Credentials=type("Credentials", (), {"from_service_account_info": staticmethod(lambda *a, **k: object())}))
    _stub("googleapiclient"); _stub("googleapiclient.discovery", build=lambda *a, **k: object())
    _stub("googleapiclient.errors", HttpError=_HttpError)
    _stub("googleapiclient.http", MediaIoBaseDownload=object, MediaFileUpload=object)

import fetch_company_financials as fc

tmp = Path(tempfile.mkdtemp())
fc.OUTPUT_PATH = tmp / "companies.json"
os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"] = json.dumps({"client_email": "x@y", "private_key": "k", "token_uri": "u"})
os.environ["GOOGLE_DRIVE_COMPANIES_FOLDER_ID"] = "root"
fc.build = lambda *a, **k: object()
fc.service_account = types.SimpleNamespace(Credentials=types.SimpleNamespace(from_service_account_info=lambda *a, **k: object()))

state = {"tickers": ["AAA", "BBB", "CCC"], "version": 1, "fail": set()}


def fake_list(drive, folder_id):
    if folder_id == "root":
        return [{"id": f"f_{t}", "name": t, "mimeType": fc.FOLDER_MIME} for t in state["tickers"]]
    t = folder_id[2:]
    if t in state["fail"]:
        raise RuntimeError("Drive 503")
    return [{"id": f"x_{t}", "name": f"{t}.xlsx", "mimeType": fc.XLSX_MIME}]


fc.list_children = fake_list
fc.download_xlsx_bytes = lambda drive, meta: meta["id"].encode()
fc.read_workbook_sheets = lambda b, label="": [{"name": "balance_sheet", "rows": [[label, state["version"] if label == "AAA" else 1]]}]


def run():
    fc.main()
    return json.loads(fc.OUTPUT_PATH.read_text(encoding="utf-8"))


def raw():
    return fc.OUTPUT_PATH.read_bytes()


try:
    d = run()                                                   # 1. lần đầu
    assert set(d["companies"]) == {"AAA", "BBB", "CCC"}
    first = raw()

    run()                                                       # 2. không đổi -> không ghi lại (generated_at giữ nguyên)
    assert raw() == first

    state["version"] = 2; state["fail"] = {"BBB"}               # 3. AAA có số mới, BBB lỗi tạm thời
    d = run()
    assert d["companies"]["AAA"]["sheets"][0]["rows"] == [["AAA", 2]]
    assert set(d["companies"]) == {"AAA", "BBB", "CCC"} and d["companies"]["BBB"]["sheets"][0]["rows"] == [["BBB", 1]]
    before = raw()

    state["fail"] = {"AAA", "BBB", "CCC"}                       # 4a. mọi mã lỗi -> giữ nguyên file
    run()
    assert raw() == before
    state["fail"] = set(); state["tickers"] = []                # 4b. folder trống -> giữ nguyên file
    run()
    assert raw() == before

    state["tickers"] = ["AAA", "CCC"]                           # 5. BBB bị xoá khỏi Drive (liệt kê OK) -> bỏ khỏi file
    d = run()
    assert set(d["companies"]) == {"AAA", "CCC"}
    print("ALL COMPANY FINANCIALS TESTS PASSED")
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
