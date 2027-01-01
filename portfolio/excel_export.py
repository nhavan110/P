"""Xuất data/MyPortfolio.xlsx (dữ liệu + định dạng openpyxl)."""
import os
from copy import copy
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Border, NamedStyle, PatternFill, Side
from openpyxl.utils import get_column_letter


def header_map(sheet) -> dict:
    return {str(c.value).strip(): c.column for c in sheet[1] if c.value}


def merge_runs(sheet, letter: str, keys: pd.Series, values: dict = None):
    """Gộp ô theo từng CỤM HÀNG LIÊN TIẾP có cùng khóa (không gộp theo giá trị, vì hai nhóm
    cùng giá trị nhưng không liền kề sẽ bị gộp chồng lên các hàng ở giữa và xoá dữ liệu).
    values: {khóa: giá trị} ghi vào ô đầu của cụm (None = giữ nguyên giá trị đã ghi từ DataFrame)."""
    keys = keys.reset_index(drop=True)
    start = 0
    for i in range(1, len(keys) + 1):
        if i == len(keys) or keys.iloc[i] != keys.iloc[start]:
            r1, r2 = start + 2, i + 1
            if r2 > r1:
                sheet.merge_cells(f"{letter}{r1}:{letter}{r2}")
            if values is not None:
                v = values.get(keys.iloc[start])
                sheet[f"{letter}{r1}"] = None if (v is None or pd.isna(v)) else float(v)
            start = i


def apply_style_to_cols(sheet, col_names, style, hm):
    for name in col_names:
        ci = hm.get(name)
        if ci:
            for row in sheet.iter_rows(min_row=2, min_col=ci, max_col=ci):
                for cell in row:
                    cell.style = style


def export_excel(df_pr: pd.DataFrame, stock_codes: list, output_file: Path) -> None:
    """df_pr: bảng đã tính xong (date dạng chuỗi, đã có MonthYear, MR, Year, YR(VNI))."""
    # Thứ tự cột cố định theo yêu cầu — "Sharpe ratio" và "Max drawdown" (dạng công
    # thức Excel) được chèn thêm ở bước 11a ngay sau khi ghi file này, nên ở đây
    # chỉ cần các cột số liệu gốc, không lấy 2 cột Sharpe/MaxDrawdown dạng số
    # (chỉ dùng riêng cho JSON dashboard).
    EXPORT_COLUMNS = [
        "date", *stock_codes, "VNINDEX",
        "E1", "W", "E0", "D", "DR", "DR(VNI)", "CR", "MR", "YR", "YR(VNI)",
    ]
    df_export = df_pr[[c for c in EXPORT_COLUMNS if c in df_pr.columns]].copy()
    # Ghi + định dạng trên file tạm rồi mới thay file thật: lỗi giữa chừng không để lại xlsx hỏng.
    tmp_file = Path(output_file).with_name(Path(output_file).stem + ".tmp.xlsx")
    df_export.to_excel(tmp_file, index=False)


    # ── 11. ĐỊNH DẠNG OPENPYXL ───────────────────────────────────────────────────
    wb = load_workbook(tmp_file)
    ws = wb["Sheet1"]

    hm = header_map(ws)

    _month_key = df_pr["MonthYear"].astype(str)
    _year_key  = df_pr["Year"]
    merge_runs(ws, get_column_letter(hm["MR"]),      _month_key)
    merge_runs(ws, get_column_letter(hm["YR"]),      _year_key)
    merge_runs(ws, get_column_letter(hm["YR(VNI)"]), _year_key)

    yr_vni_idx = hm.get("YR(VNI)")
    if yr_vni_idx:
        # Sharpe & Max drawdown: ghi đúng các số đã tính ở bước 7 (cùng số với dashboard/JSON),
        # thay cho công thức Excel cũ (dùng YR chưa quy năm, gồm cả ngày trống, và lấy dư 1 hàng).
        _by_year = df_pr.groupby("Year")[["Sharpe", "MaxDrawdown"]].first()
        sharpe_letter = get_column_letter(yr_vni_idx + 1)
        dd_letter     = get_column_letter(yr_vni_idx + 2)
        ws[f"{sharpe_letter}1"] = "Sharpe ratio"
        ws[f"{dd_letter}1"]     = "Max drawdown"
        merge_runs(ws, sharpe_letter, _year_key, _by_year["Sharpe"].to_dict())
        merge_runs(ws, dd_letter,     _year_key, _by_year["MaxDrawdown"].to_dict())


    hm = header_map(ws)

    date_style = NamedStyle(name="date_fmt", number_format="DD-MM-YYYY")
    int_acc    = NamedStyle(name="int_acc",  number_format='_(* #,##0_);_(* (#,##0);_(* "-"_);_(@_)')
    pct_style  = NamedStyle(name="pct_2",    number_format="0.00%")

    date_col = hm.get("date")
    if date_col:
        for row in ws.iter_rows(min_row=2, min_col=date_col, max_col=date_col):
            for cell in row:
                cell.style = date_style

    apply_style_to_cols(ws, [*stock_codes, "VNINDEX", "E1", "W", "E0", "D"], int_acc, hm)
    apply_style_to_cols(ws, ["DR", "DR(VNI)", "CR", "MR", "YR", "YR(VNI)", "Max drawdown"], pct_style, hm)

    sharpe_ci = hm.get("Sharpe ratio") or (yr_vni_idx + 1 if yr_vni_idx else None)
    if sharpe_ci:
        for row in ws.iter_rows(min_row=1, min_col=sharpe_ci, max_col=sharpe_ci):
            for cell in row:
                cell.number_format = "0.00"

    thin = Border(left=Side(style="thin"), right=Side(style="thin"),
                  top=Side(style="thin"),  bottom=Side(style="thin"))
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=1, max_col=ws.max_column):
        for cell in row:
            if cell.value is not None:
                cell.border = thin

    COLOR_MAP = {
        "date": "C0FFC0",
        **{c: ("C0FFC0" if i % 2 == 0 else "CCFFFF") for i, c in enumerate(stock_codes)},
        "VNINDEX": "FFA500",
        "E1": "4F81BD", "W": "4F81BD", "E0": "4F81BD", "D": "4F81BD",
        "DR": "8E7CC3", "DR(VNI)": "8E7CC3", "CR": "8E7CC3", "MR": "8E7CC3",
        "YR": "8E7CC3", "YR(VNI)": "8E7CC3", "Sharpe ratio": "8E7CC3", "Max drawdown": "8E7CC3",
    }

    hm = header_map(ws)
    for col_name, hex_color in COLOR_MAP.items():
        ci = hm.get(col_name)
        if ci:
            fill = PatternFill(start_color=hex_color, end_color=hex_color, fill_type="solid")
            for row in ws.iter_rows(min_row=1, min_col=ci, max_col=ci):
                for cell in row:
                    cell.fill = fill

    src = ws["A1"]
    for col in range(2, ws.max_column + 1):
        tgt = ws.cell(row=1, column=col)
        tgt.font      = copy(src.font)
        tgt.alignment = copy(src.alignment)

    COLUMN_WIDTHS = {
        "date": 10.6,
        **{c: 8.6 for c in stock_codes},
        "VNINDEX": 8.8, "E1": 11.0, "W": 11.0, "E0": 11.0, "D": 11.0,
        "DR": 8.1, "DR(VNI)": 8.1, "CR": 8.1, "MR": 8.1,
        "YR": 8.1, "YR(VNI)": 8.1, "Sharpe ratio": 11.2, "Max drawdown": 14.2,
    }
    hm = header_map(ws)
    for name, width in COLUMN_WIDTHS.items():
        ci = hm.get(name)
        if ci:
            ws.column_dimensions[get_column_letter(ci)].width = width

    wb.save(tmp_file)
    os.replace(tmp_file, output_file)
    print(f"✅ Đã lưu: {output_file}")
