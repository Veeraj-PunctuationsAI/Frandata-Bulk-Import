"""
Excel → CSV staging for DuckDB imports.

Excel (.xlsx) is converted to a temporary CSV under the import temp folder,
then loaded by DuckDB read_csv. This is an internal staging step only — the
user still uploads Excel; excel_staged.csv is not exposed or stored permanently.

Avoids PyArrow's arrow.dll path (sheet.to_arrow()), which can hard-crash
python.exe on Windows + Python 3.13 (access violation 0xc0000005).

Load order:
  1. openpyxl  — stable for .xlsx / .xlsm (pure Python, no arrow.dll)
"""
from __future__ import annotations

import csv
import io
import structlog

logger = structlog.get_logger(__name__)


def _cell_str(value) -> str:
    if value is None:
        return ""
    return str(value)


def _openpyxl_to_csv(
    file_bytes: bytes,
    csv_path: str,
    sheet_name: str | None,
) -> int:
    import openpyxl

    wb = openpyxl.load_workbook(
        io.BytesIO(file_bytes),
        read_only=True,
        data_only=True,
    )
    try:
        if sheet_name:
            if sheet_name not in wb.sheetnames:
                raise ValueError(
                    f"The expected worksheet '{sheet_name}' was not found in the uploaded file. "
                    "Please verify the sheet name and re-upload."
                )
            ws = wb[sheet_name]
        else:
            ws = wb.active
            if ws is None:
                raise ValueError("The Excel file has no worksheets.")

        row_count = 0
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
            for row in ws.iter_rows(values_only=True):
                str_row = [_cell_str(v) for v in row]
                if row_count == 0 or any(c.strip() for c in str_row):
                    writer.writerow(str_row)
                    row_count += 1

        if row_count == 0:
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(["column_1"])
            row_count = 1

        return row_count
    finally:
        wb.close()


def excel_bytes_to_staging_csv(
    file_bytes: bytes,
    csv_path: str,
    *,
    sheet_name: str | None = None,
    file_ext: str = "xlsx",
) -> str:
    """
    Write Excel content to a UTF-8 CSV file for DuckDB read_csv.
    Always uses openpyxl as it's the only supported engine now.
    """
    rows = _openpyxl_to_csv(file_bytes, csv_path, sheet_name)
    logger.debug(
        "excel_loader.openpyxl_ok",
        sheet=sheet_name,
        staged_rows=rows,
        file_ext=file_ext,
    )
    return "openpyxl"
