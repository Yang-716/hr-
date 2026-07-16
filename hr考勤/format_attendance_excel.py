from pathlib import Path

from attendance.excel_formatter import format_attendance_workbook


INPUT_FILE = Path("/Users/yangxinran/Documents/hr考勤/原始记录_20260701-20260712_第一部分处理后.xlsx")
OUTPUT_FILE = Path("/Users/yangxinran/Documents/hr考勤/原始记录_20260701-20260712_格式化示例.xlsx")


if __name__ == "__main__":
    result = format_attendance_workbook(INPUT_FILE, OUTPUT_FILE)
    print(result)
