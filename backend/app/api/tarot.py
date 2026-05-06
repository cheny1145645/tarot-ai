"""
塔罗牌API路由
参考 legal-rag 的异步化设计
"""

import copy
import json
import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.config import settings
from app.core.interpreter import tarot_interpreter
from app.core.llm_client import llm_client, LLMConfig
from app.core.tarot_knowledge import tarot_kb
from app.core.reading_store import rate_session, get_session, list_sessions, get_score_stats

router = APIRouter(prefix="/api/tarot", tags=["塔罗牌"])
logger = logging.getLogger(__name__)


# ── 请求/响应模型 ─────────────────────────────────────────────
class DrawRequest(BaseModel):
    """抽牌请求"""
    spread: str = "三牌阵"


class InterpretRequest(BaseModel):
    """解读请求"""
    question: str = ""
    spread: str = "三牌阵"
    drawn_cards: Optional[list] = None  # 可选指定牌
    style: str = "default"  # 解读风格：default / concise / story / psychology / spiritual

    # LLM配置覆盖
    llm_provider: Optional[str] = None
    llm_ollama_model: Optional[str] = None
    llm_remote_model: Optional[str] = None
    llm_remote_base_url: Optional[str] = None
    llm_remote_api_key: Optional[str] = None


# ── 配置相关请求/响应模型 ─────────────────────────────────────
class LLMConfigRequest(BaseModel):
    """LLM配置请求"""
    provider: str = "remote"
    ollama_url: str = ""
    ollama_model: str = ""
    remote_url: str = ""
    remote_api_key: str = ""
    remote_model: str = ""
    temperature: float = 0.7
    max_tokens: int = 4096


class LLMConfigResponse(BaseModel):
    """LLM配置响应"""
    provider: str
    ollama_url: str
    ollama_model: str
    remote_url: str
    remote_api_key: str  # 返回时可以隐藏部分
    remote_model: str
    temperature: float
    max_tokens: int


class InterpretResponse(BaseModel):
    """解读响应"""
    session_id: str
    question: str
    spread: str
    cards: list
    answer: str
    thinking: Optional[str] = None
    context: str


# ── 基础信息接口 ─────────────────────────────────────────────
@router.get("/cards")
async def get_all_cards():
    """获取所有78张牌"""
    return {
        "cards": tarot_kb.get_all_cards(),
        "major_arcana": tarot_kb.get_major_arcana(),
        "minor_arcana": tarot_kb.get_minor_arcana(),
    }


@router.get("/spreads")
async def get_all_spreads():
    """获取所有牌阵"""
    return {"spreads": tarot_kb.get_all_spreads()}


@router.get("/elements")
async def get_elements():
    """获取四元素含义"""
    return {"elements": tarot_kb.elements}


@router.get("/numbers")
async def get_numbers():
    """获取数字灵数"""
    return {"numbers": tarot_kb.numbers}


@router.get("/planets")
async def get_planets():
    """获取行星含义"""
    return {"planets": tarot_kb.planets}


# ── 抽牌接口 ─────────────────────────────────────────────
@router.post("/draw")
async def draw_cards(request: DrawRequest):
    """抽牌接口"""
    try:
        spread = tarot_kb.get_spread(request.spread)
        if not spread:
            raise HTTPException(status_code=400, detail=f"未知的牌阵: {request.spread}")

        cards = tarot_interpreter.draw_cards(request.spread)

        return {
            "spread": request.spread,
            "positions": spread["positions"],
            "cards": [
                {
                    "name": c["name"],
                    "en_name": c.get("en_name"),
                    "position": c["position"],
                    "position_meaning": c["position_meaning"],
                    "is_reversed": c["is_reversed"],
                    "element": c["element"],
                    "number": c.get("number"),
                    "suit": c.get("suit"),
                    "keywords": c.get("keywords", []),
                }
                for c in cards
            ],
        }
    except Exception as e:
        logger.error(f"抽牌失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── LLM配置接口 ────────────────────────────────────────────
@router.get("/config")
async def get_config():
    """获取当前LLM配置"""
    try:
        cfg = llm_client.get_config()
        # 隐藏API Key的部分信息
        masked_key = "***" + cfg.remote_api_key[-4:] if cfg.remote_api_key and len(cfg.remote_api_key) > 4 else ""

        return {
            "provider": cfg.provider,
            "ollama_url": cfg.effective_ollama_url(),
            "ollama_model": cfg.effective_ollama_model(),
            "remote_url": cfg.effective_remote_url(),
            "remote_api_key": masked_key,
            "remote_model": cfg.effective_remote_model(),
            "temperature": cfg.temperature,
            "max_tokens": cfg.max_tokens,
        }
    except Exception as e:
        logger.error(f"获取配置失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/config")
async def update_config(request: LLMConfigRequest):
    """更新LLM配置"""
    try:
        new_config = LLMConfig(
            provider=request.provider,
            ollama_base_url=request.ollama_url,
            ollama_model=request.ollama_model,
            remote_base_url=request.remote_url,
            remote_api_key=request.remote_api_key,
            remote_model=request.remote_model,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )

        llm_client.set_config(new_config)
        logger.info(f"[API] LLM配置已更新: provider={request.provider}")

        return {
            "status": "success",
            "message": "配置已更新",
            "config": {
                "provider": request.provider,
                "ollama_model": request.ollama_model,
                "remote_model": request.remote_model,
            },
        }
    except Exception as e:
        logger.error(f"更新配置失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/config/ollama/models")
async def list_ollama_models(base_url: Optional[str] = None):
    """获取Ollama可用模型列表"""
    try:
        url = base_url or settings.ollama_base_url
        models = llm_client.list_ollama_models(url)
        return {"models": models}
    except Exception as e:
        logger.error(f"获取Ollama模型列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── 同步解读接口 ─────────────────────────────────────────
@router.post("/interpret", response_model=InterpretResponse)
async def interpret(request: InterpretRequest):
    """同步解读接口"""
    try:
        # 处理LLM配置覆盖
        llm_override = _build_llm_override(request)
        
        result = tarot_interpreter.interpret(
            question=request.question,
            spread_name=request.spread,
            drawn_cards=request.drawn_cards,
            llm_config_override=llm_override,
            style=request.style,
        )
        
        return InterpretResponse(**result)
    except Exception as e:
        logger.error(f"解读失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── 流式解读接口 ─────────────────────────────────────────
@router.post("/interpret/stream")
async def interpret_stream(request: InterpretRequest, background_tasks: BackgroundTasks):
    """流式解读接口（SSE）"""
    try:
        # 处理LLM配置覆盖
        llm_override = _build_llm_override(request)
        
        def generate():
            for chunk in tarot_interpreter.interpret_stream(
                question=request.question,
                spread_name=request.spread,
                drawn_cards=request.drawn_cards,
                llm_config_override=llm_override,
                style=request.style,
            ):
                yield chunk
        
        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    except Exception as e:
        logger.error(f"流式解读失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── 辅助函数 ─────────────────────────────────────────────
def _build_llm_override(request: InterpretRequest) -> Optional[LLMConfig]:
    """构建LLM配置覆盖"""
    if not any([
        request.llm_provider,
        request.llm_ollama_model,
        request.llm_remote_model,
        request.llm_remote_base_url,
        request.llm_remote_api_key,
    ]):
        return None
    
    base_cfg = llm_client.get_config()
    llm_override = copy.copy(base_cfg)
    
    if request.llm_provider:
        llm_override.provider = request.llm_provider
    if request.llm_ollama_model:
        llm_override.ollama_model = request.llm_ollama_model
    if request.llm_remote_base_url:
        llm_override.remote_base_url = request.llm_remote_base_url
    if request.llm_remote_api_key:
        llm_override.remote_api_key = request.llm_remote_api_key
    if request.llm_remote_model:
        llm_override.remote_model = request.llm_remote_model
    
    return llm_override


# ── 追问接口 ─────────────────────────────────────────────
class FollowupRequest(BaseModel):
    """追问请求（支持真正多轮对话）"""
    session_id: str
    question: str
    original_question: str = ""
    spread: str = "三牌阵"
    cards: Optional[list] = None
    original_answer: str = ""
    # 多轮历史：[{"role": "user"|"assistant", "content": "..."}]
    # 前端负责维护并每次追问时传入完整历史（不含当前这条）
    history: Optional[list] = None
    
    # LLM配置覆盖
    llm_provider: Optional[str] = None
    llm_ollama_model: Optional[str] = None
    llm_remote_model: Optional[str] = None
    llm_remote_base_url: Optional[str] = None
    llm_remote_api_key: Optional[str] = None


class FollowupResponse(BaseModel):
    """追问响应"""
    session_id: str
    question: str
    answer: str


@router.post("/followup/stream")
async def followup_stream(request: FollowupRequest):
    """
    流式追问接口（SSE）- 真正多轮对话
    
    消息结构：
    - system: 追问专用 system prompt（含原始牌局背景）
    - history: 前端传来的已有多轮 Q&A
    - 当前 question 作为最新 user 消息
    """
    try:
        llm_override = _build_llm_override(request)
        
        # 构建 system prompt（包含原始牌局背景，让每轮追问都有上下文）
        cards_str = _build_cards_info(request.cards) if request.cards else "无"
        system_prompt = f"""你是一位专业的塔罗解读师，擅长深度解读和追问解答。

以下是本次解读的背景信息，请在所有追问中保持这个背景：

【原始问题】{request.original_question or "General Reading"}

【抽取的牌】
{cards_str}

【原始解读】
{request.original_answer}

---

请基于以上背景，针对用户的追问给出深入、有洞察力的回答。
- 直接回答追问，不要重复原始解读的内容
- 保持原来的解读风格：直接、有洞察、不废话
- 如果追问与牌面相关，要结合具体的牌来回答
- 如果追问超出牌面范围，如实说明但依然给出帮助"""

        # 构建多轮消息列表
        messages = [{"role": "system", "content": system_prompt}]
        
        # 加入历史对话（前端传来的已有 Q&A 轮次）
        history = request.history or []
        for h in history:
            role = h.get("role", "user")
            content = h.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        
        # 加入当前这条追问
        messages.append({"role": "user", "content": request.question})

        def generate():
            import json as _json
            full_answer = []
            try:
                for chunk, chunk_type in llm_client.chat_stream_messages(messages, llm_override):
                    if chunk_type == "thinking":
                        yield f"data: {_json.dumps({'type': 'thinking', 'content': chunk}, ensure_ascii=False)}\n\n"
                    else:
                        full_answer.append(chunk)
                        yield f"data: {_json.dumps({'type': 'text', 'content': chunk}, ensure_ascii=False)}\n\n"
            except Exception as e:
                logger.error(f"[{request.session_id}] 流式追问失败: {e}")
                yield f"data: {_json.dumps({'type': 'error', 'content': str(e)}, ensure_ascii=False)}\n\n"
                return
            yield f"data: {_json.dumps({'type': 'done'})}\n\n"
            logger.info(f"[{request.session_id}] 追问完成，共 {len(history)+1} 轮")

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    except Exception as e:
        logger.error(f"流式追问失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/followup", response_model=FollowupResponse)
async def followup(request: FollowupRequest):
    """
    同步追问接口（兼容旧版，推荐使用 /followup/stream）
    """
    try:
        llm_override = _build_llm_override(request)
        
        cards_str = _build_cards_info(request.cards) if request.cards else "无"
        system_prompt = f"""你是一位专业的塔罗解读师，擅长深度解读和追问解答。

以下是本次解读的背景信息：

【原始问题】{request.original_question or "General Reading"}
【抽取的牌】
{cards_str}
【原始解读】
{request.original_answer}

请基于以上背景，针对用户的追问给出深入、有洞察力的回答。直接回答，保持原来的解读风格。"""

        messages = [{"role": "system", "content": system_prompt}]
        history = request.history or []
        for h in history:
            role = h.get("role", "user")
            content = h.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": request.question})

        logger.info(f"[{request.session_id}] 同步追问（轮次 {len(history)+1}）: {request.question}")
        
        try:
            answer, _ = llm_client.chat_messages(messages, llm_override)
        except Exception as e:
            logger.error(f"[{request.session_id}] 追问LLM调用失败: {e}")
            answer = "抱歉，追问过程中出现了问题，请稍后再试。"
        
        return FollowupResponse(
            session_id=request.session_id,
            question=request.question,
            answer=answer,
        )
    except Exception as e:
        logger.error(f"追问失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))



# ── 打分接口 ─────────────────────────────────────────────
class RatingRequest(BaseModel):
    """打分请求"""
    session_id: str
    stars: int  # 1-5


@router.post("/rating")
async def rate_reading(request: RatingRequest):
    """
    对一次解读打分（1-5 星）
    
    打分后系统会自动将参与本次解读的知识片段权重上调（高分）或下调（低分），
    从而在后续解读中优先使用被验证过准确的知识。
    """
    result = rate_session(request.session_id, request.stars)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/rating/sessions")
async def get_reading_sessions(limit: int = 20):
    """获取最近的解读记录（含评分状态）"""
    sessions = list_sessions(limit=limit)
    return {"sessions": sessions, "total": len(sessions)}


@router.get("/rating/session/{session_id}")
async def get_reading_session(session_id: str):
    """获取某次解读的详情（含评分、用到的知识片段）"""
    s = get_session(session_id)
    if not s:
        raise HTTPException(status_code=404, detail=f"Session 不存在: {session_id}")
    return s


@router.get("/rating/stats")
async def get_rating_stats():
    """获取知识打分统计（高质量/低质量知识片段数）"""
    return get_score_stats()


def _build_cards_info(cards: list) -> str:
    """构建牌信息用于追问"""
    if not cards:
        return "无"
    info_parts = []
    for i, card in enumerate(cards, 1):
        pos = "逆位" if card.get("is_reversed") else "正位"
        info_parts.append(
            f"第{i}张：{card.get('name', '未知')}（{pos}）| 位置：{card.get('position', '')} | 元素：{card.get('element', '')}"
        )
    return "\n".join(info_parts)
