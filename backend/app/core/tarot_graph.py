"""
塔罗牌内置知识图谱（NetworkX-style 邻接表实现）

构建规则：
  1. 数字序列关系 — 大阿尔卡纳 0→1→…→21 的旅程，以及小阿尔卡纳同花色 1→10
  2. 元素同族关系 — 同一元素的牌互相关联
  3. 主题原型关系 — 灵性/智慧/力量/情感等主题聚簇
  4. 对冲关系 — 火↔水 / 风↔土 的对立牌对

置信度机制：
  - 每张牌有 confidence 字段（0.0~5.0，默认 3.0）
  - 用户打分后由 reading_store.rate_session 通过 update_card_confidence() 调整
  - 解读时高置信度牌的图谱上下文会优先注入 prompt

存储：data/tarot_graph.json（自动生成，不手动维护）
"""

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

_GRAPH_FILE = Path(__file__).parent.parent.parent / "data" / "tarot_graph.json"

# ── 关系类型常量 ────────────────────────────────────────────
REL_SEQUENCE = "数字序列"       # 大阿尔卡纳旅程 / 同花色升序
REL_ELEMENT = "同一元素"        # 同花色/同元素
REL_THEME = "主题原型"          # 灵性、力量、情感等
REL_OPPOSING = "元素对冲"       # 火↔水 / 风↔土
REL_COMPLEMENT = "能量互补"     # 互补不对冲的异元素组合
REL_JOURNEY = "愚人旅程"        # 大阿尔卡纳0-21灵魂旅程

# ── 主题分组 ────────────────────────────────────────────────
_THEME_GROUPS = {
    "智慧与洞见": ["女祭司", "隐士", "正义", "星星", "命运之轮"],
    "力量与意志": ["魔术师", "力量", "战车", "皇帝", "审判"],
    "灵性与转化": ["愚人", "高塔", "死神", "月亮", "世界"],
    "爱与关系": ["皇后", "恋人", "星币王后", "圣杯王后"],
    "物质与繁盛": ["皇后", "教皇", "恶魔", "命运之轮"],
    "牺牲与等待": ["吊人", "死神", "节制"],
}

# 元素对冲映射
_OPPOSING = {"火": "水", "水": "火", "风": "土", "土": "风"}


class TarotGraph:
    """
    内置塔罗牌知识图谱
    
    节点：78张牌（含大小阿尔卡纳）
    边：数字序列 / 元素同族 / 主题原型 / 元素对冲 / 愚人旅程
    置信度：每张牌的可靠性评分（用户打分反馈驱动）
    """

    def __init__(self):
        self.nodes: Dict[str, Dict] = {}    # {card_name: {element, number, confidence, themes, ...}}
        self.edges: List[Dict] = []          # [{from, to, relation, weight}]
        self._adj: Dict[str, List[Dict]] = {}  # 快速查找用邻接表
        self._load_or_build()

    # ── 初始化 ──────────────────────────────────────────────────

    def _load_or_build(self):
        """从文件加载，否则构建并保存"""
        if _GRAPH_FILE.exists():
            try:
                with open(_GRAPH_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.nodes = data.get("nodes", {})
                self.edges = data.get("edges", [])
                self._rebuild_adj()
                logger.info(f"[TarotGraph] 已加载图谱: {len(self.nodes)} 节点, {len(self.edges)} 边")
                return
            except Exception as e:
                logger.warning(f"[TarotGraph] 加载失败, 重新构建: {e}")

        self._build()
        self._save()

    def _build(self):
        """构建内置图谱"""
        from app.core.tarot_knowledge import tarot_kb

        # 1. 建立节点（所有78张牌）
        for name, card in tarot_kb.cards.items():
            self.nodes[name] = {
                "element": card.get("element", ""),
                "number": card.get("number"),
                "is_major": card.get("is_major_arcana", False),
                "suit": card.get("suit", ""),
                "planet": card.get("planet", ""),
                "confidence": 3.0,   # 默认中等置信度
                "themes": [],
            }

        # 2. 大阿尔卡纳愚人旅程（0→1→…→21）
        major_order = [
            "愚人","魔术师","女祭司","皇后","皇帝","教皇",
            "恋人","战车","力量","隐士","命运之轮","正义",
            "吊人","死神","节制","恶魔","高塔","星星",
            "月亮","太阳","审判","世界"
        ]
        for i in range(len(major_order) - 1):
            self._add_edge(major_order[i], major_order[i+1], REL_JOURNEY, weight=0.9)
            self._add_edge(major_order[i+1], major_order[i], REL_SEQUENCE, weight=0.7)

        # 3. 小阿尔卡纳同花色数字序列
        suits = ["权杖", "圣杯", "宝剑", "星币"]
        for suit in suits:
            for num in range(1, 10):
                self._add_edge(f"{suit}{num}", f"{suit}{num+1}", REL_SEQUENCE, weight=0.8)
                self._add_edge(f"{suit}{num+1}", f"{suit}{num}", REL_SEQUENCE, weight=0.6)

        # 4. 元素同族关系
        element_groups: Dict[str, List[str]] = {"火": [], "水": [], "风": [], "土": []}
        for name, info in self.nodes.items():
            elem = info.get("element", "")
            if elem in element_groups:
                element_groups[elem].append(name)

        for elem, members in element_groups.items():
            for i, a in enumerate(members):
                for b in members[i+1:]:
                    self._add_edge(a, b, REL_ELEMENT, weight=0.7)
                    self._add_edge(b, a, REL_ELEMENT, weight=0.7)

        # 5. 元素对冲关系（只对大阿尔卡纳之间，避免过多边）
        major_names = [n for n, info in self.nodes.items() if info["is_major"]]
        for a in major_names:
            ea = self.nodes[a]["element"]
            for b in major_names:
                if a == b:
                    continue
                eb = self.nodes[b]["element"]
                if _OPPOSING.get(ea) == eb:
                    self._add_edge(a, b, REL_OPPOSING, weight=0.4)

        # 6. 主题原型关系
        for theme, members in _THEME_GROUPS.items():
            valid = [m for m in members if m in self.nodes]
            for name in valid:
                if theme not in self.nodes[name]["themes"]:
                    self.nodes[name]["themes"].append(theme)
            for i, a in enumerate(valid):
                for b in valid[i+1:]:
                    self._add_edge(a, b, REL_THEME, weight=0.6, label=theme)
                    self._add_edge(b, a, REL_THEME, weight=0.6, label=theme)

        logger.info(f"[TarotGraph] 构建完成: {len(self.nodes)} 节点, {len(self.edges)} 边")

    def _add_edge(self, src: str, tgt: str, relation: str, weight: float = 0.5, label: str = ""):
        """添加有向边（自动去重）"""
        key = (src, tgt, relation)
        for e in self._adj.get(src, []):
            if e["to"] == tgt and e["relation"] == relation:
                return  # 已存在
        edge = {"from": src, "to": tgt, "relation": relation, "weight": weight, "label": label}
        self.edges.append(edge)
        if src not in self._adj:
            self._adj[src] = []
        self._adj[src].append({"to": tgt, "relation": relation, "weight": weight, "label": label})

    def _rebuild_adj(self):
        """从 self.edges 重建邻接表"""
        self._adj = {}
        for e in self.edges:
            src = e["from"]
            if src not in self._adj:
                self._adj[src] = []
            self._adj[src].append({
                "to": e["to"],
                "relation": e["relation"],
                "weight": e.get("weight", 0.5),
                "label": e.get("label", ""),
            })

    def _save(self):
        _GRAPH_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(_GRAPH_FILE, "w", encoding="utf-8") as f:
            json.dump({"nodes": self.nodes, "edges": self.edges}, f, ensure_ascii=False, indent=2)
        logger.info(f"[TarotGraph] 图谱已保存: {_GRAPH_FILE}")

    # ── 查询 ────────────────────────────────────────────────────

    def get_neighbors(self, card_name: str, relation: Optional[str] = None, top_k: int = 5) -> List[Dict]:
        """
        获取某张牌的邻居节点
        
        返回 [{to, relation, weight, label, confidence}]
        """
        edges = self._adj.get(card_name, [])
        if relation:
            edges = [e for e in edges if e["relation"] == relation]
        # 按权重排序
        edges = sorted(edges, key=lambda x: x["weight"], reverse=True)[:top_k]
        result = []
        for e in edges:
            node_info = self.nodes.get(e["to"], {})
            result.append({
                **e,
                "confidence": node_info.get("confidence", 3.0),
                "element": node_info.get("element", ""),
                "themes": node_info.get("themes", []),
            })
        return result

    def get_card_graph_context(self, card_name: str, top_k: int = 4) -> str:
        """
        获取某张牌在图谱中的关键关联，返回注入 prompt 的文字片段
        """
        node = self.nodes.get(card_name)
        if not node:
            return ""

        parts = []

        # 愚人旅程/序列关联
        journey = self.get_neighbors(card_name, relation=REL_JOURNEY, top_k=2)
        seq = self.get_neighbors(card_name, relation=REL_SEQUENCE, top_k=2)
        for e in (journey + seq)[:2]:
            parts.append(f"{card_name} → {e['to']}（{e['relation']}）")

        # 主题原型
        themes = node.get("themes", [])
        if themes:
            parts.append(f"{card_name} 主题原型: {', '.join(themes)}")

        # 元素对冲
        opp = self.get_neighbors(card_name, relation=REL_OPPOSING, top_k=2)
        for e in opp:
            parts.append(f"{card_name} 与 {e['to']} 形成元素对冲（{node.get('element','')}↔{self.nodes.get(e['to'],{}).get('element','')}）")

        return "；".join(parts) if parts else ""

    def get_spread_graph_summary(self, card_names: List[str]) -> str:
        """
        返回整个牌阵的图谱关系摘要，用于注入 prompt
        """
        lines = []
        for name in card_names:
            ctx = self.get_card_graph_context(name)
            if ctx:
                lines.append(ctx)
        return "\n".join(lines)

    def get_node_info(self, card_name: str) -> Optional[Dict]:
        return self.nodes.get(card_name)

    def get_all_nodes(self) -> Dict:
        return self.nodes

    def get_all_edges(self) -> List[Dict]:
        return self.edges

    def get_stats(self) -> Dict:
        return {
            "total_nodes": len(self.nodes),
            "total_edges": len(self.edges),
            "avg_confidence": round(
                sum(v.get("confidence", 3.0) for v in self.nodes.values()) / max(1, len(self.nodes)), 2
            ),
        }

    # ── 置信度更新 ───────────────────────────────────────────────

    def update_confidence(self, card_name: str, delta: float) -> bool:
        """
        根据用户打分更新牌的置信度
        
        delta: 正数=提升, 负数=降低
        置信度范围: 0.0 ~ 5.0
        """
        if card_name not in self.nodes:
            return False
        old = self.nodes[card_name].get("confidence", 3.0)
        new = max(0.0, min(5.0, old + delta))
        self.nodes[card_name]["confidence"] = round(new, 2)
        self._save()
        logger.info(f"[TarotGraph] 置信度更新: {card_name} {old:.2f} → {new:.2f} (delta={delta:+.2f})")
        return True

    def batch_update_confidence(self, card_names: List[str], stars: int):
        """
        批量更新多张牌的置信度（由打分触发）
        
        stars 映射规则：
          5星 → +0.3
          4星 → +0.15
          3星 → 不变
          2星 → -0.1
          1星 → -0.2
        """
        delta_map = {5: 0.3, 4: 0.15, 3: 0.0, 2: -0.1, 1: -0.2}
        delta = delta_map.get(stars, 0.0)
        if delta == 0.0:
            return
        updated = []
        for name in card_names:
            if self.update_confidence(name, delta):
                updated.append(name)
        if updated:
            logger.info(f"[TarotGraph] 批量置信度更新完成: {len(updated)} 张牌, stars={stars}, delta={delta:+.2f}")


# 全局单例（延迟初始化避免循环依赖）
_graph_instance: Optional[TarotGraph] = None


def get_tarot_graph() -> TarotGraph:
    global _graph_instance
    if _graph_instance is None:
        _graph_instance = TarotGraph()
    return _graph_instance
