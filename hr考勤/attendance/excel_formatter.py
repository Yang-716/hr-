from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet


@dataclass(frozen=True, slots=True)
class ExcelFormatConfig:
    header_row: int = 3
    data_start_row: int = 4
    font_name: str = "微软雅黑"
    font_size: int = 9
    header_fill: str = "F4B183"
    late_fill: str = "FF0000"
    missing_fill: str = "FF0000"
    overtime_fill: str = "00B050"
    leave_fill: str = "F4B183"
    overtime_date_font: str = "FF0000"
    column_widths: dict[str, float] = field(
        default_factory=lambda: {
            "姓名": 14,
            "考勤日期": 18,
            "打卡时间": 20,
            "打卡结果": 18,
            "打卡地址": 34,
            "打卡备注": 36,
            "异常打卡原因": 28,
            "抵迟/未": 12,
        }
    )


REQUIRED_FIELDS = (
    "姓名",
    "考勤日期",
    "打卡时间",
    "打卡结果",
    "打卡地址",
    "打卡备注",
    "异常打卡原因",
    "抵迟/未",
)


def _headers(ws: Worksheet, header_row: int) -> dict[str, int]:
    headers = {
        str(ws.cell(header_row, column).value).strip(): column
        for column in range(1, ws.max_column + 1)
        if ws.cell(header_row, column).value is not None
    }
    missing = [field for field in REQUIRED_FIELDS if field not in headers]
    if missing:
        raise ValueError(f"格式化缺少必需字段: {missing}")
    return headers


def _solid_fill(color: str) -> PatternFill:
    return PatternFill(fill_type="solid", fgColor=color)


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _contiguous_groups(
    ws: Worksheet,
    column: int,
    start_row: int,
    end_row: int,
    *,
    parent_column: int | None = None,
) -> Iterable[tuple[int, int]]:
    group_start = start_row
    for row in range(start_row + 1, end_row + 2):
        at_end = row == end_row + 1
        same_value = not at_end and (
            ws.cell(row, column).value == ws.cell(row - 1, column).value
        )
        same_parent = parent_column is None or (
            not at_end
            and ws.cell(row, parent_column).value
            == ws.cell(row - 1, parent_column).value
        )
        if same_value and same_parent:
            continue
        yield group_start, row - 1
        group_start = row


def merge_employee_and_date_cells(
    ws: Worksheet,
    headers: dict[str, int],
    config: ExcelFormatConfig,
) -> None:
    """Merge only contiguous data rows; dates never merge across employees."""
    employee_column = headers["姓名"]
    date_column = headers["考勤日期"]

    for start, end in _contiguous_groups(
        ws, employee_column, config.data_start_row, ws.max_row
    ):
        if start < end and _text(ws.cell(start, employee_column).value):
            ws.merge_cells(
                start_row=start,
                start_column=employee_column,
                end_row=end,
                end_column=employee_column,
            )

    # Date grouping must be calculated independently from the original row values.
    # Merging the name column first is safe because the parent value is reconstructed
    # from the employee ranges below.
    employee_ranges: list[tuple[int, int]] = []
    for merged in ws.merged_cells.ranges:
        if merged.min_col == employee_column == merged.max_col and merged.min_row >= config.data_start_row:
            employee_ranges.append((merged.min_row, merged.max_row))
    merged_rows = {row for start, end in employee_ranges for row in range(start, end + 1)}
    employee_ranges.extend(
        (row, row)
        for row in range(config.data_start_row, ws.max_row + 1)
        if row not in merged_rows
    )

    for employee_start, employee_end in sorted(employee_ranges):
        for start, end in _contiguous_groups(
            ws, date_column, employee_start, employee_end
        ):
            if start < end and _text(ws.cell(start, date_column).value):
                ws.merge_cells(
                    start_row=start,
                    start_column=date_column,
                    end_row=end,
                    end_column=date_column,
                )


def apply_base_format(
    ws: Worksheet,
    headers: dict[str, int],
    config: ExcelFormatConfig,
) -> None:
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    base_font = Font(name=config.font_name, size=config.font_size)

    for row in ws.iter_rows(
        min_row=config.header_row,
        max_row=ws.max_row,
        min_col=1,
        max_col=ws.max_column,
    ):
        for cell in row:
            if isinstance(cell, MergedCell):
                continue
            cell.font = base_font
            cell.alignment = center

    header_fill = _solid_fill(config.header_fill)
    for cell in ws[config.header_row]:
        if not isinstance(cell, MergedCell):
            cell.fill = header_fill
            cell.font = Font(name=config.font_name, size=config.font_size, bold=True)
            cell.alignment = center

    for field, width in config.column_widths.items():
        column = headers[field]
        ws.column_dimensions[ws.cell(config.header_row, column).column_letter].width = width

    ws.freeze_panes = "B4"


def apply_exception_colors(
    ws: Worksheet,
    headers: dict[str, int],
    config: ExcelFormatConfig,
) -> None:
    time_column = headers["打卡时间"]
    result_column = headers["打卡结果"]
    address_column = headers["打卡地址"]
    remark_column = headers["打卡备注"]
    reason_column = headers["异常打卡原因"]
    date_column = headers["考勤日期"]

    red_late = _solid_fill(config.late_fill)
    red_missing = _solid_fill(config.missing_fill)
    green_overtime = _solid_fill(config.overtime_fill)
    orange_leave = _solid_fill(config.leave_fill)

    for row in range(config.data_start_row, ws.max_row + 1):
        reason = _text(ws.cell(row, reason_column).value)
        values = {
            "time": _text(ws.cell(row, time_column).value),
            "result": _text(ws.cell(row, result_column).value),
            "address": _text(ws.cell(row, address_column).value),
            "remark": _text(ws.cell(row, remark_column).value),
        }

        if "调休" in reason or any(value == "调休" for value in values.values()):
            for column in (
                time_column,
                result_column,
                address_column,
                remark_column,
                reason_column,
            ):
                ws.cell(row, column).fill = orange_leave
            continue

        if "未打卡" in reason or any(value == "未打卡" for value in values.values()):
            for column in (time_column, result_column, address_column, reason_column):
                ws.cell(row, column).fill = red_missing
            continue

        if "加班" in reason:
            ws.cell(row, reason_column).fill = green_overtime
            date_cell = ws.cell(row, date_column)
            date_cell.font = Font(
                name=config.font_name,
                size=config.font_size,
                color=config.overtime_date_font,
            )
            continue

        if "迟到" in reason:
            ws.cell(row, reason_column).fill = red_late


def merge_repeated_exception_reasons(
    ws: Worksheet,
    headers: dict[str, int],
    config: ExcelFormatConfig,
) -> None:
    """Merge repeated overtime/leave reasons inside the same employee/date block."""
    reason_column = headers["异常打卡原因"]
    employee_column = headers["姓名"]
    date_column = headers["考勤日期"]

    def inherited_value(row: int, column: int) -> object:
        value = ws.cell(row, column).value
        if value is not None:
            return value
        for merged in ws.merged_cells.ranges:
            if merged.min_col == column == merged.max_col and merged.min_row <= row <= merged.max_row:
                return ws.cell(merged.min_row, column).value
        return None

    start = config.data_start_row
    while start <= ws.max_row:
        reason = _text(ws.cell(start, reason_column).value)
        if not ("加班" in reason or reason == "调休"):
            start += 1
            continue
        employee = inherited_value(start, employee_column)
        day = inherited_value(start, date_column)
        end = start
        while end + 1 <= ws.max_row:
            next_reason = _text(ws.cell(end + 1, reason_column).value)
            if (
                next_reason != reason
                or inherited_value(end + 1, employee_column) != employee
                or inherited_value(end + 1, date_column) != day
            ):
                break
            end += 1
        if end > start:
            ws.merge_cells(
                start_row=start,
                start_column=reason_column,
                end_row=end,
                end_column=reason_column,
            )
        start = end + 1


def format_attendance_worksheet(
    ws: Worksheet,
    config: ExcelFormatConfig = ExcelFormatConfig(),
) -> None:
    headers = _headers(ws, config.header_row)
    apply_base_format(ws, headers, config)
    apply_exception_colors(ws, headers, config)
    merge_employee_and_date_cells(ws, headers, config)
    merge_repeated_exception_reasons(ws, headers, config)


def format_attendance_workbook(
    input_file: str | Path,
    output_file: str | Path,
    *,
    sheet_name: str = "原始记录",
    config: ExcelFormatConfig = ExcelFormatConfig(),
) -> Path:
    """Format a calculated workbook and save to a separate output path."""
    input_path = Path(input_file)
    output_path = Path(output_file)
    workbook = load_workbook(input_path)
    if sheet_name not in workbook.sheetnames:
        raise ValueError(f"找不到工作表: {sheet_name}")
    format_attendance_worksheet(workbook[sheet_name], config)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path
