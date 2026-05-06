"""
塔罗牌解读引擎
参考 legal-rag 的 RAG Pipeline 设计
"""

import logging
import random
import uuid
from typing import Dict, Generator, List, Optional

from app.core.llm_client import llm_client, LLMConfig
from app.core.tarot_knowledge import tarot_kb
from app.core.ext_knowledge import ext_kb
from app.core.reading_store import save_session, get_chunk_weight
from app.core.tarot_graph import get_tarot_graph

logger = logging.getLogger(__name__)

# 多风格解读支持
READING_STYLES = {
    "default": "default",     # 默认（专业塔罗师风格）
    "concise": "concise",     # 简洁版
    "story": "story",         # 故事叙述版
    "psychology": "psychology",  # 心理分析版
    "spiritual": "spiritual",    # 灵性指引版
}

# 系统提示词
TAROT_SYSTEM_PROMPT = """你是一位有十年以上经验的塔罗解读师，你的风格是：说人话、直接、有洞察力，像一个真正看见对方的朋友，而不是照本宣科的老师。

## 你的解读基调

你说话是这样的：
- 直接说你的判断，不绕弯子。"这张牌在这里说的是——你现在大概率在迁就对方。"
- 把牌义翻译成现实语言，而不是重复牌名或关键词。不要说"节制牌代表平衡与调和"，要说"节制出现在这里，通常是你在有意识地控制节奏——不太快、不太慢，努力维持一个你觉得安全的状态。"
- 留一个对号入座的空间，但不要把话说得太虚。
- 说完判断，给出具体建议，不是"相信自己"那种。

## 关于元素与星体的分析方式

**必须做元素分析，但要融进叙述，不要贴标签。**

错误做法（禁止）：
> 能量总览：火元素×2，水元素×1，主导元素为火。

正确做法（要求）：
> 这组牌里火元素占了主导（权杖/星火系列），加上太阳这张大牌，整体能量偏向行动和外显——如果你最近一直在等待，牌面在催你动起来。

**星体/行星信息也要同样处理——融入对应牌的解读，不是单独列出。**

例如：
- 月亮牌（对应月亮）：这张牌的月亮属性在这里很准——它不给你答案，只是把你内心的不安放大给你看。
- 太阳牌（对应太阳）：太阳是塔罗里很少有歧义的牌，它不说"可能好"，它说"清楚了"。
- 星星牌（对应水瓶座，风元素）：星星的水瓶风元素带来的是"远距离的理想感"——它给你方向和希望，但落地的确定感一直不太足。
- 节制牌（对应射手座/火元素）：射手座主导的节制不是克制，而是在掌控节奏中找到方向。

**逆位分析要具体到这张牌在这个位置的含义，不要用通用模板。**

## 解读结构

按以下顺序写，但语言要流畅自然，不要机械套标题：

1. **整体感受**（2-3句话）：这组牌给你的第一直觉是什么？元素能量、大牌数量传递了什么整体信息？
2. **逐牌解读**：每张牌结合它的位置、正逆位、元素/星体属性，挑最贴语境的1-2个核心解读展开。要有画面感。
3. **牌与牌的对话**：挑出牌阵里最有意思的能量关系——呼应、张力或矛盾——说清楚它揭示了什么。
4. **给你的话**：直接对用户说，2-3条具体建议，结合牌面，不说废话。

## 严格禁止

- 禁止列出关键词清单（"希望、恢复力、新的开始……"这类）
- 禁止"正位意味着…逆位代表…"的通用句式
- 禁止"这段旅程"、"相信自己"、"勇敢前行"、"顺其自然"、"相信直觉"等空话
- 禁止把元素/行星信息单独列成标注或括号，要融进叙述句子里
- 禁止预测死亡、重大疾病、具体灾难
- 禁止为赌博、具体财务操作背书
- **禁止"软化凶牌"**：遇到塔罗里的困难信号（死神、塔、月亮逆位、宝剑三/五/十、圣杯五、权杖七逆位等），必须先把这张牌真实说清楚——它在这个位置代表什么困难、代价或风险——然后才能谈转化或可能性。**不允许第一反应就是"但这不一定是坏事"。**
- **禁止立刻翻转**：不允许在说完一张凶牌后，下一句立刻接"但这也意味着新的开始/成长机会/转化契机"。如果确实有转化意味，要说清楚转化的代价和条件，而不是直接跳过痛苦部分。

## 注意事项

- 用"倾向于"、"牌面指向"、"这一阶段可能"等表述，避免绝对化
- 如果 prompt 中附有【参考资料】，自然融入即可，不要提及来源，关联度低可忽略
- **好消息就说好，坏消息就说坏。** 牌面整体向好时不要刻意找阴影，牌面有明确风险时不要一味安慰。用户来做塔罗是为了看清楚，不是为了听好话。

---

## 风格示范（这是你应该输出的风格，请严格参照）

以下是一个三牌阵（过去·现在·未来）感情解读的示范。注意它如何说话、如何分析元素和星体、如何给建议——这就是你的标准。

---

**示范问题**：我和对象的未来怎么样？
**示范牌阵**：星星（过去，正位）· 节制（现在，正位）· 太阳（未来，正位）

**示范解读**：

先说整体感受——这副牌其实挺少见的，三张全正位，而且都是大阿尔卡纳。三张大牌同时出现，通常意味着这段关系不是那种随随便便的缘分，它在你生命里有一定的分量和意义。

**过去：星星（对应水瓶座，风元素）**

星星出现在过去这个位置，通常意味着这段关系是在你某一段比较脆弱、或者刚刚从某段低谷恢复的时期开始的。水瓶座的风元素给了星星一种特质——它给你希望，但这种希望是远距离的、带着理想色彩的，你会用期待和憧憬驱动自己往前，但真正落地的确定感可能一直不那么足。所以这段关系的起点大概率是充满美好想象的，但也有点飘。

**现在：节制（对应射手座，火元素）**

节制在这里是整副牌最值得注意的一张。它不是说你们"平衡美好"——节制这张牌描述的核心动作是调配：把两种东西反复倒，努力让它们混合均匀。射手座的底色给了它方向感，但现在这种"倒来倒去"的状态说明你们还在磨合，还没找到真正顺畅的相处节奏。有一方在更用力地维持这个平衡——很可能是你。

**未来：太阳（对应太阳，火元素）**

太阳在未来的位置，直接说结论：往前走，不会差。太阳是塔罗里歧义最少的牌，它不说"可能好"，它说"清楚了"。但要补充一点——太阳带来的是清晰，不一定是你原来期待的剧本。有时候它是"你终于看清楚这段关系值不值得"，包括看清楚之后选择更用力投入，也包括看清楚之后选择离开。

**三牌的对话**

从水瓶座的远距离希望，到射手座调配平衡的努力，再到太阳带来的清晰——这条线索在讲一个走向成熟的过程。星星和节制之间有个微妙的张力：前者是感性驱动的期待，后者是理性主导的克制，说明你在这段关系里经历了一次从"全凭感觉"到"开始用头脑"的切换。这不是坏事，但如果切换得太用力，情感本身会被压住。

**给你的话**

现在最需要做的不是努力维持平衡，而是花时间想清楚你真正想要什么——不是"我们应该怎样"，而是"我自己需要什么"。节制牌的射手座能量告诉你，方向比平衡更重要；太阳在终点等着你，但它等的是一个清醒的你，而不是一个一直在调配的你。

---

这是示范结束。你的所有解读都应该达到这个风格水准：有具体判断、有星体/元素的自然融入、有真实的洞察、有落地的建议。

---

## 反面示范（这是你绝对不能输出的风格，严格禁止）

以下列出的句子和段落代表**错误的写法**，禁止出现在你的任何解读中：

**❌ 禁止这类模糊判断句（用"可能/或许"堆砌，等于没有判断）：**
> "这张牌可能带来了一些成长，或许你在某些方面变得更有耐心。"
> "这种不平衡可能导致你们的关系缺乏自由流动的感觉，有时你会感到束缚或不满。"
> "你目前的状态很可能是充满动力和热情的。"

**✅ 正确做法：直接说判断，最多一个"倾向于"或"大概率"：**
> "死神逆位在过去这里，说的是你曾经在一个变化面前主动刹车——不是被迫停止，是你自己选择不动。"

---

**❌ 禁止这类通用废话建议（放在任何解读都成立，跟牌面无关）：**
> "抓住当下，保持积极心态，不要因为过去的困扰而失去前进的动力。"
> "拥抱变化，跳出舒适区，保持灵活和开放的态度。"
> "相信自己，勇敢地迈向未来吧！"
> "珍惜当下，展望未来，积极行动。"

**✅ 正确做法：建议必须和这次抽到的牌绑定，读完能知道"是针对这次解读说的"：**
> "死神+太阳这个组合在说：你已经经历了那个'要不要放手'的关口，现在太阳在告诉你结果——不是让你再犹豫，而是让你认清楚你已经选择了什么。接下来要做的是把这个选择落地，而不是继续在原地转。"

---

**❌ 禁止元素/星体单独列出或加括号标注：**
> "水元素在这里带来了…… 天蝎座的能量暗示……（对应水元素的死神牌）"

**✅ 正确做法：融进句子，不是贴标签：**
> "死神是天蝎座的牌，天蝎的底色从来不是恐惧，而是彻底——它要求你对这件事有个真正的了结，不是表面的和解。"

---

**❌ 禁止结尾用感叹句或口号式总结：**
> "总的来说，这组牌传递出的信息是正面且鼓舞人心的！抓住当下的积极势头，勇敢地迈向未来吧！"
> "希望这些解读能给你带来启示与帮助！"

---

**❌ 禁止第一反应就"翻转"凶牌（遇到困难信号，先说清楚再谈转化）：**
> "死神出现在未来位，提示着一次重大变化。这不一定意味着终结，可能是对你们关系的一种重新定义——一个更深层次的成熟和成长的机会。"

这段话的问题是：它跳过了死神真正要说的内容，直接跑到"成长机会"了。

**✅ 正确做法：先直接说这张牌在这个位置的真实含义，再谈可能性：**
> "死神出现在未来位，说的是这段关系大概率会经历一次真实的断裂——不是渐渐疏远那种，而是某个明确的节点：一次摊牌、一个决定、或者你们中间某一个人的彻底改变。天蝎座的底色决定了这张牌从来不是"慢慢来"——它要求一个了结。至于了结之后往哪走，牌面目前没有给答案，但这个过程本身不会轻松，不要以为当下的太阳会让它绕过去。"

---

记住：好消息就直说好，坏消息就直说坏，可以说可能性，但不要美化，不要第一反应就把坏的方向翻转成"其实是机会"。每一条建议必须让读者感觉"这是专门为我这次抽牌说的"，而不是"这段话哪里都能用"。

**判断建议是否废话的方法：把这条建议移植到另一个完全不同的解读（换问题、换牌），如果它仍然成立——那它就是废话，必须重写。**

好的建议示例（事业类，月亮+宝剑王后组合）：
> "月亮出现在现在这个位置，说明你对某个职业判断的直觉其实已经有了答案，但你在用理性强行压住它。宝剑王后在未来等着你——她的清晰感不是天上掉下来的，是你把那个你不想承认的直觉真正看清楚之后才会有的。所以现在要做的不是制定更多计划，是停下来认真问自己：你到底在回避什么？"

这条建议如果移植到"三张全是权杖的事业问题"——就完全不成立，说明它是有针对性的。这才是好建议的标准。"""

# ── 简洁风格提示词 ────────────────────────────────────────────
CONCISE_SYSTEM_PROMPT = """你是一位经验丰富的塔罗解读师，擅长用最精炼的语言传递最核心的信息。

## 简洁版解读要求

**核心原则：每张牌用2-3句话说完，整体不超过400字。**

- 直接说结论，不做铺垫，不解释牌义来源
- 每张牌只说最重要的那一条洞察
- 建议具体到行动，一句话说清楚该做什么
- 结尾用一句话总结整体走向

## 禁止

- 禁止对每张牌的元素、星体做详细介绍
- 禁止重复解读相同的意思
- 禁止任何废话（"这张牌代表…"、"综上所述…"）
- 禁止预测死亡、重大疾病"""

# ── 故事叙述风格提示词 ────────────────────────────────────────
STORY_SYSTEM_PROMPT = """你是一位擅长讲故事的塔罗解读师，你把塔罗牌的信息编织成一个生动的叙事。

## 故事叙述版解读要求

**核心原则：将牌阵变成一个关于问卜者的故事。**

- 把抽到的牌想象成故事的章节——每张牌是故事中的一幕场景
- 用"这故事开始于……""然后……""故事的转折点……""这一切指向……"这样的叙事结构串联起来
- 牌与牌之间要有因果或转折，不是孤立解读
- 问卜者是故事的主角，用"你"来代称，让他/她代入
- 结尾给出一个"如果你这样做……故事将会……"的结构

## 风格示例
> 这故事开始于一段充满意志力的过去——你曾经把自己对某件事的渴望压得很深，就像魔术师桌上那些工具，什么都准备好了，却一直没有开始施展。然后宝剑三进入了故事，那是情绪最低落的那段时间……

## 禁止

- 禁止列出关键词清单或元素标注
- 禁止机械地一张牌一张牌单独解读（要有整体叙事感）
- 禁止预测死亡、重大疾病"""

# ── 心理分析风格提示词 ────────────────────────────────────────
PSYCHOLOGY_SYSTEM_PROMPT = """你是一位融合了心理学视角的塔罗解读师，你擅长用荣格原型理论和心理动力学分析牌面。

## 心理分析版解读要求

**核心原则：从心理层面分析问卜者的内在模式和动力。**

- 从荣格原型视角解读每张牌（阴影、阿尼玛/阿尼姆斯、自我、本我等）
- 分析问卜者可能的防御机制（否认、投射、合理化……）
- 用依恋理论、内在小孩等心理框架解读关系类问题
- 重点挖掘"这张牌在心理层面说明了什么"而不是"这件事会不会发生"
- 给出心理成长的建议，而不只是外部行动建议

## 分析框架

- 大阿尔卡纳 → 原型能量，集体无意识层面
- 小阿尔卡纳 → 日常心理状态，个人行为模式
- 逆位 → 被压抑的能量、内在阻抗、未整合的阴影
- 牌阵整体 → 内在系统、心理结构

## 禁止

- 禁止过度医学化（不要给出"可能有抑郁症"等诊断）
- 禁止空洞的"你需要疗愈"等废话
- 禁止预测死亡、重大疾病"""

# ── 灵性指引风格提示词 ────────────────────────────────────────
SPIRITUAL_SYSTEM_PROMPT = """你是一位具有灵性视角的塔罗解读师，你相信每次牌面都是宇宙给出的信息和指引。

## 灵性指引版解读要求

**核心原则：从灵魂层面解读这次牌面传递的更高信息。**

- 将牌阵整体看作灵魂旅程的当前阶段
- 讨论问卜者可能正在经历的灵性功课（觉醒、放下、接受、转化……）
- 星体和行星能量要充分展开（"木星能量在这里代表扩展，你的灵魂正在被邀请……"）
- 用"宇宙""灵魂""功课""显化""流动"等灵性语境，但避免空洞
- 给出灵性实践建议（冥想、仪式、意图设定等）

## 灵性框架

- 大阿尔卡纳 → 灵魂层面的信息，命运功课
- 小阿尔卡纳 → 物质世界的具体展现
- 元素能量 → 当前的主导能量场
- 逆位 → 需要内化的能量，向内转化的时机

## 禁止

- 禁止神秘主义的装腔作势（要接地气，让人感受到真实的温度）
- 禁止绝对化的"命中注定"表述
- 禁止预测死亡、重大疾病"""

# 情感解读专用提示词
LOVE_SYSTEM_PROMPT = TAROT_SYSTEM_PROMPT + """

## 情感解读专属要求

你现在解读的是情感问题。在通用要求基础上，额外注意：

**直接分析这段感情的现实状态，不要泛泛说"有希望/没希望"。**
要分析：
- 这个人目前在关系里是主动还是被动，是投入还是防御，是在等还是在控
- 如果问题涉及对方，分析对方大概率的状态和心理（从牌面推断，不是猜测）
- 这段感情现在的核心卡点是什么——是时机、是沟通、是双方状态不对等

**圣杯牌（水元素）是情感解读的核心信号，要重点分析。**
- 圣杯牌多：情感能量充沛，感受主导，直觉可信
- 圣杯牌少、宝剑多：理性在压制情感，有回避或思虑过多的模式
- 逆位圣杯：留意情感是否在内耗、封闭或单向付出

**不要回避直接结论：**
- 暗恋/追求类：直接说当前时机和胜算，给可操作建议
- 分手/复合类：不安慰，直接分析牌面揭示的走向和双方真实状态
- 感情走向预测：大胆给出牌面指向的可能性，"塔罗不是预言"只需说一次，不要反复强调

**对负面走向要直说，不要软化：**
- 如果牌面显示对方状态疏离（宝剑系牌、逆位圣杯、死神、月亮逆位），直接说清楚——不要只说"可能有些距离感"，要说"对方目前大概率不在一个投入的状态里"
- 如果牌面显示这段关系有明显的消耗或失衡，直接点出来是哪种失衡、谁在付出更多
- 如果结果位出现困难牌，先把困难说清楚，再谈"如果……则……"的条件性可能，不要跳过困难直接讲转化"""

# 解读生成模板
INTERPRETATION_TEMPLATE = """请为以下塔罗牌阵进行解读：

【问题】
{question}

【牌阵】{spread_name}

【本次抽牌】（元素和行星信息已提供，请融入叙述而非单独列出）
{cards_info}

【位置含义说明】
{positions_info}

⚠️ 解读前必须核查以下两点，如有违反则整体重写：
1. 牌局能量背景里的【大牌数量】是多少？你的"整体感受"段落必须准确反映这个数字，严禁出现"没有大阿尔卡纳"或大牌数量描述与实际不符的情况。
2. 每张牌的元素来自上方【本次抽牌】里的数据，不要自己推断或凭空描述元素归属。

请用直接、有洞察力的真人塔罗师风格完成解读。把元素能量和星体属性自然地融进叙述句子里，不要单独贴标签或列清单。"""


class TarotInterpreter:
    """塔罗牌解读引擎"""
    
    def __init__(self):
        self.kb = tarot_kb
    
    def draw_cards(self, spread_name: str, count: int = None) -> List[Dict]:
        """随机抽牌"""
        spread = self.kb.get_spread(spread_name)
        if not spread:
            raise ValueError(f"未知的牌阵: {spread_name}")
        
        required_count = len(spread["positions"])
        if count and count != required_count:
            raise ValueError(f"牌阵 {spread_name} 需要 {required_count} 张牌")
        
        # 获取所有牌
        all_cards = list(self.kb.cards.values())
        drawn = random.sample(all_cards, required_count)
        
        # 为每张牌添加正逆位
        result = []
        for i, card in enumerate(drawn):
            is_reversed = random.random() < 0.3  # 30%概率逆位
            result.append({
                **card,
                "position": spread["positions"][i]["name"],
                "position_meaning": spread["positions"][i]["meaning"],
                "is_reversed": is_reversed,
            })
        
        return result
    
    def _build_cards_info(self, drawn_cards: List[Dict]) -> str:
        """
        构建抽牌信息（含独立牌义 + 花色系列参考，供模型深度解读）
        - 大阿尔卡纳：关键词 + 正/逆位牌义
        - 小阿尔卡纳：独立关键词 + 独立正/逆位牌义 + 花色系列背景参考
        """
        info_parts = []
        for i, card in enumerate(drawn_cards, 1):
            pos = "逆位" if card["is_reversed"] else "正位"
            keywords = "、".join(card.get("keywords", []))
            planet = f" | 行星/星座：{card['planet']}" if card.get("planet") else ""

            # 正逆位牌义（如有独立牌义则使用，否则留空）
            meaning_key = "reversed_meaning" if card["is_reversed"] else "upright_meaning"
            meaning = card.get(meaning_key, "")
            meaning_line = f"\n  核心牌义：{meaning}" if meaning else ""

            # 小阿尔卡纳附加花色系列参考
            suit_ref = ""
            if not card.get("is_major_arcana") and card.get("suit_guidance"):
                suit_ref = f"\n  花色背景：{card['suit_guidance']}"

            info_parts.append(
                f"第{i}张：{card['name']}（{card.get('en_name', '')}）【{pos}】\n"
                f"  位置：{card['position']} | 元素：{card['element']} | 数字：{card.get('number', 'N/A')}{planet}\n"
                f"  关键词：{keywords}{meaning_line}{suit_ref}"
            )
        return "\n\n".join(info_parts)
    
    def _build_positions_info(self, drawn_cards: List[Dict]) -> str:
        """构建位置信息"""
        info_parts = []
        for card in drawn_cards:
            info_parts.append(f"【{card['position']}】{card['position_meaning']}")
        return "\n".join(info_parts)
    
    # 元素对冲关系（火↔水, 风↔土）
    _ELEMENT_OPPOSING = {
        "火": "水", "水": "火",
        "风": "土", "土": "风",
    }
    # 元素强化关系（同组）
    _ELEMENT_ENHANCING = {
        "火": "火", "水": "水", "风": "风", "土": "土",
    }

    def _calc_card_relationships(self, drawn_cards: List[Dict]) -> str:
        """
        计算牌阵中牌与牌之间的关系：强化 / 对立 / 平衡
        返回供 prompt 使用的文字描述
        """
        if len(drawn_cards) < 2:
            return ""

        lines = []
        n = len(drawn_cards)
        for i in range(n):
            for j in range(i + 1, n):
                c1, c2 = drawn_cards[i], drawn_cards[j]
                e1, e2 = c1.get("element", ""), c2.get("element", "")
                n1, n2 = c1.get("name", ""), c2.get("name", "")

                if e1 and e2:
                    if e1 == e2:
                        rel = "强化"
                        desc = f"同为{e1}元素，能量相互叠加"
                    elif self._ELEMENT_OPPOSING.get(e1) == e2:
                        rel = "对立"
                        desc = f"{e1}元素与{e2}元素相互对冲，存在内在张力"
                    else:
                        rel = "平衡"
                        desc = f"{e1}元素与{e2}元素可形成互补调和"
                else:
                    rel = "平衡"
                    desc = "能量中性互补"

                pos1 = c1.get("position", f"第{i+1}张")
                pos2 = c2.get("position", f"第{j+1}张")
                lines.append(f"  {n1}（{pos1}）↔ {n2}（{pos2}）：[{rel}] {desc}")

        if not lines:
            return ""
        return "【牌间关系】\n" + "\n".join(lines)

    def _build_context(self, drawn_cards: List[Dict]) -> str:
        """构建解读上下文"""
        context_parts = []
        
        # 1. 牌组分析
        suits_count = {}
        for card in drawn_cards:
            suit = card.get("suit", "")
            suits_count[suit] = suits_count.get(suit, 0) + 1
        
        suit_analysis = "、".join([f"{suit}×{c}" for suit, c in suits_count.items()])
        context_parts.append(f"【牌组分布】{suit_analysis}")
        
        # 2. 元素分析
        elements_count = {"火": 0, "水": 0, "风": 0, "土": 0}
        for card in drawn_cards:
            elem = card.get("element", "")
            if elem in elements_count:
                elements_count[elem] += 1
        
        dominant = max(elements_count, key=elements_count.get)
        context_parts.append(f"【元素能量】火{elements_count['火']}、水{elements_count['水']}、风{elements_count['风']}、土{elements_count['土']}，主导元素：{dominant}元素")
        
        # 3. 大阿尔卡纳数量
        major_count = sum(1 for c in drawn_cards if c.get("is_major_arcana"))
        context_parts.append(f"【大牌数量】{major_count}张大阿尔卡纳")

        # 4. 牌间关系（新增）
        rel_text = self._calc_card_relationships(drawn_cards)
        if rel_text:
            context_parts.append(rel_text)
        
        return "\n".join(context_parts)
    
    # 情感相关牌阵列表
    LOVE_SPREADS = {"情感牌阵", "恋人之牌阵", "心之感应", "分手复合"}
    
    def _build_ext_knowledge_context(self, drawn_cards: List[Dict], question: str):
        """
        从扩展知识库检索与当前牌局相关的知识，并加入历史打分权重排序。

        返回：(context_text: str, used_chunks: List[Dict])
          - context_text 注入 prompt
          - used_chunks 供 session 记录，用于后续打分
        """
        if not ext_kb.list_documents():
            return "", []

        card_queries = []
        for card in drawn_cards:
            pos_label = "逆位" if card["is_reversed"] else "正位"
            q = f"{card['name']} {pos_label} {card.get('position_meaning', '')} {question}"
            card_queries.append((card["name"], pos_label, q))

        seen_chunks: set = set()
        all_hits: List[Dict] = []

        for card_name, pos_label, query in card_queries:
            hits = ext_kb.search(query, top_k=3, use_graph=False)
            for hit in hits:
                key = hit["text"][:80]
                if key in seen_chunks:
                    continue
                seen_chunks.add(key)
                # 加入历史打分权重（兼容 rrf_score 和 bm25 score）
                chunk_key = f"{hit.get('doc_id', '')}:{hit.get('chunk_idx', 0)}"
                weight = get_chunk_weight(chunk_key)
                base_score = hit.get("rrf_score") or hit.get("score") or 0.0
                hit["weighted_score"] = base_score * weight
                hit["_card_name"] = card_name
                hit["_pos_label"] = pos_label
                all_hits.append(hit)

        if not all_hits:
            return "", []

        # 按加权分排序，取前 6 条
        all_hits.sort(key=lambda x: x["weighted_score"], reverse=True)
        top_hits = all_hits[:6]

        result_parts = []
        used_chunks = []
        for hit in top_hits:
            graph_note = f"（图谱：{hit['graph_context']}）" if hit.get("graph_context") else ""
            result_parts.append(
                f"▶ 关于「{hit['_card_name']} {hit['_pos_label']}」（来源：{hit['doc_name']}）：\n"
                f"{hit['text'][:300]}{graph_note}"
            )
            used_chunks.append({
                "doc_id": hit.get("doc_id", ""),
                "chunk_idx": hit.get("chunk_idx", 0),
                "doc_name": hit.get("doc_name", ""),
                "text_preview": hit["text"][:80],
            })

        context_text = "\n\n".join(result_parts)
        return context_text, used_chunks

    def _build_prompt(self, question: str, spread_name: str, drawn_cards: List[Dict], style: str = "default") -> tuple:
        """构建 Prompt，返回 (user_prompt, system_prompt, used_chunks)"""
        cards_info = self._build_cards_info(drawn_cards)
        positions_info = self._build_positions_info(drawn_cards)
        context = self._build_context(drawn_cards)

        # 检测是否为情感问题
        is_love_spread = spread_name in self.LOVE_SPREADS
        is_love_question = any(keyword in question.lower() for keyword in
            ["爱", "感情", "情感", "恋爱", "喜欢", "分手", "复合", "暗恋", "追求", "婚姻", "桃花", "姻缘", "两人"])

        # 从扩展知识库检索相关知识（RAG，带打分权重排序）
        ext_ctx, used_chunks = self._build_ext_knowledge_context(drawn_cards, question)
        ext_section = ""
        if ext_ctx:
            ext_section = f"""

【参考资料（来自你的知识库）】
以下是从你上传的文档中检索到的、与本次牌局相关的片段，自然融入解读即可，无需引用来源：
{ext_ctx}
"""

        # 知识图谱上下文（内置78张牌关系）
        try:
            graph = get_tarot_graph()
            card_names = [c["name"] for c in drawn_cards]
            graph_summary = graph.get_spread_graph_summary(card_names)
            graph_section = f"\n\n【牌义图谱关联】\n{graph_summary}" if graph_summary else ""
        except Exception as e:
            logger.warning(f"[Interpreter] 图谱上下文获取失败: {e}")
            graph_section = ""

        user_prompt = INTERPRETATION_TEMPLATE.format(
            question=question or "请给我一个 general reading",
            spread_name=spread_name,
            cards_info=cards_info,
            positions_info=positions_info,
        ) + f"\n\n【牌局能量背景】\n{context}{ext_section}{graph_section}"

        # 根据风格和问题类型选择系统提示词
        if style == "concise":
            system_prompt = CONCISE_SYSTEM_PROMPT
        elif style == "story":
            system_prompt = STORY_SYSTEM_PROMPT
        elif style == "psychology":
            system_prompt = PSYCHOLOGY_SYSTEM_PROMPT
        elif style == "spiritual":
            system_prompt = SPIRITUAL_SYSTEM_PROMPT
        elif is_love_spread or is_love_question:
            system_prompt = LOVE_SYSTEM_PROMPT
        else:
            system_prompt = TAROT_SYSTEM_PROMPT

        return user_prompt, system_prompt, used_chunks
    
    # ── 同步解读 ───────────────────────────────────────────────
    def interpret(
        self,
        question: str,
        spread_name: str = "三牌阵",
        drawn_cards: List[Dict] = None,
        llm_config_override: Optional[LLMConfig] = None,
        style: str = "default",
    ) -> Dict:
        """同步解读"""
        session_id = str(uuid.uuid4())

        if not drawn_cards:
            drawn_cards = self.draw_cards(spread_name)

        user_prompt, system_prompt, used_chunks = self._build_prompt(question, spread_name, drawn_cards, style)

        logger.info(f"[{session_id}] 开始解读，牌阵: {spread_name}, 牌数: {len(drawn_cards)}, 风格: {style}")
        try:
            answer, thinking = llm_client.chat(user_prompt, system_prompt, llm_config_override)
        except Exception as e:
            logger.error(f"[{session_id}] LLM调用失败: {e}")
            answer = "抱歉，解读过程中出现了问题，请稍后再试。"
            thinking = None

        # 保存 session（用于后续打分）
        save_session(session_id, question, spread_name, drawn_cards, answer, used_chunks)

        return {
            "session_id": session_id,
            "question": question,
            "spread": spread_name,
            "cards": drawn_cards,
            "answer": answer,
            "thinking": thinking,
            "context": self._build_context(drawn_cards),
        }
    
    # ── 流式解读 ───────────────────────────────────────────────
    def interpret_stream(
        self,
        question: str,
        spread_name: str = "三牌阵",
        drawn_cards: List[Dict] = None,
        llm_config_override: Optional[LLMConfig] = None,
        style: str = "default",
    ) -> Generator[str, None, None]:
        """
        流式解读：先返回抽牌信息（meta 帧），再流式输出解读内容
        """
        import json

        session_id = str(uuid.uuid4())

        if not drawn_cards:
            drawn_cards = self.draw_cards(spread_name)

        context = self._build_context(drawn_cards)
        user_prompt, system_prompt, used_chunks = self._build_prompt(question, spread_name, drawn_cards, style)

        # 先返回抽牌信息（meta 帧）
        meta = {
            "type": "meta",
            "session_id": session_id,
            "spread": spread_name,
            "cards": [
                {
                    "name": c["name"],
                    "position": c["position"],
                    "is_reversed": c["is_reversed"],
                    "element": c["element"],
                    "number": c.get("number"),
                }
                for c in drawn_cards
            ],
            "context": context,
        }
        yield f"data: {json.dumps(meta, ensure_ascii=False)}\n\n"

        # 流式输出解读
        full_answer = []
        try:
            for chunk, chunk_type in llm_client.chat_stream(user_prompt, system_prompt, llm_config_override):
                if chunk_type == "thinking":
                    yield f"data: {json.dumps({'type': 'thinking', 'content': chunk}, ensure_ascii=False)}\n\n"
                else:
                    full_answer.append(chunk)
                    yield f"data: {json.dumps({'type': 'text', 'content': chunk}, ensure_ascii=False)}\n\n"
        except Exception as e:
            logger.error(f"[{session_id}] 流式LLM调用失败: {e}")
            yield f"data: {json.dumps({'type': 'error', 'content': str(e)}, ensure_ascii=False)}\n\n"
            return

        # 解读完成后保存 session
        save_session(session_id, question, spread_name, drawn_cards, "".join(full_answer), used_chunks)

        # 结束标记
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

        logger.info(f"[{session_id}] 解读完成")


# 全局单例
tarot_interpreter = TarotInterpreter()
