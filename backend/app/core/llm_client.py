"""
llm_client.py
统一 LLM 调用层，支持两种模式：
  - ollama  : 调用本地 Ollama API
  - remote  : 调用远程 OpenAI 兼容接口（DeepSeek/硅基流动等）

运行时配置通过 LLMConfig 持有，优先级：
  请求参数 > 运行时 set_config() > settings 全局默认
"""

import json
import logging
from dataclasses import dataclass
from typing import Generator, List, Optional, Tuple

import requests

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class LLMConfig:
    """LLM 运行时配置，可由前端动态设置"""
    
    provider: str = "remote"  # "ollama" | "remote"
    
    # Ollama 本地配置
    ollama_base_url: str = ""
    ollama_model: str = ""
    
    # 远程 API 配置
    remote_base_url: str = ""
    remote_api_key: str = ""
    remote_model: str = ""
    
    # 推理参数
    temperature: float = 0.7
    top_p: float = 0.9
    max_tokens: int = 4096
    
    def effective_ollama_url(self) -> str:
        return self.ollama_base_url or settings.ollama_base_url
    
    def effective_ollama_model(self) -> str:
        return self.ollama_model or settings.ollama_model
    
    def effective_remote_url(self) -> str:
        return self.remote_base_url or settings.remote_base_url
    
    def effective_remote_model(self) -> str:
        return self.remote_model or settings.remote_model


class LLMClient:
    """
    统一 LLM 调用客户端
    全局单例，持有当前运行时配置
    """
    
    def __init__(self):
        self._config = LLMConfig(
            provider=settings.llm_provider,
            ollama_base_url=settings.ollama_base_url,
            ollama_model=settings.ollama_model,
            remote_base_url=settings.remote_base_url,
            remote_api_key=settings.remote_api_key,
            remote_model=settings.remote_model,
            temperature=settings.temperature,
            top_p=settings.top_p,
            max_tokens=settings.max_tokens,
        )
    
    def set_config(self, config: LLMConfig):
        """更新运行时配置"""
        self._config = config
        logger.info(f"[LLMClient] 配置已更新 -> provider={config.provider}, model={config.effective_ollama_model() if config.provider == 'ollama' else config.effective_remote_model()}")
    
    def get_config(self) -> LLMConfig:
        return self._config
    
    # ── Ollama 调用 ───────────────────────────────────────────────
    def _call_ollama(self, prompt: str, system: str, config: LLMConfig) -> Tuple[str, Optional[str]]:
        url = f"{config.effective_ollama_url()}/api/chat"
        payload = {
            "model": config.effective_ollama_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "options": {
                "temperature": config.temperature,
                "top_p": config.top_p,
            },
        }
        response = requests.post(url, json=payload, timeout=600)
        response.raise_for_status()
        data = response.json()
        message = data.get("message", {})
        content = message.get("content", "")
        thinking = message.get("thinking", None)
        return content, thinking

    def _call_ollama_messages(self, messages: List[dict], config: LLMConfig) -> Tuple[str, Optional[str]]:
        """支持多轮消息列表的 Ollama 调用"""
        url = f"{config.effective_ollama_url()}/api/chat"
        payload = {
            "model": config.effective_ollama_model(),
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": config.temperature,
                "top_p": config.top_p,
            },
        }
        response = requests.post(url, json=payload, timeout=600)
        response.raise_for_status()
        data = response.json()
        message = data.get("message", {})
        content = message.get("content", "")
        thinking = message.get("thinking", None)
        return content, thinking
    
    # ── 远程 API 调用 ─────────────────────────────────────────────
    def _call_remote(self, prompt: str, system: str, config: LLMConfig) -> Tuple[str, Optional[str]]:
        url = f"{config.effective_remote_url().rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.remote_api_key}",
        }
        payload = {
            "model": config.effective_remote_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": config.temperature,
            "top_p": config.top_p,
            "max_tokens": config.max_tokens,
            "stream": False,
        }
        response = requests.post(url, json=payload, headers=headers, timeout=600)
        response.raise_for_status()
        data = response.json()
        choice = data.get("choices", [{}])[0]
        message = choice.get("message", {})
        content = message.get("content", "")
        # DeepSeek-R1 等推理模型会返回 reasoning_content
        thinking = message.get("reasoning_content", None)
        return content, thinking

    def _call_remote_messages(self, messages: List[dict], config: LLMConfig) -> Tuple[str, Optional[str]]:
        """支持多轮消息列表的远程 API 调用"""
        url = f"{config.effective_remote_url().rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.remote_api_key}",
        }
        payload = {
            "model": config.effective_remote_model(),
            "messages": messages,
            "temperature": config.temperature,
            "top_p": config.top_p,
            "max_tokens": config.max_tokens,
            "stream": False,
        }
        response = requests.post(url, json=payload, headers=headers, timeout=600)
        response.raise_for_status()
        data = response.json()
        choice = data.get("choices", [{}])[0]
        message = choice.get("message", {})
        content = message.get("content", "")
        thinking = message.get("reasoning_content", None)
        return content, thinking
    
    # ── Ollama 流式调用 ───────────────────────────────────────────
    def _stream_ollama(self, prompt: str, system: str, config: LLMConfig) -> Generator[Tuple[str, str], None, None]:
        """yield (chunk_text, chunk_type)"""
        url = f"{config.effective_ollama_url()}/api/chat"
        payload = {
            "model": config.effective_ollama_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": True,
            "options": {"temperature": config.temperature, "top_p": config.top_p},
        }
        with requests.post(url, json=payload, timeout=600, stream=True) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                msg = data.get("message", {})
                thinking_chunk = msg.get("thinking", "")
                content_chunk = msg.get("content", "")
                if thinking_chunk:
                    yield (thinking_chunk, "thinking")
                if content_chunk:
                    yield (content_chunk, "text")
                if data.get("done"):
                    break

    def _stream_ollama_messages(self, messages: List[dict], config: LLMConfig) -> Generator[Tuple[str, str], None, None]:
        """多轮消息列表的 Ollama 流式调用"""
        url = f"{config.effective_ollama_url()}/api/chat"
        payload = {
            "model": config.effective_ollama_model(),
            "messages": messages,
            "stream": True,
            "options": {"temperature": config.temperature, "top_p": config.top_p},
        }
        with requests.post(url, json=payload, timeout=600, stream=True) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                msg = data.get("message", {})
                thinking_chunk = msg.get("thinking", "")
                content_chunk = msg.get("content", "")
                if thinking_chunk:
                    yield (thinking_chunk, "thinking")
                if content_chunk:
                    yield (content_chunk, "text")
                if data.get("done"):
                    break
    
    # ── 远程 API 流式调用 ─────────────────────────────────────────
    def _stream_remote(self, prompt: str, system: str, config: LLMConfig) -> Generator[Tuple[str, str], None, None]:
        """yield (chunk_text, chunk_type)"""
        url = f"{config.effective_remote_url().rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.remote_api_key}",
        }
        payload = {
            "model": config.effective_remote_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": config.temperature,
            "top_p": config.top_p,
            "max_tokens": config.max_tokens,
            "stream": True,
        }
        with requests.post(url, json=payload, headers=headers, timeout=600, stream=True) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                text = line.decode("utf-8") if isinstance(line, bytes) else line
                if text.startswith("data:"):
                    text = text[5:].strip()
                if text == "[DONE]":
                    break
                try:
                    data = json.loads(text)
                except Exception:
                    continue
                delta = data.get("choices", [{}])[0].get("delta", {})
                thinking_chunk = delta.get("reasoning_content", "") or ""
                content_chunk = delta.get("content", "") or ""
                if thinking_chunk:
                    yield (thinking_chunk, "thinking")
                if content_chunk:
                    yield (content_chunk, "text")

    def _stream_remote_messages(self, messages: List[dict], config: LLMConfig) -> Generator[Tuple[str, str], None, None]:
        """多轮消息列表的远程 API 流式调用"""
        url = f"{config.effective_remote_url().rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.remote_api_key}",
        }
        payload = {
            "model": config.effective_remote_model(),
            "messages": messages,
            "temperature": config.temperature,
            "top_p": config.top_p,
            "max_tokens": config.max_tokens,
            "stream": True,
        }
        with requests.post(url, json=payload, headers=headers, timeout=600, stream=True) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                text = line.decode("utf-8") if isinstance(line, bytes) else line
                if text.startswith("data:"):
                    text = text[5:].strip()
                if text == "[DONE]":
                    break
                try:
                    data = json.loads(text)
                except Exception:
                    continue
                delta = data.get("choices", [{}])[0].get("delta", {})
                thinking_chunk = delta.get("reasoning_content", "") or ""
                content_chunk = delta.get("content", "") or ""
                if thinking_chunk:
                    yield (thinking_chunk, "thinking")
                if content_chunk:
                    yield (content_chunk, "text")
    
    # ── 统一流式接口 ─────────────────────────────────────────────
    def chat_stream(self, prompt: str, system: str, config_override: Optional[LLMConfig] = None) -> Generator[Tuple[str, str], None, None]:
        """流式调用，yield (chunk_text, chunk_type)"""
        cfg = config_override or self._config
        if cfg.provider == "remote":
            if not cfg.remote_api_key:
                raise ValueError("远程 API 未配置：请填写 API Key")
            yield from self._stream_remote(prompt, system, cfg)
        else:
            yield from self._stream_ollama(prompt, system, cfg)

    def chat_stream_messages(self, messages: List[dict], config_override: Optional[LLMConfig] = None) -> Generator[Tuple[str, str], None, None]:
        """多轮消息列表的流式调用，yield (chunk_text, chunk_type)"""
        cfg = config_override or self._config
        if cfg.provider == "remote":
            if not cfg.remote_api_key:
                raise ValueError("远程 API 未配置：请填写 API Key")
            yield from self._stream_remote_messages(messages, cfg)
        else:
            yield from self._stream_ollama_messages(messages, cfg)
    
    # ── 统一同步接口 ─────────────────────────────────────────────
    def chat(self, prompt: str, system: str, config_override: Optional[LLMConfig] = None) -> Tuple[str, Optional[str]]:
        """同步调用"""
        cfg = config_override or self._config
        try:
            if cfg.provider == "remote":
                if not cfg.remote_api_key:
                    raise ValueError("远程 API 未配置：请填写 API Key")
                return self._call_remote(prompt, system, cfg)
            else:
                return self._call_ollama(prompt, system, cfg)
        except requests.exceptions.Timeout:
            raise RuntimeError("模型调用超时，请检查服务是否正常运行")
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(f"无法连接到模型服务: {e}")
        except requests.exceptions.HTTPError as e:
            raise RuntimeError(f"模型 API 返回错误: {e.response.status_code}")

    def chat_messages(self, messages: List[dict], config_override: Optional[LLMConfig] = None) -> Tuple[str, Optional[str]]:
        """多轮消息列表的同步调用"""
        cfg = config_override or self._config
        try:
            if cfg.provider == "remote":
                if not cfg.remote_api_key:
                    raise ValueError("远程 API 未配置：请填写 API Key")
                return self._call_remote_messages(messages, cfg)
            else:
                return self._call_ollama_messages(messages, cfg)
        except requests.exceptions.Timeout:
            raise RuntimeError("模型调用超时，请检查服务是否正常运行")
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(f"无法连接到模型服务: {e}")
        except requests.exceptions.HTTPError as e:
            raise RuntimeError(f"模型 API 返回错误: {e.response.status_code}")
    
    # ── 工具方法 ───────────────────────────────────────────────
    def list_ollama_models(self, base_url: str = None) -> list:
        """获取本地 Ollama 模型列表"""
        url = f"{(base_url or settings.ollama_base_url).rstrip('/')}/api/tags"
        try:
            resp = requests.get(url, timeout=5)
            resp.raise_for_status()
            models = resp.json().get("models", [])
            return [{"name": m.get("name", ""), "size": m.get("size", 0)} for m in models]
        except Exception as e:
            logger.warning(f"[LLMClient] 拉取模型列表失败: {e}")
            return []


# 全局单例
llm_client = LLMClient()



@dataclass
class LLMConfig:
    """LLM 运行时配置，可由前端动态设置"""
    
    provider: str = "remote"  # "ollama" | "remote"
    
    # Ollama 本地配置
    ollama_base_url: str = ""
    ollama_model: str = ""
    
    # 远程 API 配置
    remote_base_url: str = ""
    remote_api_key: str = ""
    remote_model: str = ""
    
    # 推理参数
    temperature: float = 0.7
    top_p: float = 0.9
    max_tokens: int = 4096
    
    def effective_ollama_url(self) -> str:
        return self.ollama_base_url or settings.ollama_base_url
    
    def effective_ollama_model(self) -> str:
        return self.ollama_model or settings.ollama_model
    
    def effective_remote_url(self) -> str:
        return self.remote_base_url or settings.remote_base_url
    
    def effective_remote_model(self) -> str:
        return self.remote_model or settings.remote_model


class LLMClient:
    """
    统一 LLM 调用客户端
    全局单例，持有当前运行时配置
    """
    
    def __init__(self):
        self._config = LLMConfig(
            provider=settings.llm_provider,
            ollama_base_url=settings.ollama_base_url,
            ollama_model=settings.ollama_model,
            remote_base_url=settings.remote_base_url,
            remote_api_key=settings.remote_api_key,
            remote_model=settings.remote_model,
            temperature=settings.temperature,
            top_p=settings.top_p,
            max_tokens=settings.max_tokens,
        )
    
    def set_config(self, config: LLMConfig):
        """更新运行时配置"""
        self._config = config
        logger.info(f"[LLMClient] 配置已更新 -> provider={config.provider}, model={config.effective_ollama_model() if config.provider == 'ollama' else config.effective_remote_model()}")
    
    def get_config(self) -> LLMConfig:
        return self._config
    
    # ── Ollama 调用 ───────────────────────────────────────────────
    def _call_ollama(self, prompt: str, system: str, config: LLMConfig) -> Tuple[str, Optional[str]]:
        url = f"{config.effective_ollama_url()}/api/chat"
        payload = {
            "model": config.effective_ollama_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "options": {
                "temperature": config.temperature,
                "top_p": config.top_p,
            },
        }
        response = requests.post(url, json=payload, timeout=600)
        response.raise_for_status()
        data = response.json()
        message = data.get("message", {})
        content = message.get("content", "")
        thinking = message.get("thinking", None)
        return content, thinking
    
    # ── 远程 API 调用 ─────────────────────────────────────────────
    def _call_remote(self, prompt: str, system: str, config: LLMConfig) -> Tuple[str, Optional[str]]:
        url = f"{config.effective_remote_url().rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.remote_api_key}",
        }
        payload = {
            "model": config.effective_remote_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": config.temperature,
            "top_p": config.top_p,
            "max_tokens": config.max_tokens,
            "stream": False,
        }
        response = requests.post(url, json=payload, headers=headers, timeout=600)
        response.raise_for_status()
        data = response.json()
        choice = data.get("choices", [{}])[0]
        message = choice.get("message", {})
        content = message.get("content", "")
        # DeepSeek-R1 等推理模型会返回 reasoning_content
        thinking = message.get("reasoning_content", None)
        return content, thinking
    
    # ── Ollama 流式调用 ───────────────────────────────────────────
    def _stream_ollama(self, prompt: str, system: str, config: LLMConfig) -> Generator[Tuple[str, str], None, None]:
        """yield (chunk_text, chunk_type)"""
        url = f"{config.effective_ollama_url()}/api/chat"
        payload = {
            "model": config.effective_ollama_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": True,
            "options": {"temperature": config.temperature, "top_p": config.top_p},
        }
        with requests.post(url, json=payload, timeout=600, stream=True) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                msg = data.get("message", {})
                thinking_chunk = msg.get("thinking", "")
                content_chunk = msg.get("content", "")
                if thinking_chunk:
                    yield (thinking_chunk, "thinking")
                if content_chunk:
                    yield (content_chunk, "text")
                if data.get("done"):
                    break
    
    # ── 远程 API 流式调用 ─────────────────────────────────────────
    def _stream_remote(self, prompt: str, system: str, config: LLMConfig) -> Generator[Tuple[str, str], None, None]:
        """yield (chunk_text, chunk_type)"""
        url = f"{config.effective_remote_url().rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.remote_api_key}",
        }
        payload = {
            "model": config.effective_remote_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": config.temperature,
            "top_p": config.top_p,
            "max_tokens": config.max_tokens,
            "stream": True,
        }
        with requests.post(url, json=payload, headers=headers, timeout=600, stream=True) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                text = line.decode("utf-8") if isinstance(line, bytes) else line
                if text.startswith("data:"):
                    text = text[5:].strip()
                if text == "[DONE]":
                    break
                try:
                    data = json.loads(text)
                except Exception:
                    continue
                delta = data.get("choices", [{}])[0].get("delta", {})
                thinking_chunk = delta.get("reasoning_content", "") or ""
                content_chunk = delta.get("content", "") or ""
                if thinking_chunk:
                    yield (thinking_chunk, "thinking")
                if content_chunk:
                    yield (content_chunk, "text")
    
    # ── 统一流式接口 ─────────────────────────────────────────────
    def chat_stream(self, prompt: str, system: str, config_override: Optional[LLMConfig] = None) -> Generator[Tuple[str, str], None, None]:
        """流式调用，yield (chunk_text, chunk_type)"""
        cfg = config_override or self._config
        if cfg.provider == "remote":
            if not cfg.remote_api_key:
                raise ValueError("远程 API 未配置：请填写 API Key")
            yield from self._stream_remote(prompt, system, cfg)
        else:
            yield from self._stream_ollama(prompt, system, cfg)
    
    # ── 统一同步接口 ─────────────────────────────────────────────
    def chat(self, prompt: str, system: str, config_override: Optional[LLMConfig] = None) -> Tuple[str, Optional[str]]:
        """同步调用"""
        cfg = config_override or self._config
        try:
            if cfg.provider == "remote":
                if not cfg.remote_api_key:
                    raise ValueError("远程 API 未配置：请填写 API Key")
                return self._call_remote(prompt, system, cfg)
            else:
                return self._call_ollama(prompt, system, cfg)
        except requests.exceptions.Timeout:
            raise RuntimeError("模型调用超时，请检查服务是否正常运行")
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(f"无法连接到模型服务: {e}")
        except requests.exceptions.HTTPError as e:
            raise RuntimeError(f"模型 API 返回错误: {e.response.status_code}")
    
    # ── 工具方法 ───────────────────────────────────────────────
    def list_ollama_models(self, base_url: str = None) -> list:
        """获取本地 Ollama 模型列表"""
        url = f"{(base_url or settings.ollama_base_url).rstrip('/')}/api/tags"
        try:
            resp = requests.get(url, timeout=5)
            resp.raise_for_status()
            models = resp.json().get("models", [])
            return [{"name": m.get("name", ""), "size": m.get("size", 0)} for m in models]
        except Exception as e:
            logger.warning(f"[LLMClient] 拉取模型列表失败: {e}")
            return []


# 全局单例
llm_client = LLMClient()
