"""
vector_store.py
===============
轻量级向量存储层 —— 不依赖 chromadb / faiss，纯 numpy 实现。

存储结构：
  data/vectors/
    {collection}.npy     向量矩阵  shape=(N, D)  float32
    {collection}.json    元数据列表  [{"id": ..., "text": ..., ...}, ...]

嵌入来源：
  优先调用 Ollama /api/embeddings（使用当前配置的 ollama 模型或专用嵌入模型）
  Ollama 不可用时，_embed() 返回 None，由 search() 返回 None 告知上层降级到 BM25。

检索：
  cosine_search(query, collection, top_k) → List[{score, meta}] 或 None（降级信号）
"""

import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import requests

from app.config import settings

logger = logging.getLogger(__name__)

_VECTORS_DIR = Path(__file__).parent.parent.parent / "data" / "vectors"
_VECTORS_DIR.mkdir(parents=True, exist_ok=True)

# 用于嵌入的 Ollama 模型：优先使用专用小型嵌入模型，不存在则 fallback 到对话模型
_EMBED_MODEL_CANDIDATES = [
    "nomic-embed-text",   # 高质量中英双语嵌入，推荐
    "mxbai-embed-large",  # 英文强，中文尚可
]


def _get_ollama_base() -> str:
    return settings.ollama_base_url.rstrip("/")


def _pick_embed_model() -> str:
    """从 Ollama 已安装模型里挑选最合适的嵌入模型，找不到就用对话模型。"""
    try:
        resp = requests.get(f"{_get_ollama_base()}/api/tags", timeout=5)
        if resp.ok:
            installed = {m["name"].split(":")[0] for m in resp.json().get("models", [])}
            for cand in _EMBED_MODEL_CANDIDATES:
                if cand in installed:
                    logger.info(f"[VectorStore] 选择嵌入模型: {cand}")
                    return cand
            # fallback: 用当前配置的对话模型（大多数也支持 /api/embeddings）
            return settings.ollama_model or "qwen2.5:7b"
    except Exception:
        pass
    return settings.ollama_model or "qwen2.5:7b"


_cached_embed_model: Optional[str] = None


def _embed(texts: List[str]) -> Optional[np.ndarray]:
    """
    调用 Ollama /api/embeddings 生成向量。
    返回 shape=(N, D) 的 float32 矩阵，失败返回 None。
    """
    global _cached_embed_model
    if _cached_embed_model is None:
        _cached_embed_model = _pick_embed_model()

    model = _cached_embed_model
    base = _get_ollama_base()
    vectors = []

    for text in texts:
        try:
            resp = requests.post(
                f"{base}/api/embeddings",
                json={"model": model, "prompt": text[:512]},  # Ollama 嵌入 prompt 字段
                timeout=30,
            )
            if resp.ok:
                vec = resp.json().get("embedding")
                if vec:
                    vectors.append(vec)
                else:
                    logger.warning(f"[VectorStore] Ollama 返回空 embedding，text={text[:30]}")
                    return None
            else:
                logger.warning(f"[VectorStore] Ollama embeddings HTTP {resp.status_code}")
                return None
        except requests.exceptions.ConnectionError:
            logger.warning("[VectorStore] Ollama 不可达，向量检索降级为 BM25")
            return None
        except Exception as e:
            logger.warning(f"[VectorStore] 嵌入失败: {e}")
            return None

    if not vectors:
        return None
    return np.array(vectors, dtype=np.float32)


def _norm(matrix: np.ndarray) -> np.ndarray:
    """L2 归一化，避免零向量除零。"""
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return matrix / norms


def _collection_paths(collection: str) -> Tuple[Path, Path]:
    return (
        _VECTORS_DIR / f"{collection}.npy",
        _VECTORS_DIR / f"{collection}.json",
    )


def load_collection(collection: str) -> Tuple[Optional[np.ndarray], List[Dict]]:
    """加载集合，返回 (向量矩阵 or None, 元数据列表)。"""
    npy_path, meta_path = _collection_paths(collection)
    if not npy_path.exists() or not meta_path.exists():
        return None, []
    try:
        matrix = np.load(str(npy_path))
        with open(meta_path, "r", encoding="utf-8") as f:
            metas = json.load(f)
        return matrix, metas
    except Exception as e:
        logger.warning(f"[VectorStore] 加载集合 {collection} 失败: {e}")
        return None, []


def save_collection(collection: str, matrix: np.ndarray, metas: List[Dict]):
    """保存集合到磁盘。"""
    npy_path, meta_path = _collection_paths(collection)
    np.save(str(npy_path), matrix.astype(np.float32))
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metas, f, ensure_ascii=False)
    logger.debug(f"[VectorStore] 保存集合 {collection}: {len(metas)} 条")


def add_texts(
    collection: str,
    texts: List[str],
    metas: List[Dict],
) -> bool:
    """
    批量向集合添加文本+元数据。
    成功返回 True，失败（Ollama 不可用等）返回 False。
    """
    if not texts:
        return True

    new_vecs = _embed(texts)
    if new_vecs is None:
        return False  # 调用方按需降级

    existing_matrix, existing_metas = load_collection(collection)

    if existing_matrix is not None and len(existing_metas) > 0:
        combined_matrix = np.vstack([existing_matrix, new_vecs])
        combined_metas = existing_metas + metas
    else:
        combined_matrix = new_vecs
        combined_metas = metas

    save_collection(collection, combined_matrix, combined_metas)
    logger.info(f"[VectorStore] 集合 {collection} 新增 {len(texts)} 条，共 {len(combined_metas)} 条")
    return True


def remove_by_filter(collection: str, filter_key: str, filter_value: str) -> int:
    """
    从集合中删除满足 meta[filter_key] == filter_value 的所有条目。
    返回删除条数。
    """
    matrix, metas = load_collection(collection)
    if matrix is None or not metas:
        return 0

    keep_idx = [i for i, m in enumerate(metas) if m.get(filter_key) != filter_value]
    removed = len(metas) - len(keep_idx)

    if removed == 0:
        return 0

    new_matrix = matrix[keep_idx]
    new_metas = [metas[i] for i in keep_idx]
    save_collection(collection, new_matrix, new_metas)
    logger.info(f"[VectorStore] 集合 {collection} 删除 {removed} 条 ({filter_key}={filter_value})")
    return removed


def cosine_search(
    query: str,
    collection: str,
    top_k: int = 10,
) -> Optional[List[Dict]]:
    """
    对集合做语义相似度检索。
    返回 List[{score, **meta}]，score 为 cosine 相似度 [0,1]。
    集合不存在 / Ollama 不可达 → 返回 None（信号：降级到 BM25）。
    """
    matrix, metas = load_collection(collection)
    if matrix is None or len(metas) == 0:
        return None  # 集合为空，降级

    q_vec = _embed([query])
    if q_vec is None:
        return None  # Ollama 不可达，降级

    q_norm = _norm(q_vec)       # (1, D)
    m_norm = _norm(matrix)      # (N, D)
    scores = (m_norm @ q_norm.T).flatten()  # (N,)

    top_indices = np.argsort(scores)[::-1][:top_k]
    results = []
    for idx in top_indices:
        item = dict(metas[idx])
        item["_vec_score"] = float(scores[idx])
        results.append(item)

    return results


def get_collection_size(collection: str) -> int:
    """返回集合中向量条数，集合不存在返回 0。"""
    _, metas = load_collection(collection)
    return len(metas)
