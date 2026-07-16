from __future__ import annotations

import traceback

import streamlit as st

from attendance.processor import AttendanceProcessingError, process_attendance_file


st.set_page_config(page_title="人事考勤工具", page_icon="📋", layout="centered")

st.title("📋 人事考勤自动化工具")
st.caption("上传原始考勤记录，系统将自动清洗、计算并生成标准考勤明细。")

uploaded_file = st.file_uploader(
    "上传原始考勤Excel",
    type=["xlsx"],
    help="请选择考勤系统直接导出的 .xlsx 文件，文件中需包含“原始记录”工作表。",
)

if uploaded_file is not None:
    size_mb = uploaded_file.size / 1024 / 1024
    upload_signature = (uploaded_file.name, uploaded_file.size)
    st.info(f"已选择：{uploaded_file.name}（{size_mb:.2f} MB）")

    if st.button("开始处理", type="primary", use_container_width=True):
        progress_bar = st.progress(0)
        status_text = st.empty()

        def update_progress(value: int, message: str) -> None:
            progress_bar.progress(value)
            status_text.write(message)

        try:
            result = process_attendance_file(
                uploaded_file.getvalue(),
                uploaded_file.name,
                update_progress,
            )
            st.session_state["attendance_result"] = result
            st.session_state["attendance_result_signature"] = upload_signature
            st.success("处理完成，可以下载考勤明细。")
        except AttendanceProcessingError as exc:
            progress_bar.empty()
            status_text.empty()
            st.error(str(exc))
        except Exception:
            progress_bar.empty()
            status_text.empty()
            st.error("处理失败，请确认文件格式正确后重试。")
            with st.expander("查看技术错误信息"):
                st.code(traceback.format_exc())

result = st.session_state.get("attendance_result")
if uploaded_file is None or st.session_state.get("attendance_result_signature") != (
    uploaded_file.name,
    uploaded_file.size,
):
    result = None
if result is not None:
    st.subheader("处理结果")
    col1, col2, col3 = st.columns(3)
    col1.metric("员工人数", result.employee_count)
    col2.metric("输入记录", result.input_rows)
    col3.metric("输出记录", result.output_rows)

    st.write(f"统计日期：{result.start_date:%Y-%m-%d} 至 {result.end_date:%Y-%m-%d}")
    st.write(
        f"删除无效记录 {result.deleted_rows} 条；"
        f"迟到 {result.late_rows} 条；未打卡 {result.missing_rows} 条；"
        f"调休 {result.leave_rows} 条；加班标注 {result.overtime_rows} 条。"
    )
    for warning in result.warnings:
        st.warning(warning)

    st.download_button(
        "下载生成的考勤明细Excel",
        data=result.output_bytes,
        file_name=result.output_filename,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
        use_container_width=True,
    )

st.divider()
st.caption("原始文件不会被覆盖。处理结果仅在当前页面会话中保存。")
