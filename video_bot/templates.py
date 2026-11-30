from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from video_bot.claude_kit import CLAUDE_KIT_JS
from video_bot.config import STYLE_PRESETS


@dataclass
class SlideItem:
    badge: str
    heading: str
    body: str
    metric_label: str = ""
    metric_value: int = 0


@dataclass
class GeneratedVideoSpec:
    title: str
    subtitle: str
    narration: str
    visual_mode: str = "steps"  # "ai_net" | "code" | "math" | "chart" | "orbit" | "steps"
    slides: list[SlideItem] = field(default_factory=list)
    html_code: str = ""
    used_ai: bool = False


def detect_visual_archetype(prompt: str) -> str:
    p = prompt.lower()
    if any(w in p for w in ("пифагор", "геометр", "треугольн", "математ", "формул", "уравнен", "теорем", "интеграл", "функци")):
        return "math"
    if any(w in p for w in ("нейросет", "ии", "искусственн", "claude", "клод", "gpt", "llm", "трансформер", "мозг")):
        return "ai_net"
    if any(w in p for w in ("код", "python", "питон", "программир", "алгоритм", "сортировк", "блокчейн", "сервер", "api", "javascript")):
        return "code"
    if any(w in p for w in ("бизнес", "деньг", "крипт", "биткоин", "инвест", "продаж", "маркетинг", "рынок", "экономик", "график", "рост")):
        return "chart"
    if any(w in p for w in ("космос", "планет", "солнечн", "атом", "квантов", "физик", "гравитац", "орбит", "вселенн", "звезд")):
        return "orbit"
    return "steps"


_DOMAIN_KNOWLEDGE: dict[str, tuple[str, list[SlideItem]]] = {
    "math": (
        "Математика и Геометрия",
        [
            SlideItem(
                "ФОРМУЛА",
                "Точное соотношение величин",
                "В прямоугольном треугольнике сумма площадей квадратов на катетах a² + b² строго равна площади квадрата на гипотенузе c².",
                "Геометрическая точность",
                100,
            ),
            SlideItem(
                "ДОКАЗАТЕЛЬСТВО",
                "Наглядная перестановка площадей",
                "Если перестроить четыре равных прямоугольных треугольника внутри большого квадрата, свободная площадь остаётся неизменной.",
                "Наглядность",
                95,
            ),
            SlideItem(
                "ПРИМЕНЕНИЕ",
                "От архитектуры до 3D-графики",
                "Эта формула вычисляет расстояния в навигации, физике векторов, игровых движках и компьютерном зрении.",
                "Охват задач",
                98,
            ),
        ],
    ),
    "ai_net": (
        "Архитектура ИИ · Нейросети",
        [
            SlideItem(
                "ТОКЕНИЗАЦИЯ",
                "Превращение смысла в векторы",
                "Модель разбивает запрос на токены и переводит каждый в многомерный числовой вектор в пространстве смыслов.",
                "Глубина контекста",
                92,
            ),
            SlideItem(
                "ВНИМАНИЕ",
                "Механизм Self-Attention",
                "Слои внимания сопоставляют каждое слово со всеми остальными, мгновенно находя скрытые логические связи.",
                "Связь понятий",
                96,
            ),
            SlideItem(
                "ГЕНЕРАЦИЯ",
                "Синтез знаний и кода",
                "На каждом шаге нейросеть оценивает вероятности идей, проверяет логику и строит осмысленный ответ или рабочий код.",
                "Точность вывода",
                99,
            ),
        ],
    ),
    "code": (
        "Алгоритмы и Инженерия Кода",
        [
            SlideItem(
                "ВХОДНЫЕ ДАННЫЕ",
                "Структурирование задачи",
                "Любой алгоритм начинается с чёткого представления данных в памяти: массивов, хэш-таблиц или графов.",
                "Оптимизация памяти",
                88,
            ),
            SlideItem(
                "ВЫЧИСЛЕНИЕ",
                "Пошаговая логика O(n log n)",
                "Эффективный код разделяет большую задачу на малые подзадачи, сокращая миллионы лишних операций до долей секунды.",
                "Скорость выполнения",
                95,
            ),
            SlideItem(
                "РЕЗУЛЬТАТ",
                "Чистая архитектура",
                "Модульные функции, автотесты и обработка ошибок превращают прототип в надёжную продакшн-систему.",
                "Надёжность",
                100,
            ),
        ],
    ),
    "chart": (
        "Аналитика и Динамика Роста",
        [
            SlideItem(
                "ТРЕНД",
                "Эффект сложного процента",
                "Небольшое регулярное улучшение ключевых метрик даёт экспоненциальный отрыв на дистанции нескольких месяцев.",
                "Динамика тренда",
                78,
            ),
            SlideItem(
                "ФОКУС",
                "Принцип Парето 80 / 20",
                "Двадцать процентов точных системных действий создают восемьдесят процентов итоговой выручки и результата.",
                "Конверсия",
                91,
            ),
            SlideItem(
                "МАСШТАБ",
                "Управляемая система",
                "Опираясь на твёрдые цифры вместо догадок, проект кратно растёт без потери рентабельности.",
                "Рост системы",
                100,
            ),
        ],
    ),
    "orbit": (
        "Фундаментальные Законы Физики",
        [
            SlideItem(
                "БАЛАНС СИЛ",
                "Притяжение и инерция",
                "Орбитальное движение возникает на точном балансе центростремительного притяжения и тангенциальной скорости тела.",
                "Стабильность орбиты",
                94,
            ),
            SlideItem(
                "ЭНЕРГИЯ",
                "Закон сохранения",
                "Энергия замкнутой системы никогда не исчезает бесследно, а лишь переходит из кинетической формы в потенциальную и тепловую.",
                "Точность закона",
                100,
            ),
            SlideItem(
                "МАСШТАБ",
                "От атома до галактик",
                "Единые математические уравнения описывают как движение спутников на орбите, так и эволюцию звёздных систем.",
                "Универсальность",
                98,
            ),
        ],
    ),
}


def build_offline_video_spec(prompt: str, style_key: str, target_duration: int = 16) -> GeneratedVideoSpec:
    """Строит содержательный сценарий и HTML5-код с визуальной симуляцией ClaudeKit."""
    cleaned = re.sub(r"\s+", " ", prompt).strip()
    lines = [ln.strip(" •-*—") for ln in prompt.splitlines() if ln.strip(" •-*—")]

    raw_title = lines[0] if lines else cleaned
    raw_title = re.sub(
        r"^(?:сделай|создай|сгенерируй|нарисуй|покажи|объясни|расскажи)\s+(?:мне\s+)?(?:видео|ролик|анимацию)?\s*(?:про|о|об|на тему|как работает|:)?\s*",
        "",
        raw_title,
        flags=re.IGNORECASE,
    ).strip()
    if not raw_title:
        raw_title = cleaned or "Интерактивный разбор"

    words = raw_title.split()
    title = " ".join(words[:7]) + ("…" if len(words) > 7 else "")
    title = title[:1].upper() + title[1:]

    archetype = detect_visual_archetype(prompt)
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+|\n+", prompt.strip())
        if len(s.strip()) > 12
    ]

    if len(sentences) >= 3:
        subtitle = "Структурный разбор · ClaudeKit"
        slides = [
            SlideItem(
                badge=f"ТЕЗИС 0{idx}",
                heading=(" ".join(sent.split()[:4]).rstrip(".,:;!?")[:1].upper() + " ".join(sent.split()[:4]).rstrip(".,:;!?")[1:]),
                body=sent[:165],
                metric_label=f"Ключевой блок {idx}",
                metric_value=min(100, 30 * idx + 10),
            )
            for idx, sent in enumerate(sentences[:4], start=1)
        ]
    elif archetype in _DOMAIN_KNOWLEDGE:
        subtitle, template_slides = _DOMAIN_KNOWLEDGE[archetype]
        slides = [
            SlideItem(
                badge=s.badge,
                heading=s.heading,
                body=s.body,
                metric_label=s.metric_label,
                metric_value=s.metric_value,
            )
            for s in template_slides
        ]
    else:
        subtitle = "Аналитический разбор · ClaudeKit"
        slides = [
            SlideItem(
                badge="СУТЬ",
                heading=title,
                body=f"Главный принцип темы «{raw_title[:100]}»: сложная система становится понятной, когда мы выделяем её базовый механизм.",
                metric_label="Ясность модели",
                metric_value=90,
            ),
            SlideItem(
                badge="МЕХАНИЗМ",
                heading="Причина и следствие",
                body="Каждый элемент цепочки усиливает следующий этап, превращая разрозненные шаги в предсказуемый процесс.",
                metric_label="Системность",
                metric_value=95,
            ),
            SlideItem(
                badge="ВЫВОД",
                heading="Практическая формула",
                body=f"Понимание ключевой логики «{title}» позволяет принимать точные решения и избегать типичных ошибок.",
                metric_label="Применимость",
                metric_value=100,
            ),
        ]

    narration = " ".join([f"{title}."] + [s.body for s in slides])
    spec = GeneratedVideoSpec(
        title=title,
        subtitle=subtitle,
        narration=narration,
        visual_mode=archetype,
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
    """Генерирует богатый HTML5 Canvas код анимации на базе ClaudeKit."""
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
            "visualMode": spec.visual_mode,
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
      width: 100%; height: 100%; overflow: hidden;
      background: {st["bg1"]};
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    }}
    canvas {{ display: block; width: 100vw; height: 100vh; }}
  </style>
  <script>{CLAUDE_KIT_JS}</script>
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

    window.renderFrame = function(t, totalDuration) {{
      const K = window.ClaudeKit;
      const dur = totalDuration || META.defaultDuration || 16;
      const W = canvas.width;
      const H = canvas.height;
      const minDim = Math.min(W, H);
      const pad = W * 0.075;

      // Градиентный фон
      const grad = ctx.createLinearGradient(0, 0, W * (0.6 + 0.4 * Math.sin(t * 0.45)), H);
      grad.addColorStop(0, META.bg1);
      grad.addColorStop(1, META.bg2);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);

      // Тонкая инженерная сетка
      ctx.save();
      ctx.strokeStyle = META.accent2;
      ctx.globalAlpha = META.styleKey === 'apple_light' ? 0.07 : 0.11;
      const step = Math.round(minDim / 11);
      const shift = (t * 20) % step;
      for (let gx = -step + shift; gx < W + step; gx += step) {{
        ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke();
      }}
      for (let gy = -step + shift; gy < H + step; gy += step) {{
        ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke();
      }}
      ctx.restore();

      const introDur = Math.min(2.5, dur * 0.17);
      if (t < introDur) {{
        const p = K.easeOutCubic(t / Math.min(1.0, introDur * 0.72));
        ctx.save();
        ctx.translate(W / 2, H * 0.42);
        ctx.scale(0.9 + 0.1 * p, 0.9 + 0.1 * p);
        ctx.globalAlpha = p;

        ctx.font = `700 ${{Math.round(minDim * 0.028)}}px sans-serif`;
        const tagW = ctx.measureText(META.subtitle).width + minDim * 0.08;
        const tagH = minDim * 0.06;
        ctx.fillStyle = META.accent;
        K.roundRect(ctx, -tagW / 2, -minDim * 0.18, tagW, tagH, tagH / 2);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(META.subtitle, 0, -minDim * 0.18 + tagH / 2);

        ctx.fillStyle = META.text;
        ctx.font = `800 ${{Math.round(minDim * 0.068)}}px sans-serif`;
        K.wrapText(ctx, META.title, 0, -minDim * 0.03, W - pad * 2, minDim * 0.085, 3);
        ctx.restore();
      }} else {{
        const bodyDur = Math.max(0.5, dur - introDur);
        const count = Math.max(1, SLIDES.length);
        const segDur = bodyDur / count;
        const idx = Math.min(count - 1, Math.floor((t - introDur) / segDur));
        const localT = (t - introDur) - idx * segDur;
        const enterP = K.easeOutCubic(localT / Math.min(0.65, segDur * 0.35));
        const slide = SLIDES[idx];

        // Верхняя строка
        ctx.save();
        ctx.fillStyle = META.muted;
        ctx.font = `600 ${{Math.round(minDim * 0.027)}}px sans-serif`;
        ctx.textAlign = 'left';
        ctx.fillText(META.title.toUpperCase(), pad, H * 0.075);
        ctx.textAlign = 'right';
        ctx.fillStyle = META.accent;
        ctx.fillText(`${{idx + 1}} / ${{count}}`, W - pad, H * 0.075);
        ctx.restore();

        // Карточка тезиса
        const cardW = W - pad * 2;
        const cardH = H * 0.38;
        const cardY = H * 0.11 + (1 - enterP) * (H * 0.04);
        K.drawGlassCard(ctx, pad, cardY, cardW, cardH, minDim * 0.038, META.card, META.accent, enterP);

        ctx.save();
        ctx.globalAlpha = enterP;
        const ix = pad + minDim * 0.05;
        let cy = cardY + minDim * 0.065;
        ctx.font = `700 ${{Math.round(minDim * 0.026)}}px sans-serif`;
        const bw = ctx.measureText(slide.badge).width + minDim * 0.05;
        const bh = minDim * 0.048;
        ctx.fillStyle = META.accent;
        K.roundRect(ctx, ix, cy - bh * 0.72, bw, bh, bh / 2);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.fillText(slide.badge, ix + minDim * 0.025, cy - bh * 0.2);

        cy += minDim * 0.078;
        ctx.fillStyle = META.text;
        ctx.font = `800 ${{Math.round(minDim * 0.050)}}px sans-serif`;
        cy = K.wrapText(ctx, slide.heading, ix, cy, cardW - minDim * 0.1, minDim * 0.062, 2);

        cy += minDim * 0.02;
        ctx.fillStyle = META.muted;
        ctx.font = `500 ${{Math.round(minDim * 0.035)}}px sans-serif`;
        K.wrapText(ctx, slide.body, ix, cy, cardW - minDim * 0.1, minDim * 0.048, 4);
        ctx.restore();

        // Интерактивная тематическая визуализация ClaudeKit в нижней части сцены!
        const vizX = pad;
        const vizY = H * 0.525;
        const vizW = W - pad * 2;
        const vizH = H * 0.255;
        const simProg = K.clamp(localT / Math.max(0.8, segDur * 0.75), 0, 1);

        if (META.visualMode === 'ai_net') {{
          K.drawNeuralNet(ctx, vizX + vizW * 0.06, vizY, vizW * 0.88, vizH, [3, 5, 4, 2], t, META.accent, META.accent2);
        }} else if (META.visualMode === 'code') {{
          K.drawCodeWindow(
            ctx, vizX, vizY, vizW, vizH, 'claude_engine.py',
            ['def analyze_system(data):', '    vectors = embed(data)', '    insight = attention(vectors)', '    return optimize(insight)'],
            simProg, META.accent, META.text
          );
        }} else if (META.visualMode === 'math') {{
          K.drawGeometryProof(ctx, W / 2, vizY + vizH * 0.44, Math.min(vizW, vizH) * 0.78, t, META.accent, META.accent2, META.text);
        }} else if (META.visualMode === 'chart') {{
          K.drawLineChart(ctx, vizX, vizY, vizW, vizH, [14, 22, 31, 49, 68, 95, 134], simProg, META.accent, META.accent2, META.muted);
        }} else if (META.visualMode === 'orbit') {{
          K.drawOrbitSystem(ctx, W / 2, vizY + vizH * 0.5, Math.min(vizW, vizH) * 0.46, 3, t, META.accent, META.accent2);
        }} else {{
          // Анимированный график прогресса + живая волна
          K.drawLineChart(ctx, vizX, vizY, vizW, vizH * 0.85, [20, 38, 52, 74, 96], simProg, META.accent, META.accent2, META.muted);
        }}
      }}

      const progH = Math.max(6, H * 0.006);
      ctx.fillStyle = 'rgba(255,255,255,0.16)';
      ctx.fillRect(0, H - progH, W, progH);
      ctx.fillStyle = META.accent;
      ctx.fillRect(0, H - progH, W * Math.min(1, t / dur), progH);
    }};

    if (!window.__HEADLESS_CAPTURE__) {{
      const startMs = performance.now();
      function tick(nowMs) {{
        window.renderFrame(((nowMs - startMs) / 1000) % META.defaultDuration, META.defaultDuration);
        requestAnimationFrame(tick);
      }}
      requestAnimationFrame(tick);
    }}
  </script>
</body>
</html>
"""
