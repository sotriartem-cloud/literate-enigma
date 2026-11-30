from __future__ import annotations

import array
import math
import re
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import edge_tts
import imageio_ffmpeg

from video_bot.config import VOICE_PRESETS


@dataclass
class SubtitleCue:
    start: float
    end: float
    text: str


@dataclass
class TTSResult:
    audio_path: Path | None
    duration_sec: float
    cues: list[SubtitleCue]


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def get_ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_media_duration(media_path: Path) -> float:
    """Определяет точную длительность аудио/видео через встроенный ffmpeg (без ffprobe)."""
    proc = subprocess.run(
        [get_ffmpeg_exe(), "-hide_banner", "-i", str(media_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    match = _DURATION_RE.search(proc.stderr)
    if not match:
        return 0.0
    hours = int(match.group(1))
    minutes = int(match.group(2))
    seconds = float(match.group(3))
    return hours * 3600 + minutes * 60 + seconds


async def synthesize_voiceover(
    narration_text: str,
    voice_key: str,
    output_mp3: Path,
    *,
    rate: str = "+5%",
    fallback_duration: float = 15.0,
) -> TTSResult:
    """Генерирует нейросетевую озвучку (edge-tts) и разбивает речь на динамичные субтитры."""
    cleaned = re.sub(r"\s+", " ", narration_text).strip()
    preset = VOICE_PRESETS.get(voice_key, VOICE_PRESETS["dmitry"])
    voice_id = preset["voice"]

    if not cleaned or not voice_id or voice_key == "none":
        cues = build_proportional_cues(cleaned, fallback_duration) if cleaned else []
        return TTSResult(audio_path=None, duration_sec=fallback_duration, cues=cues)

    try:
        comm = edge_tts.Communicate(
            cleaned,
            voice=voice_id,
            rate=rate,
            boundary="WordBoundary",
        )
        audio_chunks: list[bytes] = []
        words: list[tuple[float, float, str]] = []

        async for event in comm.stream():
            etype = event.get("type")
            if etype == "audio":
                data = event.get("data")
                if data:
                    audio_chunks.append(data)
            elif etype in ("WordBoundary", "SentenceBoundary"):
                offset_s = float(event.get("offset", 0)) / 10_000_000.0
                dur_s = float(event.get("duration", 0)) / 10_000_000.0
                w_text = str(event.get("text", "")).strip()
                if w_text:
                    words.append((offset_s, offset_s + max(dur_s, 0.12), w_text))

        if not audio_chunks:
            raise RuntimeError("Empty TTS audio stream")

        output_mp3.write_bytes(b"".join(audio_chunks))
        real_dur = probe_media_duration(output_mp3)
        if real_dur <= 0.3:
            real_dur = words[-1][1] + 0.4 if words else fallback_duration

        cues = _group_words_into_cues(words) if words else build_proportional_cues(cleaned, real_dur)
        return TTSResult(
            audio_path=output_mp3,
            duration_sec=real_dur + 0.6,
            cues=cues,
        )
    except Exception:
        cues = build_proportional_cues(cleaned, fallback_duration)
        return TTSResult(audio_path=None, duration_sec=fallback_duration, cues=cues)


def _group_words_into_cues(
    words: list[tuple[float, float, str]],
    max_words: int = 5,
    max_chars: int = 38,
) -> list[SubtitleCue]:
    cues: list[SubtitleCue] = []
    cur_words: list[str] = []
    cur_start = 0.0
    cur_end = 0.0

    for start, end, word in words:
        if not cur_words:
            cur_start = start
            cur_end = end
            cur_words = [word]
            continue

        candidate = " ".join(cur_words + [word])
        ends_sentence = cur_words[-1].endswith((".", "!", "?", ":", ";"))
        if len(cur_words) >= max_words or len(candidate) > max_chars or ends_sentence:
            cues.append(SubtitleCue(start=cur_start, end=cur_end + 0.08, text=" ".join(cur_words)))
            cur_start = start
            cur_end = end
            cur_words = [word]
        else:
            cur_end = end
            cur_words.append(word)

    if cur_words:
        cues.append(SubtitleCue(start=cur_start, end=cur_end + 0.15, text=" ".join(cur_words)))
    return cues


def build_proportional_cues(text: str, total_duration: float) -> list[SubtitleCue]:
    tokens = text.split()
    if not tokens:
        return []

    phrases: list[str] = []
    buf: list[str] = []
    for tok in tokens:
        buf.append(tok)
        if len(buf) >= 5 or len(" ".join(buf)) >= 36 or tok.endswith((".", "!", "?")):
            phrases.append(" ".join(buf))
            buf = []
    if buf:
        phrases.append(" ".join(buf))

    total_chars = max(sum(len(p) for p in phrases), 1)
    usable = max(total_duration - 0.6, 1.0)
    cursor = 0.25
    cues: list[SubtitleCue] = []
    for phrase in phrases:
        span = usable * (len(phrase) / total_chars)
        cues.append(SubtitleCue(start=cursor, end=cursor + span, text=phrase))
        cursor += span
    return cues


def generate_ambient_wav(
    output_wav: Path,
    duration_sec: float,
    style: str = "claude_dark",
    sample_rate: int = 22050,
) -> Path:
    """Синтезирует мягкую атмосферную фоновую подложку без авторских прав."""
    chords: dict[str, tuple[float, float, float, float]] = {
        "claude_dark": (110.0, 164.81, 220.0, 277.18),     # A major7 warm ambient
        "cyber_neon": (82.41, 123.47, 164.81, 246.94),     # E minor synthwave
        "manim_science": (130.81, 196.00, 246.94, 293.66), # C maj9 contemplative
        "apple_light": (146.83, 220.00, 277.18, 329.63),   # D major airy
        "reels_pop": (98.00, 146.83, 196.00, 293.66),      # G energetic pulse
        "business_pro": (110.0, 164.81, 220.0, 329.63),    # A clean corporate
    }
    f1, f2, f3, f4 = chords.get(style, chords["claude_dark"])
    total_samples = max(int(duration_sec * sample_rate), sample_rate)
    samples = array.array("h", [0]) * total_samples

    two_pi = 2.0 * math.pi
    fade_samples = min(int(1.2 * sample_rate), total_samples // 4)
    pulse_hz = 2.0 if style in ("cyber_neon", "reels_pop") else 0.35

    for i in range(total_samples):
        t = i / sample_rate
        lfo = 0.72 + 0.28 * math.sin(two_pi * pulse_hz * t)
        val = (
            0.38 * math.sin(two_pi * f1 * t)
            + 0.26 * math.sin(two_pi * f2 * t)
            + 0.20 * math.sin(two_pi * f3 * t + 0.5)
            + 0.16 * math.sin(two_pi * f4 * t + 1.1)
        ) * lfo

        env = 1.0
        if fade_samples > 0:
            if i < fade_samples:
                env = i / fade_samples
            elif i > total_samples - fade_samples:
                env = (total_samples - i) / fade_samples

        samples[i] = int(max(-1.0, min(1.0, val * env * 0.28)) * 32767)

    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())

    return output_wav
