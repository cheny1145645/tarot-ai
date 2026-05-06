"""
FastAPI 应用入口
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path

from app.api import tarot
from app.api import knowledge
from app.api import video

app = FastAPI(
    title="塔罗牌AI智能解读系统",
    description="基于AI的塔罗牌解读服务",
    version="1.0.0",
)

# CORS配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(tarot.router)
app.include_router(knowledge.router)
app.include_router(video.router)

# 获取前端文件所在目录的父目录（项目根目录）
frontend_dir = Path(__file__).parent.parent.parent

# 挂载静态文件目录（如果存在）
static_dir = frontend_dir / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# 挂载整个项目根目录用于访问前端文件（仅用于开发环境）
app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/api/health")
async def api_health():
    """API 健康检查（带 /api 前缀）"""
    return {"status": "healthy", "api": "v1.0.0"}
