@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   Music Tag 音乐刮削工具
echo ============================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py %*
) else (
    python app.py %*
)
if errorlevel 1 (
    echo 启动失败，请检查上方提示及项目目录中的 music-tag.log。
    pause
    exit /b 1
)
