from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook


INPUT_FILE = Path("/Users/yangxinran/Desktop/原始记录_20260701-20260712.xlsx")
OUTPUT_FILE = Path("/Users/yangxinran/Documents/hr考勤/原始记录_20260701-20260712_第一部分处理后.xlsx")
REPORT_FILE = Path("/Users/yangxinran/Documents/hr考勤/第一部分处理校验.json")

SOURCE_SHEET = "原始记录"
HEADER_ROW = 3
KEEP_FIELDS = [
    "姓名",
    "考勤日期",
    "打卡时间",
    "打卡结果",
    "打卡地址",
    "打卡备注",
    "异常打卡原因",
]
OUTPUT_FIELDS = KEEP_FIELDS + ["抵迟/未"]


def normalize_invalid_result(value: object) -> str:
    """Normalize punctuation/whitespace only for rule matching."""
    text = "" if value is None else str(value)
    text = text.translate(str.maketrans({"，": ",", "：": ":"}))
    return re.sub(r"[\s,:，：]+", "", text)


def is_target_invalid_result(value: object) -> bool:
    return normalize_invalid_result(value) == "打卡无效此记录已被更新"


def address_contains_joto(value: object) -> bool:
    return "joto" in ("" if value is None else str(value)).casefold()


def locate_headers(ws) -> dict[str, int]:
    headers = {
        ws.cell(HEADER_ROW, column).value: column
        for column in range(1, ws.max_column + 1)
    }
    missing = [field for field in KEEP_FIELDS if field not in headers]
    if missing:
        raise ValueError(f"缺少必需字段: {missing}")
    return headers


def build_before_dataframe() -> pd.DataFrame:
    return pd.read_excel(
        INPUT_FILE,
        sheet_name=SOURCE_SHEET,
        header=HEADER_ROW - 1,
        dtype=str,
        keep_default_na=False,
        engine="openpyxl",
    )


def process_workbook() -> tuple[list[int], list[dict[str, str]]]:
    wb = load_workbook(INPUT_FILE)
    if SOURCE_SHEET not in wb.sheetnames:
        raise ValueError(f"找不到工作表: {SOURCE_SHEET}")

    for sheet_name in list(wb.sheetnames):
        if sheet_name != SOURCE_SHEET:
            del wb[sheet_name]

    ws = wb[SOURCE_SHEET]
    headers = locate_headers(ws)
    result_column = headers["打卡结果"]
    address_column = headers["打卡地址"]

    rows_to_delete: list[int] = []
    deleted_examples: list[dict[str, str]] = []
    for row in range(HEADER_ROW + 1, ws.max_row + 1):
        result = ws.cell(row, result_column).value
        address = ws.cell(row, address_column).value
        if is_target_invalid_result(result) and address_contains_joto(address):
            rows_to_delete.append(row)
            if len(deleted_examples) < 5:
                deleted_examples.append(
                    {
                        field: "" if ws.cell(row, headers[field]).value is None
                        else str(ws.cell(row, headers[field]).value)
                        for field in KEEP_FIELDS
                    }
                )

    for row in reversed(rows_to_delete):
        ws.delete_rows(row, 1)

    # Remove title merges before column deletion because openpyxl does not resize
    # merged ranges automatically when columns are deleted.
    for merged_range in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(merged_range))

    # Delete unwanted columns from right to left to preserve retained values/styles.
    keep_source_columns = {headers[field] for field in KEEP_FIELDS}
    for column in range(ws.max_column, 0, -1):
        if column not in keep_source_columns:
            ws.delete_cols(column, 1)

    ws.cell(HEADER_ROW, ws.max_column + 1, "抵迟/未")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(OUTPUT_FIELDS))
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(OUTPUT_FIELDS))
    wb.save(OUTPUT_FILE)
    return rows_to_delete, deleted_examples


def main() -> None:
    before = build_before_dataframe()
    rows_to_delete, deleted_examples = process_workbook()
    after = pd.read_excel(
        OUTPUT_FILE,
        sheet_name=SOURCE_SHEET,
        header=HEADER_ROW - 1,
        dtype=str,
        keep_default_na=False,
        engine="openpyxl",
    )

    expected_mask = (
        before["打卡结果"].map(is_target_invalid_result)
        & before["打卡地址"].map(address_contains_joto)
    )
    expected_after = before.loc[~expected_mask, KEEP_FIELDS].reset_index(drop=True)
    actual_after = after[KEEP_FIELDS].reset_index(drop=True)

    pd.testing.assert_frame_equal(expected_after, actual_after, check_dtype=False)
    if after.columns.tolist() != OUTPUT_FIELDS:
        raise AssertionError(f"输出字段错误: {after.columns.tolist()}")
    if not after["抵迟/未"].eq("").all():
        raise AssertionError("抵迟/未列存在非空数据")

    report = {
        "input_file": str(INPUT_FILE),
        "output_file": str(OUTPUT_FILE),
        "before_sheets": pd.ExcelFile(INPUT_FILE, engine="openpyxl").sheet_names,
        "after_sheets": pd.ExcelFile(OUTPUT_FILE, engine="openpyxl").sheet_names,
        "before_rows": int(len(before)),
        "after_rows": int(len(after)),
        "deleted_rows": int(len(rows_to_delete)),
        "before_columns": before.columns.tolist(),
        "after_columns": after.columns.tolist(),
        "before_examples": before[KEEP_FIELDS].head(5).to_dict(orient="records"),
        "deleted_examples": deleted_examples,
        "after_examples": after.head(5).to_dict(orient="records"),
        "validation": "passed",
    }
    REPORT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
