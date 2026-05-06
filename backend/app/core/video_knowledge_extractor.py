"""
视频知识点提取器

把视频转写文本 → LLM过滤 → 结构化知识点 → 写入扩展知识库

流程：
  1. 判断转写文本是否与塔罗牌相关（过滤无关视频）
  2. 按段落分块（500字/块）
  3. LLM提取每块中的知识点（结构化JSON）
  4. 构建"虚拟文档"写入 ext_kb（复用现有入库逻辑）
"""

import json
import logging
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.core.llm_client import llm_client
from app.core.ext_knowledge import ext_kb
from app.core.doc_parser import KnowledgeGraph, chunk_text, extract_triples

logger = logging.getLogger(__name__)

# 任务产出的知识条目存储目录（待审核）
_PENDING_DIR = Path(__file__).parent.parent.parent / "data" / "video_pending"
_PENDING_DIR.mkdir(parents=True, exist_ok=True)


# ── Prompt 定义 ───────────────────────────────────────────────────

_RELEVANCE_PROMPT = """判断以下文字是否包含塔罗牌相关知识内容（塔罗牌牌义、解读方法、牌阵用法、元素体系、星座对应等）。

文字内容：
{text}

只回答 yes 或 no，不要解释。"""


_EXTRACT_PROMPT = """你是一位塔罗牌知识整理专家。从以下视频转写文字中提取塔罗牌相关知识点，整理成结构化格式。

转写文字：
{chunk}

要求：
1. 只提取明确的塔罗牌知识（牌义、位置含义、解读方法、元素/数字/星座含义等）
2. 过滤掉：广告词、无关闲聊、模糊不清的内容、主播个人故事（除非直接说明牌义）
3. 每条知识点格式：{{"card": "牌名（若无则填null）", "topic": "知识类型", "content": "具体内容", "confidence": "high/medium/low"}}
4. confidence说明：high=权威明确，medium=合理推断，low=模糊/存疑

只返回JSON数组，不要其他内容：
[
  {{"card": "...", "topic": "...", "content": "...", "confidence": "..."}},
  ...
]

如果没有有效知识点，返回空数组 []"""


# ── 核心处理函数 ──────────────────────────────────────────────────

def _is_tarot_relevant(text: str) -> bool:
    """用 LLM 判断文字是否与塔罗牌相关"""
    # 快速关键词预检，避免浪费 LLM 调用
    TAROT_KEYWORDS = [
        "塔罗", "tarot", "大阿", "小阿", "权杖", "圣杯", "宝剑", "星币", "金币",
        "愚人", "魔术师", "女祭司", "皇后", "皇帝", "教皇", "恋人", "战车",
        "力量", "隐士", "命运", "正义", "吊人", "死神", "节制", "恶魔", "高塔",
        "星星", "月亮", "太阳", "审判", "世界", "牌阵", "逆位", "正位",
    ]
    text_lower = text.lower()
    hits = sum(1 for kw in TAROT_KEYWORDS if kw in text_lower)
    if hits < 2:
        logger.info("[VideoExtractor] 关键词预检不足，判定为非塔罗内容")
        return False

    # LLM 二次确认
    try:
        prompt = _RELEVANCE_PROMPT.format(text=text[:800])
        answer, _ = llm_client.chat(prompt, "你只回答yes或no。")
        return "yes" in answer.lower()
    except Exception as e:
        logger.warning(f"[VideoExtractor] 相关性判断失败，默认通过: {e}")
        return True


def _extract_knowledge_from_chunk(chunk: str) -> List[Dict]:
    """从单个文本块中提取知识点，返回知识点列表"""
    try:
        prompt = _EXTRACT_PROMPT.format(chunk=chunk)
        answer, _ = llm_client.chat(prompt, "只返回JSON，不要其他内容。")

        # 提取 JSON 数组
        match = re.search(r'\[.*\]', answer, re.DOTALL)
        if not match:
            logger.debug(f"[VideoExtractor] 未找到JSON数组，原始回复: {answer[:100]}")
            return []

        items = json.loads(match.group())
        if not isinstance(items, list):
            return []

        # 过滤掉低置信度和内容为空的条目
        valid = []
        for item in items:
            if not isinstance(item, dict):
                continue
            content = item.get("content", "").strip()
            if len(content) < 10:  # 过短的条目丢弃
                continue
            if item.get("confidence") == "low":  # 存疑内容跳过
                continue
            valid.append({
                "card":       item.get("card"),
                "topic":      item.get("topic", "综合解读"),
                "content":    content,
                "confidence": item.get("confidence", "medium"),
            })

        return valid

    except (json.JSONDecodeError, Exception) as e:
        logger.warning(f"[VideoExtractor] 知识点提取失败: {e}")
        return []


def extract_knowledge(transcript: str, video_url: str, task_id: str) -> Dict:
    """
    从视频转写文本中提取知识点，保存为待审核条目。

    返回待审核记录的摘要。
    """
    # Step 1: 相关性过滤
    if not _is_tarot_relevant(transcript):
        return {
            "status":  "skipped",
            "reason":  "视频内容与塔罗牌无关，已跳过",
            "items":   [],
        }

    # Step 2: 分块
    chunks = chunk_text(transcript, chunk_size=500, overlap=100)
    logger.info(f"[VideoExtractor] 分 {len(chunks)} 块处理，来源: {video_url}")

    # Step 3: 逐块提取
    all_items: List[Dict] = []
    for i, chunk in enumerate(chunks):
        logger.debug(f"[VideoExtractor] 处理第 {i+1}/{len(chunks)} 块")
        items = _extract_knowledge_from_chunk(chunk)
        all_items.extend(items)

    if not all_items:
        return {
            "status":  "empty",
            "reason":  "未提取到有效知识点",
            "items":   [],
        }

    # Step 4: 保存待审核记录
    pending_id = str(uuid.uuid4())[:12]
    pending_data = {
        "id":          pending_id,
        "task_id":     task_id,
        "video_url":   video_url,
        "created_at":  datetime.now().isoformat(),
        "status":      "pending",     # pending / approved / rejected
        "item_count":  len(all_items),
        "items":       all_items,
    }

    pending_path = _PENDING_DIR / f"{pending_id}.json"
    with open(pending_path, "w", encoding="utf-8") as f:
        json.dump(pending_data, f, ensure_ascii=False, indent=2)

    logger.info(f"[VideoExtractor] 保存待审核记录 {pending_id}，共 {len(all_items)} 条")

    return {
        "status":     "pending_review",
        "pending_id": pending_id,
        "item_count": len(all_items),
        "items":      all_items,
    }


# ── 审核入库 ──────────────────────────────────────────────────────

def approve_and_ingest(pending_id: str, selected_indices: Optional[List[int]] = None) -> Dict:
    """
    审核通过并将知识点写入扩展知识库。

    selected_indices: 指定要入库的条目下标（None = 全部入库）
    """
    pending_path = _PENDING_DIR / f"{pending_id}.json"
    if not pending_path.exists():
        raise FileNotFoundError(f"待审核记录不存在: {pending_id}")

    with open(pending_path, "r", encoding="utf-8") as f:
        pending_data = json.load(f)

    all_items = pending_data["items"]

    if selected_indices is not None:
        items_to_ingest = [all_items[i] for i in selected_indices if 0 <= i < len(all_items)]
    else:
        items_to_ingest = all_items

    if not items_to_ingest:
        return {"status": "empty", "ingested": 0}

    # 构建"虚拟文档"文本（将知识点拼合成可分块的文本）
    doc_lines = [f"来源：{pending_data['video_url']}", ""]
    for item in items_to_ingest:
        card_prefix = f"【{item['card']}】" if item.get("card") else ""
        doc_lines.append(f"{card_prefix}{item['topic']}：{item['content']}")
        doc_lines.append("")

    virtual_doc_text = "\n".join(doc_lines)

    # 写入临时文本文件，复用 ext_kb.ingest_document() 的分块+图谱逻辑
    import tempfile
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", encoding="utf-8", delete=False
    ) as tmp:
        tmp.write(virtual_doc_text)
        tmp_path = tmp.name

    try:
        display_name = f"视频知识 [{pending_id}]"
        meta = _ingest_text_document(tmp_path, display_name, virtual_doc_text)
    finally:
        import os
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

    # 更新待审核记录状态
    pending_data["status"] = "approved"
    pending_data["ingested_count"] = len(items_to_ingest)
    with open(pending_path, "w", encoding="utf-8") as f:
        json.dump(pending_data, f, ensure_ascii=False, indent=2)

    return {
        "status":    "ingested",
        "ingested":  len(items_to_ingest),
        "doc_meta":  meta,
    }


def _ingest_text_document(file_path: str, display_name: str, raw_text: str) -> Dict:
    """
    将纯文本内容写入扩展知识库（绕过文件类型检测，直接注入）
    复用 ext_kb 的分块、三元组提取、索引逻辑
    """
    import os
    import json as _json
    from datetime import datetime as _dt

    doc_id = str(uuid.uuid4())[:12]

    # 分块
    chunks = chunk_text(raw_text, chunk_size=400, overlap=80)

    # 提取三元组
    graph = KnowledgeGraph()
    all_triples = []
    for chunk in chunks:
        triples = extract_triples(chunk)
        for t in triples:
            graph.add_triple(t["subject"], t["relation"], t["object"], t["source"])
        all_triples.extend(triples)

    # 写入文档数据（直接访问 ext_kb 的私有目录）
    from app.core.ext_knowledge import _DOCS_DIR, _GRAPHS_DIR

    doc_data = {
        "id":          doc_id,
        "name":        display_name,
        "file_type":   "video",
        "upload_time": _dt.now().isoformat(),
        "char_count":  len(raw_text),
        "chunk_count": len(chunks),
        "triple_count": len(all_triples),
        "chunks":      chunks,
    }
    with open(_DOCS_DIR / f"{doc_id}.json", "w", encoding="utf-8") as f:
        _json.dump(doc_data, f, ensure_ascii=False)

    with open(_GRAPHS_DIR / f"{doc_id}.json", "w", encoding="utf-8") as f:
        _json.dump(graph.to_dict(), f, ensure_ascii=False)

    # 增量合并到全局图并更新索引（通过 ext_kb 公开方法）
    for subj, edges in graph.adj.items():
        for edge in edges:
            ext_kb._merged_graph.add_triple(
                subj, edge["relation"], edge["target"], edge.get("source", "")
            )
    ext_kb._save_merged_graph()

    meta = {
        "id":           doc_id,
        "name":         display_name,
        "file_type":    "video",
        "upload_time":  doc_data["upload_time"],
        "char_count":   len(raw_text),
        "chunk_count":  len(chunks),
        "triple_count": len(all_triples),
    }
    ext_kb._index.append(meta)
    ext_kb._save_index()

    # 向量索引（降级安全）
    try:
        from app.core.vector_store import add_texts as _vec_add
        from app.core.ext_knowledge import _VEC_COLLECTION
        chunk_metas = [
            {
                "doc_id": doc_id,
                "doc_name": display_name,
                "chunk_idx": i,
                "text": chunk,
                "graph_context": "",
            }
            for i, chunk in enumerate(chunks)
        ]
        _vec_add(_VEC_COLLECTION, chunks, chunk_metas)
    except Exception as e:
        logger.debug(f"[VideoExtractor] 向量索引跳过: {e}")

    logger.info(f"[VideoExtractor] 入库完成: {display_name}，{len(chunks)} 块，{len(all_triples)} 三元组")
    return meta


# ── 待审核记录管理 ────────────────────────────────────────────────

def list_pending() -> List[Dict]:
    """列出所有待审核的视频知识记录"""
    records = []
    for f in sorted(_PENDING_DIR.glob("*.json"), reverse=True):
        try:
            with open(f, "r", encoding="utf-8") as fp:
                data = json.load(fp)
            # 不返回 items 列表（避免数据量过大），只返回摘要
            records.append({
                "id":          data["id"],
                "task_id":     data.get("task_id", ""),
                "video_url":   data.get("video_url", ""),
                "created_at":  data.get("created_at", ""),
                "status":      data.get("status", "pending"),
                "item_count":  data.get("item_count", 0),
            })
        except Exception:
            pass
    return records


def get_pending_detail(pending_id: str) -> Optional[Dict]:
    """获取某条待审核记录的完整内容（含所有知识点）"""
    path = _PENDING_DIR / f"{pending_id}.json"
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def reject_pending(pending_id: str) -> bool:
    """标记为已拒绝（不入库）"""
    path = _PENDING_DIR / f"{pending_id}.json"
    if not path.exists():
        return False
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["status"] = "rejected"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return True
