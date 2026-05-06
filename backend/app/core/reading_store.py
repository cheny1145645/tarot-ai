"""
解读 Session 存储与知识打分机制

功能：
  1. 每次解读完成后，保存 session（抽的牌、用了哪些知识片段、解读结果）
  2. 用户可以对解读进行打分（1-5 星）
  3. 打分高的 session 中，参与的知识片段的权重会自动提升
  4. ext_knowledge 检索时可以将权重作为加分项，让被验证过的知识排在前面

存储结构：
  data/reading_store/
    sessions/
      {session_id}.json   解读记录（含所用知识片段 ID）
    chunk_scores.json     知识片段分数字典 {chunk_key: {score_sum, count, avg}}
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).parent.parent.parent / "data" / "reading_store"
_SESSIONS_DIR = _BASE_DIR / "sessions"
_SCORES_FILE = _BASE_DIR / "chunk_scores.json"

# 单个知识片段的分数调整幅度（星级 → 权重增量，5星满分）
_STAR_WEIGHT = {1: -0.3, 2: -0.1, 3: 0.1, 4: 0.3, 5: 0.5}


def _ensure_dirs():
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    _SESSIONS_DIR.mkdir(exist_ok=True)


# ── 分数存储 ────────────────────────────────────────────────────

def _load_scores() -> Dict[str, Dict]:
    if _SCORES_FILE.exists():
        try:
            with open(_SCORES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"[ReadingStore] 加载分数文件失败: {e}")
    return {}


def _save_scores(scores: Dict[str, Dict]):
    with open(_SCORES_FILE, "w", encoding="utf-8") as f:
        json.dump(scores, f, ensure_ascii=False, indent=2)


def get_chunk_weight(chunk_key: str) -> float:
    """
    获取某个知识片段的权重加成（0.0 ~ 2.0，默认 1.0）
    chunk_key = doc_id + ":" + chunk_idx（由 ext_knowledge.search 返回的 doc_id 和 chunk_idx 拼合）
    """
    _ensure_dirs()
    scores = _load_scores()
    entry = scores.get(chunk_key)
    if not entry:
        return 1.0
    # avg_delta 范围大约 -0.3 ~ 0.5，基础 1.0 + avg_delta
    return max(0.1, 1.0 + entry.get("avg_delta", 0.0))


# ── Session 保存 ────────────────────────────────────────────────

def save_session(
    session_id: str,
    question: str,
    spread: str,
    cards: List[Dict],
    answer: str,
    used_chunks: Optional[List[Dict]] = None,
) -> None:
    """
    保存一次解读的 session

    used_chunks: 本次检索用到的知识片段列表
      每项结构: {doc_id, chunk_idx, doc_name, text(前80字)}
    """
    _ensure_dirs()
    data = {
        "session_id": session_id,
        "question": question,
        "spread": spread,
        "cards": [
            {"name": c.get("name"), "position": c.get("position"), "is_reversed": c.get("is_reversed")}
            for c in cards
        ],
        "answer_preview": answer[:200],  # 只存预览，节省空间
        "used_chunks": used_chunks or [],
        "rating": None,
        "rated_at": None,
        "created_at": datetime.now().isoformat(),
    }
    path = _SESSIONS_DIR / f"{session_id}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    logger.info(f"[ReadingStore] Session 已保存: {session_id}，知识片段: {len(used_chunks or [])} 条")


# ── 打分 ────────────────────────────────────────────────────────

def rate_session(session_id: str, stars: int) -> Dict:
    """
    对一次解读打分（1-5 星）

    返回: {success, message, chunks_updated}
    """
    _ensure_dirs()

    if stars not in range(1, 6):
        return {"success": False, "message": "stars 必须是 1-5 的整数"}

    path = _SESSIONS_DIR / f"{session_id}.json"
    if not path.exists():
        return {"success": False, "message": f"Session 不存在: {session_id}"}

    with open(path, "r", encoding="utf-8") as f:
        session = json.load(f)

    if session.get("rating") is not None:
        return {"success": False, "message": "该 session 已经打过分了"}

    # 更新 session
    session["rating"] = stars
    session["rated_at"] = datetime.now().isoformat()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(session, f, ensure_ascii=False, indent=2)

    # 更新知识片段分数
    used_chunks = session.get("used_chunks", [])
    delta = _STAR_WEIGHT.get(stars, 0.0)
    scores = _load_scores()
    chunks_updated = 0

    for chunk in used_chunks:
        key = f"{chunk.get('doc_id', '')}:{chunk.get('chunk_idx', 0)}"
        if not key.startswith(":"):  # 有效 key
            entry = scores.get(key, {"delta_sum": 0.0, "count": 0, "avg_delta": 0.0})
            entry["delta_sum"] = entry.get("delta_sum", 0.0) + delta
            entry["count"] = entry.get("count", 0) + 1
            entry["avg_delta"] = entry["delta_sum"] / entry["count"]
            scores[key] = entry
            chunks_updated += 1

    _save_scores(scores)

    # 更新内置图谱中涉及牌的置信度
    try:
        from app.core.tarot_graph import get_tarot_graph
        card_names = [c.get("name", "") for c in session.get("cards", []) if c.get("name")]
        if card_names:
            get_tarot_graph().batch_update_confidence(card_names, stars)
    except Exception as e:
        logger.warning(f"[ReadingStore] 图谱置信度更新失败: {e}")

    logger.info(
        f"[ReadingStore] 打分完成: {session_id} → {stars}星，更新了 {chunks_updated} 个知识片段权重"
    )
    return {
        "success": True,
        "message": f"已记录 {stars} 星评价",
        "chunks_updated": chunks_updated,
        "delta": delta,
    }


# ── 查询 ─────────────────────────────────────────────────────────

def get_session(session_id: str) -> Optional[Dict]:
    """获取 session 详情"""
    _ensure_dirs()
    path = _SESSIONS_DIR / f"{session_id}.json"
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_sessions(limit: int = 20) -> List[Dict]:
    """列出最近的 sessions（按时间倒序）"""
    _ensure_dirs()
    files = sorted(_SESSIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    result = []
    for f in files[:limit]:
        try:
            with open(f, "r", encoding="utf-8") as fp:
                s = json.load(fp)
                result.append({
                    "session_id": s["session_id"],
                    "question": s["question"],
                    "spread": s["spread"],
                    "rating": s.get("rating"),
                    "created_at": s.get("created_at"),
                    "cards": s.get("cards", []),
                })
        except Exception:
            pass
    return result


def get_score_stats() -> Dict:
    """获取知识打分统计"""
    _ensure_dirs()
    scores = _load_scores()
    if not scores:
        return {"total_chunks_scored": 0, "high_quality_chunks": 0, "low_quality_chunks": 0}

    high = sum(1 for v in scores.values() if v.get("avg_delta", 0) > 0.2)
    low = sum(1 for v in scores.values() if v.get("avg_delta", 0) < -0.1)
    return {
        "total_chunks_scored": len(scores),
        "high_quality_chunks": high,
        "low_quality_chunks": low,
    }
