# AI 短剧内容生产 × 多平台自动分发工作流（End-to-End Demo）

一套独立从零搭建的两段式 AI 自动化工作流，基于 **LangGraph + FastAPI + 多模态适配器 + FFmpeg + Playwright** 实现，覆盖：
1. **短剧内容生产**：一句创意 → 剧本与角色卡 → 结构化分镜 → 9:16 电影剧照 → 图生视频（I2V）与多角色配音 → 片头片尾 + `xfade` 转场 + 氛围 BGM 混音 9:16 成片；
2. **内容分发闭环**：自动抽帧批量生成 3 套平台封面（抖音 9:16 / 小红书 3:4 / B站 16:9）+ 3 种视频规格（9:16 完整版 / 3.5s 黄金钩子切片 / 16:9 横屏 B 站版）+ 4 平台差异化文案包 → 多平台自动发布与回执追踪。

## 架构流程图

```mermaid
flowchart LR
    A["创意输入 / 参数配置"] --> B["1. 剧本与分镜节点<br/>(GLM-4-Flash + Pydantic Schema)"]
    B --> C["2. 分镜出图节点<br/>(CogView-3-Flash / Pollinations 降级)"]
    C --> D["3. 配音与图生视频节点<br/>(Edge-TTS + CogVideoX-Flash / 运镜降级)"]
    D --> E["4. 电影级成片合成<br/>(片头片尾 + xfade转场 + BGM混音)"]
    E --> F["5. 分发素材批量裂变<br/>(3套封面 + 3规格视频 + 4平台文案)"]
    F --> G["6. 多平台自动发布<br/>(Playwright / Dry-Run 回执看板)"]
```

## 每段选型与「自研边界」说明

| 环节 | 第三方模型 / 工具 | 本人从零自研部分 |
| :--- | :--- | :--- |
| **编排与状态管理** | LangGraph、FastAPI | 两段 6 节点 `StateGraph` 编排、`MemorySaver` 状态检查点、SSE 实时进度流、全产物落盘与历史回放 |
| **剧本 → 分镜** | 智谱 `GLM-4-Flash`（兼容 DeepSeek / 硅基流动等 OpenAI 兼容接口，支持零 Key 兜底） | Pydantic 强约束分镜 JSON Schema、全局画风与角色外貌锚点注入、JSON 提取与失败重试 |
| **分镜 → 图片** | 智谱 `CogView-3-Flash` / Pollinations 免费 Flux | 错峰出图调度、9:16 分辨率标准化、外网限流超时自动降级兜底 |
| **图片 → 视频 → 成片** | 智谱 `CogVideoX-Flash`（异步 I2V）、Edge-TTS、FFmpeg（预留可灵/万相 Adapter） | 异步 I2V 任务提交与轮询状态机、多角色音色路由、Pillow 爆款描边字幕层渲染、电影片头片尾、`xfade` 转场链与氛围 BGM 混音 |
| **素材批量生成** | `GLM-4-Flash`、Pillow、FFmpeg | 自动批量生成抖音 9:16 / 小红书 3:4 / B站 16:9 三套封面；自动衍生 3.5s 钩子切片与 16:9 高斯模糊横屏版；4 平台差异化文案包 |
| **多平台自动发布** | Playwright | `BasePlatformPublisher` 抽象与 4 平台适配器、按平台自动匹配对应比例视频与封面、Dry-Run 校验回执与 Cookie 登录态自动填表双模式 |

## 快速启动

```powershell
# 1. 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 复制环境变量模板并填入免费智谱 API Key（可选，不填也可零 Key 运行）
Copy-Item .env.example .env

# 3. 启动可视化工作台
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# 浏览器打开 http://localhost:8000
```

如需启用 Playwright 真机自动填表，执行 `.\.venv\Scripts\playwright.exe install chromium` 并在 `cookies/{平台名}.json` 放入登录态即可。

## 7×24 小时免费云端部署（一键上线公网 Demo）

仓库已内置 `Dockerfile`（自动安装 Linux 中文字体，兼容 7860 与 `$PORT`）、`render.yaml` 与预置真 AI 成品样例（`demo_seed/demo_jinka_nixi`），打开公网链接即可零等待观看成片。

### 方式一：Render 免费部署（推荐，国内直连较稳）
1. 登录 [Render](https://dashboard.render.com) → 点击 **New +** → 选择 **Blueprint**（或 **Web Service**）；
2. 关联本 GitHub 仓库 `pink-lxf/Video-Generation`，Render 会自动识别 `render.yaml` 和 `Dockerfile`；
3. 在环境变量 `ZHIPU_API_KEY` 填入你的智谱免费 Key（不填也可预览预置成片与零 Key 模式），点击 **Deploy**，约 3 分钟即可获得永久公网 `https://xxx.onrender.com` 链接。

### 方式二：Hugging Face Spaces（免费 Docker 托管）
1. 登录 [Hugging Face Spaces](https://huggingface.co/spaces) → **Create new Space** → SDK 选择 **Docker** → Blank；
2. 将本仓库代码推送或同步至 Space，在 Space 的 **Settings → Variables and secrets** 中添加 Secret `ZHIPU_API_KEY`；
3. 自动构建完成后即可获得永久在线公网地址（默认监听 `7860` 端口）。

