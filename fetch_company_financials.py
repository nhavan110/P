"""
Quét folder Google Drive "đc/" theo cấu trúc:

    đc/
      TCB/TCB.xlsx
      HPG/HPG.xlsx
      FPT/FPT.xlsx
      ...

Mỗi subfolder = 1 mã doanh nghiệp, chứa 1 file .xlsx với nhiều sheet
(balance_sheet, income_statement, cash_flow, chi_so_tai_chinh, ...).

Script tải từng file, đọc toàn bộ sheet bằng openpyxl (giá trị đã tính, không
công thức), rồi ghi ra data/companies.json để trang web (tab "Phân tích doanh
nghiệp") đọc tĩnh — không gọi Google Drive API trực tiếp từ trình duyệt.

Lưu ý về công thức: file .xlsx tạo bằng code (openpyxl, pandas...) có ô công thức
nhưng KHÔNG lưu sẵn giá trị tính được. Excel tự tính lại khi mở nên người dùng vẫn
thấy số, còn openpyxl (data_only=True) chỉ đọc giá trị lưu sẵn -> ra None/trống.
Vì vậy nếu phát hiện ô công thức chưa có giá trị, script nhờ LibreOffice (nếu có
cài, lệnh `soffice`) tính lại một bản sao rồi lấy giá trị bù vào các ô còn trống.

Biến môi trường cần có:
  GOOGLE_SERVICE_ACCOUNT_JSON        (dùng chung với upload_to_drive.py)
  GOOGLE_DRIVE_COMPANIES_FOLDER_ID   ID của folder "đc/" (share quyền Viewer
                                      trở lên cho email service account)

Nếu thiếu GOOGLE_DRIVE_COMPANIES_FOLDER_ID, script sẽ bỏ qua (không lỗi) để
không chặn phần cập nhật portfolio chính khi tính năng này chưa được cấu hình.
"""

import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, date
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from upload_to_drive import load_credentials_info  # tái dùng hàm parse secret

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
OUTPUT_PATH = Path(__file__).resolve().parent / "data" / "companies.json"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
GSHEET_MIME = "application/vnd.google-apps.spreadsheet"
FOLDER_MIME = "application/vnd.google-apps.folder"


def list_children(drive, folder_id):
    """Liệt kê toàn bộ file/folder con trực tiếp của folder_id (có phân trang)."""
    items = []
    page_token = None
    while True:
        resp = drive.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            spaces="drive",
            fields="nextPageToken, files(id, name, mimeType)",
            pageSize=100,
            pageToken=page_token,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        items.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return items


def download_xlsx_bytes(drive, file_meta):
    """Tải nội dung file xlsx (hoặc export nếu là Google Sheets) về bytes."""
    file_id = file_meta["id"]
    if file_meta["mimeType"] == GSHEET_MIME:
        request = drive.files().export_media(fileId=file_id, mimeType=XLSX_MIME)
    else:
        request = drive.files().get_media(fileId=file_id, supportsAllDrives=True)

    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    buf.seek(0)
    return buf.read()


def cell_to_json(value):
    """Chuẩn hoá giá trị cell về kiểu JSON-serializable, giữ nguyên number/text."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def fill_merged_cells(ws, rows):
    """Điền giá trị ô gốc của các vùng merge vào toàn bộ vùng trong `rows`, để không
    bị mất dữ liệu khi đọc theo hàng/cột. (Ghi vào danh sách `rows`, KHÔNG ghi vào ô
    của worksheet vì MergedCell.value của openpyxl là chỉ-đọc.)"""
    for merged_range in list(ws.merged_cells.ranges):
        min_row, min_col = merged_range.min_row, merged_range.min_col
        max_row, max_col = merged_range.max_row, merged_range.max_col
        top_left = rows[min_row - 1][min_col - 1] if min_row <= len(rows) and min_col <= len(rows[min_row - 1]) else None
        for r in range(min_row, max_row + 1):
            for c in range(min_col, max_col + 1):
                if (r, c) == (min_row, min_col):
                    continue
                if r <= len(rows) and c <= len(rows[r - 1]):
                    rows[r - 1][c - 1] = top_left


def count_uncached_formulas(xlsx_bytes):
    """Đếm ô công thức chưa có giá trị lưu sẵn (đọc data_only ra None)."""
    wb_f = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False, read_only=True)
    wb_v = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True, read_only=True)
    total = 0
    try:
        for ws_f in wb_f.worksheets:
            ws_v = wb_v[ws_f.title]
            for row_f, row_v in zip(ws_f.iter_rows(values_only=False), ws_v.iter_rows(values_only=True)):
                for cf, vv in zip(row_f, row_v):
                    if cf.data_type == "f" and vv is None:
                        total += 1
    finally:
        wb_f.close()
        wb_v.close()
    return total


def recalc_with_libreoffice(xlsx_bytes, timeout=180):
    """Nhờ LibreOffice mở file rồi lưu lại -> các ô công thức có giá trị tính sẵn.
    Trả về bytes xlsx mới, hoặc None nếu không có LibreOffice / chuyển đổi lỗi."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        print("⚠️  Không tìm thấy LibreOffice (soffice) -> không tính lại được công thức.")
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="recalc_") as tmp:
            tmp = Path(tmp)
            (tmp / "in").mkdir()
            (tmp / "out").mkdir()
            src = tmp / "in" / "book.xlsx"
            src.write_bytes(xlsx_bytes)
            env = os.environ.copy()
            env.setdefault("SAL_USE_VCLPLUGIN", "svp")
            subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation={(tmp / 'profile').as_uri()}",
                    "--headless", "--calc",
                    "--convert-to", "xlsx:Calc MS Excel 2007 XML",
                    "--outdir", str(tmp / "out"),
                    str(src),
                ],
                check=True, timeout=timeout, capture_output=True, env=env,
            )
            out = tmp / "out" / "book.xlsx"
            return out.read_bytes() if out.exists() else None
    except Exception as e:  # noqa: BLE001
        print(f"⚠️  LibreOffice tính lại công thức thất bại: {e}")
        return None


def _is_error_value(v):
    return isinstance(v, str) and v.startswith("#") and v.endswith(("!", "?", "A"))


def read_workbook_sheets(xlsx_bytes, label=""):
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True)

    # Công thức chưa có giá trị lưu sẵn -> tính lại bằng LibreOffice rồi bù vào ô trống.
    wb_re = None
    missing = count_uncached_formulas(xlsx_bytes)
    if missing:
        print(f"ℹ️  {label}: {missing} ô công thức chưa có giá trị lưu sẵn -> tính lại bằng LibreOffice")
        recalculated = recalc_with_libreoffice(xlsx_bytes)
        if recalculated:
            wb_re = openpyxl.load_workbook(io.BytesIO(recalculated), data_only=True)

    sheets = []
    for name in wb.sheetnames:
        ws = wb[name]
        if ws.max_row == 1 and ws.max_column == 1 and ws.cell(1, 1).value is None:
            continue  # bỏ qua sheet trống

        if wb_re is not None and name in wb_re.sheetnames:
            ws_re = wb_re[name]
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c, MergedCell) or c.value is not None:
                        continue  # giữ nguyên giá trị đã có sẵn trong file
                    v = ws_re[c.coordinate].value
                    if v is not None and not _is_error_value(v):
                        c.value = v

        rows = [
            [cell_to_json(v) for v in row]
            for row in ws.iter_rows(values_only=True)
        ]
        fill_merged_cells(ws, rows)
        # bỏ các hàng hoàn toàn trống ở cuối
        while rows and all(v is None for v in rows[-1]):
            rows.pop()
        sheets.append({"name": name, "rows": rows})
    return sheets


def main():
    service_account_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    root_folder_id = os.environ.get("GOOGLE_DRIVE_COMPANIES_FOLDER_ID")

    if not root_folder_id:
        print(
            "ℹ️  Chưa cấu hình GOOGLE_DRIVE_COMPANIES_FOLDER_ID — bỏ qua bước "
            "cập nhật data/companies.json (tab Phân tích doanh nghiệp)."
        )
        return
    if not service_account_json:
        raise RuntimeError("Missing GOOGLE_SERVICE_ACCOUNT_JSON environment variable")

    credentials_info = load_credentials_info(service_account_json)
    print(f"ℹ️  Đăng nhập bằng service account: {credentials_info.get('client_email')}")

    credentials = service_account.Credentials.from_service_account_info(
        credentials_info,
        scopes=SCOPES,
    )
    drive = build("drive", "v3", credentials=credentials)

    try:
        top_level = list_children(drive, root_folder_id)
    except HttpError as e:
        print(f"❌ Lỗi khi đọc folder 'đc/' (folder_id={root_folder_id}):", file=sys.stderr)
        print(e.error_details if hasattr(e, "error_details") else e, file=sys.stderr)
        print(
            "→ Kiểm tra: (1) GOOGLE_DRIVE_COMPANIES_FOLDER_ID đúng chưa, "
            f"(2) folder đó đã share quyền Viewer cho {credentials_info.get('client_email')} chưa.",
            file=sys.stderr,
        )
        raise

    company_folders = [f for f in top_level if f["mimeType"] == FOLDER_MIME]
    if not company_folders:
        print("⚠️  Không tìm thấy subfolder doanh nghiệp nào trong 'đc/'.")

    companies = {}
    for folder in sorted(company_folders, key=lambda f: f["name"]):
        ticker = folder["name"].strip().upper()
        children = list_children(drive, folder["id"])
        xlsx_files = [
            f for f in children
            if f["mimeType"] in (XLSX_MIME, GSHEET_MIME) or f["name"].lower().endswith(".xlsx")
        ]
        if not xlsx_files:
            print(f"⚠️  {ticker}: không tìm thấy file .xlsx trong folder, bỏ qua.")
            continue

        # Ưu tiên file trùng tên với ticker (vd TCB/TCB.xlsx), nếu không lấy file đầu tiên.
        target = next(
            (f for f in xlsx_files if f["name"].lower() == f"{ticker.lower()}.xlsx"),
            xlsx_files[0],
        )

        try:
            xlsx_bytes = download_xlsx_bytes(drive, target)
            sheets = read_workbook_sheets(xlsx_bytes, label=ticker)
        except Exception as e:  # noqa: BLE001 - báo lỗi nhưng vẫn xử lý các mã khác
            print(f"❌ {ticker}: lỗi khi tải/đọc file '{target['name']}': {e}", file=sys.stderr)
            continue

        companies[ticker] = {"file_name": target["name"], "sheets": sheets}
        print(f"✅ {ticker}: đọc {len(sheets)} sheet từ '{target['name']}'")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "companies": companies,
    }
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )
    print(f"✅ Đã ghi {OUTPUT_PATH} ({len(companies)} doanh nghiệp)")


if __name__ == "__main__":
    main()
