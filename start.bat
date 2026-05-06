@echo off
chcp 65001 >nul
title 塔罗牌AI - 一键启动脚本

echo.
echo ========================================
echo   塔罗牌AI智能解读系统 - 启动脚本
echo ========================================
echo.

:: 检查端口占用
echo [1/3] 检查端口 8001 占用情况...
netstat -ano | findstr ":8001" | findstr "LISTENING" >nul 2>&1
if %errorlevel% == 0 (
    echo.
    echo [警告] 端口 8001 已被占用！
    echo.
    echo 请先运行 stop.bat 清理端口，或者手动关闭占用端口的程序。
    echo.
    pause
    exit /b 1
)
echo [✓] 端口 8001 可用
echo.

:: 检查 Python 环境
echo [2/3] 检查 Python 环境...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python，请先安装 Python 3.9+
    echo.
    pause
    exit /b 1
)
python --version
echo.

:: 激活外部虚拟环境
cd /d "%~dp0.."
if not exist "tarot-venv\Scripts\activate.bat" (
    echo [错误] 未找到虚拟环境 E:\gongzuo\tarot-venv
    echo.
    pause
    exit /b 1
)
call tarot-venv\Scripts\activate.bat

:: 返回 backend 目录
cd /d "%~dp0backend"

:: 检查依赖
echo [3/3] 检查依赖包...
pip show fastapi >nul 2>&1
if %errorlevel% neq 0 (
    echo.
    echo [提示] 正在安装依赖包...
    echo.
    pip install fastapi uvicorn python-multipart requests pydantic pydantic-settings -i https://pypi.tuna.tsinghua.edu.cn/simple
    if %errorlevel% neq 0 (
        echo [错误] 依赖包安装失败
        pause
        exit /b 1
    )
)
echo [✓] 依赖检查完成
echo.

:: 启动服务
echo ========================================
echo   正在启动后端服务...
echo ========================================
echo.
echo 后端地址: http://localhost:8001
echo 前端地址: http://localhost:8001/
echo.
echo 按 Ctrl+C 可以停止服务
echo.
echo ========================================
echo.

:: 延迟3秒后自动打开浏览器
start /b cmd /c "timeout /t 3 /nobreak >nul && start http://localhost:8001"

python -m uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload

:: 如果服务异常退出
echo.
echo ========================================
echo   服务已停止
echo ========================================
echo.
pause
