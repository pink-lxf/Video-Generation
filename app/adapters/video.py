from __future__ import annotations

import asyncio
import base64
import textwrap
from pathlib import Path
from typing import Optional
import httpx
from PIL import Image, ImageDraw

from app.adapters.image import find_cjk_font
from app.adapters.tts_ffmpeg import probe_media_duration, run_ffmpeg, run_in_thread
from app.config import settings
from app.schemas import ShotScene


def _render_subtitle_overlay(shot: ShotScene, output_png: Path, drama_title: str = "") -> Path:
    """渲染爆款竖屏短剧风格透明底字幕层（底部渐变暗角 + 双层粗描边大字 + 右上角剧集角标）。"""
    w, h = 720, 1280
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 底部柔和电影暗角（不挡主画面，让白字黄字极其锐利）
    for y in range(h - 360, h):
        alpha = int(175 * ((y - (h - 360)) / 360))
        draw.line([(0, y), (w, y)], fill=(5, 7, 14, alpha))

    # 顶部极简剧集水印角标
    font_badge = find_cjk_font(22, bold=True)
    if drama_title:
        clean = drama_title.replace("《", "").replace("》", "")[:10]
        draw.rounded_rectangle([36, 44, 286, 86], radius=20, fill=(10, 14, 24, 150))
        draw.text((54, 52), f"热播短剧 · {clean}", fill=(250, 204, 21, 240), font=font_badge)

    font_speaker = find_cjk_font(26, bold=True)
    font_sub = find_cjk_font(40, bold=True)

    lines = textwrap.wrap(shot.dialogue, width=13)[:2]
    total_text_h = len(lines) * 54
    start_y = h - 195 - total_text_h

    # 金黄色角色小标签居中
    speaker_text = f"— {shot.speaker} —"
    sb = draw.textbbox((0, 0), speaker_text, font=font_speaker)
    sx = (w - (sb[2] - sb[0])) // 2
    for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2)]:
        draw.text((sx + dx, start_y - 42 + dy), speaker_text, fill=(0, 0, 0, 230), font=font_speaker)
    draw.text((sx, start_y - 42), speaker_text, fill=(250, 204, 21, 255), font=font_speaker)

    # 爆款短剧粗描边大字（首行纯白、次行淡金高对比）
    y = start_y
    for idx, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_sub)
        tw = bbox[2] - bbox[0]
        tx = (w - tw) // 2
        fill_color = (255, 255, 255, 255) if idx == 0 else (254, 240, 138, 255)
        for dx in (-3, -2, 0, 2, 3):
            for dy in (-3, -2, 0, 2, 3):
                if dx != 0 or dy != 0:
                    draw.text((tx + dx, y + dy), line, fill=(0, 0, 0, 235), font=font_sub)
        draw.text((tx, y), line, fill=fill_color, font=font_sub)
        y += 54

    overlay.save(output_png, "PNG")
    return output_png


async def _generate_i2v_via_zhipu(
    shot: ShotScene,
    image_path: Path,
    api_key: str,
    raw_video_path: Path,
) -> bool:
    """调用智谱免费 CogVideoX-Flash（真 AI 图生视频，让人物与镜头真正动起来）。"""
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    image_data_url = f"data:image/jpeg;base64,{b64}"

    submit_url = settings.zhipu_base_url.rstrip("/") + "/videos/generations"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    motion_hint = {
        "zoom_in": "slow dramatic cinematic push-in camera, subtle realistic character breathing and eye movement",
        "zoom_out": "smooth cinematic pull-back revealing the grand scene, realistic natural motion",
        "pan_right": "smooth cinematic camera pan right, subtle lighting reflections and character motion",
        "pan_left": "smooth cinematic camera pan left, atmospheric depth and natural character movement",
    }.get(shot.camera_motion, "cinematic camera motion, natural character movement")

    payload = {
        "model": "cogvideox-flash",
        "image_url": image_data_url,
        "prompt": f"{shot.image_prompt}, {motion_hint}, smooth 24fps film shot",
        "with_audio": False,
    }
    try:
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
            resp = await client.post(submit_url, headers=headers, json=payload)
            resp.raise_for_status()
            task_id = resp.json().get("id")
            if not task_id:
                return False

            poll_url = f"{settings.zhipu_base_url.rstrip('/')}/async-result/{task_id}"
            for _ in range(40):  # 最多等待 ~120s
                await asyncio.sleep(3.0)
                st = await client.get(poll_url, headers=headers)
                if st.status_code != 200:
                    continue
                body = st.json()
                status = body.get("task_status")
                if status == "SUCCESS":
                    video_url = body["video_result"][0]["url"]
                    vid_resp = await client.get(video_url, timeout=60.0)
                    if vid_resp.status_code == 200 and len(vid_resp.content) > 50_000:
                        raw_video_path.write_bytes(vid_resp.content)
                        return True
                    return False
                if status == "FAIL":
                    return False
    except Exception:
        pass
    return False


def _compose_ai_video_with_audio_sub(
    raw_video: Path,
    subtitle_png: Path,
    audio_path: Path,
    duration_sec: float,
    output_path: Path,
) -> None:
    """将真 AI 生成的动态 MP4 统一规范为 720x1280 25fps，对齐配音时长并叠加大字幕。"""
    src_dur = max(probe_media_duration(raw_video), 1.0)
    target_dur = duration_sec + 0.35
    # 若原 AI 视频比台词短，平滑减速或循环补齐；若更长则精准截取
    speed_factor = max(0.65, min(1.35, target_dur / src_dur))

    filter_complex = (
        f"[0:v]setpts={speed_factor:.3f}*PTS,"
        f"scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,fps=25,format=rgba[mv];"
        f"[mv][1:v]overlay=0:0,format=yuv420p[outv]"
    )
    run_ffmpeg(
        [
            "-stream_loop",
            "-1",
            "-i",
            str(raw_video),
            "-i",
            str(subtitle_png),
            "-i",
            str(audio_path),
            "-filter_complex",
            filter_complex,
            "-map",
            "[outv]",
            "-map",
            "2:a",
            "-t",
            f"{target_dur:.2f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(output_path),
        ]
    )


def _render_kenburns_clip(
    shot: ShotScene,
    image_path: Path,
    subtitle_png: Path,
    audio_path: Path,
    duration_sec: float,
    output_path: Path,
) -> None:
    """零成本电影感动态运镜 + 胶片暗角 + 爆款大字幕 + 配音合成。"""
    fps = 25
    target_dur = duration_sec + 0.35
    total_frames = max(int(target_dur * fps), 55)

    if shot.camera_motion == "zoom_in":
        zp = f"zoompan=z='min(zoom+0.0020,1.24)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={total_frames}:s=720x1280:fps={fps}"
    elif shot.camera_motion == "zoom_out":
        zp = f"zoompan=z='if(lte(zoom,1.0),1.22,max(1.0,zoom-0.0020))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={total_frames}:s=720x1280:fps={fps}"
    elif shot.camera_motion == "pan_right":
        zp = f"zoompan=z='1.18':x='min(iw-iw/zoom, on*1.3)':y='ih/2-(ih/zoom/2)':d={total_frames}:s=720x1280:fps={fps}"
    else:
        zp = f"zoompan=z='1.18':x='max(0, (iw-iw/zoom)-on*1.3)':y='ih/2-(ih/zoom/2)':d={total_frames}:s=720x1280:fps={fps}"

    filter_complex = (
        f"[0:v]scale=1080:1920,{zp},vignette=PI/5,format=rgba[mv];"
        f"[mv][1:v]overlay=0:0,format=yuv420p[outv]"
    )

    run_ffmpeg(
        [
            "-loop",
            "1",
            "-i",
            str(image_path),
            "-i",
            str(subtitle_png),
            "-i",
            str(audio_path),
            "-filter_complex",
            filter_complex,
            "-map",
            "[outv]",
            "-map",
            "2:a",
            "-t",
            f"{target_dur:.2f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(output_path),
        ]
    )


async def generate_shot_video_async(
    shot: ShotScene,
    image_path: Path,
    audio_path: Path,
    duration_sec: float,
    output_path: Path,
    provider: str = "kenburns",
    drama_title: str = "",
    zhipu_api_key: Optional[str] = None,
) -> tuple[Path, str]:
    """
    图生视频策略路由：
    - zhipu（配了 ZHIPU_API_KEY）：调用免费 CogVideoX-Flash 真 AI 图生视频（人物真会动）
    - kenburns：零成本本地 FFmpeg 电影动态运镜 + 暗角 + 爆款字幕
    - kling / wanx：商业 I2V 预留扩展位
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    subtitle_png = output_path.with_suffix(".sub.png")
    await run_in_thread(_render_subtitle_overlay, shot, subtitle_png, drama_title)

    eff_zhipu = (zhipu_api_key or settings.zhipu_api_key or "").strip()
    if provider == "zhipu" and eff_zhipu:
        raw_mp4 = output_path.with_suffix(".raw_i2v.mp4")
        ok = await _generate_i2v_via_zhipu(shot, image_path, eff_zhipu, raw_mp4)
        if ok:
            await run_in_thread(
                _compose_ai_video_with_audio_sub,
                raw_mp4,
                subtitle_png,
                audio_path,
                duration_sec,
                output_path,
            )
            subtitle_png.unlink(missing_ok=True)
            raw_mp4.unlink(missing_ok=True)
            return output_path, "zhipu:cogvideox-flash(免费真AI视频)"

    await run_in_thread(
        _render_kenburns_clip,
        shot,
        image_path,
        subtitle_png,
        audio_path,
        duration_sec,
        output_path,
    )
    subtitle_png.unlink(missing_ok=True)
    engine = (
        f"{provider}:fallback-kenburns"
        if provider in ("kling", "wanx", "zhipu")
        else "ffmpeg:cinematic-kenburns"
    )
    return output_path, engine
