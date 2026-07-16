from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

import pandas as pd
from openpyxl import Workbook, load_workbook

from .calendar import calendar_warning, is_weekend_or_holiday, is_workday
from .excel_formatter import ExcelFormatConfig, format_attendance_workbook
from .rules import (
    PunchRecord,
    apply_special_employee_rule,
    calculate_compensatory_leave,
    calculate_first_late_exemption,
    calculate_late,
    calculate_missing_clock,
    calculate_overtime,
)


ProgressCallback = Callable[[int, str], None]

SOURCE_SHEET = "原始记录"
SOURCE_FIELDS = [
    "姓名",
    "考勤日期",
    "打卡时间",
    "打卡结果",
    "打卡地址",
    "打卡备注",
    "异常打卡原因",
]
OUTPUT_FIELDS = SOURCE_FIELDS + ["抵迟/未"]


class AttendanceProcessingError(ValueError):
    """A user-facing validation or processing error."""


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    output_bytes: bytes
    output_filename: str
    input_rows: int
    deleted_rows: int
    output_rows: int
    employee_count: int
    start_date: date
    end_date: date
    late_rows: int
    missing_rows: int
    leave_rows: int
    overtime_rows: int
    warnings: tuple[str, ...] = ()


def _progress(callback: ProgressCallback | None, value: int, message: str) -> None:
    if callback is not None:
        callback(value, message)


def _find_header_row(file_path: Path) -> int:
    # Some HR exports declare an incorrect worksheet dimension (A1:A1). Normal
    # mode reconstructs the real used range; read-only mode would miss the header.
    workbook = load_workbook(file_path, read_only=False, data_only=False)
    if SOURCE_SHEET not in workbook.sheetnames:
        raise AttendanceProcessingError("未找到名为“原始记录”的工作表。")
    ws = workbook[SOURCE_SHEET]
    required = set(SOURCE_FIELDS)
    for row in range(1, min(ws.max_row, 30) + 1):
        values = {
            str(ws.cell(row, column).value).strip()
            for column in range(1, ws.max_column + 1)
            if ws.cell(row, column).value is not None
        }
        if required.issubset(values):
            return row
    raise AttendanceProcessingError("未找到完整表头，请确认上传的是原始考勤导出文件。")


def _normalize_invalid_result(value: object) -> str:
    text = "" if value is None else str(value)
    translation = str.maketrans({"，": "", "：": "", ",": "", ":": "", " ": ""})
    return "".join(text.translate(translation).split())


def _clean_source(file_path: Path) -> tuple[pd.DataFrame, int, int]:
    header_row = _find_header_row(file_path)
    try:
        frame = pd.read_excel(
            file_path,
            sheet_name=SOURCE_SHEET,
            header=header_row - 1,
            dtype=str,
            keep_default_na=False,
            engine="openpyxl",
        )
    except Exception as exc:
        raise AttendanceProcessingError(f"Excel读取失败：{exc}") from exc

    missing = [field for field in SOURCE_FIELDS if field not in frame.columns]
    if missing:
        raise AttendanceProcessingError(f"缺少必需字段：{'、'.join(missing)}")
    input_rows = len(frame)
    frame = frame[SOURCE_FIELDS].copy()
    invalid = frame["打卡结果"].map(_normalize_invalid_result).eq(
        "打卡无效此记录已被更新"
    )
    joto = frame["打卡地址"].str.contains("JOTO", case=False, na=False)
    deleted_rows = int((invalid & joto).sum())
    frame = frame.loc[~(invalid & joto)].reset_index(drop=True)
    frame["抵迟/未"] = ""
    return frame, input_rows, deleted_rows


def _parse_attendance_date(value: object) -> date:
    text = str(value).strip().split()[0]
    for pattern in ("%y-%m-%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise AttendanceProcessingError(f"无法识别考勤日期：{value}")


def _parse_punch_time(value: object) -> datetime:
    text = str(value).strip()
    try:
        parsed = pd.to_datetime(text, errors="raise")
    except Exception as exc:
        raise AttendanceProcessingError(f"无法识别打卡时间：{value}") from exc
    return parsed.to_pydatetime()


def _display_date(value: date) -> str:
    weekdays = "一二三四五六日"
    return f"{value:%y-%m-%d} 星期{weekdays[value.weekday()]}"


def _to_punch(row: dict[str, str]) -> PunchRecord:
    return PunchRecord(
        employee=row["姓名"],
        attendance_date=_parse_attendance_date(row["考勤日期"]),
        punch_time=_parse_punch_time(row["打卡时间"]),
        result=row["打卡结果"],
        address=row["打卡地址"],
        remark=row["打卡备注"],
        exception_reason=row["异常打卡原因"],
    )


def _generated_row(record) -> dict[str, str]:
    return {
        "姓名": record.employee,
        "考勤日期": _display_date(record.attendance_date),
        "打卡时间": record.punch_time,
        "打卡结果": record.result,
        "打卡地址": record.address,
        "打卡备注": record.remark,
        "异常打卡原因": record.exception_reason,
        "抵迟/未": record.offset_late_missing,
    }


def _set_reason(rows: list[dict[str, str]], reason: str) -> None:
    for row in rows:
        row["异常打卡原因"] = reason


def _calculate(frame: pd.DataFrame) -> pd.DataFrame:
    rows = frame[OUTPUT_FIELDS].to_dict(orient="records")
    if not rows:
        raise AttendanceProcessingError("原始记录中没有可处理的数据。")

    employee_order = list(OrderedDict.fromkeys(row["姓名"] for row in rows))
    grouped: dict[tuple[str, date], list[dict[str, str]]] = {}
    all_dates: list[date] = []
    for row in rows:
        attendance_date = _parse_attendance_date(row["考勤日期"])
        all_dates.append(attendance_date)
        grouped.setdefault((row["姓名"], attendance_date), []).append(dict(row))

    start_date, end_date = min(all_dates), max(all_dates)
    dates: list[date] = []
    current = start_date
    while current <= end_date:
        dates.append(current)
        current += timedelta(days=1)

    output: list[dict[str, str]] = []
    for employee in employee_order:
        has_previous_late = False
        for attendance_date in dates:
            day_rows = [
                dict(row) for row in grouped.get((employee, attendance_date), [])
            ]
            day_rows.sort(key=lambda row: _parse_punch_time(row["打卡时间"]))
            punches = sorted((_to_punch(row) for row in day_rows), key=lambda item: item.punch_time)

            if is_weekend_or_holiday(attendance_date):
                if not day_rows:
                    continue
                overtime = calculate_overtime(
                    employee,
                    attendance_date,
                    punches,
                    is_weekend_or_holiday=True,
                )
                if overtime.matched:
                    _set_reason(day_rows, overtime.reason)
                output.extend(day_rows)
                continue

            comp_leave = calculate_compensatory_leave(
                employee,
                attendance_date,
                punches,
                is_workday=is_workday(attendance_date),
            )
            if comp_leave.matched:
                output.extend(_generated_row(row) for row in comp_leave.generated_records)
                continue

            special = apply_special_employee_rule(
                employee,
                attendance_date,
                punches,
                is_workday=is_workday(attendance_date),
            )
            if special.matched and special.code.startswith("SPECIAL_"):
                if special.reason:
                    _set_reason(day_rows, special.reason)
                output.extend(day_rows)
                continue
            if special.code in {"PUNCH_EXEMPT", "BEFORE_HIRE_DATE"}:
                output.extend(day_rows)
                continue

            missing = calculate_missing_clock(
                employee,
                attendance_date,
                punches,
                is_workday=is_workday(attendance_date),
            )

            should_calculate_late = not (
                missing.matched and missing.missing_type == "上班未打卡"
            )
            if punches and should_calculate_late:
                clock_in = punches[0]
                previous_date = attendance_date - timedelta(days=1)
                previous_rows = grouped.get((employee, previous_date), [])
                crossed_midnight = any(
                    _parse_punch_time(row["打卡时间"]).date() > previous_date
                    for row in previous_rows
                )
                late = calculate_late(
                    employee,
                    attendance_date,
                    clock_in,
                    is_workday=is_workday(attendance_date),
                    previous_day_crossed_midnight=crossed_midnight,
                )
                onboarding = apply_special_employee_rule(
                    employee,
                    attendance_date,
                    punches,
                    is_workday=is_workday(attendance_date),
                    late_result=late,
                )
                if onboarding.code == "ONBOARDING":
                    day_rows[0]["异常打卡原因"] = onboarding.reason
                elif late.matched:
                    final_late = calculate_first_late_exemption(
                        late,
                        has_previous_late_in_month=has_previous_late,
                    )
                    day_rows[0]["异常打卡原因"] = final_late.reason
                    has_previous_late = True

            if missing.matched:
                generated = _generated_row(missing.generated_records[0])
                if missing.insert_position == "above":
                    day_rows.insert(0, generated)
                else:
                    day_rows.append(generated)
            output.extend(day_rows)

    return pd.DataFrame(output, columns=OUTPUT_FIELDS)


def _save_unformatted(frame: pd.DataFrame, path: Path) -> None:
    workbook = Workbook()
    ws = workbook.active
    ws.title = SOURCE_SHEET
    ws.append(OUTPUT_FIELDS)
    for row in frame.itertuples(index=False, name=None):
        ws.append(list(row))
    workbook.save(path)


def process_attendance_file(
    uploaded_bytes: bytes,
    original_filename: str,
    progress_callback: ProgressCallback | None = None,
) -> ProcessingResult:
    if not uploaded_bytes:
        raise AttendanceProcessingError("上传文件为空。")
    if not original_filename.lower().endswith(".xlsx"):
        raise AttendanceProcessingError("仅支持 .xlsx 格式的Excel文件。")

    with TemporaryDirectory(prefix="hr_attendance_") as temp_dir:
        temp = Path(temp_dir)
        source_path = temp / "input.xlsx"
        raw_output = temp / "calculated.xlsx"
        final_output = temp / "formatted.xlsx"
        source_path.write_bytes(uploaded_bytes)

        _progress(progress_callback, 10, "正在校验Excel结构…")
        frame, input_rows, deleted_rows = _clean_source(source_path)
        _progress(progress_callback, 30, "正在清洗无效打卡记录…")

        calculated = _calculate(frame)
        _progress(progress_callback, 75, "正在执行考勤规则…")

        _save_unformatted(calculated, raw_output)
        format_attendance_workbook(
            raw_output,
            final_output,
            config=ExcelFormatConfig(header_row=1, data_start_row=2),
        )
        _progress(progress_callback, 95, "正在生成Excel格式…")
        output_bytes = final_output.read_bytes()

    dates = [_parse_attendance_date(value) for value in frame["考勤日期"]]
    reasons = calculated["异常打卡原因"].astype(str)
    warning = calendar_warning({value.year for value in dates})
    warnings = (warning,) if warning else ()
    output_name = f"标准考勤明细_{min(dates):%Y%m%d}-{max(dates):%Y%m%d}.xlsx"
    _progress(progress_callback, 100, "处理完成")
    return ProcessingResult(
        output_bytes=output_bytes,
        output_filename=output_name,
        input_rows=input_rows,
        deleted_rows=deleted_rows,
        output_rows=len(calculated),
        employee_count=int(calculated["姓名"].nunique()),
        start_date=min(dates),
        end_date=max(dates),
        late_rows=int(reasons.str.contains("迟到", na=False).sum()),
        missing_rows=int(calculated["打卡时间"].eq("未打卡").sum()),
        leave_rows=int(calculated["打卡时间"].eq("调休").sum()),
        overtime_rows=int(reasons.str.contains("加班", na=False).sum()),
        warnings=warnings,
    )
