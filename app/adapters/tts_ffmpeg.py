from __future__ import annotations

import asyncio
import math
import re
import struct
import subprocess
import textwrap
import wave
from pathlib import Path
import edge_tts
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFilter

from app.adapters.image import find_cjk_font
from app.schemas import DramaScript, ShotScene


def get_ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def run_ffmpeg(args: list[str]) -> None:
    cmd = [get_ffmpeg_exe(), "-y", *args]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg 执行失败: {proc.stderr[-700:]}")


async def synthesize_voice(
    text: str,
    voice: str,
    output_path: Path,
) -> tuple[Path, float]:
    """使用微软免费 Edge-TTS 生成中文情感配音，失败时自动生成静音兜底音轨。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        communicate = edge_tts.Communicate(text=text, voice=voice, rate="+8%")
        await communicate.save(str(output_path))
        duration = probe_media_duration(output_path)
        if duration > 0.5:
            return output_path, duration
    except Exception:
        pass

    est_sec = max(2.8, min(6.0, len(text) * 0.19))
    wav_path = output_path.with_suffix(".wav")
    _write_soft_fallback_wav(wav_path, est_sec)
    run_ffmpeg(["-i", str(wav_path), "-c:a", "libmp3lame", "-b:a", "128k", str(output_path)])
    wav_path.unlink(missing_ok=True)
    return output_path, est_sec


def _write_soft_fallback_wav(path: Path, duration_sec: float) -> None:
    sr = 22050
    n_frames = int(sr * duration_sec)
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_frames):
            val = int(100 * math.sin(2 * math.pi * 110 * i / sr))
            frames.extend(val.to_bytes(2, byteorder="little", signed=True))
        wf.writeframes(bytes(frames))


def _generate_cinematic_bgm_wav(path: Path, duration_sec: float) -> Path:
    """
    纯 Python 合成电影级悬疑/燃向氛围配乐（小调和弦 Pad + 低音心跳脉冲 + 节拍张力），
    免版权、零外网依赖，显著提升短剧成片听觉质感。
    """
    sr = 22050
    total_samples = int(sr * (duration_sec + 1.0))
    # D 小调史诗和弦进行（Dm -> Bb -> F -> C）
    chords = [
        (73.42, 146.83, 174.61, 220.00),  # Dm
        (58.27, 116.54, 146.83, 174.61),  # Bb
        (87.31, 174.61, 220.00, 261.63),  # F
        (65.41, 130.81, 164.81, 196.00),  # C
    ]
    bar_sec = 4.0

    buf = bytearray()
    for i in range(total_samples):
        t = i / sr
        chord = chords[int(t / bar_sec) % len(chords)]
        # 1) 温暖电影弦乐 Pad
        pad = (
            0.35 * math.sin(2 * math.pi * chord[1] * t)
            + 0.28 * math.sin(2 * math.pi * chord[2] * t)
            + 0.22 * math.sin(2 * math.pi * chord[3] * t)
        )
        # 2) 低音心跳脉冲（每 0.5 秒一次低频律动，营造短剧紧迫感）
        beat_phase = (t % 0.5) / 0.5
        pulse_env = math.exp(-beat_phase * 7.5)
        sub_bass = 0.55 * pulse_env * math.sin(2 * math.pi * chord[0] * t)

        # 3) 首尾平滑淡入淡出包络
        env = 1.0
        if t < 1.0:
            env = t
        elif t > duration_sec - 1.5:
            env = max(0.0, (duration_sec - t) / 1.5)

        sample = max(-0.95, min(0.95, (pad * 0.45 + sub_bass * 0.55) * env * 0.65))
        s16 = int(sample * 32767)
        buf.extend(struct.pack("<hh", s16, s16))

    with wave.open(str(path), "w") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))
    return path


def create_title_card_clip(
    bg_image_path: Path,
    headline: str,
    subheadline: str,
    duration_sec: float,
    output_path: Path,
) -> Path:
    """生成 1.5 秒电影质感片头（剧名入场）或片尾（追更钩子）MP4 片段。"""
    w, h = 720, 1280
    base = Image.open(bg_image_path).convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
    base = base.filter(ImageFilter.GaussianBlur(14))
    base = Image.blend(base, Image.new("RGB", (w, h), (6, 8, 16)), alpha=0.58)
    draw = ImageDraw.Draw(base)

    # 电影上下宽银幕装饰线
    draw.rectangle([0, 0, w, 90], fill=(4, 6, 12))
    draw.rectangle([0, h - 90, w, h], fill=(4, 6, 12))

    font_big = find_cjk_font(56, bold=True)
    font_sub = find_cjk_font(28, bold=True)

    lines = textwrap.wrap(headline.replace("《", "").replace("》", ""), width=10)[:2]
    yy = h // 2 - 90
    for line in lines:
        bb = draw.textbbox((0, 0), line, font=font_big)
        tx = (w - (bb[2] - bb[0])) // 2
        for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3)]:
            draw.text((tx + dx, yy + dy), line, fill=(0, 0, 0), font=font_big)
        draw.text((tx, yy), line, fill=(250, 204, 21), font=font_big)
        yy += 74

    sb = draw.textbbox((0, 0), subheadline, font=font_sub)
    sx = (w - (sb[2] - sb[0])) // 2
    draw.rounded_rectangle([sx - 24, yy + 16, sx + (sb[2] - sb[0]) + 24, yy + 64], radius=22, fill=(220, 38, 38))
    draw.text((sx, yy + 24), subheadline, fill=(255, 255, 255), font=font_sub)

    img_tmp = output_path.with_suffix(".card.jpg")
    base.save(img_tmp, "JPEG", quality=92)

    run_ffmpeg(
        [
            "-loop",
            "1",
            "-i",
            str(img_tmp),
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-t",
            f"{duration_sec:.2f}",
            "-vf",
            "scale=720:1280,fps=25,format=yuv420p",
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
    img_tmp.unlink(missing_ok=True)
    return output_path


def probe_media_duration(media_path: Path) -> float:
    cmd = [get_ffmpeg_exe(), "-i", str(media_path)]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not m:
        return 3.5
    h, mi, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return round(h * 3600 + mi * 60 + s, 2)


def resolve_voice_for_shot(shot: ShotScene, script: DramaScript) -> str:
    for ch in script.characters:
        if ch.name == shot.speaker:
            return ch.voice
    return "zh-CN-YunjianNeural"


def concat_video_clips(
    clip_paths: list[Path],
    output_path: Path,
    script: DramaScript | None = None,
    first_image: Path | None = None,
    last_image: Path | None = None,
) -> tuple[Path, float]:
    """
    电影级成片合成：
    1. 自动加入 1.5s 电影片头（剧名）与 1.6s 追更片尾；
    2. 使用 FFmpeg xfade 滤镜链在镜头间做 0.45s 丝滑转场（淡化/平滑左推交替）；
    3. 合成并混入悬疑/燃向氛围 BGM（自动平衡人声与配乐音量）。
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work_clips = list(clip_paths)

    # 片头 + 片尾
    if script and first_image and first_image.exists():
        intro_path = output_path.parent / "_intro_card.mp4"
        create_title_card_clip(
            first_image, script.title, f"热播第1集 · {script.genre}", 1.5, intro_path
        )
        work_clips.insert(0, intro_path)

    if script and last_image and last_image.exists():
        outro_path = output_path.parent / "_outro_card.mp4"
        create_title_card_clip(
            last_image, "未完待续 · 下一集高能", "点赞收藏 · 追更看彻底反转", 1.6, outro_path
        )
        work_clips.append(outro_path)

    durations = [probe_media_duration(p) for p in work_clips]
    fade_d = 0.40

    # 构建 xfade 视频链与 acrossfade 音频链
    inputs: list[str] = []
    for p in work_clips:
        inputs.extend(["-i", str(p)])

    transitions = ["fade", "smoothleft", "dissolve", "smoothright", "fade"]
    v_filters = [f"[{i}:v]fps=25,format=yuv420p,settb=AVTB[v{i}]" for i in range(len(work_clips))]
    a_filters = [f"[{i}:a]aformat=sample_rates=44100:channel_layouts=stereo[a{i}]" for i in range(len(work_clips))]

    v_curr = "[v0]"
    a_curr = "[a0]"
    running_dur = durations[0]

    for i in range(1, len(work_clips)):
        offset = max(0.1, running_dur - fade_d)
        tr = transitions[(i - 1) % len(transitions)]
        v_next = f"[vx{i}]"
        a_next = f"[ax{i}]"
        v_filters.append(f"{v_curr}[v{i}]xfade=transition={tr}:duration={fade_d:.2f}:offset={offset:.2f}{v_next}")
        a_filters.append(f"{a_curr}[a{i}]acrossfade=d={fade_d:.2f}{a_next}")
        v_curr = v_next
        a_curr = a_next
        running_dur = offset + durations[i]

    # 生成并混入电影氛围 BGM
    bgm_wav = output_path.parent / "_cinematic_bgm.wav"
    _generate_cinematic_bgm_wav(bgm_wav, running_dur)
    bgm_idx = len(work_clips)
    inputs.extend(["-i", str(bgm_wav)])

    mix_filter = (
        f"[{bgm_idx}:a]volume=0.22[bgm];"
        f"{a_curr}volume=1.08[voice];"
        f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
    )
    filter_complex = ";".join(v_filters + a_filters + [mix_filter])

    run_ffmpeg(
        [
            *inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            v_curr,
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )

    bgm_wav.unlink(missing_ok=True)
    dur = probe_media_duration(output_path)
    return output_path, dur


def create_video_variants(final_video: Path, out_dir: Path) -> list[dict]:
    """基于 9:16 完整成片，自动批量衍生多平台规格素材（3.5秒钩子切片 + 16:9 横屏B站版）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    full_dur = probe_media_duration(final_video)

    variants = [
        {
            "variant_name": "9:16 竖屏完整成片（含片头片尾+BGM）",
            "aspect_ratio": "9:16 (720×1280)",
            "target_platforms": ["抖音", "小红书", "视频号"],
            "duration_sec": full_dur,
            "path": final_video,
        }
    ]

    hook_path = out_dir / "variant_hook_3s.mp4"
    hook_dur = min(3.8, full_dur)
    run_ffmpeg(
        [
            "-ss",
            "1.2",
            "-i",
            str(final_video),
            "-t",
            f"{hook_dur:.2f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(hook_path),
        ]
    )
    variants.append(
        {
            "variant_name": "黄金3.5秒钩子切片（投流/预告）",
            "aspect_ratio": "9:16 (720×1280)",
            "target_platforms": ["抖音投流", "小红书预告"],
            "duration_sec": probe_media_duration(hook_path),
            "path": hook_path,
        }
    )

    landscape_path = out_dir / "variant_16x9_bilibili.mp4"
    filter_complex = (
        "[0:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,boxblur=18:3[bg];"
        "[0:v]scale=-1:720[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2[outv]"
    )
    run_ffmpeg(
        [
            "-i",
            str(final_video),
            "-filter_complex",
            filter_complex,
            "-map",
            "[outv]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(landscape_path),
        ]
    )
    variants.append(
        {
            "variant_name": "16:9 横屏高斯模糊适配版",
            "aspect_ratio": "16:9 (1280×720)",
            "target_platforms": ["B站", "西瓜视频", "YouTube"],
            "duration_sec": probe_media_duration(landscape_path),
            "path": landscape_path,
        }
    )

    return variants


async def run_in_thread(fn, *args, **kwargs):
    return await asyncio.to_thread(fn, *args, **kwargs)
