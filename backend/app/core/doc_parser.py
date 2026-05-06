"""
文档解析模块
支持 PDF (.pdf) 和 Word (.docx/.doc) 文档的文本提取与知识图谱构建

知识隔离原则：
  - 内置 tarot_knowledge.py 是只读基础层，不会被修改
  - 本模块产生的所有数据存入独立的 ext_knowledge/ 目录
  - 两层知识通过 ExtendedKnowledgeBase 统一查询，解读时合并使用
"""

import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ── 可选依赖延迟导入 ──────────────────────────────────────────
def _try_import_fitz():
    try:
        import fitz  # PyMuPDF
        return fitz
    except ImportError:
        return None

def _try_import_docx():
    try:
        from docx import Document
        return Document
    except ImportError:
        return None


# ── 文本提取 ──────────────────────────────────────────────────

def extract_text_from_pdf(file_path: str) -> str:
    """从 PDF 提取纯文本（含多列布局处理）"""
    fitz = _try_import_fitz()
    if not fitz:
        raise ImportError("请安装 PyMuPDF：pip install pymupdf")

    doc = fitz.open(file_path)
    parts = []
    for page in doc:
        # 使用 "text" 模式，自动处理列布局
        text = page.get_text("text", sort=True)
        if text.strip():
            parts.append(text)
    doc.close()
    return "\n\n".join(parts)


def extract_text_from_docx(file_path: str) -> str:
    """从 Word 文档提取纯文本（含表格）"""
    Document = _try_import_docx()
    if not Document:
        raise ImportError("请安装 python-docx：pip install python-docx")

    doc = Document(file_path)
    parts = []

    for element in doc.element.body:
        tag = element.tag.split("}")[-1]
        if tag == "p":
            # 普通段落
            from docx.oxml.ns import qn
            para_text = "".join(
                node.text or ""
                for node in element.iter()
                if node.tag in (qn("w:t"), "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")
            )
            if para_text.strip():
                parts.append(para_text.strip())
        elif tag == "tbl":
            # 表格：逐行逐格提取
            rows = element.findall(
                ".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr"
            )
            for row in rows:
                cells = row.findall(
                    ".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tc"
                )
                row_texts = []
                for cell in cells:
                    cell_text = "".join(
                        node.text or ""
                        for node in cell.iter()
                        if node.tag == "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
                    )
                    row_texts.append(cell_text.strip())
                if any(row_texts):
                    parts.append(" | ".join(row_texts))

    return "\n".join(parts)


def extract_text(file_path: str) -> str:
    """根据文件类型自动选择提取方式"""
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_text_from_pdf(file_path)
    elif suffix in (".docx", ".doc"):
        return extract_text_from_docx(file_path)
    else:
        raise ValueError(f"不支持的文件格式: {suffix}，仅支持 .pdf / .docx / .doc")


# ── 文本分块 ──────────────────────────────────────────────────

def chunk_text(text: str, chunk_size: int = 400, overlap: int = 80) -> List[str]:
    """
    将长文本按段落分块，保留一定重叠防止上下文断裂
    优先按段落边界切割，保证语义完整
    """
    # 先按自然段落切
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]

    chunks = []
    current = ""

    for para in paragraphs:
        if len(current) + len(para) + 1 <= chunk_size:
            current = (current + "\n" + para).strip() if current else para
        else:
            if current:
                chunks.append(current)
            # 超长段落强制切割
            if len(para) > chunk_size:
                for i in range(0, len(para), chunk_size - overlap):
                    sub = para[i : i + chunk_size]
                    if sub.strip():
                        chunks.append(sub.strip())
                current = para[-(overlap):] if len(para) > overlap else para
            else:
                current = para

    if current:
        chunks.append(current)

    return chunks


# ── 知识图谱三元组提取 ────────────────────────────────────────

# 塔罗相关实体模式：牌名、元素、概念
_TAROT_ENTITIES = re.compile(
    r"(愚[人者]|魔术师|女祭司|皇[后帝]|教皇|恋人|战车|力量|隐士|命运之轮|正义|吊[人男]|死神|"
    r"节制|恶魔|高塔|星星|月亮|太阳|审判|世界|"
    r"权杖|圣杯|宝剑|星币|"
    r"火[元素]?|水[元素]?|风[元素]?|土[元素]?|"
    r"正位|逆位|大阿尔卡纳|小阿尔卡纳|"
    r"凯尔特十字|三牌阵|单牌|牌阵|"
    r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)"  # 英文专有名词
)

_RELATION_PATTERNS = [
    # 模式：主体 + 关系词 + 客体
    (r"(.{2,15}?)(?:代表|象征|意味着|表示|指向|对应|关联)(.{2,40}?)(?:[，。；\n]|$)", "象征"),
    (r"(.{2,15}?)(?:与|和|及)(.{2,15}?)(?:相关|有关|关联|相连)", "关联"),
    (r"(.{2,15}?)(?:是|为|属于|归属)(.{2,20}?)(?:的|[，。；\n]|$)", "归属"),
    (r"(.{2,15}?)(?:影响|作用于|促进|阻碍)(.{2,20}?)(?:[，。；\n]|$)", "影响"),
    (r"(.{2,15}?)(?:正位.*?代表|正位.*?象征)(.{2,40}?)(?:[，。；\n]|$)", "正位含义"),
    (r"(.{2,15}?)(?:逆位.*?代表|逆位.*?象征)(.{2,40}?)(?:[，。；\n]|$)", "逆位含义"),
]


def extract_triples(text: str) -> List[Dict]:
    """
    从文本中提取知识图谱三元组
    返回 List[{subject, relation, object, source_text}]
    """
    triples = []
    seen = set()

    for pattern, relation_type in _RELATION_PATTERNS:
        for match in re.finditer(pattern, text, re.MULTILINE):
            subj = match.group(1).strip().rstrip("的地得了着")
            obj = match.group(2).strip().rstrip("。，；")

            # 过滤太短或太长的
            if len(subj) < 2 or len(obj) < 2:
                continue
            if len(subj) > 20 or len(obj) > 60:
                continue

            key = (subj, relation_type, obj[:20])
            if key in seen:
                continue
            seen.add(key)

            triples.append({
                "subject": subj,
                "relation": relation_type,
                "object": obj,
                "source": text[max(0, match.start()-20):match.end()+20].strip(),
            })

    return triples


# ── 图结构邻接表 ──────────────────────────────────────────────

class KnowledgeGraph:
    """
    轻量级知识图谱（邻接表实现，无需图数据库）
    节点：实体（牌名、概念）
    边：关系 + 属性文本
    """

    def __init__(self):
        # {entity: [{relation, target, source}, ...]}
        self.adj: Dict[str, List[Dict]] = {}
        # 反向索引：{entity: [{relation, source_entity, source}, ...]}
        self.rev: Dict[str, List[Dict]] = {}

    def add_triple(self, subject: str, relation: str, obj: str, source: str = ""):
        if subject not in self.adj:
            self.adj[subject] = []
        self.adj[subject].append({"relation": relation, "target": obj, "source": source})

        if obj not in self.rev:
            self.rev[obj] = []
        self.rev[obj].append({"relation": relation, "source_entity": subject, "source": source})

    def query(self, entity: str, depth: int = 2) -> List[Dict]:
        """BFS 查询实体的关联信息，最大深度 depth"""
        if entity not in self.adj and entity not in self.rev:
            return []

        visited = set()
        result = []
        queue = [(entity, 0)]

        while queue:
            node, d = queue.pop(0)
            if node in visited or d > depth:
                continue
            visited.add(node)

            for edge in self.adj.get(node, []):
                result.append({
                    "from": node,
                    "relation": edge["relation"],
                    "to": edge["target"],
                    "source": edge.get("source", ""),
                })
                if d + 1 <= depth and edge["target"] not in visited:
                    queue.append((edge["target"], d + 1))

        return result

    def to_dict(self) -> Dict:
        return {"adj": self.adj, "rev": self.rev}

    @classmethod
    def from_dict(cls, data: Dict) -> "KnowledgeGraph":
        g = cls()
        g.adj = data.get("adj", {})
        g.rev = data.get("rev", {})
        return g
