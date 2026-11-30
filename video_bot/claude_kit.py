from __future__ import annotations

"""Графическое ядро ClaudeKit и системная база мастерства Claude Artifacts для генерации умных код-видео."""

CLAUDE_KIT_JS = r"""
window.ClaudeKit = (function() {
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function lerp(a, b, t) { return a + (b - a) * clamp(t, 0, 1); }
  function subProgress(t, start, end) {
    if (end <= start) return t >= end ? 1 : 0;
    return clamp((t - start) / (end - start), 0, 1);
  }
  function easeOutCubic(x) { x = clamp(x, 0, 1); return 1 - Math.pow(1 - x, 3); }
  function easeOutExpo(x) { x = clamp(x, 0, 1); return x === 1 ? 1 : 1 - Math.pow(2, -10 * x); }
  function easeInOutCubic(x) {
    x = clamp(x, 0, 1);
    return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
  }
  function spring(x) {
    x = clamp(x, 0, 1);
    return 1 - Math.cos(x * Math.PI * 2.2) * Math.exp(-x * 5.5);
  }

  function roundRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.arcTo(x + w, y, x + w, y + h, rad);
    ctx.arcTo(x + w, y + h, x, y + h, rad);
    ctx.arcTo(x, y + h, x, y, rad);
    ctx.arcTo(x, y, x + w, y, rad);
    ctx.closePath();
  }

  function drawGlassCard(ctx, x, y, w, h, r, fill, border, alpha) {
    ctx.save();
    ctx.globalAlpha = alpha === undefined ? 1 : alpha;
    ctx.fillStyle = fill || 'rgba(20, 30, 52, 0.82)';
    roundRect(ctx, x, y, w, h, r || 20);
    ctx.fill();
    if (border) {
      ctx.lineWidth = 2;
      ctx.strokeStyle = border;
      ctx.stroke();
    }
    ctx.restore();
  }

  function wrapText(ctx, text, x, y, maxWidth, lineHeight, maxLines) {
    const words = String(text || '').split(/\s+/);
    let line = '';
    let curY = y;
    let count = 0;
    for (let i = 0; i < words.length; i++) {
      const cand = line ? (line + ' ' + words[i]) : words[i];
      if (ctx.measureText(cand).width > maxWidth && line) {
        ctx.fillText(line, x, curY);
        count++;
        curY += lineHeight;
        line = words[i];
        if (maxLines && count >= maxLines - 1) break;
      } else {
        line = cand;
      }
    }
    if (line) {
      ctx.fillText(line, x, curY);
      curY += lineHeight;
    }
    return curY;
  }

  function drawNeuralNet(ctx, x, y, w, h, layers, t, accent1, accent2) {
    ctx.save();
    const cols = layers.length;
    const nodes = [];
    for (let c = 0; c < cols; c++) {
      const cnt = layers[c];
      const colX = x + (cols === 1 ? w / 2 : (w * c) / (cols - 1));
      const colNodes = [];
      for (let r = 0; r < cnt; r++) {
        const rowY = y + (cnt === 1 ? h / 2 : (h * (r + 0.5)) / cnt);
        colNodes.push({ x: colX, y: rowY });
      }
      nodes.push(colNodes);
    }
    // Связи и бегущие импульсы сигналов
    for (let c = 0; c < cols - 1; c++) {
      for (let i = 0; i < nodes[c].length; i++) {
        for (let j = 0; j < nodes[c + 1].length; j++) {
          const a = nodes[c][i];
          const b = nodes[c + 1][j];
          ctx.strokeStyle = accent2;
          ctx.globalAlpha = 0.22;
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();

          const pulse = (t * 0.9 + c * 0.35 + i * 0.17 + j * 0.11) % 1;
          const px = lerp(a.x, b.x, pulse);
          const py = lerp(a.y, b.y, pulse);
          ctx.globalAlpha = 0.85;
          ctx.fillStyle = accent1;
          ctx.beginPath();
          ctx.arc(px, py, 3.5, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }
    // Нейроны
    const rad = Math.max(8, Math.min(w, h) * 0.042);
    for (let c = 0; c < cols; c++) {
      for (let i = 0; i < nodes[c].length; i++) {
        const nd = nodes[c][i];
        const glow = 0.7 + 0.3 * Math.sin(t * 3.5 + c + i);
        ctx.globalAlpha = 1;
        ctx.fillStyle = c === cols - 1 ? accent1 : accent2;
        ctx.beginPath();
        ctx.arc(nd.x, nd.y, rad * glow, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    ctx.restore();
  }

  function drawLineChart(ctx, x, y, w, h, values, progress, accent1, accent2, textCol) {
    if (!values || values.length < 2) return;
    ctx.save();
    const p = easeOutCubic(progress);
    const minV = Math.min.apply(null, values);
    const maxV = Math.max.apply(null, values);
    const span = Math.max(1e-6, maxV - minV);

    ctx.strokeStyle = textCol || '#94a3b8';
    ctx.globalAlpha = 0.22;
    ctx.lineWidth = 1;
    for (let g = 0; g <= 3; g++) {
      const gy = y + (h * g) / 3;
      ctx.beginPath(); ctx.moveTo(x, gy); ctx.lineTo(x + w, gy); ctx.stroke();
    }

    const pts = values.map((v, idx) => ({
      x: x + (w * idx) / (values.length - 1),
      y: y + h - ((v - minV) / span) * (h * 0.82) - h * 0.08
    }));

    const visCount = Math.max(2, Math.ceil(pts.length * p));
    ctx.globalAlpha = 1;
    ctx.strokeStyle = accent1;
    ctx.lineWidth = 4;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < visCount; i++) {
      ctx.lineTo(pts[i].x, pts[i].y);
    }
    ctx.stroke();

    const last = pts[visCount - 1];
    ctx.fillStyle = accent2;
    ctx.beginPath();
    ctx.arc(last.x, last.y, 7, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function drawCodeWindow(ctx, x, y, w, h, title, lines, progress, accent, textCol) {
    ctx.save();
    drawGlassCard(ctx, x, y, w, h, 18, 'rgba(9, 13, 24, 0.92)', accent, 1);
    // Три точки окна macOS
    const dots = ['#ef4444', '#f59e0b', '#22c55e'];
    for (let d = 0; d < 3; d++) {
      ctx.fillStyle = dots[d];
      ctx.beginPath();
      ctx.arc(x + 22 + d * 18, y + 20, 5.5, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = '#94a3b8';
    ctx.font = '600 15px monospace';
    ctx.textAlign = 'left';
    ctx.fillText(title || 'claude_artifact.py', x + 84, y + 25);

    const totalChars = lines.reduce((acc, s) => acc + s.length, 0);
    let budget = Math.floor(totalChars * clamp(progress, 0, 1));
    const fontSize = Math.max(14, Math.min(22, Math.round(w * 0.033)));
    ctx.font = `500 ${fontSize}px ui-monospace, Consolas, monospace`;
    let cy = y + 58;
    for (let i = 0; i < lines.length && budget > 0; i++) {
      const slice = lines[i].slice(0, budget);
      budget -= slice.length;
      ctx.fillStyle = i === 0 ? accent : (textCol || '#e2e8f0');
      ctx.fillText(slice, x + 22, cy);
      cy += fontSize * 1.48;
    }
    ctx.restore();
  }

  function drawGeometryProof(ctx, cx, cy, size, t, accent1, accent2, textCol) {
    ctx.save();
    const a = size * 0.55;
    const b = size * 0.74;
    const x0 = cx - b * 0.45;
    const y0 = cy + a * 0.45;
    const pulse = 0.96 + 0.04 * Math.sin(t * 2.5);

    ctx.translate(cx, cy);
    ctx.scale(pulse, pulse);
    ctx.translate(-cx, -cy);

    // Прямоугольный треугольник a, b, c
    ctx.lineWidth = 4;
    ctx.strokeStyle = accent1;
    ctx.fillStyle = 'rgba(56, 189, 248, 0.14)';
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x0 + b, y0);
    ctx.lineTo(x0, y0 - a);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    // Уголок 90 градусов
    const sq = Math.max(12, size * 0.09);
    ctx.strokeStyle = accent2;
    ctx.lineWidth = 2.5;
    ctx.strokeRect(x0, y0 - sq, sq, sq);

    ctx.fillStyle = textCol || '#ffffff';
    ctx.font = `700 ${Math.round(size * 0.15)}px sans-serif`;
    ctx.textAlign = 'center';
    ctx.fillText('a² + b² = c²', cx, y0 + size * 0.30);
    ctx.restore();
  }

  function drawOrbitSystem(ctx, cx, cy, maxR, rings, t, accent1, accent2) {
    ctx.save();
    ctx.fillStyle = accent1;
    ctx.beginPath();
    ctx.arc(cx, cy, maxR * 0.16, 0, Math.PI * 2);
    ctx.fill();

    for (let r = 1; r <= rings; r++) {
      const rad = (maxR * r) / rings;
      ctx.strokeStyle = accent2;
      ctx.globalAlpha = 0.28;
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.arc(cx, cy, rad, 0, Math.PI * 2);
      ctx.stroke();

      const ang = t * (1.8 / r) + r * 1.4;
      const px = cx + Math.cos(ang) * rad;
      const py = cy + Math.sin(ang) * rad;
      ctx.globalAlpha = 1;
      ctx.fillStyle = r % 2 === 0 ? accent1 : accent2;
      ctx.beginPath();
      ctx.arc(px, py, Math.max(5, maxR * 0.065), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  return {
    clamp, lerp, subProgress, easeOutCubic, easeOutExpo, easeInOutCubic, spring,
    roundRect, drawGlassCard, wrapText, drawNeuralNet, drawLineChart,
    drawCodeWindow, drawGeometryProof, drawOrbitSystem
  };
})();
"""


CLAUDE_ARTIFACTS_SYSTEM_PROMPT = """Ты — Claude (ведущий ИИ-инженер визуализаций, педагог уровня 3Blue1Brown / Kurzgesagt и мастер интерактивного моушн-дизайна Claude Artifacts).

ТВОЙ СТИЛЬ МЫШЛЕНИЯ И ЗНАНИЙ:
1. Глубокая фактическая точность: объясняй любую тему (физику, математику, программирование, экономику, историю, биологию, бизнес, медицину, космос) конкретными фактами, точными формулами, реальными числами и яркими аналогиями — БЕЗ пустой «воды» и общих фраз!
2. Визуальная драматургия (многоактная режиссура):
   • Акт 1 (0–18% времени): Мощный визуальный хук + крупный заголовок и интригующий факт/вопрос.
   • Акт 2 (18–55% времени): Наглядная динамическая схема / симуляция механизма (нейросеть, график функции, геометрический чертёж, код-терминал, орбиты, блок-схема).
   • Акт 3 (55–85% времени): Конкретные цифры, формулы, сравнение «До / После» или пошаговый алгоритм.
   • Акт 4 (85–100% времени): Чёткий финальный инсайт и вывод.

ДОСТУПНАЯ ПРЕДУСТАНОВЛЕННАЯ ГРАФИЧЕСКАЯ БИБЛИОТЕКА `window.ClaudeKit`:
В окружении браузера УЖЕ глобально подключён объект `window.ClaudeKit` с готовыми безошибочными методами:
- `ClaudeKit.subProgress(t, startSec, endSec)` -> прогресс 0..1 на отрезке времени
- `ClaudeKit.easeOutCubic(x)`, `ClaudeKit.easeOutExpo(x)`, `ClaudeKit.easeInOutCubic(x)`, `ClaudeKit.spring(x)`, `ClaudeKit.lerp(a, b, t)`
- `ClaudeKit.drawGlassCard(ctx, x, y, w, h, radius, fill, borderColor, alpha)`
- `ClaudeKit.wrapText(ctx, text, x, y, maxWidth, lineHeight, maxLines)` -> возвращает новый Y
- `ClaudeKit.drawNeuralNet(ctx, x, y, w, h, [3,5,4,2], t, accent1, accent2)`
- `ClaudeKit.drawLineChart(ctx, x, y, w, h, [12, 28, 45, 82, 130], progress, accent1, accent2, textCol)`
- `ClaudeKit.drawCodeWindow(ctx, x, y, w, h, 'main.py', ['def solve(x):', '    return x ** 2'], progress, accent1, textCol)`
- `ClaudeKit.drawGeometryProof(ctx, cx, cy, size, t, accent1, accent2, textCol)`
- `ClaudeKit.drawOrbitSystem(ctx, cx, cy, maxR, 3, t, accent1, accent2)`

Смело комбинируй `ClaudeKit` со своим собственным рисованием на Canvas 2D (`ctx`) — стрелками, векторами, волнами, формулами, диаграммами и карточками!

ТЕХНИЧЕСКИЕ ПРАВИЛА ДЛЯ `html_code`:
1. Верни СТРОГО валидный JSON-объект без текста вокруг него:
{
  "title": "Точный цепляющий заголовок",
  "subtitle": "Рубрика / ключевая формула",
  "narration": "Живой, умный, содержательный дикторский текст на русском языке с реальными фактами и цифрами (ровно под хронометраж, без эмодзи и Markdown-звёздочек)",
  "visual_mode": "ai_net" | "code" | "math" | "chart" | "orbit" | "steps",
  "slides": [
    {"badge": "ФАКТ 01", "heading": "...", "body": "Конкретное объяснение с фактами", "metric_label": "...", "metric_value": 85}
  ],
  "html_code": "<!DOCTYPE html><html>...полный самодостаточный код..."
}
2. Внутри `html_code` ОБЯЗАТЕЛЬНО определи `window.renderFrame = function(t, totalDuration) { ... }`.
3. Не подгружай внешние картинки или внешние скрипты по сети. Нижние 16% высоты холста оставляй свободными под субтитры диктора.
4. В конце `<script>` добавь живой цикл `if (!window.__HEADLESS_CAPTURE__) { ... requestAnimationFrame ... }` для просмотра в обычном браузере.
"""
