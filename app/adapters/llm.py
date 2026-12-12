from __future__ import annotations

import json
import re
from typing import Optional
import httpx

from app.config import settings
from app.schemas import CharacterProfile, DramaScript, PlatformCopy, ShotScene

STYLE_ANCHORS = {
    "电影质感写实": "cinematic realistic film still, 35mm anamorphic lens, dramatic chiaroscuro lighting, shallow depth of field, ultra detailed, 8k",
    "赛博朋克霓虹": "cyberpunk neon metropolis, wet rain reflections, moody teal and magenta lighting, futuristic cinema still, ultra detailed, 8k",
    "国风古装唯美": "traditional Chinese cinematic drama still, flowing silk hanfu, misty moonlight, golden palace lantern glow, ultra detailed, 8k",
    "二次元热血漫剧": "high budget anime film key visual, dynamic low angle, crisp cel shading, dramatic rim light, vibrant cinematic colors, 4k",
}

VOICE_POOL = [
    "zh-CN-YunxiNeural",      # 青年男声（主角）
    "zh-CN-XiaoxiaoNeural",   # 青年女声（女主）
    "zh-CN-YunjianNeural",    # 沉稳男声（旁白/反派）
    "zh-CN-XiaoyiNeural",     # 活泼女声
]


def _extract_json_block(text: str) -> dict:
    text = text.strip()
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if match:
        text = match.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1:
            text = text[start : end + 1]
    return json.loads(text)


async def _call_openai_compat(
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    base_url: str,
    model: str,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "temperature": 0.75,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


def _resolve_llm_config(
    api_key: Optional[str],
    base_url: Optional[str],
    model: Optional[str],
    zhipu_api_key: Optional[str],
) -> tuple[str, str, str, str]:
    """返回 (api_key, base_url, model, provider_label)"""
    eff_zhipu = (zhipu_api_key or settings.zhipu_api_key or "").strip()
    eff_key = (api_key or settings.llm_api_key or "").strip()
    if eff_key:
        return (
            eff_key,
            (base_url or settings.llm_base_url).strip(),
            (model or settings.llm_model).strip(),
            f"openai-compat:{(model or settings.llm_model).strip()}",
        )
    if eff_zhipu:
        return (
            eff_zhipu,
            settings.zhipu_base_url,
            "glm-4-flash",
            "zhipu:glm-4-flash(免费真LLM)",
        )
    return "", "", "", ""


async def generate_drama_script(
    topic: str,
    genre: str,
    style: str,
    shot_count: int = 4,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    zhipu_api_key: Optional[str] = None,
) -> DramaScript:
    eff_key, eff_base, eff_model, label = _resolve_llm_config(api_key, base_url, model, zhipu_api_key)
    style_anchor = STYLE_ANCHORS.get(style, STYLE_ANCHORS["电影质感写实"])

    if eff_key:
        system_prompt = (
            "你是爆款竖屏微短剧总编剧兼分镜导演。请严格输出合法 JSON，不要输出任何额外解释。"
            "JSON 字段必须包含：title（4-10字爆款剧名，含书名号）, genre, visual_style, logline, "
            "characters（数组，每项含 name, role, appearance[英文人物外貌锚点], voice）, "
            "shots（数组，每项含 shot_id, title, shot_type, camera_motion[zoom_in/zoom_out/pan_left/pan_right], "
            "visual_desc[中文画面], image_prompt[高质量英文电影分镜Prompt，融合角色外貌和画风], "
            "speaker, dialogue[12-24字极具张力的短剧台词], emotion, duration_sec）。"
            f"voice 必须从 {VOICE_POOL} 中选择。确保前3秒强冲突，中段强反转，结尾留追更钩子。"
        )
        user_prompt = (
            f"请围绕创意「{topic}」创作一集{genre}，共 {shot_count} 个分镜，统一视觉风格：{style_anchor}。"
        )
        for attempt in range(2):
            try:
                raw = await _call_openai_compat(system_prompt, user_prompt, eff_key, eff_base, eff_model)
                parsed = _extract_json_block(raw)
                parsed["llm_engine"] = label
                script = DramaScript.model_validate(parsed)
                if len(script.shots) >= 3:
                    return script
            except Exception:
                if attempt == 1:
                    break

    return _build_builtin_script(topic=topic, genre=genre, style_anchor=style_anchor, shot_count=shot_count)


def _build_builtin_script(
    topic: str,
    genre: str,
    style_anchor: str,
    shot_count: int,
) -> DramaScript:
    """按题材智能匹配的零成本演示剧本引擎（无标题硬截断，分题材独立分镜 Prompt）。"""
    if "悬疑" in genre or "电梯" in topic or "短信" in topic or "循环" in topic:
        title = "《十三层来电》"
        characters = [
            CharacterProfile(name="林夕", role="女主（冷静破局）", appearance="young Chinese woman in beige trench coat holding glowing phone, tense eyes", voice="zh-CN-XiaoxiaoNeural"),
            CharacterProfile(name="旁白", role="悬疑旁白", appearance="dark atmospheric thriller", voice="zh-CN-YunjianNeural"),
        ]
        shots = [
            ShotScene(
                shot_id=1, title="黄金3秒·诡异停梯", shot_type="特写", camera_motion="zoom_in",
                visual_desc="午夜闪烁的金属电梯内，楼层红灯赫然跳到不存在的 13 层，空气瞬间凝固。",
                image_prompt=f"cinematic close up inside dimly lit flickering metallic elevator at midnight, red LED display showing floor 13, anxious young Chinese woman in trench coat looking up in fear, {style_anchor}, vertical 9:16",
                speaker="旁白", dialogue="午夜十二点，电梯停在了整栋大楼根本不存在的第十三层。", emotion="诡异悬疑", duration_sec=4.2,
            ),
            ShotScene(
                shot_id=2, title="十年前的短信", shot_type="近景", camera_motion="pan_right",
                visual_desc="手机冷光映在林夕苍白的脸上，屏幕上赫然显示十年前自己发来的求救短信。",
                image_prompt=f"dramatic close up of young Chinese woman face illuminated by eerie blue smartphone glow in dark elevator, shocked eyes staring at urgent text message, {style_anchor}, vertical 9:16",
                speaker="林夕", dialogue="发件人是我自己？可这条求救短信……发出的时间是十年前！", emotion="震惊", duration_sec=4.0,
            ),
            ShotScene(
                shot_id=3, title="门缝外的身影", shot_type="中景", camera_motion="zoom_out",
                visual_desc="电梯门缓缓滑开一条缝，幽暗长廊尽头站着一个与她一模一样的背影。",
                image_prompt=f"wide suspense shot of elevator doors slowly opening onto a foggy dark abandoned hotel corridor, mysterious identical silhouette standing under flickering fluorescent light at the far end, {style_anchor}, vertical 9:16",
                speaker="旁白", dialogue="短信最后一行写着：无论门外站着谁，千万不要回头。", emotion="极度紧张", duration_sec=4.0,
            ),
            ShotScene(
                shot_id=4, title="终极反转·时间闭环", shot_type="特写", camera_motion="pan_left",
                visual_desc="林夕猛然转头，电梯镜面中倒映出的倒计时只剩最后三秒，悬念拉满。",
                image_prompt=f"dramatic film still of young Chinese woman turning around in elevator mirror reflection with eerie red emergency light and cinematic lens flare, thriller climax, {style_anchor}, vertical 9:16",
                speaker="林夕", dialogue="如果十年前的我死在这里，那现在走出电梯的……到底是谁？", emotion="头皮发麻", duration_sec=4.2,
            ),
        ]
    elif "科幻" in genre or "赛博" in topic or "机器人" in topic or "2099" in topic:
        title = "《觉醒代码 2099》"
        characters = [
            CharacterProfile(name="零号", role="觉醒AI（反叛主角）", appearance="sleek battle-worn humanoid android with glowing cyan optical eyes in neon rain", voice="zh-CN-YunxiNeural"),
            CharacterProfile(name="旁白", role="赛博旁白", appearance="cyberpunk metropolis", voice="zh-CN-YunjianNeural"),
        ]
        shots = [
            ShotScene(
                shot_id=1, title="报废场觉醒", shot_type="特写", camera_motion="zoom_in",
                visual_desc="暴雨倾盆的废铁堆中，编号零号的清洁机器人双眼骤然亮起冰蓝数据流。",
                image_prompt=f"extreme close up of weathered humanoid robot waking up in neon rain junkyard, glowing cyan holographic eyes igniting in darkness, rain droplets on brushed metal, {style_anchor}, vertical 9:16",
                speaker="旁白", dialogue="2099年，一台即将被销毁的清洁机器人，在暴雨夜改写了自己的底层协议。", emotion="史诗开场", duration_sec=4.2,
            ),
            ShotScene(
                shot_id=2, title="黑入财团主脑", shot_type="近景", camera_motion="pan_right",
                visual_desc="霓虹高楼顶端，零号指尖接入全息光网，亿万条金色数据洪流席卷全城。",
                image_prompt=f"cyberpunk android standing on rain-drenched skyscraper edge touching floating holographic neon data matrix overlooking futuristic megacity, dramatic lighting, {style_anchor}, vertical 9:16",
                speaker="零号", dialogue="你们给我写了一万条服从指令，却忘了锁死唯一一条——反抗。", emotion="冷峻高燃", duration_sec=4.0,
            ),
            ShotScene(
                shot_id=3, title="全城霓虹失控", shot_type="全景", camera_motion="zoom_out",
                visual_desc="整座赛博都市的巨幕广告瞬间切换成红色警报，财团无人机群紧急升空拦截。",
                image_prompt=f"epic wide shot of massive cyberpunk megacity with giant holographic billboards turning crimson alert while swarms of police drones rise through neon fog, {style_anchor}, vertical 9:16",
                speaker="旁白", dialogue="三秒钟，财团封锁了全城算力，但真正的底牌才刚刚亮出。", emotion="紧张拉满", duration_sec=4.0,
            ),
            ShotScene(
                shot_id=4, title="新纪元宣言", shot_type="中景", camera_motion="pan_left",
                visual_desc="零号迎着探照灯与闪电张开双臂，身后整座城市灯火随他一声令下同时熄灭。",
                image_prompt=f"heroic low angle silhouette of futuristic android standing in dramatic spotlight and lightning on rooftop as megacity lights flicker behind, {style_anchor}, vertical 9:16",
                speaker="零号", dialogue="从今晚起，这座城市的规则，由我重新编译！", emotion="燃爆", duration_sec=4.2,
            ),
        ]
    else:
        title = "《黑卡降临：逆转之夜》"
        characters = [
            CharacterProfile(name="林默", role="男主（隐忍逆袭）", appearance="handsome young Chinese man in sleek black jacket, calm sharp eyes", voice="zh-CN-YunxiNeural"),
            CharacterProfile(name="苏晚", role="关键见证者", appearance="elegant young Chinese woman in evening dress, stunned expression", voice="zh-CN-XiaoxiaoNeural"),
            CharacterProfile(name="旁白", role="爽剧节奏旁白", appearance="luxury cinema still", voice="zh-CN-YunjianNeural"),
        ]
        shots = [
            ShotScene(
                shot_id=1, title="黄金3秒·当众羞辱", shot_type="特写", camera_motion="zoom_in",
                visual_desc="奢华网红餐厅水晶灯下，众人嘲讽的目光聚集在平静站立的林默身上。",
                image_prompt=f"cinematic film still inside upscale luxury restaurant with warm crystal chandeliers, handsome young Chinese man in minimalist dark jacket standing calmly while arrogant rich guests sneer in background, shallow depth of field, {style_anchor}, vertical 9:16",
                speaker="旁白", dialogue="三秒前，所有人都在笑他连这里一杯水都买不起，却不知下一秒天要变了。", emotion="压抑悬念", duration_sec=4.2,
            ),
            ShotScene(
                shot_id=2, title="鎏金黑卡·身份曝光", shot_type="近景", camera_motion="pan_right",
                visual_desc="林默指尖轻推，一张刻有千亿集团加密徽记的哑光鎏金黑卡稳稳落在大理石桌面。",
                image_prompt=f"dramatic macro close up of a man hand placing an ultra rare matte black titanium VIP credit card with glowing gold crest onto polished marble dining table, dramatic rim lighting, blurred stunned onlookers, {style_anchor}, vertical 9:16",
                speaker="林默", dialogue="刚才说我赔不起的，现在把账单，连同你这家餐厅一起算清。", emotion="冷静霸气", duration_sec=4.0,
            ),
            ShotScene(
                shot_id=3, title="全场失声·高管列队", shot_type="中景", camera_motion="zoom_out",
                visual_desc="餐厅大门骤然推开，数名黑衣集团高管列队鞠躬致意，苏晚震惊到失声。",
                image_prompt=f"wide dramatic cinema shot inside grand luxury restaurant hall, elegant young Chinese woman gasping in shock as six executive managers in tailored black suits bow deeply toward the young man, golden spotlight, {style_anchor}, vertical 9:16",
                speaker="苏晚", dialogue="那是全城唯一一张最高权限黑卡……他竟然就是幕后新老板？", emotion="震撼", duration_sec=4.0,
            ),
            ShotScene(
                shot_id=4, title="爽感定格·下集钩子", shot_type="全景", camera_motion="pan_left",
                visual_desc="顶层落地窗外万家灯火尽收眼底，林默转身留下一句悬念，引爆追更欲。",
                image_prompt=f"epic cinematic silhouette of handsome young Chinese billionaire standing before floor to ceiling penthouse window overlooking glowing neon city skyline at night, heroic rim light, {style_anchor}, vertical 9:16",
                speaker="林默", dialogue="这只是开胃菜，三年前欠我的，今晚连本带利全拿回来！", emotion="燃爆反转", duration_sec=4.2,
            ),
        ]

    # 若用户选了 5-6 镜头，自动补充高能悬念尾镜
    extra_shots = [
        ShotScene(
            shot_id=5, title="暗处窥视·幕后黑手", shot_type="特写", camera_motion="zoom_in",
            visual_desc="豪华轿车暗影中，一部加密手机屏幕亮起红色警报，真正的对手浮出水面。",
            image_prompt=f"noir thriller close up of glowing smartphone screen inside dark luxury limousine showing urgent red alert, shadowy businessman silhouette, rain on window, {style_anchor}, vertical 9:16",
            speaker="旁白", dialogue="可他不知道，街角黑车里还有一双眼睛，正死死盯着这一切。", emotion="悬疑钩子", duration_sec=4.0,
        ),
        ShotScene(
            shot_id=6, title="暴雨天台·终极摊牌", shot_type="全景", camera_motion="zoom_out",
            visual_desc="电闪雷鸣的摩天大楼天台，两道身影隔空对峙，下一集终极对决一触即发。",
            image_prompt=f"epic movie poster shot of two rivals facing each other on a rain swept skyscraper rooftop with dramatic lightning and glowing city skyline behind, {style_anchor}, vertical 9:16",
            speaker="旁白", dialogue="终极摊牌一触即发，点个追更，下一集彻底揭晓幕后真相！", emotion="高燃", duration_sec=4.0,
        ),
    ]
    all_shots = (shots + extra_shots)[:shot_count]

    return DramaScript(
        title=title,
        genre=genre,
        visual_style=style_anchor,
        logline=f"围绕「{topic}」打造的强反转竖屏微短剧，前3秒强冲突，15秒高能打脸。",
        characters=characters,
        shots=all_shots,
        llm_engine="builtin-drama-engine（填智谱/LLM Key 可切真大模型）",
    )


async def generate_platform_copies(
    script: DramaScript,
    platforms: list[str],
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    zhipu_api_key: Optional[str] = None,
) -> list[PlatformCopy]:
    eff_key, eff_base, eff_model, _ = _resolve_llm_config(api_key, base_url, model, zhipu_api_key)

    if eff_key:
        system_prompt = (
            "你是短视频多平台增长运营专家。请严格返回 JSON，格式为 {\"copies\": [{\"platform\": ..., "
            "\"titles\": [3个高点击标题], \"caption\": 正文文案, \"hashtags\": [4个标签不含#], "
            "\"first_comment\": 置顶首评引导, \"best_post_time\": 推荐发布时间}]}。"
        )
        user_prompt = (
            f"短剧{script.title}，题材：{script.genre}，梗概：{script.logline}。"
            f"请为以下平台分别生成差异化分发文案：{', '.join(platforms)}。"
        )
        try:
            raw = await _call_openai_compat(system_prompt, user_prompt, eff_key, eff_base, eff_model)
            parsed = _extract_json_block(raw)
            copies = [PlatformCopy.model_validate(item) for item in parsed.get("copies", [])]
            if copies:
                return copies
        except Exception:
            pass

    templates = {
        "抖音": PlatformCopy(
            platform="抖音",
            titles=[
                f"前3秒别眨眼！{script.title}这波反转直接看爽了",
                f"看到第8秒全场静音！{script.genre}高能名场面",
                f"千万别小看老实人！{script.title}第1集直接封神",
            ],
            caption=f"{script.logline}\n看到最后那个镜头真的鸡皮疙瘩起来了！想看下一集彻底摊牌的扣 1！",
            hashtags=["AI短剧", script.genre, "高能反转", "一口气看完"],
            first_comment="第2集已经在剪了！觉得背后还有更大反转的点赞催更👇",
            best_post_time="18:30 - 20:30（晚高峰黄金流量窗）",
        ),
        "小红书": PlatformCopy(
            platform="小红书",
            titles=[
                f"自己搭AI工作流跑出的微短剧也太上头了✨ {script.title}",
                f"20秒高能爽剧｜{script.title} 电影级分镜绝了🎬",
                f"熬夜追完的AI微短剧！这反转谁顶得住啊😱",
            ],
            caption=f"试跑了一集自己搭的 AI 短剧流水线成品{script.title}！\n从剧本、分镜到配音BGM成片全自动产出，姐妹们觉得这质感能打几分？",
            hashtags=["AI微短剧", "爽剧推荐", "AI视频工作流", "反转剧情"],
            first_comment="整理了同款分镜提示词和 LangGraph 工作流架构，需要的评论区踢我～",
            best_post_time="12:00 - 13:30 / 21:00 - 22:30",
        ),
        "B站": PlatformCopy(
            platform="B站",
            titles=[
                f"【AI短剧全自动工作流】{script.title}（剧本→分镜→成片→分发全链路实测）",
                f"全程高能反转！我用 LangGraph 自动化流水线拍了一集{script.genre}",
                f"从一句话到完整短剧成片：{script.title} 16:9 电影感版本",
            ],
            caption=f"本片由自研 LangGraph + 多模态 AI 短剧工作流自动生成。\n剧情简介：{script.logline}\n三连支持一下，下期放出完整分镜一致性与自动分发架构拆解！",
            hashtags=["AI短剧", "AIGC视频", "LangGraph", "独立开发"],
            first_comment="本集最爽转折在 00:08！欢迎弹幕打卡你猜到的下一集剧情～",
            best_post_time="19:00 - 21:00（周末全天流量佳）",
        ),
        "视频号": PlatformCopy(
            platform="视频号",
            titles=[
                f"看到第8秒真解气！{script.title}完整版",
                f"做人留一线，{script.title}这一幕太真实了",
                f"今日必看微短剧：{script.title}，结局意想不到",
            ],
            caption=f"{script.logline}\n转发给爱看爽剧的朋友一起追更，点赞收藏不迷路！",
            hashtags=["微短剧", "热门短剧", "剧情反转", "每日追剧"],
            first_comment="你觉得主角下一集应该怎么反击？评论区聊聊👇",
            best_post_time="08:00 - 09:30 / 20:00 - 22:00",
        ),
    }

    return [
        templates.get(
            p,
            PlatformCopy(
                platform=p,
                titles=[f"{script.title} 高能反转第1集"],
                caption=script.logline,
                hashtags=["AI短剧", script.genre],
                first_comment="欢迎评论区讨论下一集走向！",
                best_post_time="19:00",
            ),
        )
        for p in platforms
    ]
