"""
扩展知识库 API
提供文档上传、列表、删除、检索、图谱查询接口

所有接口都操作独立的扩展知识库（ext_knowledge），
绝对不会修改内置 tarot_knowledge 数据。
"""

import logging
import os
import tempfile
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.core.ext_knowledge import ext_kb
from app.core.tarot_graph import get_tarot_graph

router = APIRouter(prefix="/api/knowledge", tags=["扩展知识库"])
logger = logging.getLogger(__name__)

# 允许的文件类型
_ALLOWED_TYPES = {".pdf", ".docx", ".doc"}
# 单文件最大 50MB
_MAX_SIZE_MB = 50


# ── 响应模型 ────────────────────────────────────────────────────

class DocMeta(BaseModel):
    id: str
    name: str
    file_type: str
    upload_time: str
    char_count: int
    chunk_count: int
    triple_count: int


class SearchResult(BaseModel):
    score: float
    text: str
    doc_name: str
    doc_id: str
    graph_context: str


class GraphEdge(BaseModel):
    from_entity: str
    relation: str
    to_entity: str
    source: str


# ── 上传文档 ─────────────────────────────────────────────────────

@router.post("/upload", response_model=DocMeta)
async def upload_document(
    file: UploadFile = File(...),
    display_name: Optional[str] = Form(None),
):
    """
    上传并解析文档（PDF / DOCX / DOC）

    流程：
      1. 校验文件类型与大小
      2. 写入临时文件
      3. 调用 ext_kb.ingest_document()
      4. 删除临时文件，返回元数据
    """
    # 校验扩展名
    filename = file.filename or "unknown"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _ALLOWED_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型 '{ext}'，仅支持: {', '.join(_ALLOWED_TYPES)}",
        )

    # 读取内容
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > _MAX_SIZE_MB:
        raise HTTPException(
            status_code=413,
            detail=f"文件过大 ({size_mb:.1f}MB)，最大允许 {_MAX_SIZE_MB}MB",
        )

    # 写临时文件（保留后缀，确保解析器能识别格式）
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(content)
            tmp_path = tmp.name

        name = display_name or filename
        meta = ext_kb.ingest_document(tmp_path, display_name=name)
        return DocMeta(**meta)

    except (ValueError, RuntimeError) as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"[KB] 上传失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"处理失败: {e}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


# ── 文档列表 ─────────────────────────────────────────────────────

@router.get("/documents", response_model=List[DocMeta])
async def list_documents():
    """获取所有已导入文档的元信息"""
    return [DocMeta(**d) for d in ext_kb.list_documents()]


# ── 删除文档 ─────────────────────────────────────────────────────

@router.delete("/documents/{doc_id}")
async def delete_document(doc_id: str, rebuild_graph: bool = False):
    """
    删除指定文档

    - rebuild_graph=false（默认）：仅删除文档数据，合并图保留该文档节点
      （下次重启或手动重建时才清除）
    - rebuild_graph=true：删除后立即重建合并图（较慢，彻底清除）
    """
    ok = ext_kb.delete_document(doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"文档不存在: {doc_id}")

    if rebuild_graph:
        ext_kb.rebuild_merged_graph()
        return {"status": "deleted", "graph_rebuilt": True}

    return {"status": "deleted", "graph_rebuilt": False}


# ── 检索接口 ─────────────────────────────────────────────────────

class SearchRequest(BaseModel):
    query: str
    top_k: int = 5
    use_graph: bool = True


@router.post("/search", response_model=List[SearchResult])
async def search_knowledge(req: SearchRequest):
    """
    检索扩展知识库

    - 关键词匹配（BM25-like）
    - 知识图谱增强（为每条结果附加图上下文）
    """
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="查询不能为空")

    results = ext_kb.search(req.query, top_k=req.top_k, use_graph=req.use_graph)
    return [
        SearchResult(
            score=float(r.get("rrf_score") or r.get("score") or 0.0),
            text=r["text"],
            doc_name=r["doc_name"],
            doc_id=r["doc_id"],
            graph_context=r.get("graph_context", ""),
        )
        for r in results
    ]


# ── 图谱查询 ─────────────────────────────────────────────────────

@router.get("/graph/{entity}")
async def query_graph(entity: str, depth: int = 2):
    """
    查询知识图谱中某个实体的关联信息

    返回以 entity 为中心，depth 跳以内的所有边
    """
    if depth > 3:
        depth = 3  # 防止过深遍历

    edges = ext_kb.search_graph(entity, depth=depth)
    return {
        "entity": entity,
        "depth": depth,
        "edges": [
            {
                "from": e["from"],
                "relation": e["relation"],
                "to": e["to"],
                "source": e.get("source", ""),
            }
            for e in edges
        ],
    }



# ── 统计接口 ─────────────────────────────────────────────────────

@router.get("/stats")
async def get_stats():
    """获取知识库统计信息"""
    stats = ext_kb.get_stats()
    # 附加向量索引状态
    try:
        from app.core.vector_store import get_collection_size
        from app.core.ext_knowledge import _VEC_COLLECTION
        stats["vector_index_size"] = get_collection_size(_VEC_COLLECTION)
    except Exception:
        stats["vector_index_size"] = -1  # 不可用
    return stats


# ── 向量索引管理 ──────────────────────────────────────────────────

@router.post("/vector/rebuild")
async def rebuild_vector_index():
    """
    重建全量向量索引（对所有已入库文档重新生成向量）。
    
    使用场景：
    - 首次启动向量功能（旧文档没有向量）
    - Ollama 模型变更后希望用新模型重建
    - 向量文件损坏时
    
    注意：此操作较慢（每个 chunk 调用一次 Ollama），文档较多时请耐心等待。
    """
    try:
        from app.core.vector_store import (
            add_texts as _vec_add,
            remove_by_filter as _vec_remove,
            _VECTORS_DIR,
            _VEC_COLLECTION,
        )
        from app.core.ext_knowledge import _DOCS_DIR, _VEC_COLLECTION as _coll
        import json as _json
        from pathlib import Path as _Path

        # 先清空旧索引
        npy = _VECTORS_DIR / f"{_coll}.npy"
        meta = _VECTORS_DIR / f"{_coll}.json"
        if npy.exists():
            npy.unlink()
        if meta.exists():
            meta.unlink()

        docs = ext_kb.list_documents()
        total_chunks = 0
        failed_docs = []

        for doc_meta in docs:
            doc_file = _DOCS_DIR / f"{doc_meta['id']}.json"
            if not doc_file.exists():
                continue
            with open(doc_file, "r", encoding="utf-8") as f:
                doc_data = _json.load(f)

            chunks = doc_data.get("chunks", [])
            if not chunks:
                continue

            chunk_metas = [
                {
                    "doc_id": doc_meta["id"],
                    "doc_name": doc_meta["name"],
                    "chunk_idx": i,
                    "text": c,
                    "graph_context": "",
                }
                for i, c in enumerate(chunks)
            ]
            ok = _vec_add(_coll, chunks, chunk_metas)
            if ok:
                total_chunks += len(chunks)
            else:
                failed_docs.append(doc_meta["name"])
                break  # Ollama 不可达，终止

        if failed_docs:
            return {
                "status": "partial",
                "total_chunks": total_chunks,
                "message": "Ollama 不可达，向量重建中断。请确认 Ollama 已运行后重试。",
            }

        return {
            "status": "ok",
            "total_chunks": total_chunks,
            "doc_count": len(docs),
        }

    except Exception as e:
        logger.error(f"[KB] 向量重建失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))



@router.get("/graph/builtin/stats")
async def get_builtin_graph_stats():
    """获取内置塔罗图谱统计（节点数、边数、平均置信度）"""
    return get_tarot_graph().get_stats()


@router.get("/graph/builtin/card/{card_name}")
async def get_card_graph_info(card_name: str, top_k: int = 6):
    """
    获取某张牌在内置图谱中的邻居关系与置信度
    
    - top_k: 返回关联最强的几条边
    """
    graph = get_tarot_graph()
    node = graph.get_node_info(card_name)
    if not node:
        raise HTTPException(status_code=404, detail=f"图谱中不存在该牌: {card_name}")
    
    neighbors = graph.get_neighbors(card_name, top_k=top_k)
    return {
        "card": card_name,
        "node": node,
        "neighbors": neighbors,
        "graph_context": graph.get_card_graph_context(card_name),
    }


@router.get("/graph/builtin/confidence")
async def get_confidence_ranking(top: int = 20, bottom: int = 10):
    """
    获取置信度排行：最高和最低的牌
    """
    graph = get_tarot_graph()
    nodes = graph.get_all_nodes()
    sorted_by_conf = sorted(nodes.items(), key=lambda x: x[1].get("confidence", 3.0), reverse=True)
    return {
        "highest": [
            {"name": n, "confidence": info["confidence"], "themes": info.get("themes", [])}
            for n, info in sorted_by_conf[:top]
        ],
        "lowest": [
            {"name": n, "confidence": info["confidence"], "themes": info.get("themes", [])}
            for n, info in sorted_by_conf[-bottom:]
        ],
    }


@router.get("/graph/builtin/all_nodes")
async def get_all_graph_nodes():
    """获取图谱所有节点（含置信度，用于前端可视化）"""
    graph = get_tarot_graph()
    nodes = graph.get_all_nodes()
    return {
        "nodes": [
            {"name": k, **v}
            for k, v in nodes.items()
        ],
        "total": len(nodes),
    }
