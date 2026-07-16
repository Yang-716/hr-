from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
import re
from typing import Mapping, Sequence


@dataclass(frozen=True, slots=True)
class AttendanceConfig:
    """All mutable business thresholds and employee exceptions live here."""

    normal_start: time = time(9, 0)
    non_joto_late_at: time = time(9, 30)
    single_punch_split: time = time(13, 30)
    overnight_next_day_normal_until: time = time(13, 30)
    first_late_max_minutes: int = 60
    overtime_full_day_over_hours: float = 4.0
    exempt_employees: frozenset[str] = frozenset({"耿爱"})
    special_schedule_employee: str = "马菊"
    hire_dates: Mapping[str, date] = field(
        default_factory=lambda: {
            "王雷": date(2026, 4, 7),
            "沈宇芮": date(2026, 4, 7),
        }
    )


@dataclass(frozen=True, slots=True)
class PunchRecord:
    employee: str
    attendance_date: date
    punch_time: datetime
    result: str = ""
    address: str = ""
    remark: str = ""
    exception_reason: str = ""


@dataclass(frozen=True, slots=True)
class GeneratedRecord:
    employee: str
    attendance_date: date
    punch_time: str
    result: str
    address: str
    remark: str
    exception_reason: str
    offset_late_missing: str = ""


@dataclass(frozen=True, slots=True)
class RuleResult:
    matched: bool
    code: str = ""
    reason: str = ""
    fill_color: str | None = None
    overtime_days: float | None = None
    work_hours: float | None = None
    missing_type: str | None = None
    insert_position: str | None = None
    generated_records: tuple[GeneratedRecord, ...] = ()
    requires_confirmation: bool = False
    email_required: bool = False
    metadata: Mapping[str, object] = field(default_factory=dict)


NO_MATCH = RuleResult(matched=False)


_CHINESE_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def is_field_punch(address: str) -> bool:
    """Every address not containing JOTO is treated as a field punch."""
    return "joto" not in (address or "").casefold()


def _parse_chinese_hour(value: str) -> int | None:
    if value == "十":
        return 10
    if value.startswith("十") and len(value) == 2:
        digit = _CHINESE_DIGITS.get(value[1])
        return None if digit is None else 10 + digit
    if value.endswith("十") and len(value) == 2:
        digit = _CHINESE_DIGITS.get(value[0])
        return None if digit is None else digit * 10
    if len(value) == 1:
        return _CHINESE_DIGITS.get(value)
    return None


def extract_appointment_time(remark: str) -> time | None:
    """Extract the agreed arrival time from common Chinese HR remarks."""
    text = (remark or "").strip().replace("：", ":")
    if not text:
        return None

    # Prefer the portion immediately following an appointment expression so that
    # “约定十点半到达，实际十点二十到达” selects 10:30, not the actual time.
    appointment = re.search(
        r"(?:约定|约的|约到|约|客户)\D{0,8}"
        r"(?P<hour>\d{1,2}|[一二两三四五六七八九十]{1,2})"
        r"(?:[:点时](?P<minute>\d{1,2})分?|点(?P<half>半))?",
        text,
    )
    if appointment is None:
        appointment = re.search(
            r"(?:上午|下午)?(?P<hour>\d{1,2}|[一二两三四五六七八九十]{1,2})"
            r"(?:[:点时](?P<minute>\d{1,2})分?|点(?P<half>半))"
            r".{0,8}(?:到|到达|开会|客户|现场)",
            text,
        )
    if appointment is None:
        return None

    hour_text = appointment.group("hour")
    hour = int(hour_text) if hour_text.isdigit() else _parse_chinese_hour(hour_text)
    if hour is None:
        return None
    minute = 30 if appointment.group("half") else int(appointment.group("minute") or 0)
    if "下午" in appointment.group(0) and hour < 12:
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour, minute)


def _is_active(employee: str, attendance_date: date, config: AttendanceConfig) -> bool:
    hire_date = config.hire_dates.get(employee)
    return hire_date is None or attendance_date >= hire_date


def _valid_punches(records: Sequence[PunchRecord]) -> list[PunchRecord]:
    """The cleanup stage must remove updated-invalid JOTO rows before this call."""
    return sorted(records, key=lambda record: record.punch_time)


def _duration_hours(records: Sequence[PunchRecord]) -> float | None:
    punches = _valid_punches(records)
    if len(punches) < 2:
        return None
    return (punches[-1].punch_time - punches[0].punch_time).total_seconds() / 3600


def is_full_day_missing(
    employee: str,
    attendance_date: date,
    records: Sequence[PunchRecord],
    *,
    is_workday: bool,
    config: AttendanceConfig = AttendanceConfig(),
) -> bool:
    """Return whether an expected employee has no punches for a workday."""
    if not is_workday:
        return False
    if employee in config.exempt_employees:
        return False
    if not _is_active(employee, attendance_date, config):
        return False
    return len(_valid_punches(records)) == 0


def calculate_compensatory_leave(
    employee: str,
    attendance_date: date,
    records: Sequence[PunchRecord],
    *,
    is_workday: bool,
    config: AttendanceConfig = AttendanceConfig(),
) -> RuleResult:
    """Create the two specified compensatory-leave rows for a full-day absence."""
    if not is_full_day_missing(
        employee,
        attendance_date,
        records,
        is_workday=is_workday,
        config=config,
    ):
        return NO_MATCH

    generated = GeneratedRecord(
        employee=employee,
        attendance_date=attendance_date,
        punch_time="调休",
        result="调休",
        address="调休",
        remark="调休",
        exception_reason="调休",
    )
    return RuleResult(
        matched=True,
        code="COMPENSATORY_LEAVE",
        reason="调休",
        fill_color="orange",
        generated_records=(generated, generated),
        metadata={"merge_exception_reason": True},
    )


def calculate_overtime(
    employee: str,
    attendance_date: date,
    records: Sequence[PunchRecord],
    *,
    is_weekend_or_holiday: bool,
    config: AttendanceConfig = AttendanceConfig(),
) -> RuleResult:
    """Calculate weekend/holiday overtime using earliest and latest punches."""
    if not is_weekend_or_holiday:
        return NO_MATCH
    if employee in config.exempt_employees:
        return NO_MATCH
    if employee == config.special_schedule_employee:
        return NO_MATCH
    if not _is_active(employee, attendance_date, config):
        return NO_MATCH

    punches = _valid_punches(records)
    if not punches:
        return NO_MATCH
    if len(punches) == 1:
        return RuleResult(
            matched=True,
            code="OVERTIME_SINGLE_PUNCH",
            reason="加班打卡不完整，待本人确认",
            fill_color=None,
            requires_confirmation=True,
            email_required=False,
            metadata={"single_punch_time": punches[0].punch_time},
        )

    hours = _duration_hours(punches)
    assert hours is not None
    # Confirmed rule: exactly four hours is 0.5 day; only >4 is one day.
    overtime_days = 1.0 if hours > config.overtime_full_day_over_hours else 0.5
    reason = "加班1天" if overtime_days == 1.0 else "加班0.5天"
    return RuleResult(
        matched=True,
        code="OVERTIME",
        reason=reason,
        fill_color="green",
        overtime_days=overtime_days,
        work_hours=hours,
        metadata={
            "first_punch": punches[0].punch_time,
            "last_punch": punches[-1].punch_time,
            "merge_exception_reason": True,
            "attendance_date_font_color": "red",
        },
    )


def calculate_missing_clock(
    employee: str,
    attendance_date: date,
    records: Sequence[PunchRecord],
    *,
    is_workday: bool,
    config: AttendanceConfig = AttendanceConfig(),
) -> RuleResult:
    """Identify a missing start/end punch when exactly one punch exists."""
    if not is_workday:
        return NO_MATCH
    if employee in config.exempt_employees:
        return NO_MATCH
    if employee == config.special_schedule_employee:
        return NO_MATCH
    if not _is_active(employee, attendance_date, config):
        return NO_MATCH

    punches = _valid_punches(records)
    if len(punches) != 1:
        return NO_MATCH

    punch = punches[0]
    # Confirmed rule: 13:30 itself is treated as the morning side.
    if punch.punch_time.time() <= config.single_punch_split:
        missing_type = "下班未打卡"
        insert_position = "below"
    else:
        missing_type = "上班未打卡"
        insert_position = "above"

    generated = GeneratedRecord(
        employee=employee,
        attendance_date=attendance_date,
        punch_time="未打卡",
        result="未打卡",
        address="未打卡",
        remark="",
        exception_reason="未打卡",
    )
    return RuleResult(
        matched=True,
        code="MISSING_CLOCK",
        reason=missing_type,
        fill_color="red",
        missing_type=missing_type,
        insert_position=insert_position,
        generated_records=(generated,),
    )


def calculate_late(
    employee: str,
    attendance_date: date,
    clock_in: PunchRecord,
    *,
    is_workday: bool,
    previous_day_crossed_midnight: bool = False,
    is_second_punch: bool = False,
    config: AttendanceConfig = AttendanceConfig(),
) -> RuleResult:
    """Calculate lateness; weekend/holiday and special employees do not match."""
    if not is_workday:
        return NO_MATCH
    if employee in config.exempt_employees:
        return NO_MATCH
    if employee == config.special_schedule_employee:
        return NO_MATCH
    if not _is_active(employee, attendance_date, config):
        return NO_MATCH

    punch_at = clock_in.punch_time.time()
    if previous_day_crossed_midnight:
        threshold = config.overnight_next_day_normal_until
        is_late = punch_at > threshold
        threshold_type = "overnight"
    elif not is_field_punch(clock_in.address):
        threshold = config.normal_start
        is_late = punch_at > threshold
        threshold_type = "joto"
    else:
        if is_second_punch and punch_at > time(15, 0):
            return NO_MATCH
        threshold = extract_appointment_time(clock_in.remark)
        if threshold is None:
            # A field punch without an explicit appointment time has no basis for
            # automatic lateness under the confirmed rule.
            return NO_MATCH
        is_late = punch_at > threshold
        threshold_type = "field_appointment"

    if not is_late:
        return NO_MATCH

    late_minutes = max(
        0,
        int(
            (
                datetime.combine(attendance_date, punch_at)
                - datetime.combine(attendance_date, threshold)
            ).total_seconds()
            // 60
        ),
    )
    late_minutes_from_nine = max(
        0,
        int(
            (
                datetime.combine(attendance_date, punch_at)
                - datetime.combine(attendance_date, config.normal_start)
            ).total_seconds()
            // 60
        ),
    )
    return RuleResult(
        matched=True,
        code="LATE",
        reason="迟到",
        fill_color="red",
        metadata={
            "threshold": threshold,
            "threshold_type": threshold_type,
            "is_field_punch": is_field_punch(clock_in.address),
            "late_minutes": late_minutes,
            "late_minutes_from_nine": late_minutes_from_nine,
            "clock_in": clock_in.punch_time,
        },
    )


def calculate_first_late_exemption(
    late_result: RuleResult,
    *,
    has_previous_late_in_month: bool,
    config: AttendanceConfig = AttendanceConfig(),
) -> RuleResult:
    """Convert the first monthly late result within one hour into an exemption."""
    if not late_result.matched or late_result.code != "LATE":
        return NO_MATCH
    if has_previous_late_in_month:
        return late_result

    late_minutes = int(
        late_result.metadata.get(
            "late_minutes",
            late_result.metadata.get("late_minutes_from_nine", 0),
        )
    )
    if late_minutes > config.first_late_max_minutes:
        return late_result
    return replace(
        late_result,
        code="FIRST_LATE_EXEMPTION",
        reason="首次迟到一小时罚款豁免",
        fill_color="red",
    )


def apply_special_employee_rule(
    employee: str,
    attendance_date: date,
    records: Sequence[PunchRecord],
    *,
    is_workday: bool,
    late_result: RuleResult | None = None,
    config: AttendanceConfig = AttendanceConfig(),
) -> RuleResult:
    """Apply exemptions, onboarding, and Ma Ju's special working-hour rule."""
    if employee in config.exempt_employees:
        return RuleResult(matched=True, code="PUNCH_EXEMPT", reason="无需打卡")

    hire_date = config.hire_dates.get(employee)
    if hire_date is not None and attendance_date < hire_date:
        return RuleResult(matched=True, code="BEFORE_HIRE_DATE", reason="入职前无需处理")
    if hire_date is not None and attendance_date == hire_date:
        late_minutes = (
            int(late_result.metadata.get("late_minutes_from_nine", 0))
            if late_result is not None and late_result.matched
            else None
        )
        if late_minutes is not None and late_minutes <= config.first_late_max_minutes:
            return RuleResult(
                matched=True,
                code="ONBOARDING",
                reason="入职办理",
                fill_color=None,
                metadata={"does_not_consume_first_late": True},
            )
        return NO_MATCH

    if employee != config.special_schedule_employee:
        return NO_MATCH
    if not is_workday or attendance_date.weekday() >= 5:
        return RuleResult(matched=True, code="SPECIAL_WEEKEND_IGNORED", reason="无需处理")

    hours = _duration_hours(records)
    if hours is None:
        return RuleResult(
            matched=True,
            code="SPECIAL_INCOMPLETE_PUNCH",
            reason="",
            requires_confirmation=True,
            work_hours=hours,
        )

    required_hours = 3.0 if attendance_date.weekday() == 4 else 1.5
    if hours >= required_hours:
        return RuleResult(
            matched=True,
            code="SPECIAL_ATTENDANCE_NORMAL",
            reason="",
            work_hours=hours,
            metadata={"required_hours": required_hours},
        )
    return RuleResult(
        matched=True,
        code="SPECIAL_WORK_HOURS_INSUFFICIENT",
        reason=f"实际工作时长为{hours:.2f}小时",
        work_hours=hours,
        metadata={"required_hours": required_hours},
    )
