from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from attendance.excel_formatter import ExcelFormatConfig, format_attendance_workbook
from attendance.rules import (
    PunchRecord,
    apply_special_employee_rule,
    calculate_compensatory_leave,
    calculate_first_late_exemption,
    calculate_late,
    calculate_missing_clock,
    calculate_overtime,
)


INPUT_FILE = Path("/Users/yangxinran/Documents/hr考勤/原始记录_20260701-20260712_第一部分处理后.xlsx")
UNFORMATTED_FILE = Path("/Users/yangxinran/Documents/hr考勤/标准考勤明细_程序测试_未格式化.xlsx")
OUTPUT_FILE = Path("/Users/yangxinran/Documents/hr考勤/标准考勤明细_程序测试.xlsx")

FIELDS = ["姓名", "考勤日期", "打卡时间", "打卡结果", "打卡地址", "打卡备注", "异常打卡原因", "抵迟/未"]
START_DATE = date(2026, 7, 1)
END_DATE = date(2026, 7, 12)


def parse_attendance_date(value: str) -> date:
    return datetime.strptime(value.split()[0], "%y-%m-%d").date()


def display_attendance_date(value: date) -> str:
    weekdays = "一二三四五六日"
    return f"{value:%y-%m-%d} 星期{weekdays[value.weekday()]}"


def to_punch_record(row: dict[str, str]) -> PunchRecord:
    return PunchRecord(
        employee=row["姓名"],
        attendance_date=parse_attendance_date(row["考勤日期"]),
        punch_time=datetime.strptime(row["打卡时间"], "%Y-%m-%d %H:%M"),
        result=row["打卡结果"],
        address=row["打卡地址"],
        remark=row["打卡备注"],
        exception_reason=row["异常打卡原因"],
    )


def generated_to_row(record) -> dict[str, str]:
    return {
        "姓名": record.employee,
        "考勤日期": display_attendance_date(record.attendance_date),
        "打卡时间": record.punch_time,
        "打卡结果": record.result,
        "打卡地址": record.address,
        "打卡备注": record.remark,
        "异常打卡原因": record.exception_reason,
        "抵迟/未": record.offset_late_missing,
    }


def set_reason(rows: list[dict[str, str]], reason: str) -> None:
    for row in rows:
        row["异常打卡原因"] = reason


def process_current_rules() -> pd.DataFrame:
    source = pd.read_excel(
        INPUT_FILE,
        sheet_name="原始记录",
        header=2,
        dtype=str,
        keep_default_na=False,
        engine="openpyxl",
    )
    source_rows = source[FIELDS].to_dict(orient="records")

    employee_order = list(OrderedDict.fromkeys(row["姓名"] for row in source_rows))
    grouped: dict[tuple[str, date], list[dict[str, str]]] = {}
    for row in source_rows:
        key = (row["姓名"], parse_attendance_date(row["考勤日期"]))
        grouped.setdefault(key, []).append(dict(row))

    dates = []
    current = START_DATE
    while current <= END_DATE:
        dates.append(current)
        current += timedelta(days=1)

    output_rows: list[dict[str, str]] = []
    for employee in employee_order:
        has_previous_late = False
        for attendance_date in dates:
            is_workday = attendance_date.weekday() < 5
            is_weekend_or_holiday = not is_workday
            day_rows = [
                dict(row) for row in grouped.get((employee, attendance_date), [])
            ]
            punch_records = [to_punch_record(row) for row in day_rows]
            punch_records.sort(key=lambda record: record.punch_time)
            day_rows.sort(key=lambda row: datetime.strptime(row["打卡时间"], "%Y-%m-%d %H:%M"))

            if is_weekend_or_holiday:
                if not day_rows:
                    continue
                overtime = calculate_overtime(
                    employee,
                    attendance_date,
                    punch_records,
                    is_weekend_or_holiday=True,
                )
                if overtime.matched:
                    set_reason(day_rows, overtime.reason)
                output_rows.extend(day_rows)
                continue

            comp_leave = calculate_compensatory_leave(
                employee,
                attendance_date,
                punch_records,
                is_workday=True,
            )
            if comp_leave.matched:
                output_rows.extend(generated_to_row(row) for row in comp_leave.generated_records)
                continue

            special = apply_special_employee_rule(
                employee,
                attendance_date,
                punch_records,
                is_workday=True,
            )
            if special.matched and special.code.startswith("SPECIAL_"):
                if special.reason:
                    set_reason(day_rows, special.reason)
                output_rows.extend(day_rows)
                continue
            if special.code in {"PUNCH_EXEMPT", "BEFORE_HIRE_DATE"}:
                output_rows.extend(day_rows)
                continue

            missing = calculate_missing_clock(
                employee,
                attendance_date,
                punch_records,
                is_workday=True,
            )

            late = None
            if punch_records:
                clock_in = punch_records[0]
                previous_records = grouped.get((employee, attendance_date - timedelta(days=1)), [])
                crossed_midnight = any(
                    datetime.strptime(row["打卡时间"], "%Y-%m-%d %H:%M").date()
                    > attendance_date - timedelta(days=1)
                    for row in previous_records
                )
                late = calculate_late(
                    employee,
                    attendance_date,
                    clock_in,
                    is_workday=True,
                    previous_day_crossed_midnight=crossed_midnight,
                )
                onboarding = apply_special_employee_rule(
                    employee,
                    attendance_date,
                    punch_records,
                    is_workday=True,
                    late_result=late,
                )
                if onboarding.code == "ONBOARDING":
                    day_rows[0]["异常打卡原因"] = onboarding.reason
                    late = None
                elif late.matched:
                    final_late = calculate_first_late_exemption(
                        late,
                        has_previous_late_in_month=has_previous_late,
                    )
                    day_rows[0]["异常打卡原因"] = final_late.reason
                    has_previous_late = True

            if missing.matched:
                generated = generated_to_row(missing.generated_records[0])
                if missing.insert_position == "above":
                    day_rows.insert(0, generated)
                else:
                    day_rows.append(generated)
            output_rows.extend(day_rows)

    return pd.DataFrame(output_rows, columns=FIELDS)


def save_workbook(data: pd.DataFrame) -> None:
    workbook = Workbook()
    ws = workbook.active
    ws.title = "原始记录"
    ws.append(FIELDS)
    for row in data.itertuples(index=False, name=None):
        ws.append(list(row))
    workbook.save(UNFORMATTED_FILE)
    format_attendance_workbook(
        UNFORMATTED_FILE,
        OUTPUT_FILE,
        config=ExcelFormatConfig(header_row=1, data_start_row=2),
    )


if __name__ == "__main__":
    result = process_current_rules()
    save_workbook(result)
    print(f"rows={len(result)}")
    print(f"employees={result['姓名'].nunique()}")
    print(f"output={OUTPUT_FILE}")
