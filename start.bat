@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   音乐刮削工具 启动中...
echo   浏览器会自动打开，用完关闭本窗口即可停止
echo ============================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py
) else (
    python app.py
)
pause
