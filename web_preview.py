from __future__ import annotations

import asyncio
import os
import urllib.parse
import uuid
from collections import OrderedDict
from dataclasses import asdict

from aiohttp import web

from konspekt_bot.config import FormatSettings
from konspekt_bot.docx_builder import build_konspekt_docx, suggest_filename

MAX_CACHED_DOCS = 40
_DOC_CACHE: OrderedDict[str, tuple[str, bytes]] = OrderedDict()

SAMPLE_KONSPEKT = """# Законы термодинамики и тепловые процессы

Термодинамика — раздел физики, изучающий наиболее общие свойства макроскопических систем и способы передачи и превращения энергии в таких системах.

## 1. Основные понятия

**Термодинамическая система** — совокупность макроскопических тел, которые могут взаимодействовать между собой и обмениваться энергией с окружающей средой.
**Внутренняя энергия (U)** — сумма кинетической энергии теплового движения всех частиц системы и потенциальной энергии их взаимодействия.

Виды термодинамических систем:
- Открытая система — обменивается с внешней средой веществом и энергией.
- Закрытая система — обменивается только энергией, масса остаётся постоянной.
- Изолированная система — не обменивается ни веществом, ни энергией.

## 2. Начала термодинамики

1. **Нулевое начало:** если две системы находятся в тепловом равновесии с третьей, то они находятся в тепловом равновесии и друг с другом.
2. **Первое начало:** количество теплоты *Q*, переданное системе, расходуется на изменение её внутренней энергии *ΔU* и совершение системой работы *A*: `Q = ΔU + A`.
3. **Второе начало:** невозможен круговой процесс, единственным результатом которого является передача теплоты от менее нагретого тела к более нагретому.

| Изопроцесс | Постоянный параметр | Уравнение |
| --- | --- | --- |
| Изотермический | Температура (T = const) | pV = const |
| Изобарный | Давление (p = const) | V / T = const |
| Изохорный | Объём (V = const) | p / T = const |
"""


def _store_doc(filename: str, payload: bytes) -> str:
    doc_id = uuid.uuid4().hex[:12]
    _DOC_CACHE[doc_id] = (filename, payload)
    while len(_DOC_CACHE) > MAX_CACHED_DOCS:
        _DOC_CACHE.popitem(last=False)
    return doc_id


async def handle_index(_request: web.Request) -> web.Response:
    return web.Response(text=INDEX_HTML, content_type="text/html", charset="utf-8")


async def handle_health(_request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def handle_convert(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Некорректный JSON"}, status=400)

    text = str(data.get("text", "")).strip()
    if not text:
        return web.json_response({"error": "Введите текст конспекта"}, status=400)

    cfg = FormatSettings(
        font_name="Times New Roman",
        font_size_pt=int(data.get("font_size_pt", 14)),
        line_spacing=float(data.get("line_spacing", 1.5)),
        first_line_indent_cm=float(data.get("first_line_indent_cm", 1.25)),
        justify=bool(data.get("justify", True)),
        page_numbers=bool(data.get("page_numbers", False)),
        auto_title=bool(data.get("auto_title", True)),
    )

    docx_bytes = await asyncio.to_thread(build_konspekt_docx, text, cfg)
    filename = suggest_filename(text)
    doc_id = _store_doc(filename, docx_bytes)

    return web.json_response(
        {
            "doc_id": doc_id,
            "filename": filename,
            "size_kb": round(len(docx_bytes) / 1024, 1),
            "download_url": f"api/download/{doc_id}",
            "settings": asdict(cfg),
        }
    )


async def handle_download(request: web.Request) -> web.Response:
    doc_id = request.match_info.get("doc_id", "")
    entry = _DOC_CACHE.get(doc_id)
    if not entry:
        return web.Response(text="Файл не найден или устарел, создайте его заново.", status=404)

    filename, payload = entry
    encoded = urllib.parse.quote(filename)
    headers = {
        "Content-Disposition": f"attachment; filename=\"konspekt.docx\"; filename*=UTF-8''{encoded}",
        "Cache-Control": "no-store",
    }
    return web.Response(
        body=payload,
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=headers,
    )


async def handle_sample(_request: web.Request) -> web.Response:
    return web.json_response({"sample": SAMPLE_KONSPEKT})


INDEX_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Конспект-бот — Текст в Word (.docx) по стандарту</title>
  <style>
    :root {
      --bg: #0f172a;
      --panel: #1e293b;
      --panel-soft: #263349;
      --border: rgba(148, 163, 184, 0.18);
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-strong: #0284c7;
      --user-msg: #0369a1;
      --bot-msg: #1e293b;
      --success: #22c55e;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: radial-gradient(circle at top, #172554 0%, #0f172a 55%);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }
    header {
      padding: 16px 24px;
      border-bottom: 1px solid var(--border);
      background: rgba(15, 23, 42, 0.82);
      backdrop-filter: blur(10px);
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 12px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .avatar {
      width: 42px;
      height: 42px;
      border-radius: 12px;
      background: linear-gradient(135deg, #38bdf8, #2563eb);
      display: grid;
      place-items: center;
      font-weight: 700;
      font-size: 18px;
      color: #fff;
      box-shadow: 0 6px 18px rgba(37, 99, 235, 0.35);
    }
    .brand h1 {
      margin: 0;
      font-size: 17px;
      font-weight: 650;
    }
    .brand p {
      margin: 2px 0 0;
      font-size: 13px;
      color: var(--muted);
    }
    .badges {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }
    .badge {
      font-size: 12px;
      padding: 5px 10px;
      border-radius: 999px;
      background: rgba(56, 189, 248, 0.12);
      border: 1px solid rgba(56, 189, 248, 0.28);
      color: #bae6fd;
    }
    main {
      max-width: 1120px;
      width: 100%;
      margin: 0 auto;
      padding: 20px;
      display: grid;
      grid-template-columns: 1.45fr 1fr;
      gap: 20px;
      flex: 1;
    }
    @media (max-width: 880px) {
      main { grid-template-columns: 1fr; }
    }
    .chat-card, .side-card {
      background: rgba(30, 41, 59, 0.72);
      border: 1px solid var(--border);
      border-radius: 18px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      box-shadow: 0 16px 40px rgba(2, 6, 23, 0.45);
    }
    .chat-feed {
      flex: 1;
      min-height: 360px;
      max-height: 520px;
      overflow-y: auto;
      padding: 18px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      background: linear-gradient(180deg, rgba(15, 23, 42, 0.55), rgba(15, 23, 42, 0.78));
    }
    .bubble {
      max-width: 86%;
      padding: 12px 15px;
      border-radius: 15px;
      font-size: 14px;
      line-height: 1.5;
      word-break: break-word;
    }
    .bubble.bot {
      align-self: flex-start;
      background: var(--panel);
      border: 1px solid var(--border);
      border-bottom-left-radius: 4px;
    }
    .bubble.user {
      align-self: flex-end;
      background: var(--user-msg);
      color: #fff;
      border-bottom-right-radius: 4px;
      white-space: pre-wrap;
    }
    .doc-attachment {
      display: flex;
      align-items: center;
      gap: 12px;
      margin-top: 8px;
      padding: 11px 13px;
      border-radius: 12px;
      background: rgba(56, 189, 248, 0.11);
      border: 1px solid rgba(56, 189, 248, 0.32);
      text-decoration: none;
      color: var(--text);
      transition: background 0.15s ease, transform 0.1s ease;
    }
    .doc-attachment:hover {
      background: rgba(56, 189, 248, 0.2);
      transform: translateY(-1px);
    }
    .doc-icon {
      width: 40px;
      height: 40px;
      border-radius: 10px;
      background: #2563eb;
      color: #fff;
      font-weight: 700;
      font-size: 12px;
      display: grid;
      place-items: center;
      flex-shrink: 0;
    }
    .doc-meta {
      flex: 1;
      min-width: 0;
    }
    .doc-name {
      font-weight: 600;
      font-size: 14px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .doc-sub {
      font-size: 12px;
      color: #7dd3fc;
      margin-top: 2px;
    }
    .composer {
      padding: 14px;
      border-top: 1px solid var(--border);
      background: rgba(15, 23, 42, 0.75);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    textarea {
      width: 100%;
      min-height: 115px;
      resize: vertical;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: #0f172a;
      color: var(--text);
      padding: 12px 14px;
      font-family: inherit;
      font-size: 14px;
      line-height: 1.45;
      outline: none;
    }
    textarea:focus {
      border-color: var(--accent);
    }
    .composer-actions {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }
    .btn {
      border: none;
      border-radius: 10px;
      padding: 10px 16px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      transition: opacity 0.15s ease, transform 0.1s ease;
    }
    .btn:active { transform: scale(0.98); }
    .btn-primary {
      background: linear-gradient(135deg, #0ea5e9, #2563eb);
      color: #fff;
    }
    .btn-ghost {
      background: var(--panel-soft);
      color: var(--text);
      border: 1px solid var(--border);
      font-weight: 500;
      font-size: 13px;
      padding: 8px 13px;
    }
    .btn:disabled {
      opacity: 0.55;
      cursor: wait;
    }
    .side-body {
      padding: 18px;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }
    .side-title {
      margin: 0;
      font-size: 15px;
      font-weight: 650;
    }
    .field-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .field {
      display: flex;
      flex-direction: column;
      gap: 5px;
      font-size: 12.5px;
      color: var(--muted);
    }
    select {
      background: #0f172a;
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 8px 10px;
      font-size: 13.5px;
    }
    .check-row {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 13.5px;
      color: var(--text);
      cursor: pointer;
    }
    .code-box {
      background: #0b1120;
      border: 1px solid var(--border);
      border-radius: 11px;
      padding: 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12.5px;
      color: #cbd5e1;
      line-height: 1.55;
      overflow-x: auto;
    }
    .hint {
      font-size: 12.5px;
      color: var(--muted);
      line-height: 1.5;
      margin: 0;
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <div class="avatar">W</div>
      <div>
        <h1>Telegram-бот «Текст → Конспект Word»</h1>
        <p>Интерактивный тест генератора .docx (тот же движок, что и в Telegram-боте)</p>
      </div>
    </div>
    <div class="badges">
      <span class="badge">Times New Roman · 14 пт</span>
      <span class="badge">Интервал 1,5 · Отступ 1,25 см</span>
      <span class="badge">Поля ГОСТ 30/15/20/20 мм</span>
    </div>
  </header>

  <main>
    <section class="chat-card">
      <div class="chat-feed" id="chatFeed">
        <div class="bubble bot">
          Привет! Я бот для оформления конспектов в <b>Word (.docx)</b>.<br><br>
          Схема простая: отправьте сюда любой текст — и сразу получите готовый файл
          <b>Times New Roman, 14 пт</b> по стандарту конспекта / ГОСТ. Можете прямо сейчас проверить,
          как выглядит итоговый документ!
        </div>
      </div>

      <div class="composer">
        <textarea id="inputText" placeholder="Вставьте сюда текст конспекта, лекции или ответ из ChatGPT..."></textarea>
        <div class="composer-actions">
          <button type="button" class="btn btn-ghost" id="sampleBtn">Подставить пример конспекта</button>
          <button type="button" class="btn btn-primary" id="sendBtn">Сделать Word (.docx)</button>
        </div>
      </div>
    </section>

    <aside class="side-card">
      <div class="side-body">
        <h2 class="side-title">Параметры оформления (/settings в боте)</h2>
        <div class="field-grid">
          <label class="field">
            Размер шрифта
            <select id="fontSize">
              <option value="14" selected>14 пт (стандарт)</option>
              <option value="12">12 пт</option>
            </select>
          </label>
          <label class="field">
            Межстрочный интервал
            <select id="lineSpacing">
              <option value="1.5" selected>1,5 (ГОСТ)</option>
              <option value="1.15">1,15</option>
              <option value="1.0">1,0 (одинарный)</option>
            </select>
          </label>
          <label class="field">
            Красная строка
            <select id="firstIndent">
              <option value="1.25" selected>1,25 см (ГОСТ)</option>
              <option value="0">Без отступа</option>
            </select>
          </label>
          <label class="field">
            Выравнивание
            <select id="justifyAlign">
              <option value="true" selected>По ширине</option>
              <option value="false">По левому краю</option>
            </select>
          </label>
        </div>

        <label class="check-row">
          <input type="checkbox" id="autoTitle" checked />
          Автозаголовок по первой короткой строке
        </label>
        <label class="check-row">
          <input type="checkbox" id="pageNumbers" />
          Нумерация страниц внизу по центру
        </label>

        <hr style="border: none; border-top: 1px solid var(--border); width: 100%; margin: 2px 0;" />

        <h2 class="side-title">Запуск вашего Telegram-бота</h2>
        <p class="hint">
          1. Получите токен у <b>@BotFather</b> в Telegram.<br>
          2. Создайте файл <code>.env</code> с вашим токеном и запустите бота:
        </p>
        <div class="code-box">cp .env.example .env<br># впишите BOT_TOKEN=... в .env<br>pip install -r requirements.txt<br>python bot.py</div>
        <p class="hint">
          Либо одной командой через Docker: <code>docker compose up -d --build</code>
        </p>
      </div>
    </aside>
  </main>

  <script>
    const chatFeed = document.getElementById('chatFeed');
    const inputText = document.getElementById('inputText');
    const sendBtn = document.getElementById('sendBtn');
    const sampleBtn = document.getElementById('sampleBtn');

    function appendUserBubble(text) {
      const div = document.createElement('div');
      div.className = 'bubble user';
      const preview = text.length > 360 ? text.slice(0, 360) + '…' : text;
      div.textContent = preview;
      chatFeed.appendChild(div);
      chatFeed.scrollTop = chatFeed.scrollHeight;
    }

    function appendBotDocBubble(data) {
      const div = document.createElement('div');
      div.className = 'bubble bot';

      const title = document.createElement('div');
      title.textContent = 'Готово! Ваш конспект оформлен в Word:';
      div.appendChild(title);

      const link = document.createElement('a');
      link.className = 'doc-attachment';
      link.href = data.download_url;
      link.setAttribute('download', data.filename);

      const icon = document.createElement('div');
      icon.className = 'doc-icon';
      icon.textContent = 'DOCX';

      const meta = document.createElement('div');
      meta.className = 'doc-meta';

      const nameEl = document.createElement('div');
      nameEl.className = 'doc-name';
      nameEl.textContent = data.filename;

      const subEl = document.createElement('div');
      subEl.className = 'doc-sub';
      subEl.textContent = `${data.size_kb} КБ · Нажмите, чтобы скачать файл Word`;

      meta.appendChild(nameEl);
      meta.appendChild(subEl);
      link.appendChild(icon);
      link.appendChild(meta);
      div.appendChild(link);

      chatFeed.appendChild(div);
      chatFeed.scrollTop = chatFeed.scrollHeight;
    }

    function appendBotError(msg) {
      const div = document.createElement('div');
      div.className = 'bubble bot';
      div.textContent = 'Ошибка: ' + msg;
      chatFeed.appendChild(div);
      chatFeed.scrollTop = chatFeed.scrollHeight;
    }

    sampleBtn.addEventListener('click', async () => {
      try {
        const res = await fetch('api/sample');
        const data = await res.json();
        inputText.value = data.sample || '';
        inputText.focus();
      } catch (e) {
        console.error(e);
      }
    });

    sendBtn.addEventListener('click', async () => {
      const text = inputText.value.trim();
      if (!text) {
        inputText.focus();
        return;
      }

      sendBtn.disabled = true;
      appendUserBubble(text);

      try {
        const payload = {
          text,
          font_size_pt: Number(document.getElementById('fontSize').value),
          line_spacing: Number(document.getElementById('lineSpacing').value),
          first_line_indent_cm: Number(document.getElementById('firstIndent').value),
          justify: document.getElementById('justifyAlign').value === 'true',
          auto_title: document.getElementById('autoTitle').checked,
          page_numbers: document.getElementById('pageNumbers').checked,
        };

        const res = await fetch('api/convert', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          appendBotError(data.error || 'Не удалось создать документ');
        } else {
          appendBotDocBubble(data);
          inputText.value = '';
        }
      } catch (err) {
        appendBotError('Сбой соединения с сервером');
      } finally {
        sendBtn.disabled = false;
      }
    });

    inputText.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        sendBtn.click();
      }
    });
  </script>
</body>
</html>
"""


def create_web_app() -> web.Application:
    app = web.Application(client_max_size=10 * 1024 * 1024)
    app.router.add_get("/", handle_index)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/api/sample", handle_sample)
    app.router.add_post("/api/convert", handle_convert)
    app.router.add_get("/api/download/{doc_id}", handle_download)
    return app


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    web.run_app(create_web_app(), host="0.0.0.0", port=port)
