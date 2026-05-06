@echo off
chcp 65001 >nul
echo ========================================
echo   塔罗牌AI后端服务启动
echo ========================================
echo.

cd /d "%~dp0"

:: 检查Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到Python，请先安装Python 3.10+
    pause
    exit /b 1
)

:: 安装依赖
echo [1/3] 安装依赖...
pip install -r requirements.txt -q
if errorlevel 1 (
    echo [错误] 依赖安装失败
    pause
    exit /b 1
)

:: 检查.env
if not exist ".env" (
    echo [2/3] 创建配置文件...
    copy .env.example .env
    echo [注意] 请编辑 .env 填写 API Key
)

:: 启动服务
echo [3/3] 启动服务...
echo.
echo 服务地址: http://localhost:8000
echo API文档:  http://localhost:8000/docs
echo.
python run.py

pause
