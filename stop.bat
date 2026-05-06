@echo off
chcp 65001 >nul
title 塔罗牌AI - 清理端口脚本

echo.
echo ========================================
echo   塔罗牌AI - 清理端口脚本
echo ========================================
echo.

:: 要清理的端口号
set TARGET_PORT=8001

echo [提示] 正在查找占用端口 %TARGET_PORT% 的进程...
echo.

:: 查找占用端口的进程
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%TARGET_PORT%" ^| findstr "LISTENING"') do (
    set PID=%%a
)

:: 如果没有找到占用
if "%PID%"=="" (
    echo [✓] 端口 %TARGET_PORT% 没有被占用
    echo.
    echo ========================================
    echo   清理完成
    echo ========================================
    echo.
    pause
    exit /b 0
)

:: 显示占用进程信息
echo [发现] 发现占用端口 %TARGET_PORT% 的进程:
echo.
netstat -ano | findstr ":%TARGET_PORT%" | findstr "LISTENING"
echo.

:: 获取进程名称
for /f "tokens=1" %%b in ('tasklist ^| findstr "%PID%"') do (
    set PROCESS_NAME=%%b
)
echo 进程 ID: %PID%
echo 进程名称: %PROCESS_NAME%
echo.

:: 询问用户是否继续
set /p CONFIRM="确认终止该进程吗？(Y/N): "

if /i not "%CONFIRM%"=="Y" (
    echo.
    echo [取消] 已取消清理操作
    echo.
    pause
    exit /b 0
)

:: 终止进程
echo.
echo [提示] 正在终止进程 %PID% (%PROCESS_NAME%)...
taskkill /F /PID %PID% >nul 2>&1

if %errorlevel% == 0 (
    echo [✓] 进程已成功终止
) else (
    echo [错误] 终止进程失败，请手动关闭
    echo.
    pause
    exit /b 1
)

:: 等待一秒确保端口释放
timeout /t 1 /nobreak >nul

:: 再次检查
netstat -ano | findstr ":%TARGET_PORT%" | findstr "LISTENING" >nul 2>&1
if %errorlevel% == 0 (
    echo.
    echo [警告] 端口 %TARGET_PORT% 仍被占用，可能需要手动清理
) else (
    echo [✓] 端口 %TARGET_PORT% 已释放
)

echo.
echo ========================================
echo   清理完成
echo ========================================
echo.
pause
