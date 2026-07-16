# 人事考勤自动化工具

## HR使用方法

1. 双击 `启动考勤工具.command`。
2. 浏览器打开后，上传考勤系统导出的 `.xlsx` 文件。
3. 点击“开始处理”。
4. 处理完成后点击“下载生成的考勤明细Excel”。

原始文件不会被覆盖。

## 输入要求

- 文件格式为 `.xlsx`。
- 必须包含名为“原始记录”的工作表。
- 必须包含：姓名、考勤日期、打卡时间、打卡结果、打卡地址、打卡备注、异常打卡原因。

## 开发启动

```bash
.venv/bin/streamlit run app.py
```

## 测试

```bash
.venv/bin/python -m unittest discover -s tests -v
```
