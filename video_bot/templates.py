from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from video_bot.config import STYLE_PRESETS


@dataclass
class SlideItem:
    badge: str
    heading: str
    body: str
    metric_label: str = ""
    metric_value: int = 0  # 0..100 для анимированной шкалы / графика


@dataclass
class GeneratedVideoSpec:
    title: str
    subtitle: str
    narration: str
    slides: list[SlideItem] = field(default_factory=list)
    html_code: str = ""
    used_ai: bool = False


def build_offline_video_spec(prompt: str, style_key: str, target_duration: int = 16) -> GeneratedVideoSpec:
    """Строит осмысленный сценарий и HTML5 Canvas код анимации по промпту даже без API-ключа."""
    cleaned = re.sub(r"\s+", " ", prompt).strip()
    lines = [ln.strip(" •-*—") for ln in prompt.splitlines() if ln.strip(" •-*—")]

    # Выделяем тему/заголовок
    raw_title = lines[0] if lines else cleaned
    raw_title = re.sub(
        r"^(?:сделай|создай|сгенерируй|нарисуй|покажи|объясни)\s+(?:мне\s+)?(?:видео|ролик|анимацию)?\s*(?:про|о|об|на тему|:)?\s*",
        "",
        raw_title,
        flags=re.IGNORECASE,
    ).strip()
    if not raw_title:
        raw_title = cleaned or "Интерактивная визуализация"

    words = raw_title.split()
    title = " ".join(words[:7])
    if len(words) > 7:
        title += "…"
    title = title[:1].upper() + title[1:]

    # Разбиваем текст пользователя на смысловые карточки или создаём структурный разбор темы
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+|\n+", prompt.strip())
        if len(s.strip()) > 6
    ]

    slides: list[SlideItem] = []
    if len(sentences) >= 3:
        for idx, sent in enumerate(sentences[:4], start=1):
            short_h = " ".join(sent.split()[:4]).rstrip(".,:;!?")
            slides.append(
                SlideItem(
                    badge=f"ШАГ 0{idx}",
                    heading=short_h[:1].upper() + short_h[1:],
                    body=sent[:150],
                    metric_label=f"Этап {idx}",
                    metric_value=min(100, 25 * idx),
                )
            )
    else:
        slides = [
            SlideItem(
                badge="СУТЬ ТЕМЫ",
                heading=title,
                body=f"Ключевая идея и наглядный разбор темы: «{raw_title[:110]}».",
                metric_label="Фокус внимания",
                metric_value=88,
            ),
            SlideItem(
                badge="МЕХАНИКА",
                heading="Как это устроено",
                body="Разбиваем сложный процесс на понятные визуальные блоки, связи и закономерности.",
                metric_label="Структура",
                metric_value=94,
            ),
            SlideItem(
                badge="РЕЗУЛЬТАТ",
                heading="Главный вывод",
                body=f"Применяйте принципы «{title}» на практике для быстрого и точного результата.",
                metric_label="Эффективность",
                metric_value=100,
            ),
        ]

    narration_parts = [f"{title}."] + [s.body for s in slides]
    narration = " ".join(narration_parts)

    spec = GeneratedVideoSpec(
        title=title,
        subtitle="AI Motion Design · Код-анимация",
        narration=narration,
        slides=slides,
        used_ai=False,
    )
    spec.html_code = build_procedural_html(spec, style_key=style_key, duration=target_duration)
    return spec


def build_procedural_html(
    spec: GeneratedVideoSpec,
    style_key: str = "claude_dark",
    width: int = 720,
    height: int = 1280,
    duration: float = 16.0,
) -> str:
    """Генерирует самодостаточный HTML5 Canvas + JS код анимации (как артефакт в Claude)."""
    st = STYLE_PRESETS.get(style_key, STYLE_PRESETS["claude_dark"])
    slides_json = json.dumps(
        [
            {
                "badge": s.badge,
                "heading": s.heading,
                "body": s.body,
                "metricLabel": s.metric_label,
                "metricValue": s.metric_value,
            }
            for s in spec.slides
        ],
        ensure_ascii=False,
    )
    meta_json = json.dumps(
        {
            "title": spec.title,
            "subtitle": spec.subtitle,
            "styleKey": style_key,
            "bg1": st["bg1"],
            "bg2": st["bg2"],
            "accent": st["accent"],
            "accent2": st["accent2"],
            "text": st["text"],
            "muted": st["muted"],
            "card": st["card"],
            "defaultDuration": duration,
        },
        ensure_ascii=False,
    )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <title>{spec.title}</title>
  <style>
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    html, body {{
      width: 100%;
      height: 100%;
      overflow: hidden;
      background: {st["bg1"]};
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    }}
    canvas {{
      display: block;
      width: 100vw;
      height: 100vh;
    }}
  </style>
</head>
<body>
  <canvas id="scene" width="{width}" height="{height}"></canvas>
  <script>
    const META = {meta_json};
    const SLIDES = {slides_json};
    const canvas = document.getElementById('scene');
    const ctx = canvas.getContext('2d');

    function resizeCanvas() {{
      canvas.width = window.innerWidth || {width};
      canvas.height = window.innerHeight || {height};
    }}
    resizeCanvas();
    window.addEventListener('resize', resizeCanvas);

    function easeOutCubic(x) {{
      return 1 - Math.pow(1 - Math.max(0, Math.min(1, x)), 3);
    }}
    function easeInOutQuad(x) {{
      x = Math.max(0, Math.min(1, x));
      return x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2;
    }}

    function roundRect(ctx, x, y, w, h, r) {{
      ctx.beginPath();
      ctx.moveTo(x + r, y);
      ctx.arcTo(x + w, y, x + w, y + h, r);
      ctx.arcTo(x + w, y + h, x, y + h, r);
      ctx.arcTo(x, y + h, x, y, r);
      ctx.arcTo(x, y, x + w, y, r);
      ctx.closePath();
    }}

    function wrapText(ctx, text, x, y, maxWidth, lineHeight) {{
      const words = text.split(' ');
      let line = '';
      let curY = y;
      for (let n = 0; n < words.length; n++) {{
        const testLine = line + words[n] + ' ';
        if (ctx.measureText(testLine).width > maxWidth && n > 0) {{
          ctx.fillText(line.trim(), x, curY);
          line = words[n] + ' ';
          curY += lineHeight;
        }} else {{
          line = testLine;
        }}
      }}
      if (line.trim()) {{
        ctx.fillText(line.trim(), x, curY);
        curY += lineHeight;
      }}
      return curY;
    }}

    window.renderFrame = function(t, totalDuration) {{
      const dur = totalDuration || META.defaultDuration || 16;
      const W = canvas.width;
      const H = canvas.height;
      const minDim = Math.min(W, H);
      const pad = W * 0.075;

      // 1. Анимированный градиентный фон
      const grad = ctx.createLinearGradient(
        0, 0,
        W * (0.6 + 0.4 * Math.sin(t * 0.5)),
        H
      );
      grad.addColorStop(0, META.bg1);
      grad.addColorStop(1, META.bg2);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);

      // 2. Сетка и геометрические орбиты в стиле Manim / Claude / Cyber
      ctx.save();
      ctx.strokeStyle = META.accent2;
      ctx.globalAlpha = META.styleKey === 'apple_light' ? 0.08 : 0.12;
      ctx.lineWidth = 1;
      const step = Math.round(minDim / 11);
      const offset = (t * 22) % step;
      for (let gx = -step + offset; gx < W + step; gx += step) {{
        ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke();
      }}
      for (let gy = -step + offset; gy < H + step; gy += step) {{
        ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke();
      }}

      // Мягкие светящиеся сферы
      for (let i = 0; i < 3; i++) {{
        const ox = W * (0.25 + 0.5 * ((i * 0.37 + Math.sin(t * 0.4 + i * 2) * 0.25 + 1) % 1));
        const oy = H * (0.2 + 0.6 * ((i * 0.29 + Math.cos(t * 0.35 + i) * 0.22 + 1) % 1));
        const rad = minDim * (0.24 + 0.04 * Math.sin(t + i));
        const rg = ctx.createRadialGradient(ox, oy, 2, ox, oy, rad);
        rg.addColorStop(0, i % 2 === 0 ? META.accent : META.accent2);
        rg.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.globalAlpha = META.styleKey === 'apple_light' ? 0.14 : 0.22;
        ctx.fillStyle = rg;
        ctx.beginPath();
        ctx.arc(ox, oy, rad, 0, Math.PI * 2);
        ctx.fill();
      }}
      ctx.restore();

      // 3. Тайминг сцен: Интро (первые 18% времени) + Слайды
      const introDur = Math.min(2.6, dur * 0.18);
      if (t < introDur) {{
        const p = easeOutCubic(t / Math.min(1.0, introDur * 0.7));
        ctx.save();
        ctx.translate(W / 2, H * 0.44);
        ctx.scale(0.88 + 0.12 * p, 0.88 + 0.12 * p);
        ctx.globalAlpha = p;

        // Плашка сверху
        ctx.font = `700 ${{Math.round(minDim * 0.028)}}px sans-serif`;
        const tagW = ctx.measureText(META.subtitle).width + minDim * 0.08;
        const tagH = minDim * 0.062;
        ctx.fillStyle = META.accent;
        roundRect(ctx, -tagW / 2, -minDim * 0.18, tagW, tagH, tagH / 2);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(META.subtitle, 0, -minDim * 0.18 + tagH / 2);

        // Главный заголовок
        ctx.fillStyle = META.text;
        ctx.font = `800 ${{Math.round(minDim * 0.072)}}px sans-serif`;
        wrapText(ctx, META.title, 0, -minDim * 0.04, W - pad * 2, minDim * 0.09);

        // Кольцевой анимированный индикатор запуска
        const ringR = minDim * 0.075;
        ctx.lineWidth = Math.max(4, minDim * 0.01);
        ctx.strokeStyle = META.accent2;
        ctx.beginPath();
        ctx.arc(0, minDim * 0.25, ringR, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * (t / introDur));
        ctx.stroke();
        ctx.restore();
      }} else {{
        const bodyDur = Math.max(0.5, dur - introDur);
        const count = Math.max(1, SLIDES.length);
        const segDur = bodyDur / count;
        const idx = Math.min(count - 1, Math.floor((t - introDur) / segDur));
        const localT = (t - introDur) - idx * segDur;
        const enterP = easeOutCubic(localT / Math.min(0.65, segDur * 0.35));
        const slide = SLIDES[idx];

        // Верхний компактный хедер
        ctx.save();
        ctx.fillStyle = META.muted;
        ctx.font = `600 ${{Math.round(minDim * 0.028)}}px sans-serif`;
        ctx.textAlign = 'left';
        ctx.fillText(META.title.toUpperCase(), pad, H * 0.085);
        ctx.textAlign = 'right';
        ctx.fillStyle = META.accent;
        ctx.fillText(`${{idx + 1}} / ${{count}}`, W - pad, H * 0.085);
        ctx.restore();

        // Основная карточка контента
        const cardW = W - pad * 2;
        const cardH = H * 0.50;
        const cardX = pad;
        const cardY = H * 0.14 + (1 - enterP) * (H * 0.06);

        ctx.save();
        ctx.globalAlpha = enterP;
        ctx.fillStyle = META.card;
        roundRect(ctx, cardX, cardY, cardW, cardH, minDim * 0.04);
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = META.accent;
        ctx.stroke();

        // Бейдж этапа
        const innerX = cardX + minDim * 0.055;
        let curY = cardY + minDim * 0.075;
        ctx.font = `700 ${{Math.round(minDim * 0.027)}}px sans-serif`;
        const bw = ctx.measureText(slide.badge).width + minDim * 0.055;
        const bh = minDim * 0.052;
        ctx.fillStyle = META.accent;
        roundRect(ctx, innerX, curY - bh * 0.72, bw, bh, bh / 2);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.fillText(slide.badge, innerX + minDim * 0.027, curY - bh * 0.2);

        // Заголовок слайда
        curY += minDim * 0.085;
        ctx.fillStyle = META.text;
        ctx.font = `800 ${{Math.round(minDim * 0.055)}}px sans-serif`;
        curY = wrapText(ctx, slide.heading, innerX, curY, cardW - minDim * 0.11, minDim * 0.068);

        // Текст объяснения
        curY += minDim * 0.025;
        ctx.fillStyle = META.muted;
        ctx.font = `500 ${{Math.round(minDim * 0.038)}}px sans-serif`;
        curY = wrapText(ctx, slide.body, innerX, curY, cardW - minDim * 0.11, minDim * 0.052);

        // Анимированная шкала / визуализация внутри карточки
        if (slide.metricValue > 0) {{
          const barY = cardY + cardH - minDim * 0.105;
          const barW = cardW - minDim * 0.11;
          const barH = minDim * 0.024;
          const animVal = Math.round(slide.metricValue * easeInOutQuad(localT / Math.min(1.1, segDur * 0.65)));

          ctx.fillStyle = META.text;
          ctx.font = `600 ${{Math.round(minDim * 0.028)}}px sans-serif`;
          ctx.fillText(`${{slide.metricLabel || 'Показатель'}}: ${{animVal}}%`, innerX, barY - minDim * 0.018);

          ctx.fillStyle = 'rgba(148, 163, 184, 0.22)';
          roundRect(ctx, innerX, barY, barW, barH, barH / 2);
          ctx.fill();

          const fillW = Math.max(barH, barW * (animVal / 100));
          const bgBar = ctx.createLinearGradient(innerX, barY, innerX + barW, barY);
          bgBar.addColorStop(0, META.accent);
          bgBar.addColorStop(1, META.accent2);
          ctx.fillStyle = bgBar;
          roundRect(ctx, innerX, barY, fillW, barH, barH / 2);
          ctx.fill();
        }}
        ctx.restore();

        // Декоративная живая волна / эквалайзер под карточкой
        const waveY = H * 0.72;
        const bars = 24;
        const gap = (W - pad * 2) / bars;
        ctx.save();
        for (let b = 0; b < bars; b++) {{
          const amp = (0.25 + 0.75 * Math.abs(Math.sin(t * 3.8 + b * 0.45))) * minDim * 0.065;
          ctx.fillStyle = b % 2 === 0 ? META.accent : META.accent2;
          ctx.globalAlpha = 0.65;
          roundRect(ctx, pad + b * gap + gap * 0.2, waveY - amp / 2, gap * 0.6, amp, 4);
          ctx.fill();
        }}
        ctx.restore();
      }}

      // 4. Нижняя полоса общего прогресса видео
      const progH = Math.max(6, H * 0.006);
      ctx.fillStyle = 'rgba(255,255,255,0.16)';
      ctx.fillRect(0, H - progH, W, progH);
      ctx.fillStyle = META.accent;
      ctx.fillRect(0, H - progH, W * Math.min(1, t / dur), progH);
    }};

    // При открытии HTML напрямую в браузере запускаем живое воспроизведение!
    if (!window.__HEADLESS_CAPTURE__) {{
      const startMs = performance.now();
      function tick(nowMs) {{
        const elapsed = ((nowMs - startMs) / 1000) % META.defaultDuration;
        window.renderFrame(elapsed, META.defaultDuration);
        requestAnimationFrame(tick);
      }}
      requestAnimationFrame(tick);
    }}
  </script>
</body>
</html>
"""
