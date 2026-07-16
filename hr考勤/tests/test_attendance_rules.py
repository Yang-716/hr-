import unittest
from datetime import date, datetime, time

from attendance.rules import (
    PunchRecord,
    apply_special_employee_rule,
    calculate_compensatory_leave,
    calculate_first_late_exemption,
    calculate_late,
    calculate_missing_clock,
    calculate_overtime,
    extract_appointment_time,
    is_full_day_missing,
    is_field_punch,
)


DAY = date(2026, 7, 6)


def punch(employee: str, at: str, address: str = "JOTO Tech") -> PunchRecord:
    return PunchRecord(
        employee=employee,
        attendance_date=DAY,
        punch_time=datetime.fromisoformat(at),
        address=address,
    )


class AttendanceRulesTest(unittest.TestCase):
    def test_full_day_missing_and_compensatory_leave(self):
        self.assertTrue(is_full_day_missing("张三", DAY, [], is_workday=True))
        result = calculate_compensatory_leave("张三", DAY, [], is_workday=True)
        self.assertEqual(len(result.generated_records), 2)
        self.assertTrue(all(row.remark == "调休" for row in result.generated_records))
        self.assertFalse(is_full_day_missing("耿爱", DAY, [], is_workday=True))
        self.assertTrue(is_full_day_missing("马菊", DAY, [], is_workday=True))

    def test_overtime_exactly_four_hours_is_half_day(self):
        records = [
            punch("张三", "2026-07-04 09:00"),
            punch("张三", "2026-07-04 13:00"),
        ]
        result = calculate_overtime(
            "张三", date(2026, 7, 4), records, is_weekend_or_holiday=True
        )
        self.assertEqual(result.overtime_days, 0.5)

    def test_overtime_more_than_four_hours_is_one_day(self):
        records = [
            punch("张三", "2026-07-04 09:00"),
            punch("张三", "2026-07-04 12:00"),
            punch("张三", "2026-07-04 18:00"),
        ]
        result = calculate_overtime(
            "张三", date(2026, 7, 4), records, is_weekend_or_holiday=True
        )
        self.assertEqual(result.overtime_days, 1.0)
        self.assertEqual(result.work_hours, 9.0)

    def test_single_overtime_punch_is_marked_without_email(self):
        result = calculate_overtime(
            "张三",
            date(2026, 7, 4),
            [punch("张三", "2026-07-04 09:00")],
            is_weekend_or_holiday=True,
        )
        self.assertTrue(result.requires_confirmation)
        self.assertFalse(result.email_required)
        self.assertEqual(result.reason, "加班打卡不完整，待本人确认")

    def test_missing_clock_split_includes_1330_as_morning(self):
        result = calculate_missing_clock(
            "张三",
            DAY,
            [punch("张三", "2026-07-06 13:30")],
            is_workday=True,
        )
        self.assertEqual(result.missing_type, "下班未打卡")
        self.assertEqual(result.insert_position, "below")

    def test_joto_and_non_joto_late_thresholds(self):
        joto = calculate_late(
            "张三", DAY, punch("张三", "2026-07-06 09:01"), is_workday=True
        )
        non_joto = calculate_late(
            "张三",
            DAY,
            PunchRecord(
                employee="张三",
                attendance_date=DAY,
                punch_time=datetime(2026, 7, 6, 10, 1),
                address="客户现场",
                remark="和客户约定10点",
            ),
            is_workday=True,
        )
        self.assertTrue(joto.matched)
        self.assertTrue(non_joto.matched)

    def test_field_punch_uses_appointment_time(self):
        self.assertTrue(is_field_punch("客户现场"))
        self.assertFalse(is_field_punch("JoTo Tech_考勤机"))
        self.assertEqual(extract_appointment_time("和客户约定10点"), time(10, 0))
        self.assertEqual(extract_appointment_time("约定十点半到达"), time(10, 30))
        self.assertEqual(extract_appointment_time("和客户约的8：30"), time(8, 30))

        normal = calculate_late(
            "张三",
            DAY,
            PunchRecord(
                employee="张三",
                attendance_date=DAY,
                punch_time=datetime(2026, 7, 6, 10, 0),
                address="客户现场",
                remark="和客户约定10点",
            ),
            is_workday=True,
        )
        self.assertFalse(normal.matched)

    def test_field_punch_without_appointment_is_not_automatically_late(self):
        result = calculate_late(
            "张三",
            DAY,
            PunchRecord(
                employee="张三",
                attendance_date=DAY,
                punch_time=datetime(2026, 7, 6, 11, 0),
                address="客户现场",
                remark="现场拜访",
            ),
            is_workday=True,
        )
        self.assertFalse(result.matched)

    def test_second_field_punch_after_1500_is_normal(self):
        result = calculate_late(
            "张三",
            DAY,
            PunchRecord(
                employee="张三",
                attendance_date=DAY,
                punch_time=datetime(2026, 7, 6, 15, 1),
                address="客户现场",
                remark="和客户约定10点",
            ),
            is_workday=True,
            is_second_punch=True,
        )
        self.assertFalse(result.matched)

    def test_overnight_rule_1330_is_normal(self):
        result = calculate_late(
            "张三",
            DAY,
            punch("张三", "2026-07-06 13:30"),
            is_workday=True,
            previous_day_crossed_midnight=True,
        )
        self.assertFalse(result.matched)

    def test_first_late_exemption_uses_0900_and_one_hour(self):
        late = calculate_late(
            "张三",
            DAY,
            PunchRecord(
                employee="张三",
                attendance_date=DAY,
                punch_time=datetime(2026, 7, 6, 10, 0),
                address="客户现场",
                remark="和客户约定9点30分",
            ),
            is_workday=True,
        )
        exempted = calculate_first_late_exemption(
            late, has_previous_late_in_month=False
        )
        self.assertEqual(exempted.code, "FIRST_LATE_EXEMPTION")

    def test_special_employees(self):
        self.assertEqual(
            apply_special_employee_rule("耿爱", DAY, [], is_workday=True).code,
            "PUNCH_EXEMPT",
        )
        self.assertEqual(
            apply_special_employee_rule(
                "王雷", date(2026, 4, 6), [], is_workday=True
            ).code,
            "BEFORE_HIRE_DATE",
        )
        hire_day = date(2026, 4, 7)
        hire_day_late = calculate_late(
            "沈宇芮",
            hire_day,
            PunchRecord(
                employee="沈宇芮",
                attendance_date=hire_day,
                punch_time=datetime(2026, 4, 7, 9, 30),
                address="JOTO Tech",
            ),
            is_workday=True,
        )
        self.assertEqual(
            apply_special_employee_rule(
                "沈宇芮",
                hire_day,
                [],
                is_workday=True,
                late_result=hire_day_late,
            ).code,
            "ONBOARDING",
        )
        self.assertFalse(
            apply_special_employee_rule(
                "沈宇芮", hire_day, [], is_workday=True
            ).matched
        )

    def test_maju_weekday_thresholds_and_weekend_ignore(self):
        monday_records = [
            punch("马菊", "2026-07-06 18:00"),
            punch("马菊", "2026-07-06 19:29"),
        ]
        monday = apply_special_employee_rule("马菊", DAY, monday_records, is_workday=True)
        weekend = apply_special_employee_rule(
            "马菊", date(2026, 7, 5), [], is_workday=False
        )
        self.assertEqual(monday.code, "SPECIAL_WORK_HOURS_INSUFFICIENT")
        self.assertEqual(weekend.code, "SPECIAL_WEEKEND_IGNORED")


if __name__ == "__main__":
    unittest.main()
