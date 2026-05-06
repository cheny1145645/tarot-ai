# CHANGELOG — Tarot AI v1.1.0

> 更新时间：2026-03-24  
> 文档作者：AI 协作记录

---

## 版本说明

v1.1.0 是基于 v1.0.0 之上的三项大升级：
1. **小阿尔卡纳56张独立牌义** — 彻底解决"同花色牌共享关键词"问题
2. **追问真正多轮 + SSE 流式** — 追问功能从"伪上下文"升级到真正的多轮对话
3. **前端工程重构 + 向量检索 RAG 升级** — 代码可维护性 + 检索精度双提升

---

## 一、小阿尔卡纳 56 张独立牌义

### 问题

原版：56张小阿尔卡纳共用花色关键词，例如权杖1~权杖国王都用相同的「行动/创造/热情/事业」，AI 解读时缺乏每张牌的独特性。

### 修复内容

**`backend/app/core/tarot_knowledge.py`**：

- 新增 `MINOR_ARCANA_DATA` 字典，覆盖全部 56 张小牌：
  - 每张牌独立的 `正位牌义`（一句话概括，含情境描述）
  - 每张牌独立的 `逆位牌义`
  - 每张牌独立的 `keywords` 列表（4~5个）
- 22 张大阿尔卡纳同步补充 `upright_meaning` 和 `reversed_meaning` 字段
- `suits` 字典新增 `suit_theme`、`suit_guidance` 字段（花色系列背景参考）
- 小牌生成逻辑改为从 `MINOR_ARCANA_DATA` 取独立数据，同时保留 `suit_keywords` 和 `suit_guidance`

**`backend/app/core/interpreter.py`**：

- `_build_cards_info()` 重写：
  - 根据 `is_reversed` 自动选择 `upright_meaning` 或 `reversed_meaning`
  - 大牌和小牌分别处理；小牌额外注入 `suit_guidance`（花色系列背景）
  - 形成"单牌独立牌义 + 花色背景参考"双层知识结构

### 效果

每张牌现在有独特的描述语，例如：
- 权杖1正位：「新灵感燃起，创业冲动，热情迸发，是行动的起点和潜能的种子」
- 圣杯5正位：「聚焦于失去，沉溺悲伤，看不见依然存在的东西，需要哀悼但也需要转身」
- 宝剑8逆位：「重新拥有决断力，从禁锢的思维中突破；或仍在回避改变」

---

## 二、追问功能升级为真正多轮对话 + SSE 流式

### 问题

原版追问：每次追问都是一个独立的单轮请求，AI 不知道"上一个追问是什么、得到了什么答案"。

### 修复内容

**后端 `backend/app/core/llm_client.py`**：
- 新增 6 个方法支持多轮 messages 列表：
  - `_call_ollama_messages()` / `_call_remote_messages()` — 同步多轮
  - `_stream_ollama_messages()` / `_stream_remote_messages()` — 流式多轮
  - `chat_messages(messages)` — 统一同步多轮入口
  - `chat_stream_messages(messages)` — 统一流式多轮入口

**后端 `backend/app/api/tarot.py`**：
- `FollowupRequest` 新增 `history: Optional[list]` 字段
- 新增 `POST /api/tarot/followup/stream` — SSE 流式追问端点
- 旧 `POST /api/tarot/followup` — 升级为真正多轮（保留兼容）
- messages 结构：`[system(牌局背景), ...history, user(当前追问)]`

**前端 `index.html`**：
- `currentInterpretationContext` 新增 `followupHistory: []`，每次新解读重置
- `sendFollowup()` 完全重写：
  - 调用 `/followup/stream` SSE 端点
  - 问题立即渲染，答案逐字流入（体验与主解读一致）
  - 每轮完成后追加 `{role: user/assistant, content}` 到历史
  - 下次追问携带完整历史，AI 真正"记得"之前说了什么

---

## 三、前端工程重构

### 改动

- 从 `index.html` 提取视频采集模块（~350行）→ `static/js/video-collector.js`
- 从 `index.html` 提取知识图谱模块（~200行）→ `static/js/knowledge-graph.js`
- `index.html` 中对应位置替换为注释占位
- `index.html` `</body>` 前加 `<script src>` 引用两个外部文件
- FastAPI 已挂载 `/static` 静态文件服务（`main.py`），引用路径生效

### 效果

`index.html` 从 ~6300 行精简至 ~5850 行，视频采集和知识图谱模块独立维护。

---

## 四、向量检索 + RAG 升级

### 架构

新增 `backend/app/core/vector_store.py`：
- 调用 **Ollama `/api/embeddings`** 生成向量（复用已有 Ollama 连接）
- 向量持久化到 `data/vectors/ext_knowledge.npy` + `data/vectors/ext_knowledge.json`
- 使用 **numpy cosine 相似度** 做语义检索
- 支持的嵌入模型：`nomic-embed-text`（推荐）→ `mxbai-embed-large` → 当前对话模型（fallback）

### 检索升级

`ext_knowledge.py` 的 `search()` 方法升级为 **混合检索 + RRF 融合**：
1. BM25 关键词召回 top-K×3
2. 向量语义召回 top-K×3（Ollama 不可达时跳过）
3. **Reciprocal Rank Fusion (RRF)** 融合两路排名 → 最终 top-K
4. 知识图谱增强（附加图谱上下文）

### 降级策略

- Ollama 未运行 / 嵌入失败 → 自动纯 BM25，不中断服务
- 向量索引为空（旧文档）→ 触发降级，不影响检索结果（只是没有语义维度）

### 联动更新

- `ingest_document()` 入库时同步写向量索引
- `delete_document()` 删除时同步删除向量索引
- 视频知识审核入库时同步写向量索引（`video_knowledge_extractor.py`）

### 新增 API

- `POST /api/knowledge/vector/rebuild` — 重建全量向量索引
- `GET /api/knowledge/stats` — 新增 `vector_index_size` 字段

### 新增依赖

- `numpy==1.24.4`（已安装）
- **注意**：`sentence-transformers` 在 Python 3.8 + Windows 32bit 环境下无法安装（torch 不提供预编译 wheel），已改为通过 Ollama API 获取嵌入，**不需要额外安装任何包**

### 前端展示

"导入知识"标签页底部新增：
- 向量索引状态卡片（显示已建索引条数、覆盖率、检索模式说明）
- "重建索引"按钮（触发 `POST /api/knowledge/vector/rebuild`）

---

## 五、启用向量检索的步骤

1. 确保 Ollama 已运行（`ollama serve`）
2. 推荐安装嵌入专用模型：`ollama pull nomic-embed-text`（约 274MB）
3. 打开塔罗 AI → 知识库 → 导入知识 → 点击"重建索引"
4. 重建完成后，后续检索自动使用向量+BM25 混合模式

> 不想单独安装嵌入模型也没关系，系统会用当前配置的对话模型（如 qwen2.5:7b）生成嵌入，效果稍逊但可用。

---

## 六、当前已知问题 / 未来计划

| 项目 | 状态 | 说明 |
|------|------|------|
| 历史记录 JS 提取 | 待完成 | 牵涉跨模块全局变量，暂保留内联 |
| 设置页 JS 提取 | 待完成 | 同上 |
| 向量索引自动增量同步 | 已实现 | 新导入文档自动建向量 |
| 旧文档向量补建 | 手动触发 | 通过"重建索引"按钮 |
| nomic-embed-text 中文效果 | 良好 | 经测试中英文均支持 |

---

*由 AI 自动生成于 2026-03-24*
