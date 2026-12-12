from __future__ import annotations

import asyncio
import math
import textwrap
from pathlib import Path
from typing import Optional
from urllib.parse import quote
import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.config import settings
from app.schemas import ShotScene


def find_cjk_font(size: int = 36, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            # Windows 字体
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simsun.ttc",
            # Linux Docker 容器中文字体（Render / Hugging Face Spaces）
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\msyhbd.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _save_normalized_jpeg(raw_bytes: bytes, output_path: Path) -> bool:
    if len(raw_bytes) < 12_000:
        return False
    output_path.write_bytes(raw_bytes)
    try:
        with Image.open(output_path) as im:
            im = im.convert("RGB").resize((720, 1280), Image.Resampling.LANCZOS)
            im.save(output_path, "JPEG", quality=93)
        return True
    except Exception:
        return False


async def _generate_via_zhipu(prompt: str, api_key: str, output_path: Path) -> bool:
    """调用智谱免费 CogView-3-Flash 生成 9:16 电影级高清剧照。"""
    url = settings.zhipu_base_url.rstrip("/") + "/images/generations"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "cogview-3-flash",
        "prompt": prompt,
        "size": "768x1344",
    }
    try:
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            img_url = data["data"][0]["url"]
            img_resp = await client.get(img_url)
            if img_resp.status_code == 200:
                return _save_normalized_jpeg(img_resp.content, output_path)
    except Exception:
        pass
    return False


async def _generate_via_pollinations(prompt: str, seed: int, output_path: Path) -> tuple[bool, str]:
    """错峰重试 + 多模型回退（flux -> turbo），避免并发限流退化。"""
    encoded = quote(prompt, safe="")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Accept": "image/jpeg,image/png,image/*,*/*;q=0.8",
    }
    attempts = [
        ("flux", f"https://image.pollinations.ai/prompt/{encoded}?width=720&height=1280&model=flux&nologo=true&seed={seed}"),
        ("turbo", f"https://image.pollinations.ai/prompt/{encoded}?width=720&height=1280&model=turbo&nologo=true&seed={seed + 31}"),
        ("flux-retry", f"https://image.pollinations.ai/prompt/{encoded}?width=720&height=1280&nologo=true&seed={seed + 79}"),
    ]
    async with httpx.AsyncClient(timeout=38.0, follow_redirects=True, headers=headers) as client:
        for model_tag, url in attempts:
            try:
                resp = await client.get(url)
                if resp.status_code == 200 and _save_normalized_jpeg(resp.content, output_path):
                    return True, f"pollinations:{model_tag}"
            except Exception:
                pass
            await asyncio.sleep(1.2)
    return False, ""


async def generate_shot_image(
    shot: ShotScene,
    output_path: Path,
    provider: str = "pollinations",
    seed: int = 42,
    zhipu_api_key: Optional[str] = None,
) -> tuple[Path, str]:
    """生成单个分镜图。优先智谱免费 CogView-3-Flash 或 Pollinations 真 AI 生图。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    eff_zhipu = (zhipu_api_key or settings.zhipu_api_key or "").strip()

    # 1) 智谱免费 CogView-3-Flash（最稳、高清、不限流）
    if (provider == "zhipu" or eff_zhipu) and eff_zhipu:
        ok = await _generate_via_zhipu(shot.image_prompt, eff_zhipu, output_path)
        if ok:
            return output_path, "zhipu:cogview-3-flash(免费真AI)"

    # 2) Pollinations 免费无 Key 真 AI 生图（带多模型重试）
    if provider in ("pollinations", "zhipu"):
        ok, engine = await _generate_via_pollinations(
            shot.image_prompt, seed=seed + shot.shot_id * 19, output_path=output_path
        )
        if ok:
            return output_path, engine

    # 3) 最终保底（仅在完全断网或选 local 时触发）
    _render_cinematic_storyboard_card(shot, output_path)
    engine = "local:cinematic-fallback" if provider != "local" else "local:cinematic-storyboard"
    return output_path, engine


def _render_cinematic_storyboard_card(shot: ShotScene, output_path: Path) -> None:
    """离线保底电影分镜渲染器。"""
    w, h = 720, 1280
    palettes = [
        ((12, 16, 36), (76, 29, 149), (236, 72, 153)),
        ((10, 22, 34), (14, 116, 144), (245, 158, 11)),
        ((24, 12, 28), (153, 27, 27), (251, 146, 60)),
        ((8, 24, 30), (6, 95, 70), (56, 189, 248)),
    ]
    c_top, c_mid, c_accent = palettes[(shot.shot_id - 1) % len(palettes)]

    img = Image.new("RGB", (w, h), c_top)
    draw = ImageDraw.Draw(img)
    for y in range(h):
        ratio = y / h
        if ratio < 0.55:
            t = ratio / 0.55
            r = int(c_top[0] * (1 - t) + c_mid[0] * t)
            g = int(c_top[1] * (1 - t) + c_mid[1] * t)
            b = int(c_top[2] * (1 - t) + c_mid[2] * t)
        else:
            t = (ratio - 0.55) / 0.45
            r = int(c_mid[0] * (1 - t) + 10 * t)
            g = int(c_mid[1] * (1 - t) + 12 * t)
            b = int(c_mid[2] * (1 - t) + 20 * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b))

    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    cx = int(w * (0.3 + 0.4 * (shot.shot_id % 2)))
    cy = int(h * 0.36)
    gdraw.ellipse((cx - 240, cy - 240, cx + 240, cy + 240), fill=(*c_accent, 95))
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    draw = ImageDraw.Draw(img)

    base_y = int(h * 0.68)
    for i in range(14):
        bx = i * 56 - 10
        bh = 90 + int(110 * abs(math.sin((i + shot.shot_id) * 1.15)))
        draw.rectangle([bx, base_y - bh, bx + 44, h], fill=(12, 14, 24))

    font_tag = find_cjk_font(26, bold=True)
    font_title = find_cjk_font(44, bold=True)
    font_desc = find_cjk_font(28, bold=False)

    draw.rounded_rectangle([54, 76, 300, 128], radius=12, fill=c_accent)
    draw.text((74, 86), f"SHOT 0{shot.shot_id} · {shot.shot_type}", fill=(255, 255, 255), font=font_tag)

    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(card)
    cdraw.rounded_rectangle([54, 700, w - 54, 960], radius=24, fill=(10, 12, 22, 190))
    img = Image.alpha_composite(img.convert("RGBA"), card).convert("RGB")
    draw = ImageDraw.Draw(img)
    draw.text((84, 728), shot.title, fill=(255, 255, 255), font=font_title)
    wrapped = textwrap.wrap(shot.visual_desc, width=18)[:3]
    yy = 798
    for line in wrapped:
        draw.text((84, yy), line, fill=(230, 235, 245), font=font_desc)
        yy += 40
    img.save(output_path, "JPEG", quality=92)
