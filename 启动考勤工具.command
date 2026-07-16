#!/bin/zsh
set -e

LAUNCHER_DIR="${0:A:h}"

if [[ -f "$LAUNCHER_DIR/app.py" ]]; then
  PROJECT_DIR="$LAUNCHER_DIR"
elif [[ -f "$LAUNCHER_DIR/hr考勤/app.py" ]]; then
  PROJECT_DIR="$LAUNCHER_DIR/hr考勤"
else
  echo "未找到人事考勤工具。"
  echo "请确认桌面上存在 hr考勤 文件夹，且其中包含 app.py。"
  read "?按回车键关闭窗口…"
  exit 1
fi

cd "$PROJECT_DIR"
PYTHON="$PROJECT_DIR/.venv/bin/python"

if [[ ! -x "$PYTHON" ]]; then
  echo "首次运行，正在创建运行环境…"
  python3 -m venv "$PROJECT_DIR/.venv"
fi

if ! "$PYTHON" -c "import streamlit, requests, pandas, openpyxl" >/dev/null 2>&1; then
  echo "正在安装或修复所需组件…"
  "$PYTHON" -m pip install -r "$PROJECT_DIR/requirements.txt"
fi

export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

echo "正在启动人事考勤工具…"
echo "关闭本窗口即可停止工具。"
exec "$PYTHON" -m streamlit run "$PROJECT_DIR/app.py" \
  --browser.gatherUsageStats=false \
  --server.headless=false
