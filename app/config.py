from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "outputs"
STATIC_DIR = BASE_DIR / "static"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 智谱开放平台免费 Flash 全家桶（1 个 Key = 剧本 + 生图 + 图生视频）
    zhipu_api_key: str = ""
    zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4"

    # 其他 OpenAI 兼容 LLM
    llm_api_key: str = ""
    llm_base_url: str = "https://api.siliconflow.cn/v1"
    llm_model: str = "Qwen/Qwen2.5-7B-Instruct"

    image_provider: str = "pollinations"  # zhipu | pollinations | local
    video_provider: str = "kenburns"      # zhipu | kenburns | kling | wanx
    publish_mode: str = "dry_run"         # dry_run | playwright


settings = Settings()
