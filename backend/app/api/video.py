"""
视频采集 API

两种采集入口：
  POST /api/video/submit          提交视频链接（抖音/B站等），后台异步采集
  POST /api/video/upload          上传本地视频文件，后台异步转写

其他接口：
  GET  /api/video/tasks           列出所有采集任务
  GET  /api/video/tasks/{id}      查询单个任务详情（含转写文本）
  POST /api/video/extract/{id}    对已完成的任务执行知识点提取
  GET  /api/video/pending         列出待审核的知识点记录
  GET  /api/video/pending/{id}    获取某条待审核记录的详情
  POST /api/video/approve/{id}    审核通过并入库
  POST /api/video/reject/{id}     拒绝（不入库）
  GET  /api/video/check_deps      检查系统依赖是否就绪
"""

import logging
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.core.video_collector import (
    VideoTask,
    check_dependencies,
    check_local_deps,
    collect_video,
    process_local_file,
)
from app.core.video_knowledge_extractor import (
    approve_and_ingest,
    extract_knowledge,
    get_pending_detail,
    list_pending,
    reject_pending,
)

router = APIRouter(prefix="/api/video", tags=["视频采集"])
logger = logging.getLogger(__name__)

# 上传文件的临时存放目录
_UPLOAD_DIR = Path(__file__).parent.parent.parent / "data" / "video_uploads"
_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 支持的视频/音频格式
_ALLOWED_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".flv", ".webm", ".mp3", ".m4a", ".aac", ".wav"}


# ── 请求/响应模型 ────────────────────────────────────────────────

class SubmitRequest(BaseModel):
    url: str
    auto_extract: bool = False   # 是否在采集完成后自动触发知识点提取


class ApproveRequest(BaseModel):
    selected_indices: Optional[List[int]] = None  # None = 全部入库


# ── 后台任务执行器 ────────────────────────────────────────────────

def _run_collection(url: str, task_id: str, auto_extract: bool):
    """在独立线程中执行视频链接采集（避免阻塞 FastAPI 事件循环）"""
    task = collect_video(url, task_id)
    if task.status == VideoTask.DONE and auto_extract and task.transcript:
        try:
            extract_knowledge(task.transcript, url, task.task_id)
            logger.info(f"[VideoAPI] 自动提取完成，任务: {task.task_id}")
        except Exception as e:
            logger.error(f"[VideoAPI] 自动提取失败: {e}")


def _run_local_processing(local_path: str, task_id: str, original_name: str, auto_extract: bool):
    """在独立线程中处理本地上传文件"""
    task = process_local_file(local_path, task_id, original_name)
    # 处理完成后清理上传的临时文件
    try:
        if os.path.exists(local_path):
            os.unlink(local_path)
            logger.info(f"[VideoAPI] 已清理临时文件: {local_path}")
    except Exception as e:
        logger.warning(f"[VideoAPI] 清理临时文件失败: {e}")

    if task.status == VideoTask.DONE and auto_extract and task.transcript:
        try:
            extract_knowledge(task.transcript, task.url, task.task_id)
            logger.info(f"[VideoAPI] 本地文件自动提取完成，任务: {task.task_id}")
        except Exception as e:
            logger.error(f"[VideoAPI] 本地文件自动提取失败: {e}")


# ── 接口实现 ──────────────────────────────────────────────────────

@router.get("/check_deps")
async def check_deps():
    """
    检查视频采集所需的系统依赖。

    返回两组检查结果：
    - url_deps:   链接采集需要的依赖（yt-dlp + FFmpeg + faster-whisper）
    - local_deps: 本地文件转写需要的依赖（FFmpeg + faster-whisper）
    """
    url_deps = check_dependencies()
    local_deps = check_local_deps()
    return {
        "url_ready":   all(url_deps.values()),
        "local_ready": all(local_deps.values()),
        "url_deps":    url_deps,
        "local_deps":  local_deps,
        "hint": {
            "yt_dlp":         "pip install yt-dlp",
            "ffmpeg":         "系统安装 ffmpeg（https://ffmpeg.org/download.html）",
            "faster_whisper": "pip install faster-whisper",
        },
    }


@router.post("/submit")
async def submit_video(req: SubmitRequest):
    """
    提交视频链接，立即返回任务 ID，后台异步执行采集。

    支持抖音、B站、YouTube 等 yt-dlp 支持的平台。
    注意：抖音存在反爬限制，成功率不稳定；B站和YouTube更可靠。
    """
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="视频链接不能为空")

    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="请输入完整的 HTTP/HTTPS 链接")

    # 预创建任务（pending状态），立刻返回
    task_id = str(uuid.uuid4())[:12]
    task = VideoTask(task_id, url)
    task.progress = "任务已提交，等待处理..."
    task.save()

    # 后台线程执行
    t = threading.Thread(
        target=_run_collection,
        args=(url, task_id, req.auto_extract),
        daemon=True,
    )
    t.start()

    return {
        "task_id":  task_id,
        "status":   "submitted",
        "message":  "视频采集已在后台启动，请通过列表刷新查询进度",
    }


@router.post("/upload")
async def upload_local_video(
    file: UploadFile = File(...),
    auto_extract: bool = False,
):
    """
    上传本地视频/音频文件，直接进行语音转写（不需要 yt-dlp）。

    支持格式：MP4、MOV、AVI、MKV、FLV、WebM、MP3、M4A、AAC、WAV
    文件大小建议不超过 500MB（取决于服务器磁盘空间）
    """
    # 校验文件类型
    original_name = file.filename or "unknown"
    ext = Path(original_name).suffix.lower()
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件格式 {ext}，支持：{', '.join(sorted(_ALLOWED_EXTS))}",
        )

    # 保存上传文件到临时目录
    task_id = str(uuid.uuid4())[:12]
    save_path = _UPLOAD_DIR / f"{task_id}{ext}"
    try:
        with open(save_path, "wb") as f:
            shutil.copyfileobj(file.file, f)
    finally:
        await file.close()

    file_size_mb = save_path.stat().st_size / (1024 * 1024)
    logger.info(f"[VideoAPI] 上传文件保存: {save_path}（{file_size_mb:.1f} MB）")

    # 预创建任务
    display_url = f"[本地文件] {original_name}"
    task = VideoTask(task_id, display_url, title=original_name)
    task.progress = "文件已上传，等待处理..."
    task.save()

    # 后台线程执行
    t = threading.Thread(
        target=_run_local_processing,
        args=(str(save_path), task_id, original_name, auto_extract),
        daemon=True,
    )
    t.start()

    return {
        "task_id":      task_id,
        "status":       "submitted",
        "original_name": original_name,
        "file_size_mb": round(file_size_mb, 2),
        "message":      "文件已上传，转写在后台启动，请通过列表刷新查询进度",
    }


@router.get("/tasks")
async def list_tasks():
    """列出所有视频采集任务（按时间倒序）"""
    tasks = VideoTask.list_all()
    # 不返回完整转写文本（太大），只返回摘要
    for t in tasks:
        if "transcript" in t and len(t.get("transcript", "")) > 200:
            t["transcript_preview"] = t["transcript"][:200] + "..."
            t["transcript"] = "[已省略，请通过详情接口获取]"
    return {"tasks": tasks, "total": len(tasks)}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str):
    """查询单个任务详情（包含完整转写文本）"""
    task = VideoTask.load(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    return task.to_dict()


@router.post("/extract/{task_id}")
async def trigger_extraction(task_id: str):
    """
    对已完成采集的任务手动触发知识点提取。
    提取结果保存为待审核记录，不直接入库。
    """
    task = VideoTask.load(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")

    if task.status != VideoTask.DONE:
        raise HTTPException(
            status_code=400,
            detail=f"任务尚未完成（当前状态: {task.status}），无法提取知识点",
        )

    if not task.transcript:
        raise HTTPException(status_code=400, detail="转写文本为空，无法提取")

    try:
        result = extract_knowledge(task.transcript, task.url, task_id)
        return result
    except Exception as e:
        logger.error(f"[VideoAPI] 知识点提取失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"提取失败: {e}")


@router.get("/pending")
async def list_pending_records():
    """列出所有待审核的视频知识点记录"""
    records = list_pending()
    return {"records": records, "total": len(records)}


@router.get("/pending/{pending_id}")
async def get_pending_record(pending_id: str):
    """获取某条待审核记录的完整详情（含所有知识点）"""
    data = get_pending_detail(pending_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"待审核记录不存在: {pending_id}")
    return data


@router.post("/approve/{pending_id}")
async def approve_record(pending_id: str, req: ApproveRequest):
    """
    审核通过并将知识点写入扩展知识库。

    - selected_indices: 指定要入库的条目下标（null = 全部入库）
    """
    try:
        result = approve_and_ingest(pending_id, req.selected_indices)
        return result
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"[VideoAPI] 审核入库失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"入库失败: {e}")


@router.post("/reject/{pending_id}")
async def reject_record(pending_id: str):
    """拒绝某条待审核记录（不入库）"""
    ok = reject_pending(pending_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"待审核记录不存在: {pending_id}")
    return {"status": "rejected", "id": pending_id}
