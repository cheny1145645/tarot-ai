@echo off
chcp 65001 >nul
echo ========================================
echo   停止塔罗牌AI后端服务
echo ========================================
echo.

:: 查找并终止进程
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000" ^| findstr "LISTENING"') do (
    echo 终止进程 PID: %%a
    taskkill /F /PID %%a >nul 2>&1
)

echo.
echo 服务已停止
pause
