"""
扩展知识库 —— 用户自定义导入的文档知识

隔离原则（防止污染内置知识库）：
  - 内置知识：tarot_knowledge.TarotKnowledgeBase（只读，不可修改）
  - 扩展知识：本模块管理，存储在 data/ext_knowledge/ 目录
  - 两层通过 ExtendedKnowledgeBase.search() 统一对外提供检索

存储结构：
  data/ext_knowledge/
    index.json          文档清单（id, name, type, chunk_count, triple_count, upload_time）
    docs/
      {doc_id}.json     文档元数据 + 分块文本
    graphs/
      {doc_id}.json     该文档的知识图谱（邻接表）
    graph_merged.json   所有文档的合并图（增量更新）
"""

import re
import json
import logging
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.core.doc_parser import (
    KnowledgeGraph,
    chunk_text,
    extract_text,
    extract_triples,
)

logger = logging.getLogger(__name__)

# 向量检索集合名称
_VEC_COLLECTION = "ext_knowledge"


def _rrf_fusion(
    bm25_hits: List[Dict],
    vec_hits: Optional[List[Dict]],
    top_k: int,
    k: int = 60,
) -> List[Dict]:
    """
    Reciprocal Rank Fusion (RRF) 融合 BM25 与向量检索结果。
    
    vec_hits 为 None 时（向量不可用），直接返回 bm25_hits[:top_k]。
    chunk_key = doc_id + ":" + chunk_idx，用于去重与排名融合。
    """
    if vec_hits is None:
        return bm25_hits[:top_k]

    # 建立 chunk_key -> hit 映射
    all_hits: Dict[str, Dict] = {}

    def key_of(h: Dict) -> str:
        return f"{h.get('doc_id', '')}:{h.get('chunk_idx', 0)}"

    rrf_scores: Dict[str, float] = {}

    # BM25 排名贡献
    for rank, hit in enumerate(bm25_hits):
        ck = key_of(hit)
        rrf_scores[ck] = rrf_scores.get(ck, 0.0) + 1.0 / (k + rank + 1)
        if ck not in all_hits:
            all_hits[ck] = hit

    # 向量排名贡献（vec_hits 里的元数据结构与 bm25_hits 保持一致）
    for rank, vh in enumerate(vec_hits):
        ck = key_of(vh)
        rrf_scores[ck] = rrf_scores.get(ck, 0.0) + 1.0 / (k + rank + 1)
        if ck not in all_hits:
            # vec_hits 里可能没有 score/text 等字段，补全
            all_hits[ck] = {
                "score": vh.get("_vec_score", 0.0),
                "text": vh.get("text", ""),
                "doc_name": vh.get("doc_name", ""),
                "doc_id": vh.get("doc_id", ""),
                "chunk_idx": vh.get("chunk_idx", 0),
                "graph_context": vh.get("graph_context", ""),
            }
        else:
            # 如果 BM25 已经命中，附上向量分供参考
            all_hits[ck]["_vec_score"] = vh.get("_vec_score", 0.0)

    sorted_keys = sorted(rrf_scores, key=lambda x: rrf_scores[x], reverse=True)
    fused = []
    for ck in sorted_keys[:top_k]:
        item = dict(all_hits[ck])
        item["rrf_score"] = rrf_scores[ck]
        fused.append(item)

    return fused

# 数据目录
_BASE_DIR = Path(__file__).parent.parent.parent / "data" / "ext_knowledge"
_DOCS_DIR = _BASE_DIR / "docs"
_GRAPHS_DIR = _BASE_DIR / "graphs"
_INDEX_FILE = _BASE_DIR / "index.json"
_MERGED_GRAPH_FILE = _BASE_DIR / "graph_merged.json"


def _ensure_dirs():
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    _DOCS_DIR.mkdir(exist_ok=True)
    _GRAPHS_DIR.mkdir(exist_ok=True)


class ExtendedKnowledgeBase:
    """
    扩展知识库
    职责：
      1. 导入文档 → 提取文本 → 分块 → 提取三元组 → 构建图
      2. 检索：关键词 BM25-like 匹配 + 图遍历增强
      3. 清单管理：列举、删除文档
    注意：绝对不修改 tarot_knowledge.py 中的任何数据
    """

    def __init__(self):
        _ensure_dirs()
        self._index: List[Dict] = []
        self._merged_graph: KnowledgeGraph = KnowledgeGraph()
        self._load_index()
        self._load_merged_graph()

    # ── 索引 ────────────────────────────────────────────────────

    def _load_index(self):
        if _INDEX_FILE.exists():
            try:
                with open(_INDEX_FILE, "r", encoding="utf-8") as f:
                    self._index = json.load(f)
            except Exception as e:
                logger.warning(f"[ExtKB] 加载索引失败: {e}")
                self._index = []
        else:
            self._index = []

    def _save_index(self):
        with open(_INDEX_FILE, "w", encoding="utf-8") as f:
            json.dump(self._index, f, ensure_ascii=False, indent=2)

    def _load_merged_graph(self):
        if _MERGED_GRAPH_FILE.exists():
            try:
                with open(_MERGED_GRAPH_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._merged_graph = KnowledgeGraph.from_dict(data)
                logger.info(f"[ExtKB] 已加载合并图: {len(self._merged_graph.adj)} 节点")
            except Exception as e:
                logger.warning(f"[ExtKB] 加载合并图失败: {e}")
                self._merged_graph = KnowledgeGraph()

    def _save_merged_graph(self):
        with open(_MERGED_GRAPH_FILE, "w", encoding="utf-8") as f:
            json.dump(self._merged_graph.to_dict(), f, ensure_ascii=False)

    # ── 导入 ────────────────────────────────────────────────────

    def ingest_document(
        self, file_path: str, display_name: Optional[str] = None
    ) -> Dict:
        """
        导入一个文档（PDF / DOCX）

        流程：
          1. 提取全文
          2. 分块（保留语义边界）
          3. 对每块提取知识图谱三元组
          4. 存储分块文本 + 图，更新索引 + 合并图

        返回文档信息 dict
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"文件不存在: {file_path}")

        doc_id = str(uuid.uuid4())[:12]
        name = display_name or path.name
        file_type = path.suffix.lower().lstrip(".")

        logger.info(f"[ExtKB] 开始导入: {name} ({file_type})")

        # 1. 提取文本
        try:
            raw_text = extract_text(str(path))
        except ImportError as e:
            raise RuntimeError(f"缺少依赖: {e}")
        except Exception as e:
            raise RuntimeError(f"文本提取失败: {e}")

        if not raw_text.strip():
            raise ValueError("文档内容为空，无法导入")

        # 2. 分块
        chunks = chunk_text(raw_text, chunk_size=400, overlap=80)
        logger.info(f"[ExtKB] 分块完成: {len(chunks)} 块")

        # 3. 提取知识图谱三元组
        graph = KnowledgeGraph()
        all_triples = []
        for chunk in chunks:
            triples = extract_triples(chunk)
            for t in triples:
                graph.add_triple(t["subject"], t["relation"], t["object"], t["source"])
            all_triples.extend(triples)
        logger.info(f"[ExtKB] 提取三元组: {len(all_triples)} 条")

        # 4. 存储文档数据
        doc_data = {
            "id": doc_id,
            "name": name,
            "file_type": file_type,
            "upload_time": datetime.now().isoformat(),
            "char_count": len(raw_text),
            "chunk_count": len(chunks),
            "triple_count": len(all_triples),
            "chunks": chunks,
        }
        with open(_DOCS_DIR / f"{doc_id}.json", "w", encoding="utf-8") as f:
            json.dump(doc_data, f, ensure_ascii=False)

        # 存储该文档的图
        with open(_GRAPHS_DIR / f"{doc_id}.json", "w", encoding="utf-8") as f:
            json.dump(graph.to_dict(), f, ensure_ascii=False)

        # 5. 增量合并到全局图
        for subj, edges in graph.adj.items():
            for edge in edges:
                self._merged_graph.add_triple(
                    subj, edge["relation"], edge["target"], edge.get("source", "")
                )
        self._save_merged_graph()

        # 5b. 写入向量索引（异步降级：失败不阻断导入）
        try:
            from app.core.vector_store import add_texts as _vec_add
            chunk_metas = [
                {
                    "doc_id": doc_id,
                    "doc_name": name,
                    "chunk_idx": i,
                    "text": chunk,
                    "graph_context": "",
                }
                for i, chunk in enumerate(chunks)
            ]
            ok = _vec_add(_VEC_COLLECTION, chunks, chunk_metas)
            if ok:
                logger.info(f"[ExtKB] 向量索引写入成功: {len(chunks)} 块")
            else:
                logger.info("[ExtKB] 向量索引写入跳过（Ollama 未运行），将使用 BM25")
        except Exception as e:
            logger.warning(f"[ExtKB] 向量索引写入异常（已降级）: {e}")

        # 6. 更新索引
        meta = {
            "id": doc_id,
            "name": name,
            "file_type": file_type,
            "upload_time": doc_data["upload_time"],
            "char_count": len(raw_text),
            "chunk_count": len(chunks),
            "triple_count": len(all_triples),
        }
        self._index.append(meta)
        self._save_index()

        logger.info(f"[ExtKB] 导入完成: {name} → {doc_id}")
        return meta

    # ── 查询 ────────────────────────────────────────────────────

    def search(
        self, query: str, top_k: int = 5, use_graph: bool = True
    ) -> List[Dict]:
        """
        混合检索：向量语义召回 + BM25 关键词召回 → RRF 融合排序。

        向量召回不可用（Ollama 未运行 / 向量库为空）时自动降级为纯 BM25。
        返回 List[{score, text, doc_name, doc_id, graph_context}]
        """
        if not self._index:
            return []

        keywords = list(set(re.findall(r"[\u4e00-\u9fff]{2,6}|[a-zA-Z]{3,}", query)))

        # ── BM25 召回 ──────────────────────────────────────────────
        bm25_results = []
        for meta in self._index:
            doc_file = _DOCS_DIR / f"{meta['id']}.json"
            if not doc_file.exists():
                continue
            with open(doc_file, "r", encoding="utf-8") as f:
                doc_data = json.load(f)

            for i, chunk in enumerate(doc_data.get("chunks", [])):
                score = _bm25_score(chunk, keywords)
                if score > 0:
                    bm25_results.append({
                        "score": score,
                        "text": chunk,
                        "doc_name": meta["name"],
                        "doc_id": meta["id"],
                        "chunk_idx": i,
                        "graph_context": "",
                    })

        bm25_results.sort(key=lambda x: x["score"], reverse=True)
        bm25_top = bm25_results[: top_k * 3]  # 多取一些供 RRF 使用

        # ── 向量召回 ───────────────────────────────────────────────
        vec_results: Optional[List[Dict]] = None
        try:
            from app.core.vector_store import cosine_search as _vec_search, get_collection_size
            if get_collection_size(_VEC_COLLECTION) > 0:
                raw_vec = _vec_search(query, _VEC_COLLECTION, top_k=top_k * 3)
                if raw_vec is not None:
                    # 字段对齐：vector_store 返回的 meta 结构已经和 bm25 一致
                    vec_results = raw_vec
        except Exception as e:
            logger.debug(f"[ExtKB] 向量召回跳过: {e}")

        # ── RRF 融合 ────────────────────────────────────────────────
        results = _rrf_fusion(bm25_top, vec_results, top_k=top_k)

        # ── 知识图谱增强 ─────────────────────────────────────────────
        if use_graph and results:
            for r in results:
                entities = re.findall(r"[\u4e00-\u9fff]{2,8}", r["text"])[:5]
                graph_parts = []
                seen_graph = set()
                for ent in entities:
                    for edge in self._merged_graph.query(ent, depth=1):
                        key = (edge["from"], edge["relation"], edge["to"])
                        if key not in seen_graph:
                            seen_graph.add(key)
                            graph_parts.append(
                                f"{edge['from']} {edge['relation']} {edge['to']}"
                            )
                if graph_parts:
                    r["graph_context"] = "；".join(graph_parts[:6])

        return results

    def search_graph(self, entity: str, depth: int = 2) -> List[Dict]:
        """直接查询知识图谱"""
        return self._merged_graph.query(entity, depth=depth)

    # ── 管理 ────────────────────────────────────────────────────

    def list_documents(self) -> List[Dict]:
        """返回所有已导入文档的元信息"""
        return list(self._index)

    def delete_document(self, doc_id: str) -> bool:
        """
        删除一个文档及其图谱数据
        注意：合并图不做单文档回退（成本太高），只删本文档数据
        如需完全清除图影响，调用 rebuild_merged_graph()
        """
        # 从索引移除
        before = len(self._index)
        self._index = [d for d in self._index if d["id"] != doc_id]
        if len(self._index) == before:
            return False  # 未找到

        self._save_index()

        # 删除文件
        for f in [_DOCS_DIR / f"{doc_id}.json", _GRAPHS_DIR / f"{doc_id}.json"]:
            if f.exists():
                f.unlink()

        # 删除向量索引
        try:
            from app.core.vector_store import remove_by_filter as _vec_remove
            removed = _vec_remove(_VEC_COLLECTION, "doc_id", doc_id)
            if removed > 0:
                logger.info(f"[ExtKB] 向量索引已删除 {removed} 条 (doc_id={doc_id})")
        except Exception as e:
            logger.debug(f"[ExtKB] 向量索引删除跳过: {e}")

        logger.info(f"[ExtKB] 已删除文档: {doc_id}")
        return True

    def rebuild_merged_graph(self):
        """重建合并图（删除文档后彻底清除其图数据时使用）"""
        self._merged_graph = KnowledgeGraph()
        for meta in self._index:
            graph_file = _GRAPHS_DIR / f"{meta['id']}.json"
            if graph_file.exists():
                with open(graph_file, "r", encoding="utf-8") as f:
                    g = KnowledgeGraph.from_dict(json.load(f))
                for subj, edges in g.adj.items():
                    for edge in edges:
                        self._merged_graph.add_triple(
                            subj, edge["relation"], edge["target"], edge.get("source", "")
                        )
        self._save_merged_graph()
        logger.info(f"[ExtKB] 合并图重建完成: {len(self._merged_graph.adj)} 节点")

    def get_stats(self) -> Dict:
        """返回知识库统计信息"""
        return {
            "doc_count": len(self._index),
            "total_chunks": sum(d.get("chunk_count", 0) for d in self._index),
            "total_triples": sum(d.get("triple_count", 0) for d in self._index),
            "graph_nodes": len(self._merged_graph.adj),
            "documents": self._index,
        }


# ── 辅助函数 ──────────────────────────────────────────────────

def _bm25_score(text: str, keywords: List[str], k1: float = 1.5, b: float = 0.75) -> float:
    """
    简化版 BM25 评分（不需要语料统计，适合小规模检索）
    """
    if not keywords:
        return 0.0
    text_lower = text.lower()
    score = 0.0
    text_len = len(text)
    avg_len = 300  # 经验平均块长

    for kw in keywords:
        tf = text_lower.count(kw.lower())
        if tf == 0:
            continue
        # 简化 BM25 公式
        idf = 1.0  # 不计算全局 IDF，统一权重
        norm_tf = (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * text_len / avg_len))
        score += idf * norm_tf

    return score



# 全局单例
ext_kb = ExtendedKnowledgeBase()
