"""
配置文件
参考 legal-rag 设计，支持本地/远程模型动态切换
"""

from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    # 项目信息
    project_name: str = "塔罗牌AI智能解读系统"
    
    # API服务
    host: str = "0.0.0.0"
    port: int = 8001
    
    # LLM 配置 - 支持本地Ollama和远程API
    llm_provider: str = "remote"  # "ollama" | "remote"
    
    # Ollama 本地配置
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    
    # 远程API配置（DeepSeek/硅基流动等）
    remote_base_url: str = "https://api.siliconflow.cn/v1"
    remote_api_key: str = ""
    remote_model: str = "deepseek-ai/DeepSeek-R1"
    
    # 远程API预设
    remote_presets: dict = {
        "siliconflow": {
            "base_url": "https://api.siliconflow.cn/v1",
            "models": ["deepseek-ai/DeepSeek-R1", "Qwen/Qwen2.5-72B-Instruct"],
        },
        "deepseek": {
            "base_url": "https://api.deepseek.com/v1",
            "models": ["deepseek-chat", "deepseek-reasoner"],
        },
    }
    
    # 推理参数
    temperature: float = 0.7
    top_p: float = 0.9
    max_tokens: int = 4096
    
    # 知识库路径
    data_dir: str = "../data"
    
    class Config:
        env_file = ".env"


settings = Settings()
