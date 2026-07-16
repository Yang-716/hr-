import unittest
from io import BytesIO

from openpyxl import Workbook, load_workbook

from attendance.processor import process_attendance_file


class ProcessorEndToEndTest(unittest.TestCase):
    def build_input(self) -> bytes:
        workbook = Workbook()
        ws = workbook.active
        ws.title = "原始记录"
        ws.append(["原始记录 统计日期：2026-07-03 至 2026-07-04"])
        ws.append(["报表生成时间：2026-07-05 10:00"])
        ws.append(
            [
                "姓名",
                "考勤日期",
                "打卡时间",
                "打卡结果",
                "打卡地址",
                "打卡备注",
                "异常打卡原因",
            ]
        )
        ws.append(["张三", "26-07-03 星期五", "2026-07-03 08:50", "正常", "JOTO", "", ""])
        ws.append(["张三", "26-07-03 星期五", "2026-07-03 18:10", "正常", "JOTO", "", ""])
        ws.append(["张三", "26-07-03 星期五", "2026-07-03 18:00", "打卡无效:此记录已被更新", "JOTO", "", ""])
        ws.append(["张三", "26-07-04 星期六", "2026-07-04 09:00", "正常", "JOTO", "", ""])
        ws.append(["张三", "26-07-04 星期六", "2026-07-04 13:00", "正常", "JOTO", "", ""])
        ws.append(["李四", "26-07-04 星期六", "2026-07-04 09:00", "正常", "客户现场", "", ""])
        content = BytesIO()
        workbook.save(content)
        return content.getvalue()

    def test_uploaded_file_to_downloadable_workbook(self):
        progress = []
        result = process_attendance_file(
            self.build_input(),
            "原始记录.xlsx",
            lambda value, message: progress.append((value, message)),
        )
        self.assertEqual(result.input_rows, 6)
        self.assertEqual(result.deleted_rows, 1)
        self.assertEqual(result.output_rows, 7)
        self.assertEqual(result.employee_count, 2)
        self.assertEqual(progress[-1][0], 100)

        workbook = load_workbook(BytesIO(result.output_bytes))
        self.assertEqual(workbook.sheetnames, ["原始记录"])
        ws = workbook["原始记录"]
        self.assertEqual([ws.cell(1, column).value for column in range(1, 9)], [
            "姓名", "考勤日期", "打卡时间", "打卡结果", "打卡地址", "打卡备注", "异常打卡原因", "抵迟/未"
        ])
        reasons = [ws.cell(row, 7).value for row in range(2, ws.max_row + 1)]
        self.assertIn("加班0.5天", reasons)
        self.assertIn("调休", reasons)

    def test_afternoon_only_punch_is_not_also_marked_late(self):
        workbook = Workbook()
        ws = workbook.active
        ws.title = "原始记录"
        ws.append(["姓名", "考勤日期", "打卡时间", "打卡结果", "打卡地址", "打卡备注", "异常打卡原因"])
        ws.append(["张三", "26-07-06 星期一", "2026-07-06 18:00", "正常", "JOTO", "", ""])
        content = BytesIO()
        workbook.save(content)

        result = process_attendance_file(content.getvalue(), "原始记录.xlsx")
        output = load_workbook(BytesIO(result.output_bytes))["原始记录"]
        values = [output.cell(row, 7).value for row in range(2, output.max_row + 1)]
        self.assertIn("未打卡", values)
        self.assertNotIn("迟到", values)


if __name__ == "__main__":
    unittest.main()
