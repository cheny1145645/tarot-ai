"""
视频采集模块

两种采集入口：
  1. 视频链接（抖音/B站等）：yt-dlp 下载 → FFmpeg 提取音频 → faster-whisper 转写
  2. 本地视频文件（MP4/MOV/AVI 等）：FFmpeg 提取音频 → faster-whisper 转写（不需要 yt-dlp）

依赖：
  - yt-dlp:         视频链接下载（pip install yt-dlp）        [仅链接采集需要]
  - faster-whisper: 语音转写（pip install faster-whisper）    [两种模式均需要]
  - ffmpeg:         音频提取（需系统安装，PATH 可访问）          [两种模式均需要]
"""

import json
import logging
import os
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# 任务持久化目录
_BASE_DIR = Path(__file__).parent.parent.parent / "data" / "video_tasks"
_BASE_DIR.mkdir(parents=True, exist_ok=True)


# ── 任务状态管理 ──────────────────────────────────────────────────

class VideoTask:
    """单个视频采集任务的状态"""

    PENDING    = "pending"
    RUNNING    = "running"
    DONE       = "done"
    FAILED     = "failed"

    def __init__(self, task_id: str, url: str, title: str = ""):
        self.task_id   = task_id
        self.url       = url
        self.title     = title
        self.status    = self.PENDING
        self.progress  = ""          # 当前步骤描述
        self.transcript: str = ""    # 转写文本
        self.created_at = datetime.now().isoformat()
        self.error: str = ""

    def to_dict(self) -> Dict:
        return {
            "task_id":    self.task_id,
            "url":        self.url,
            "title":      self.title,
            "status":     self.status,
            "progress":   self.progress,
            "transcript": self.transcript,
            "created_at": self.created_at,
            "error":      self.error,
        }

    def save(self):
        path = _BASE_DIR / f"{self.task_id}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, task_id: str) -> Optional["VideoTask"]:
        path = _BASE_DIR / f"{task_id}.json"
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        obj = cls(data["task_id"], data["url"], data.get("title", ""))
        obj.status     = data.get("status", cls.PENDING)
        obj.progress   = data.get("progress", "")
        obj.transcript = data.get("transcript", "")
        obj.created_at = data.get("created_at", "")
        obj.error      = data.get("error", "")
        return obj

    @classmethod
    def list_all(cls):
        tasks = []
        for f in sorted(_BASE_DIR.glob("*.json"), reverse=True):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    tasks.append(json.load(fp))
            except Exception:
                pass
        return tasks


# ── 检测依赖可用性 ────────────────────────────────────────────────

def _check_yt_dlp() -> bool:
    try:
        result = subprocess.run(
            ["yt-dlp", "--version"],
            capture_output=True, text=True, timeout=5
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _check_ffmpeg() -> bool:
    try:
        result = subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True, text=True, timeout=5
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _check_whisper() -> bool:
    try:
        from faster_whisper import WhisperModel  # noqa: F401
        return True
    except ImportError:
        return False


def check_dependencies() -> Dict[str, bool]:
    """检查三个核心依赖是否可用"""
    return {
        "yt_dlp":         _check_yt_dlp(),
        "ffmpeg":         _check_ffmpeg(),
        "faster_whisper": _check_whisper(),
    }


def check_local_deps() -> Dict[str, bool]:
    """检查本地文件模式所需依赖（不需要 yt-dlp）"""
    return {
        "ffmpeg":         _check_ffmpeg(),
        "faster_whisper": _check_whisper(),
    }


# ── 核心采集流程 ──────────────────────────────────────────────────

def _download_video(url: str, output_dir: str, task: VideoTask) -> Optional[str]:
    """
    用 yt-dlp 下载视频，返回下载的文件路径。
    只下载视频流（不提前合并），后续用 FFmpeg 提取音频。
    """
    task.progress = "步骤 1/3 — 正在下载视频..."
    task.save()

    output_template = os.path.join(output_dir, "video.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--format", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "--output", output_template,
        "--no-warnings",
        "--quiet",
        url,
    ]
    logger.info(f"[VideoCollector] 开始下载: {url}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            logger.warning(f"[VideoCollector] yt-dlp 警告: {result.stderr[:200]}")
    except subprocess.TimeoutExpired:
        raise RuntimeError("视频下载超时（>5分钟），请检查网络或链接")

    # 找到下载的文件
    for fname in os.listdir(output_dir):
        if fname.startswith("video."):
            return os.path.join(output_dir, fname)

    raise RuntimeError("视频下载失败：未找到输出文件")


def _extract_audio(video_path: str, output_dir: str, task: VideoTask) -> str:
    """用 FFmpeg 从视频提取 MP3 音频"""
    task.progress = "步骤 2/3 — 正在提取音频..."
    task.save()

    audio_path = os.path.join(output_dir, "audio.mp3")
    cmd = [
        "ffmpeg",
        "-i", video_path,
        "-vn",                    # 不要视频流
        "-ar", "16000",           # whisper 需要 16kHz
        "-ac", "1",               # 单声道
        "-q:a", "4",              # 质量 4（中等压缩）
        "-y",                     # 覆盖已有文件
        audio_path,
    ]
    logger.info(f"[VideoCollector] 提取音频: {video_path}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            raise RuntimeError(f"FFmpeg 失败: {result.stderr[-300:]}")
    except subprocess.TimeoutExpired:
        raise RuntimeError("音频提取超时（>2分钟）")

    if not os.path.exists(audio_path):
        raise RuntimeError("音频提取失败：未生成音频文件")

    return audio_path


def _transcribe_audio(audio_path: str, task: VideoTask) -> str:
    """
    用 faster-whisper 进行语音转写
    默认使用 small 模型（本地，约 450MB）
    语言自动检测（支持中文、英文等混合内容）
    如果没有 GPU 则使用 CPU，速度会慢一些
    """
    task.progress = "步骤 3/3 — 语音转写中（可能需要1-3分钟）..."
    task.save()

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise RuntimeError("未安装 faster-whisper，请运行: pip install faster-whisper")

    logger.info(f"[VideoCollector] 开始转写: {audio_path}")

    # 尝试 GPU，失败回退到 CPU
    model = None
    for device, compute_type in [("cuda", "float16"), ("cpu", "int8")]:
        try:
            model = WhisperModel("small", device=device, compute_type=compute_type)
            logger.info(f"[VideoCollector] Whisper 使用设备: {device}")
            break
        except Exception as e:
            logger.info(f"[VideoCollector] {device} 不可用，尝试下一个: {e}")

    if model is None:
        raise RuntimeError("无法初始化 Whisper 模型（CUDA/CPU 均失败）")

    segments, info = model.transcribe(
        audio_path,
        language=None,           # 自动检测语言（支持中英混合）
        beam_size=3,
        vad_filter=True,         # 过滤无声片段
        vad_parameters={"min_silence_duration_ms": 500},
    )

    detected_lang = getattr(info, "language", "unknown")
    logger.info(f"[VideoCollector] 检测到语言: {detected_lang}")
    task.progress = f"步骤 3/3 — 转写中（检测到语言：{detected_lang}）..."
    task.save()

    text_parts = []
    for seg in segments:
        text_parts.append(seg.text.strip())

    transcript = "\n".join(text_parts)
    logger.info(f"[VideoCollector] 转写完成，共 {len(transcript)} 字")
    return transcript


def collect_video(url: str, task_id: str = None) -> VideoTask:
    """
    完整视频链接采集流程（同步执行）：
      下载 → 提取音频 → 语音转写

    返回完成（或失败）的 VideoTask 对象
    建议在后台线程中调用，不要在主线程阻塞
    """
    if not task_id:
        task_id = str(uuid.uuid4())[:12]

    task = VideoTask.load(task_id)
    if task is None:
        task = VideoTask(task_id, url)

    task.status = VideoTask.RUNNING
    task.save()

    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            # Step 1: 下载视频
            video_path = _download_video(url, tmpdir, task)

            # Step 2: 提取音频
            audio_path = _extract_audio(video_path, tmpdir, task)

            # Step 3: 语音转写
            transcript = _transcribe_audio(audio_path, task)

            task.transcript = transcript
            task.status = VideoTask.DONE
            task.progress = "采集完成"
            task.save()

        except Exception as e:
            logger.error(f"[VideoCollector] 任务 {task_id} 失败: {e}", exc_info=True)
            task.status = VideoTask.FAILED
            task.error = str(e)
            task.progress = "采集失败"
            task.save()

    return task


def process_local_file(local_path: str, task_id: str = None, original_name: str = "") -> VideoTask:
    """
    本地视频/音频文件采集流程（同步执行）：
      直接提取音频 → 语音转写（跳过下载步骤）

    参数：
      local_path:     本地文件绝对路径（视频文件，已保存到服务器）
      task_id:        任务 ID（外部传入或自动生成）
      original_name:  原始文件名（用于展示）

    返回完成（或失败）的 VideoTask 对象
    建议在后台线程中调用，不要在主线程阻塞
    """
    if not task_id:
        task_id = str(uuid.uuid4())[:12]

    display_url = f"[本地文件] {original_name or os.path.basename(local_path)}"
    task = VideoTask.load(task_id)
    if task is None:
        task = VideoTask(task_id, display_url, title=original_name)

    task.status = VideoTask.RUNNING
    task.progress = "步骤 1/2 — 正在提取音频..."
    task.save()

    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            # Step 1: 提取音频（本地文件跳过下载，直接从文件路径提取）
            task.progress = "步骤 1/2 — 正在提取音频..."
            task.save()
            audio_path = _extract_audio(local_path, tmpdir, task)

            # 覆盖进度（_extract_audio 内部会改 progress，把步骤号纠正）
            task.progress = "步骤 1/2 — 音频提取完成，准备转写"
            task.save()

            # Step 2: 语音转写（复用同一函数，但步骤号调整为 2/2）
            task.progress = "步骤 2/2 — 语音转写中（可能需要1-3分钟）..."
            task.save()
            # 直接调用转写，避免 _transcribe_audio 内部会把进度改成 3/3
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                raise RuntimeError("未安装 faster-whisper，请运行: pip install faster-whisper")

            model = None
            for device, compute_type in [("cuda", "float16"), ("cpu", "int8")]:
                try:
                    model = WhisperModel("small", device=device, compute_type=compute_type)
                    break
                except Exception:
                    pass

            if model is None:
                raise RuntimeError("无法初始化 Whisper 模型（CUDA/CPU 均失败）")

            segments, info = model.transcribe(
                audio_path,
                language=None,
                beam_size=3,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500},
            )
            detected_lang = getattr(info, "language", "unknown")
            task.progress = f"步骤 2/2 — 转写中（检测到语言：{detected_lang}）..."
            task.save()

            transcript = "\n".join(seg.text.strip() for seg in segments)

            task.transcript = transcript
            task.status = VideoTask.DONE
            task.progress = "采集完成"
            task.save()

        except Exception as e:
            logger.error(f"[VideoCollector] 本地文件任务 {task_id} 失败: {e}", exc_info=True)
            task.status = VideoTask.FAILED
            task.error = str(e)
            task.progress = "采集失败"
            task.save()

    return task
