from __future__ import annotations

import textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

from app.adapters.image import find_cjk_font
from app.schemas import CoverAsset, DramaScript


def generate_batch_covers(
    script: DramaScript,
    key_image_path: Path,
    out_dir: Path,
    url_prefix: str,
) -> list[CoverAsset]:
    """基于关键帧分镜图，批量生成 3 套适配不同平台的爆款封面图。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    base_img = Image.open(key_image_path).convert("RGB")

    clean_title = script.title.replace("《", "").replace("》", "")
    covers: list[CoverAsset] = []

    # 1) 抖音/视频号 9:16 爆款爽剧封面
    p1 = out_dir / "cover_douyin_9x16.jpg"
    _make_douyin_cover(base_img, clean_title, script.genre, p1)
    covers.append(
        CoverAsset(
            style_name="抖音/视频号 · 9:16 爽剧爆款封面",
            headline=clean_title,
            subheadline=f"第1集 · {script.genre} · 3秒高能反转",
            image_url=f"{url_prefix}/{p1.name}",
            image_path=str(p1),
        )
    )

    # 2) 小红书 3:4 电影感图文封面
    p2 = out_dir / "cover_xhs_3x4.jpg"
    _make_xhs_cover(base_img, clean_title, script.logline, p2)
    covers.append(
        CoverAsset(
            style_name="小红书 · 3:4 电影感种草封面",
            headline=f"一口气看完｜{clean_title}",
            subheadline="AI 短剧全自动工作流实测成片",
            image_url=f"{url_prefix}/{p2.name}",
            image_path=str(p2),
        )
    )

    # 3) B站 16:9 横屏电影海报封面
    p3 = out_dir / "cover_bilibili_16x9.jpg"
    _make_bilibili_cover(base_img, clean_title, script.genre, script.logline, p3)
    covers.append(
        CoverAsset(
            style_name="B站 · 16:9 横屏海报封面",
            headline=f"【AI短剧】{clean_title}",
            subheadline="剧本→分镜→成片→分发 全链路自动化",
            image_url=f"{url_prefix}/{p3.name}",
            image_path=str(p3),
        )
    )

    return covers


def _make_douyin_cover(base_img: Image.Image, title: str, genre: str, out_path: Path) -> None:
    w, h = 720, 1280
    img = base_img.resize((w, h), Image.Resampling.LANCZOS).convert("RGBA")

    # 顶部与底部暗角遮罩，突出爆款大字
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for y in range(360):
        alpha = int(190 * (1 - y / 360))
        odraw.line([(0, y), (w, y)], fill=(8, 10, 18, alpha))
    for y in range(h - 460, h):
        alpha = int(230 * ((y - (h - 460)) / 460))
        odraw.line([(0, y), (w, y)], fill=(8, 10, 18, alpha))
    img = Image.alpha_composite(img, overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    font_badge = find_cjk_font(28, bold=True)
    font_big = find_cjk_font(62, bold=True)
    font_sub = find_cjk_font(30, bold=True)

    # 顶部红色爆款角标
    draw.rounded_rectangle([48, 72, 370, 132], radius=14, fill=(220, 38, 38))
    draw.text((70, 84), f"热播第1集 · {genre[:6]}", fill=(255, 255, 255), font=font_badge)

    # 底部黄金大字标题
    lines = textwrap.wrap(title, width=9)[:2]
    y_pos = h - 320
    for idx, line in enumerate(lines):
        color = (250, 204, 21) if idx == 0 else (255, 255, 255)
        for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3)]:
            draw.text((52 + dx, y_pos + dy), line, fill=(0, 0, 0), font=font_big)
        draw.text((52, y_pos), line, fill=color, font=font_big)
        y_pos += 78

    draw.rounded_rectangle([52, h - 125, w - 52, h - 62], radius=12, fill=(250, 204, 21))
    draw.text((88, h - 112), "前3秒高能反转 · 看到最后彻底解气 >>", fill=(15, 23, 42), font=font_sub)
    img.save(out_path, "JPEG", quality=92)


def _make_xhs_cover(base_img: Image.Image, title: str, logline: str, out_path: Path) -> None:
    w, h = 900, 1200
    # 居中裁切 3:4
    bw, bh = base_img.size
    crop_h = int(bw * 4 / 3)
    top = max(0, (bh - crop_h) // 2)
    cropped = base_img.crop((0, top, bw, min(bh, top + crop_h))).resize((w, h), Image.Resampling.LANCZOS)

    img = cropped.convert("RGBA")
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(card)
    cdraw.rounded_rectangle([42, h - 340, w - 42, h - 42], radius=28, fill=(15, 18, 28, 218))
    img = Image.alpha_composite(img, card).convert("RGB")
    draw = ImageDraw.Draw(img)

    font_tag = find_cjk_font(26, bold=True)
    font_title = find_cjk_font(52, bold=True)
    font_body = find_cjk_font(28, bold=False)

    draw.rounded_rectangle([74, h - 308, 330, h - 258], radius=24, fill=(244, 63, 94))
    draw.text((98, h - 299), "AI 微短剧 · 爆款必看", fill=(255, 255, 255), font=font_tag)

    draw.text((74, h - 235), title[:13], fill=(255, 255, 255), font=font_title)
    summary_lines = textwrap.wrap(logline, width=24)[:2]
    yy = h - 156
    for line in summary_lines:
        draw.text((74, yy), line, fill=(203, 213, 225), font=font_body)
        yy += 40

    img.save(out_path, "JPEG", quality=92)


def _make_bilibili_cover(
    base_img: Image.Image, title: str, genre: str, logline: str, out_path: Path
) -> None:
    w, h = 1280, 720
    # 背景模糊铺满 + 左侧剧照 + 右侧电影海报文案区
    bg = base_img.resize((w, h), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(22))
    bg = Image.blend(bg, Image.new("RGB", (w, h), (10, 14, 26)), alpha=0.62)

    poster = base_img.resize((405, 720), Image.Resampling.LANCZOS)
    bg.paste(poster, (0, 0))

    draw = ImageDraw.Draw(bg)
    draw.rectangle([405, 0, 412, h], fill=(56, 189, 248))

    font_tag = find_cjk_font(28, bold=True)
    font_title = find_cjk_font(60, bold=True)
    font_desc = find_cjk_font(30, bold=False)

    draw.rounded_rectangle([460, 96, 860, 154], radius=14, fill=(14, 165, 233))
    draw.text((484, 108), f"AI 全自动短剧 · {genre}", fill=(255, 255, 255), font=font_tag)

    lines = textwrap.wrap(title, width=11)[:2]
    yy = 200
    for line in lines:
        draw.text((460, yy), line, fill=(255, 255, 255), font=font_title)
        yy += 80

    desc_lines = textwrap.wrap(logline, width=22)[:3]
    yy = 400
    for line in desc_lines:
        draw.text((460, yy), line, fill=(203, 213, 225), font=font_desc)
        yy += 46

    draw.rounded_rectangle([460, 585, 1180, 650], radius=14, fill=(30, 41, 59))
    draw.text((490, 600), "剧本 → 分镜 → 生图 → 配音成片 → 多平台分发", fill=(250, 204, 21), font=font_tag)

    bg.save(out_path, "JPEG", quality=92)
