import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

from attendance.excel_formatter import format_attendance_workbook


HEADERS = [
    "姓名",
    "考勤日期",
    "打卡时间",
    "打卡结果",
    "打卡地址",
    "打卡备注",
    "异常打卡原因",
    "抵迟/未",
]


class ExcelFormatterTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.input_file = Path(self.temp_dir.name) / "input.xlsx"
        self.output_file = Path(self.temp_dir.name) / "output.xlsx"
        workbook = Workbook()
        ws = workbook.active
        ws.title = "原始记录"
        ws.append(["标题"])
        ws.append(["时间"])
        ws.append(HEADERS)
        ws.append(["张三", "26-07-06 星期一", "09:10", "正常", "JOTO", "", "迟到", ""])
        ws.append(["张三", "26-07-06 星期一", "未打卡", "未打卡", "未打卡", "", "未打卡", ""])
        ws.append(["李四", "26-07-11 星期六", "09:00", "正常", "JOTO", "", "加班1天", ""])
        ws.append(["李四", "26-07-11 星期六", "18:00", "正常", "JOTO", "", "加班1天", ""])
        ws.append(["王五", "26-07-07 星期二", "调休", "调休", "调休", "调休", "调休", ""])
        ws.append(["王五", "26-07-07 星期二", "调休", "调休", "调休", "调休", "调休", ""])
        workbook.save(self.input_file)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_merges_fonts_alignment_and_colors(self):
        format_attendance_workbook(self.input_file, self.output_file)
        workbook = load_workbook(self.output_file)
        ws = workbook["原始记录"]
        merged = {str(cell_range) for cell_range in ws.merged_cells.ranges}

        self.assertIn("A4:A5", merged)
        self.assertIn("B4:B5", merged)
        self.assertIn("A6:A7", merged)
        self.assertIn("B6:B7", merged)
        self.assertIn("G6:G7", merged)
        self.assertIn("G8:G9", merged)

        self.assertEqual(ws["A4"].font.name, "微软雅黑")
        self.assertEqual(ws["A4"].font.sz, 9)
        self.assertEqual(ws["A4"].alignment.horizontal, "center")
        self.assertEqual(ws["A4"].alignment.vertical, "center")
        self.assertEqual(ws["A3"].fill.fgColor.rgb[-6:], "F4B183")
        self.assertEqual(ws["G4"].fill.fgColor.rgb[-6:], "FF0000")
        self.assertEqual(ws["C5"].fill.fgColor.rgb[-6:], "FF0000")
        self.assertEqual(ws["G6"].fill.fgColor.rgb[-6:], "00B050")
        self.assertEqual(ws["C8"].fill.fgColor.rgb[-6:], "F4B183")


if __name__ == "__main__":
    unittest.main()
