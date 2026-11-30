from __future__ import annotations

import asyncio
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw

from video_bot.config import ASPECT_PRESETS, VideoUserSettings
from video_bot.llm_client import call_llm
from video_bot.renderer import _find_font, _wrap_pillow_lines
from video_bot.tts import (
    generate_ambient_wav,
    get_ffmpeg_exe,
    probe_media_duration,
    synthesize_voiceover,
)


@dataclass
class MontagePlan:
    aspect: str = "9:16"
    fit_mode: str = "crop"  # "crop" | "blur"
    speed: float = 1.0
    max_clip_sec: float | None = None
    skip_start_sec: float = 0.0
    color_grade: str = "vibrant"  # "none" | "cinematic" | "vibrant" | "bw" | "cyber" | "vintage"
    transition: str = "fade"  # "fade" | "fadeblack" | "fadewhite" | "slideleft" | "circleopen" | "none"
    transition_sec: float = 0.45
    title_banner: str = ""
    voiceover_text: str = ""
    mute_original: bool = False
    add_ambient: bool = False
    reverse_order: bool = False


@dataclass
class MontageResult:
    mp4_path: Path
    width: int
    height: int
    duration_sec: float
    plan_summary: str


def _has_audio_stream(media_path: Path) -> bool:
    proc = subprocess.run(
        [get_ffmpeg_exe(), "-hide_banner", "-i", str(media_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return "Audio:" in proc.stderr


def parse_montage_prompt_rules(prompt: str, default_aspect: str = "9:16") -> MontagePlan:
    """Умный русскоязычный парсер промпта монтажа (работает мгновенно даже без API-ключа)."""
    p = prompt.lower()
    plan = MontagePlan(aspect=default_aspect)

    if any(w in p for w in ("16:9", "ютуб", "youtube", "горизонталь")):
        plan.aspect = "16:9"
    elif any(w in p for w in ("1:1", "квадрат")):
        plan.aspect = "1:1"
    elif any(w in p for w in ("9:16", "рилс", "reels", "шортс", "shorts", "тикток", "tiktok", "вертикаль")):
        plan.aspect = "9:16"

    if any(w in p for w in ("без обрез", "размыт", "блюр", "blur", "целиком")):
        plan.fit_mode = "blur"

    # Скорость (например: «ускорь в 1.5 раза», «1.3x», «замедли»)
    speed_m = re.search(r"(?:ускор\w*|скорост\w*|в)\s*(\d+(?:[.,]\d+)?)\s*(?:x|х|раз)?", p)
    if not speed_m:
        speed_m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:x|х)\b", p)
    if speed_m:
        val = float(speed_m.group(1).replace(",", "."))
        plan.speed = max(0.5, min(2.0, val))
    elif any(w in p for w in ("ускор", "быстр", "динамич", "бодр")):
        plan.speed = 1.2
    elif any(w in p for w in ("замедл", "слоумо", "slow", "плавн")):
        plan.speed = 0.8

    # Ограничение длины каждого куска («по 3 секунды», «оставь по 4 сек»)
    slice_m = re.search(r"(?:по|оставь|вырежи|первые)\s*(\d+(?:[.,]\d+)?)\s*сек", p)
    if slice_m:
        plan.max_clip_sec = max(1.0, min(30.0, float(slice_m.group(1).replace(",", "."))))
    elif any(w in p for w in ("динамичн", "нарезк", "клипов", "коротк")):
        plan.max_clip_sec = 4.0

    # Цветокоррекция
    if any(w in p for w in ("чб", "ч/б", "черно-бел", "чёрно-бел", "нуар", "монохром")):
        plan.color_grade = "bw"
    elif any(w in p for w in ("кино", "фильм", "тепл", "тёпл", "cinematic")):
        plan.color_grade = "cinematic"
    elif any(w in p for w in ("неон", "кибер", "холодн")):
        plan.color_grade = "cyber"
    elif any(w in p for w in ("ретро", "винтаж", "пленк", "плёнк", "vhs")):
        plan.color_grade = "vintage"
    elif any(w in p for w in ("без фильтр", "оригинал", "без цвет")):
        plan.color_grade = "none"
    else:
        plan.color_grade = "vibrant"

    # Переходы
    if any(w in p for w in ("вспышк", "белый переход", "flash")):
        plan.transition = "fadewhite"
    elif any(w in p for w in ("затемнен", "черный переход", "чёрный переход")):
        plan.transition = "fadeblack"
    elif any(w in p for w in ("слайд", "сдвиг", "смах")):
        plan.transition = "slideleft"
    elif any(w in p for w in ("круг", "зум-переход")):
        plan.transition = "circleopen"
    elif any(w in p for w in ("без переход", "резк", "прямая склейка", "жестк")):
        plan.transition = "none"

    if any(w in p for w in ("без звука", "убери звук", "выключи звук", "mute")):
        plan.mute_original = True

    if any(w in p for w in ("музык", "бит", "эмбиент", "фон")):
        plan.add_ambient = True

    if any(w in p for w in ("обратн", "задом наперед")):
        plan.reverse_order = True

    # Извлечение заголовка в кавычках: «...» или "..."
    title_m = re.search(r"(?:заголовок|надпись|титр\w*|текст|плашк\w*)\s*[:«\"']\s*([^»\"'\n]{2,60})[»\"']?", prompt, re.IGNORECASE)
    if not title_m:
        title_m = re.search(r"«([^»]{2,55})»|\"([^\"]{2,55})\"", prompt)
    if title_m:
        raw_t = title_m.group(1) or (
            title_m.group(2) if title_m.lastindex and title_m.lastindex >= 2 else ""
        )
        plan.title_banner = raw_t.strip(" «»\"'").strip()

    # Озвучка поверх монтажа: «озвучь: ...»
    vo_m = re.search(r"(?:озвучь|озвучка|диктор)\s*:\s*(.+)$", prompt, re.IGNORECASE | re.DOTALL)
    if vo_m:
        plan.voiceover_text = vo_m.group(1).strip()

    return plan


async def build_montage_plan(
    prompt: str,
    clip_durations: list[float],
    settings: VideoUserSettings,
    *,
    api_key: str = "",
    model_override: str = "",
) -> MontagePlan:
    base_plan = parse_montage_prompt_rules(prompt, default_aspect=settings.aspect)
    if not api_key.strip():
        return base_plan

    sys_prompt = (
        "Ты — профессиональный режиссёр видеомонтажа. Преобразуй пожелание пользователя по монтажу видеоклипов "
        "в JSON-объект настроек монтажа без лишнего текста:\n"
        "{\n"
        '  "aspect": "9:16" | "16:9" | "1:1",\n'
        '  "fit_mode": "crop" | "blur",\n'
        '  "speed": число от 0.5 до 2.0,\n'
        '  "max_clip_sec": число секунд на клип или null,\n'
        '  "skip_start_sec": число секунд обрезки с начала каждого клипа (обычно 0),\n'
        '  "color_grade": "vibrant" | "cinematic" | "bw" | "cyber" | "vintage" | "none",\n'
        '  "transition": "fade" | "fadewhite" | "fadeblack" | "slideleft" | "circleopen" | "none",\n'
        '  "title_banner": "короткий заголовок на экране, если пользователь просил надпись, иначе пустая строка",\n'
        '  "voiceover_text": "текст дикторской озвучки на русском, если пользователь просил добавить озвучку/рассказ за кадром, иначе пустая строка",\n'
        '  "mute_original": true | false,\n'
        '  "add_ambient": true | false,\n'
        '  "reverse_order": true | false\n'
        "}"
    )
    usr_msg = (
        f"Количество видеофайлов: {len(clip_durations)}, их длительности (сек): {[round(d, 1) for d in clip_durations]}.\n"
        f"Формат по умолчанию: {settings.aspect}.\n"
        f"Промпт пользователя: {prompt}"
    )
    try:
        raw = await call_llm(
            sys_prompt,
            usr_msg,
            api_key=api_key,
            model_override=model_override,
            max_tokens=900,
        )
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return base_plan
        d = json.loads(m.group(0))
        return MontagePlan(
            aspect=str(d.get("aspect") or base_plan.aspect),
            fit_mode="blur" if d.get("fit_mode") == "blur" else "crop",
            speed=max(0.5, min(2.0, float(d.get("speed", base_plan.speed)))),
            max_clip_sec=float(d["max_clip_sec"]) if d.get("max_clip_sec") else base_plan.max_clip_sec,
            skip_start_sec=max(0.0, float(d.get("skip_start_sec", 0.0))),
            color_grade=str(d.get("color_grade") or base_plan.color_grade),
            transition=str(d.get("transition") or base_plan.transition),
            title_banner=str(d.get("title_banner") or base_plan.title_banner).strip(),
            voiceover_text=str(d.get("voiceover_text") or base_plan.voiceover_text).strip(),
            mute_original=bool(d.get("mute_original", base_plan.mute_original)),
            add_ambient=bool(d.get("add_ambient", base_plan.add_ambient)),
            reverse_order=bool(d.get("reverse_order", base_plan.reverse_order)),
        )
    except Exception:
        return base_plan


def _color_filter_expr(grade: str) -> str:
    mapping = {
        "cinematic": "eq=contrast=1.12:saturation=1.14:brightness=0.01,colorbalance=rs=0.05:bs=-0.04:rm=0.03",
        "vibrant": "eq=contrast=1.07:saturation=1.28:brightness=0.015",
        "bw": "hue=s=0,eq=contrast=1.20",
        "cyber": "eq=contrast=1.14:saturation=1.24,colorbalance=bs=0.10:rs=-0.04:gm=0.02",
        "vintage": "curves=vintage,eq=saturation=0.86",
    }
    return mapping.get(grade, "")


def _build_title_overlay_png(
    output_png: Path,
    width: int,
    height: int,
    title_text: str,
) -> Path:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    min_dim = min(width, height)
    pad = int(width * 0.08)
    font = _find_font(bold=True, size=max(22, int(min_dim * 0.046)))

    lines = _wrap_pillow_lines(draw, title_text, font, width - pad * 2 - 40)[:2]
    line_h = int(min_dim * 0.060)
    box_h = len(lines) * line_h + 28
    by = int(height * 0.075)

    draw.rounded_rectangle(
        [pad, by, width - pad, by + box_h],
        radius=20,
        fill=(12, 18, 34, 210),
        outline=(56, 189, 248, 235),
        width=3,
    )
    cy = by + 14 + line_h // 2
    for ln in lines:
        draw.text((width // 2, cy), ln, font=font, fill=(255, 255, 255, 255), anchor="mm")
        cy += line_h

    img.save(output_png, "PNG")
    return output_png


def _normalize_single_clip(
    src_path: Path,
    dst_path: Path,
    *,
    width: int,
    height: int,
    plan: MontagePlan,
) -> float:
    """Приводит любой входной ролик или фото к единому разрешению, 30 FPS, yuv420p и стерео 44.1 кГц."""
    ffmpeg = get_ffmpeg_exe()
    ext = src_path.suffix.lower()
    is_image = ext in {".jpg", ".jpeg", ".png", ".webp"}

    raw_dur = 3.5 if is_image else max(0.5, probe_media_duration(src_path))
    has_audio = False if is_image else _has_audio_stream(src_path)

    start_s = min(plan.skip_start_sec, max(0.0, raw_dur - 0.8)) if not is_image else 0.0
    avail_dur = max(0.5, raw_dur - start_s)
    if plan.max_clip_sec and avail_dur > plan.max_clip_sec * plan.speed:
        # Берём самый информативный фрагмент ближе к центру клипа
        slice_raw = plan.max_clip_sec * plan.speed
        start_s += max(0.0, (avail_dur - slice_raw) * 0.25)
        avail_dur = slice_raw

    # Масштабирование под целевой формат кадра
    if plan.fit_mode == "blur":
        scale_graph = (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=20:2[bgb];"
            f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2"
        )
    else:
        scale_graph = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}"
        )

    v_chain = [
        scale_graph,
        "setsar=1",
        f"setpts={1.0 / plan.speed:.4f}*PTS",
        "fps=30",
    ]
    grade_expr = _color_filter_expr(plan.color_grade)
    if grade_expr:
        v_chain.append(grade_expr)
    v_chain.append("format=yuv420p")
    v_filter = ",".join(v_chain) + "[vout]"

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    if is_image:
        cmd += ["-loop", "1", "-t", f"{avail_dur:.2f}", "-i", str(src_path)]
    else:
        if start_s > 0.05:
            cmd += ["-ss", f"{start_s:.2f}"]
        cmd += ["-t", f"{avail_dur:.2f}", "-i", str(src_path)]

    expected_out_dur = max(0.5, avail_dur / plan.speed)

    if has_audio and not plan.mute_original:
        # atempo поддерживает диапазон 0.5..2.0
        a_filter = f"[0:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,atempo={plan.speed:.3f}[aout]"
        full_complex = f"{v_filter};{a_filter}"
        cmd += ["-filter_complex", full_complex, "-map", "[vout]", "-map", "[aout]"]
    else:
        cmd += [
            "-f",
            "lavfi",
            "-t",
            f"{expected_out_dur:.2f}",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-filter_complex",
            v_filter,
            "-map",
            "[vout]",
            "-map",
            "1:a:0",
        ]

    cmd += [
        "-t",
        f"{expected_out_dur:.2f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        str(dst_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"Ошибка подготовки клипа {src_path.name}: {proc.stderr}")

    actual = probe_media_duration(dst_path)
    return actual if actual > 0.2 else expected_out_dur


def _join_normalized_clips(
    norm_clips: list[tuple[Path, float]],
    joined_mp4: Path,
    plan: MontagePlan,
) -> float:
    ffmpeg = get_ffmpeg_exe()
    if len(norm_clips) == 1:
        joined_mp4.write_bytes(norm_clips[0][0].read_bytes())
        return norm_clips[0][1]

    min_dur = min(d for _, d in norm_clips)
    use_xfade = plan.transition != "none" and min_dur >= 1.15 and len(norm_clips) <= 10

    if use_xfade:
        trans_dur = min(plan.transition_sec, min_dur * 0.32)
        inputs: list[str] = []
        for clip_path, _ in norm_clips:
            inputs += ["-i", str(clip_path)]

        v_parts: list[str] = []
        a_parts: list[str] = []
        cum_offset = norm_clips[0][1] - trans_dur
        prev_v = "0:v"
        prev_a = "0:a"

        for idx in range(1, len(norm_clips)):
            out_v = "vjoined" if idx == len(norm_clips) - 1 else f"vx{idx}"
            out_a = "ajoined" if idx == len(norm_clips) - 1 else f"ax{idx}"
            offset = max(0.1, cum_offset)
            v_parts.append(
                f"[{prev_v}][{idx}:v]xfade=transition={plan.transition}:duration={trans_dur:.3f}:offset={offset:.3f}[{out_v}]"
            )
            a_parts.append(
                f"[{prev_a}][{idx}:a]acrossfade=d={trans_dur:.3f}:c1=tri:c2=tri[{out_a}]"
            )
            prev_v = out_v
            prev_a = out_a
            cum_offset += norm_clips[idx][1] - trans_dur

        filter_complex = ";".join(v_parts + a_parts)
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            "[vjoined]",
            "-map",
            "[ajoined]",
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
            str(joined_mp4),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0 and joined_mp4.exists():
            return probe_media_duration(joined_mp4)

    # Безотказная прямая склейка через concat filter
    inputs = []
    concat_ins = []
    for idx, (clip_path, _) in enumerate(norm_clips):
        inputs += ["-i", str(clip_path)]
        concat_ins.append(f"[{idx}:v:0][{idx}:a:0]")

    filter_complex = f"{''.join(concat_ins)}concat=n={len(norm_clips)}:v=1:a=1[vjoined][ajoined]"
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-map",
        "[vjoined]",
        "-map",
        "[ajoined]",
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
        str(joined_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"Ошибка склейки клипов: {proc.stderr}")
    return probe_media_duration(joined_mp4)


async def execute_auto_montage(
    input_files: list[Path],
    prompt: str,
    settings: VideoUserSettings,
    work_dir: Path,
    *,
    api_key: str = "",
    model_override: str = "",
    on_progress: Callable[[str], object] | None = None,
) -> MontageResult:
    """Полный цикл автомонтажа видео/фото по текстовому промпту."""
    if not input_files:
        raise ValueError("Нет файлов для монтажа")

    work_dir.mkdir(parents=True, exist_ok=True)
    durations = [
        3.5 if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} else max(1.0, probe_media_duration(p))
        for p in input_files
    ]

    if on_progress:
        res = on_progress("🧠 Составляю режиссёрский план монтажа по вашему промпту...")
        if asyncio.iscoroutine(res):
            await res

    plan = await build_montage_plan(
        prompt,
        durations,
        settings,
        api_key=api_key,
        model_override=model_override,
    )

    _, w720, h720, w1080, h1080 = ASPECT_PRESETS.get(plan.aspect, ASPECT_PRESETS["9:16"])
    width, height = (w1080, h1080) if settings.quality == "1080p" else (w720, h720)

    ordered_files = list(reversed(input_files)) if plan.reverse_order else list(input_files)

    if on_progress:
        res = on_progress(
            f"✂️ Обрабатываю {len(ordered_files)} клип(ов): формат {plan.aspect}, скорость {plan.speed:g}x, цвет «{plan.color_grade}»..."
        )
        if asyncio.iscoroutine(res):
            await res

    def _process_all_sync() -> tuple[Path, float]:
        norm_clips: list[tuple[Path, float]] = []
        for idx, src in enumerate(ordered_files):
            dst = work_dir / f"norm_{idx:02d}.mp4"
            dur = _normalize_single_clip(
                src,
                dst,
                width=width,
                height=height,
                plan=plan,
            )
            norm_clips.append((dst, dur))

        joined = work_dir / "joined_base.mp4"
        total_dur = _join_normalized_clips(norm_clips, joined, plan)
        return joined, total_dur

    joined_mp4, total_dur = await asyncio.to_thread(_process_all_sync)

    # Пост-обработка: наложение плашки с заголовком, дикторской озвучки и фонового эмбиента
    vo_mp3: Path | None = None
    if plan.voiceover_text and settings.voice != "none":
        if on_progress:
            res = on_progress("🎙 Записываю дикторскую озвучку поверх монтажа...")
            if asyncio.iscoroutine(res):
                await res
        vo_target = work_dir / "montage_vo.mp3"
        tts = await synthesize_voiceover(
            plan.voiceover_text,
            settings.voice,
            vo_target,
            rate=settings.speech_rate,
            fallback_duration=total_dur,
        )
        vo_mp3 = tts.audio_path

    amb_wav: Path | None = None
    if plan.add_ambient or settings.ambient_music:
        amb_wav = work_dir / "montage_ambient.wav"
        await asyncio.to_thread(generate_ambient_wav, amb_wav, total_dur, settings.style)

    overlay_png: Path | None = None
    if plan.title_banner:
        overlay_png = work_dir / "title_overlay.png"
        await asyncio.to_thread(
            _build_title_overlay_png,
            overlay_png,
            width,
            height,
            plan.title_banner,
        )

    final_mp4 = work_dir / "montage_final.mp4"
    await asyncio.to_thread(
        _finalize_montage_post,
        joined_mp4=joined_mp4,
        overlay_png=overlay_png,
        vo_mp3=vo_mp3,
        amb_wav=amb_wav,
        duration=total_dur,
        final_mp4=final_mp4,
    )

    summary_parts = [
        f"формат {plan.aspect}",
        f"скорость {plan.speed:g}x",
        f"переход: {plan.transition}",
        f"цвет: {plan.color_grade}",
    ]
    if plan.title_banner:
        summary_parts.append(f"титр: «{plan.title_banner}»")
    if vo_mp3:
        summary_parts.append("с озвучкой")

    return MontageResult(
        mp4_path=final_mp4,
        width=width,
        height=height,
        duration_sec=max(1.0, probe_media_duration(final_mp4) or total_dur),
        plan_summary=", ".join(summary_parts),
    )


def _finalize_montage_post(
    *,
    joined_mp4: Path,
    overlay_png: Path | None,
    vo_mp3: Path | None,
    amb_wav: Path | None,
    duration: float,
    final_mp4: Path,
) -> None:
    if not overlay_png and not vo_mp3 and not amb_wav:
        # Достаточно быстрого ремукса с +faststart
        proc = subprocess.run(
            [
                get_ffmpeg_exe(),
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(joined_mp4),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(final_mp4),
            ],
            capture_output=True,
        )
        if proc.returncode == 0:
            return

    ffmpeg = get_ffmpeg_exe()
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(joined_mp4)]
    next_idx = 1
    filter_parts: list[str] = []

    if overlay_png and overlay_png.exists():
        cmd += ["-i", str(overlay_png)]
        filter_parts.append(f"[0:v][{next_idx}:v]overlay=0:0[vfinal]")
        v_map = "[vfinal]"
        next_idx += 1
    else:
        v_map = "0:v:0"

    audio_mix_inputs = ["[a0]"]
    base_vol = 0.28 if (vo_mp3 and vo_mp3.exists()) else 1.0
    filter_parts.append(f"[0:a]volume={base_vol:.2f}[a0]")

    if vo_mp3 and vo_mp3.exists():
        cmd += ["-i", str(vo_mp3)]
        filter_parts.append(f"[{next_idx}:a]volume=1.15[avo]")
        audio_mix_inputs.append("[avo]")
        next_idx += 1

    if amb_wav and amb_wav.exists():
        cmd += ["-i", str(amb_wav)]
        filter_parts.append(f"[{next_idx}:a]volume=0.18[aamb]")
        audio_mix_inputs.append("[aamb]")
        next_idx += 1

    if len(audio_mix_inputs) > 1:
        filter_parts.append(
            f"{''.join(audio_mix_inputs)}amix=inputs={len(audio_mix_inputs)}:duration=first:dropout_transition=1[afinal]"
        )
        a_map = "[afinal]"
    else:
        a_map = "[a0]"

    cmd += [
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        v_map,
        "-map",
        a_map,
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
        str(final_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"Ошибка финальной сборки монтажа: {proc.stderr}")
