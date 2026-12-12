from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class CharacterProfile(BaseModel):
    name: str = Field(..., description="角色名称")
    role: str = Field(..., description="角色定位")
    appearance: str = Field(..., description="视觉外貌锚点（用于保持生图角色一致性）")
    voice: str = Field(default="zh-CN-XiaoxiaoNeural", description="Edge-TTS 语音角色")


class ShotScene(BaseModel):
    shot_id: int = Field(..., description="分镜序号，从 1 开始")
    title: str = Field(..., description="镜头小标题")
    shot_type: str = Field(default="中景", description="景别：特写/近景/中景/全景")
    camera_motion: Literal["zoom_in", "zoom_out", "pan_left", "pan_right"] = Field(
        default="zoom_in", description="运镜方式"
    )
    visual_desc: str = Field(..., description="中文画面描述")
    image_prompt: str = Field(..., description="英文生图提示词")
    speaker: str = Field(..., description="说话人/旁白")
    dialogue: str = Field(..., description="台词/旁白文案")
    emotion: str = Field(default="紧张", description="情绪标签")
    duration_sec: float = Field(default=4.0, description="镜头时长（秒）")

    # 运行产物字段
    image_url: Optional[str] = None
    image_path: Optional[str] = None
    image_engine: Optional[str] = None
    audio_path: Optional[str] = None
    video_url: Optional[str] = None
    video_path: Optional[str] = None
    video_engine: Optional[str] = None


class DramaScript(BaseModel):
    title: str = Field(..., description="短剧剧名")
    genre: str = Field(..., description="题材类型")
    visual_style: str = Field(..., description="全局统一画风英文锚点")
    logline: str = Field(..., description="一句话核心卖点/钩子")
    characters: list[CharacterProfile] = Field(default_factory=list)
    shots: list[ShotScene] = Field(default_factory=list)
    llm_engine: str = Field(default="builtin-template", description="实际使用的剧本引擎")


class CoverAsset(BaseModel):
    style_name: str
    headline: str
    subheadline: str
    image_url: str
    image_path: str


class VideoVariant(BaseModel):
    variant_name: str
    aspect_ratio: str
    target_platforms: list[str]
    duration_sec: float
    video_url: str
    video_path: str


class PlatformCopy(BaseModel):
    platform: str
    titles: list[str]
    caption: str
    hashtags: list[str]
    first_comment: str
    best_post_time: str


class DistributionBundle(BaseModel):
    covers: list[CoverAsset] = Field(default_factory=list)
    video_variants: list[VideoVariant] = Field(default_factory=list)
    platform_copies: list[PlatformCopy] = Field(default_factory=list)


class PublishRecord(BaseModel):
    platform: str
    mode: str
    status: Literal["success", "simulated", "failed", "pending"]
    title_used: str
    video_variant: str
    cover_used: str
    receipt_id: str
    preview_url: str
    timestamp: str
    detail: str


class WorkflowRunRequest(BaseModel):
    topic: str = Field(default="外卖员捡到千亿集团继承人黑卡，反手买下刁难他的网红餐厅", description="短剧创意或题材")
    genre: str = Field(default="都市逆袭爽剧", description="短剧题材")
    style: str = Field(default="电影质感写实", description="画面风格")
    shot_count: int = Field(default=4, ge=3, le=6, description="分镜数量（3-6）")
    image_provider: str = Field(default="pollinations", description="zhipu | pollinations | local")
    video_provider: str = Field(default="kenburns", description="zhipu | kenburns | kling | wanx")
    publish_mode: str = Field(default="dry_run", description="dry_run | playwright")
    platforms: list[str] = Field(default_factory=lambda: ["抖音", "小红书", "B站", "视频号"])
    zhipu_api_key: Optional[str] = Field(default=None, description="可选：智谱免费全家桶 API Key")
    llm_api_key: Optional[str] = Field(default=None, description="可选覆盖 LLM Key")
    llm_base_url: Optional[str] = Field(default=None, description="可选覆盖 LLM Base URL")
    llm_model: Optional[str] = Field(default=None, description="可选覆盖 LLM Model")


class JobSnapshot(BaseModel):
    job_id: str
    status: Literal["running", "completed", "failed"] = "running"
    current_node: str = "init"
    progress: int = 0
    request: WorkflowRunRequest
    script: Optional[DramaScript] = None
    final_video_url: Optional[str] = None
    final_video_path: Optional[str] = None
    final_duration_sec: float = 0.0
    distribution: Optional[DistributionBundle] = None
    publish_records: list[PublishRecord] = Field(default_factory=list)
    node_timings: dict[str, float] = Field(default_factory=dict)
    logs: list[dict[str, Any]] = Field(default_factory=list)
    error: Optional[str] = None
