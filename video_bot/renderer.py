from __future__ import annotations

import asyncio
import json
import math
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

from video_bot.claude_kit import CLAUDE_KIT_JS
from video_bot.config import STYLE_PRESETS, VideoUserSettings
from video_bot.llm_client import generate_code_video_spec, repair_html_code
from video_bot.templates import GeneratedVideoSpec, build_procedural_html
from video_bot.tts import (
    SubtitleCue,
    generate_ambient_wav,
    get_ffmpeg_exe,
    synthesize_voiceover,
)


@dataclass
class RenderedVideoResult:
    mp4_path: Path
    html_code: str
    title: str
    width: int
    height: int
    duration_sec: float
    used_ai: bool
    renderer_used: str  # "browser" | "pillow"
    spec: GeneratedVideoSpec | None = None


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _find_font(bold: bool = False, size: int = 32) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


async def create_code_video(
    prompt: str,
    settings: VideoUserSettings,
    output_dir: Path,
    *,
    api_key: str = "",
    model_override: str = "",
    previous_spec: GeneratedVideoSpec | None = None,
    on_progress: Callable[[str], object] | None = None,
) -> RenderedVideoResult:
    """Полный цикл создания код-видео по промпту: ИИ-код -> Озвучка -> Рендер 30/60 FPS -> MP4."""
    output_dir.mkdir(parents=True, exist_ok=True)
    width, height = settings.resolution()

    if on_progress:
        res = on_progress("🧠 Анализирую тему по базе знаний Claude и пишу код анимации...")
        if asyncio.iscoroutine(res):
            await res

    spec = await generate_code_video_spec(
        prompt,
        style_key=settings.style,
        width=width,
        height=height,
        duration_sec=settings.duration_sec,
        api_key=api_key,
        model_override=model_override,
        previous_spec=previous_spec,
    )

    if on_progress:
        res = on_progress("🎙 Генерирую нейросетевую озвучку и таймкоды субтитров...")
        if asyncio.iscoroutine(res):
            await res

    vo_mp3 = output_dir / "voiceover.mp3"
    tts_res = await synthesize_voiceover(
        spec.narration,
        settings.voice,
        vo_mp3,
        rate=settings.speech_rate,
        fallback_duration=float(settings.duration_sec),
    )
    duration = max(4.0, min(90.0, tts_res.duration_sec))

    ambient_wav: Path | None = None
    if settings.ambient_music:
        ambient_wav = output_dir / "ambient.wav"
        await asyncio.to_thread(
            generate_ambient_wav,
            ambient_wav,
            duration,
            settings.style,
        )

    cues = tts_res.cues if settings.subtitles else []
    mp4_path = output_dir / "output_video.mp4"

    if on_progress:
        res = on_progress(f"🎬 Рендерю видео ({width}×{height}, {settings.fps} FPS)...")
        if asyncio.iscoroutine(res):
            await res

    rendered_by = "browser"
    browser_ok = await _try_render_via_playwright(
        spec=spec,
        settings=settings,
        width=width,
        height=height,
        duration=duration,
        cues=cues,
        voice_mp3=tts_res.audio_path,
        ambient_wav=ambient_wav,
        output_mp4=mp4_path,
        api_key=api_key,
        model_override=model_override,
    )

    if not browser_ok:
        rendered_by = "pillow"
        await asyncio.to_thread(
            _render_via_pillow,
            spec=spec,
            settings=settings,
            width=width,
            height=height,
            duration=duration,
            cues=cues,
            voice_mp3=tts_res.audio_path,
            ambient_wav=ambient_wav,
            output_mp4=mp4_path,
        )

    return RenderedVideoResult(
        mp4_path=mp4_path,
        html_code=spec.html_code,
        title=spec.title,
        width=width,
        height=height,
        duration_sec=duration,
        used_ai=spec.used_ai,
        renderer_used=rendered_by,
        spec=spec,
    )


def _build_ffmpeg_encode_cmd(
    *,
    input_args: list[str],
    voice_mp3: Path | None,
    ambient_wav: Path | None,
    duration: float,
    output_mp4: Path,
) -> list[str]:
    ffmpeg = get_ffmpeg_exe()
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *input_args]

    if voice_mp3 and voice_mp3.exists() and ambient_wav and ambient_wav.exists():
        cmd += [
            "-i",
            str(voice_mp3),
            "-i",
            str(ambient_wav),
            "-filter_complex",
            "[1:a]volume=1.0[vo];[2:a]volume=0.16[bg];[vo][bg]amix=inputs=2:duration=longest:dropout_transition=1[aout]",
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
        ]
    elif voice_mp3 and voice_mp3.exists():
        cmd += ["-i", str(voice_mp3), "-map", "0:v:0", "-map", "1:a:0"]
    elif ambient_wav and ambient_wav.exists():
        cmd += [
            "-i",
            str(ambient_wav),
            "-filter_complex",
            "[1:a]volume=0.35[aout]",
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
        ]
    else:
        # Тихая аудиодорожка, чтобы Telegram не превращал короткий MP4 в GIF без звука и плеер-контролов
        cmd += [
            "-f",
            "lavfi",
            "-t",
            f"{duration:.2f}",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
        ]

    cmd += [
        "-t",
        f"{duration:.2f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        str(output_mp4),
    ]
    return cmd


async def _launch_any_browser(playwright_obj: object) -> object | None:
    chromium = playwright_obj.chromium  # type: ignore[attr-defined]
    # На Windows 10/11 встроенный Edge и Chrome запускаются мгновенно без скачивания браузера
    for channel in ("msedge", "chrome", None):
        try:
            if channel:
                return await chromium.launch(
                    channel=channel,
                    headless=True,
                    args=["--disable-gpu", "--no-sandbox"],
                )
            return await chromium.launch(
                headless=True,
                args=["--disable-gpu", "--no-sandbox"],
            )
        except Exception:
            continue
    return None


async def _try_render_via_playwright(
    *,
    spec: GeneratedVideoSpec,
    settings: VideoUserSettings,
    width: int,
    height: int,
    duration: float,
    cues: list[SubtitleCue],
    voice_mp3: Path | None,
    ambient_wav: Path | None,
    output_mp4: Path,
    api_key: str,
    model_override: str,
) -> bool:
    try:
        from playwright.async_api import async_playwright
    except Exception:
        return False

    cues_json = json.dumps(
        [{"start": c.start, "end": c.end, "text": c.text} for c in cues],
        ensure_ascii=False,
    )

    init_shim = f"""
    {CLAUDE_KIT_JS}
    window.__HEADLESS_CAPTURE__ = true;
    window.__SUBTITLE_CUES__ = {cues_json};
    window.__rafCallbacks = [];
    window.requestAnimationFrame = function(cb) {{
      window.__rafCallbacks.push(cb);
      return window.__rafCallbacks.length;
    }};
    window.__stepTo = function(tSec, durSec) {{
      document.getAnimations().forEach(a => {{
        try {{ a.pause(); a.currentTime = tSec * 1000; }} catch(e) {{}}
      }});
      const cbs = window.__rafCallbacks.slice();
      window.__rafCallbacks = [];
      for (const cb of cbs) {{
        try {{ cb(tSec * 1000); }} catch(e) {{}}
      }}
      if (typeof window.renderFrame === 'function') {{
        window.renderFrame(tSec, durSec);
      }}
      let subEl = document.getElementById('__sub_overlay__');
      if (!subEl && window.__SUBTITLE_CUES__.length > 0) {{
        subEl = document.createElement('div');
        subEl.id = '__sub_overlay__';
        subEl.style.cssText = 'position:fixed;left:6%;right:6%;bottom:6.5%;display:flex;justify-content:center;pointer-events:none;z-index:99999;';
        const inner = document.createElement('div');
        inner.id = '__sub_inner__';
        inner.style.cssText = 'background:rgba(10,15,28,0.82);color:#fff;padding:12px 22px;border-radius:16px;font:700 ' + Math.round(Math.min(window.innerWidth, window.innerHeight)*0.038) + 'px -apple-system,Segoe UI,sans-serif;text-align:center;line-height:1.35;border:1.5px solid rgba(255,255,255,0.18);box-shadow:0 8px 24px rgba(0,0,0,0.45);';
        subEl.appendChild(inner);
        document.body.appendChild(subEl);
      }}
      if (subEl) {{
        const inner = document.getElementById('__sub_inner__');
        const active = window.__SUBTITLE_CUES__.find(c => tSec >= c.start && tSec <= c.end);
        if (active && active.text) {{
          subEl.style.display = 'flex';
          inner.textContent = active.text;
        }} else {{
          subEl.style.display = 'none';
        }}
      }}
    }};
    """

    try:
        async with async_playwright() as p:
            browser = await _launch_any_browser(p)
            if browser is None:
                return False

            try:
                context = await browser.new_context(
                    viewport={"width": width, "height": height},
                    device_scale_factor=1,
                )
                page = await context.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                await page.add_init_script(init_shim)

                with tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=".html",
                    encoding="utf-8",
                    delete=False,
                ) as tf:
                    tf.write(spec.html_code)
                    html_file = Path(tf.name)

                try:
                    await page.goto(html_file.as_uri(), wait_until="load")
                    await page.evaluate(f"window.__stepTo(0.25, {duration:.3f})")

                    # Self-Healing: если ИИ допустил ошибку в JS, чиним код на лету
                    if page_errors and api_key:
                        repaired = await repair_html_code(
                            spec.html_code,
                            "\n".join(page_errors[:3]),
                            api_key=api_key,
                            model_override=model_override,
                        )
                        page_errors.clear()
                        if repaired:
                            spec.html_code = repaired
                        else:
                            spec.html_code = build_procedural_html(
                                spec,
                                style_key=settings.style,
                                width=width,
                                height=height,
                                duration=duration,
                            )
                        html_file.write_text(spec.html_code, encoding="utf-8")
                        await page.goto(html_file.as_uri(), wait_until="load")
                        await page.evaluate(f"window.__stepTo(0.25, {duration:.3f})")
                    elif page_errors:
                        spec.html_code = build_procedural_html(
                            spec,
                            style_key=settings.style,
                            width=width,
                            height=height,
                            duration=duration,
                        )
                        html_file.write_text(spec.html_code, encoding="utf-8")
                        await page.goto(html_file.as_uri(), wait_until="load")

                    total_frames = max(1, int(round(duration * settings.fps)))
                    cmd = _build_ffmpeg_encode_cmd(
                        input_args=[
                            "-f",
                            "image2pipe",
                            "-vcodec",
                            "mjpeg",
                            "-framerate",
                            str(settings.fps),
                            "-i",
                            "-",
                        ],
                        voice_mp3=voice_mp3,
                        ambient_wav=ambient_wav,
                        duration=duration,
                        output_mp4=output_mp4,
                    )
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    assert proc.stdin is not None
                    try:
                        for frame_idx in range(total_frames):
                            t_sec = frame_idx / settings.fps
                            await page.evaluate(
                                f"window.__stepTo({t_sec:.4f}, {duration:.4f})"
                            )
                            jpg_bytes = await page.screenshot(type="jpeg", quality=90)
                            proc.stdin.write(jpg_bytes)
                    finally:
                        proc.stdin.close()
                        proc.wait(timeout=60)

                    return proc.returncode == 0 and output_mp4.exists()
                finally:
                    html_file.unlink(missing_ok=True)
            finally:
                await browser.close()
    except Exception:
        return False


def _wrap_pillow_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        bbox = draw.textbbox((0, 0), cand, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _render_via_pillow(
    *,
    spec: GeneratedVideoSpec,
    settings: VideoUserSettings,
    width: int,
    height: int,
    duration: float,
    cues: list[SubtitleCue],
    voice_mp3: Path | None,
    ambient_wav: Path | None,
    output_mp4: Path,
) -> None:
    """Автономный высокоскоростной рендер кадров через Pillow -> FFmpeg (работает даже без браузера)."""
    st = STYLE_PRESETS.get(settings.style, STYLE_PRESETS["claude_dark"])
    bg1 = _hex_to_rgb(st["bg1"])
    bg2 = _hex_to_rgb(st["bg2"])
    accent = _hex_to_rgb(st["accent"])
    accent2 = _hex_to_rgb(st["accent2"])
    txt_col = _hex_to_rgb(st["text"])
    muted_col = _hex_to_rgb(st["muted"])
    is_light = settings.style == "apple_light"
    card_fill = (255, 255, 255) if is_light else (22, 32, 52)

    min_dim = min(width, height)
    pad = int(width * 0.075)

    font_tag = _find_font(bold=True, size=max(16, int(min_dim * 0.028)))
    font_h1 = _find_font(bold=True, size=max(28, int(min_dim * 0.062)))
    font_h2 = _find_font(bold=True, size=max(24, int(min_dim * 0.050)))
    font_body = _find_font(bold=False, size=max(18, int(min_dim * 0.036)))
    font_sub = _find_font(bold=True, size=max(18, int(min_dim * 0.036)))

    # Предварительно готовим вертикальный градиент фона за O(height)
    col_strip = Image.new("RGB", (1, height))
    for y in range(height):
        k = y / max(1, height - 1)
        col_strip.putpixel(
            (0, y),
            (
                int(bg1[0] * (1 - k) + bg2[0] * k),
                int(bg1[1] * (1 - k) + bg2[1] * k),
                int(bg1[2] * (1 - k) + bg2[2] * k),
            ),
        )
    base_bg = col_strip.resize((width, height))

    total_frames = max(1, int(round(duration * settings.fps)))
    intro_dur = min(2.4, duration * 0.18)
    slides = spec.slides

    cmd = _build_ffmpeg_encode_cmd(
        input_args=[
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(settings.fps),
            "-i",
            "-",
        ],
        voice_mp3=voice_mp3,
        ambient_wav=ambient_wav,
        duration=duration,
        output_mp4=output_mp4,
    )
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for f_idx in range(total_frames):
            t = f_idx / settings.fps
            img = base_bg.copy()
            draw = ImageDraw.Draw(img)

            # Тонкая движущаяся сетка
            step = max(40, min_dim // 11)
            shift = int((t * 20) % step)
            grid_col = (
                int(bg1[0] * 0.85 + accent2[0] * 0.15),
                int(bg1[1] * 0.85 + accent2[1] * 0.15),
                int(bg1[2] * 0.85 + accent2[2] * 0.15),
            )
            for gx in range(shift, width, step):
                draw.line([(gx, 0), (gx, height)], fill=grid_col, width=1)
            for gy in range(shift, height, step):
                draw.line([(0, gy), (width, gy)], fill=grid_col, width=1)

            if t < intro_dur:
                # Интро-сцена с заголовком и кольцевым прогрессом
                tag_bbox = draw.textbbox((0, 0), spec.subtitle, font=font_tag)
                tw = (tag_bbox[2] - tag_bbox[0]) + int(min_dim * 0.08)
                th = int(min_dim * 0.06)
                tx = (width - tw) // 2
                ty = int(height * 0.28)
                draw.rounded_rectangle([tx, ty, tx + tw, ty + th], radius=th // 2, fill=accent)
                draw.text(
                    (width // 2, ty + th // 2),
                    spec.subtitle,
                    font=font_tag,
                    fill=(255, 255, 255),
                    anchor="mm",
                )

                title_lines = _wrap_pillow_lines(draw, spec.title, font_h1, width - pad * 2)
                cur_y = int(height * 0.40)
                for ln in title_lines[:3]:
                    draw.text((width // 2, cur_y), ln, font=font_h1, fill=txt_col, anchor="mm")
                    cur_y += int(min_dim * 0.082)

                ring_r = int(min_dim * 0.065)
                cx, cy = width // 2, int(height * 0.68)
                draw.arc(
                    [cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r],
                    start=-90,
                    end=-90 + int(360 * (t / max(0.1, intro_dur))),
                    fill=accent2,
                    width=max(4, int(min_dim * 0.01)),
                )
            else:
                body_dur = max(0.5, duration - intro_dur)
                count = max(1, len(slides))
                seg_dur = body_dur / count
                idx = min(count - 1, int((t - intro_dur) / seg_dur))
                local_t = (t - intro_dur) - idx * seg_dur
                enter_p = 1.0 - pow(1.0 - min(1.0, local_t / max(0.25, min(0.6, seg_dur * 0.35))), 3)
                slide = slides[idx]

                # Верхняя строка
                draw.text((pad, int(height * 0.06)), spec.title[:34].upper(), font=font_tag, fill=muted_col)
                draw.text(
                    (width - pad, int(height * 0.06)),
                    f"{idx + 1} / {count}",
                    font=font_tag,
                    fill=accent,
                    anchor="ra",
                )

                card_y = int(height * 0.13 + (1.0 - enter_p) * (height * 0.05))
                card_h = int(height * 0.50)
                draw.rounded_rectangle(
                    [pad, card_y, width - pad, card_y + card_h],
                    radius=int(min_dim * 0.04),
                    fill=card_fill,
                    outline=accent,
                    width=2,
                )

                ix = pad + int(min_dim * 0.05)
                iy = card_y + int(min_dim * 0.05)
                bb = draw.textbbox((0, 0), slide.badge, font=font_tag)
                bw = (bb[2] - bb[0]) + int(min_dim * 0.05)
                bh = int(min_dim * 0.05)
                draw.rounded_rectangle([ix, iy, ix + bw, iy + bh], radius=bh // 2, fill=accent)
                draw.text((ix + bw // 2, iy + bh // 2), slide.badge, font=font_tag, fill=(255, 255, 255), anchor="mm")

                iy += bh + int(min_dim * 0.04)
                inner_w = (width - pad * 2) - int(min_dim * 0.10)
                for ln in _wrap_pillow_lines(draw, slide.heading, font_h2, inner_w)[:2]:
                    draw.text((ix, iy), ln, font=font_h2, fill=txt_col)
                    iy += int(min_dim * 0.065)

                iy += int(min_dim * 0.02)
                for ln in _wrap_pillow_lines(draw, slide.body, font_body, inner_w)[:4]:
                    draw.text((ix, iy), ln, font=font_body, fill=muted_col)
                    iy += int(min_dim * 0.050)

                if slide.metric_value > 0:
                    anim_v = int(slide.metric_value * min(1.0, local_t / max(0.3, min(1.0, seg_dur * 0.6))))
                    bar_y = card_y + card_h - int(min_dim * 0.09)
                    bar_h = max(10, int(min_dim * 0.022))
                    draw.text(
                        (ix, bar_y - int(min_dim * 0.04)),
                        f"{slide.metric_label or 'Показатель'}: {anim_v}%",
                        font=font_tag,
                        fill=txt_col,
                    )
                    draw.rounded_rectangle([ix, bar_y, ix + inner_w, bar_y + bar_h], radius=bar_h // 2, fill=(70, 82, 102))
                    fill_w = max(bar_h, int(inner_w * (anim_v / 100.0)))
                    draw.rounded_rectangle([ix, bar_y, ix + fill_w, bar_y + bar_h], radius=bar_h // 2, fill=accent)

                # Живой эквалайзер снизу карточки
                bars = 22
                gap = (width - pad * 2) / bars
                wy = int(height * 0.72)
                for b_idx in range(bars):
                    amp = int((0.25 + 0.75 * abs(math.sin(t * 3.8 + b_idx * 0.45))) * min_dim * 0.06)
                    bx0 = int(pad + b_idx * gap + gap * 0.2)
                    bx1 = int(pad + b_idx * gap + gap * 0.8)
                    col = accent if b_idx % 2 == 0 else accent2
                    draw.rounded_rectangle([bx0, wy - amp // 2, bx1, wy + amp // 2], radius=3, fill=col)

            # Субтитры поверх видео
            active_cue = next((c for c in cues if c.start <= t <= c.end), None)
            if active_cue and active_cue.text:
                sub_lines = _wrap_pillow_lines(draw, active_cue.text, font_sub, width - pad * 2 - 36)
                line_h = int(min_dim * 0.048)
                box_h = len(sub_lines) * line_h + 24
                box_w = width - pad * 2
                bx = pad
                by = height - int(height * 0.065) - box_h
                draw.rounded_rectangle(
                    [bx, by, bx + box_w, by + box_h],
                    radius=16,
                    fill=(10, 15, 28),
                    outline=accent2,
                    width=2,
                )
                sy = by + 12 + line_h // 2
                for sl in sub_lines:
                    draw.text((width // 2, sy), sl, font=font_sub, fill=(255, 255, 255), anchor="mm")
                    sy += line_h

            # Нижний прогресс-бар
            prog_h = max(6, int(height * 0.006))
            prog_w = int(width * min(1.0, t / max(0.1, duration)))
            draw.rectangle([0, height - prog_h, prog_w, height], fill=accent)

            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        stderr_out = proc.stderr.read() if proc.stderr else b""
        proc.wait(timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(
                f"FFmpeg encode failed ({proc.returncode}): {stderr_out.decode('utf-8', errors='replace')}"
            )
