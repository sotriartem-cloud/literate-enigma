from __future__ import annotations

import json
import os
import re
from typing import Any

import aiohttp

from video_bot.config import STYLE_PRESETS
from video_bot.templates import (
    GeneratedVideoSpec,
    SlideItem,
    build_offline_video_spec,
)


def resolve_provider(api_key: str, custom_model: str = "") -> tuple[str, str, str]:
    """Определяет (provider_type, endpoint_url, model) автоматически по префиксу ключа."""
    key = api_key.strip()
    custom_base = os.getenv("AI_BASE_URL", "").strip()
    if custom_base:
        url = custom_base.rstrip("/")
        if not url.endswith("/chat/completions"):
            url += "/chat/completions"
        return ("openai", url, custom_model or "gpt-4o-mini")

    if key.startswith("sk-ant-"):
        return (
            "anthropic",
            "https://api.anthropic.com/v1/messages",
            custom_model or "claude-3-7-sonnet-latest",
        )
    if key.startswith("sk-or-"):
        return (
            "openrouter",
            "https://openrouter.ai/api/v1/chat/completions",
            custom_model or "google/gemini-2.5-flash",
        )
    if key.startswith("AIza"):
        return (
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            custom_model or "gemini-2.5-flash",
        )
    if key.startswith("gsk_"):
        return (
            "groq",
            "https://api.groq.com/openai/v1/chat/completions",
            custom_model or "llama-3.3-70b-versatile",
        )
    if custom_model.startswith("deepseek"):
        return (
            "deepseek",
            "https://api.deepseek.com/chat/completions",
            custom_model,
        )
    return (
        "openai",
        "https://api.openai.com/v1/chat/completions",
        custom_model or "gpt-4o-mini",
    )


async def call_llm(
    system_prompt: str,
    user_prompt: str,
    *,
    api_key: str,
    model_override: str = "",
    max_tokens: int = 4000,
) -> str:
    provider, url, model = resolve_provider(api_key, model_override)
    timeout = aiohttp.ClientTimeout(total=75)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        if provider == "anthropic":
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            payload: dict[str, Any] = {
                "model": model,
                "max_tokens": max_tokens,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            async with session.post(url, headers=headers, json=payload) as resp:
                data = await resp.json()
                if resp.status >= 400:
                    raise RuntimeError(f"Anthropic API error {resp.status}: {data}")
                blocks = data.get("content", [])
                return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if provider == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/sotriartem-cloud/literate-enigma"
            headers["X-Title"] = "AI Video Studio Bot"

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.55,
            "max_tokens": max_tokens,
        }
        async with session.post(url, headers=headers, json=payload) as resp:
            data = await resp.json()
            if resp.status >= 400 and provider == "openrouter" and not model_override:
                # Автоматический откат на бесплатную модель OpenRouter, если нет баланса
                payload["model"] = "deepseek/deepseek-chat-v3-0324:free"
                async with session.post(url, headers=headers, json=payload) as resp2:
                    data = await resp2.json()
                    if resp2.status >= 400:
                        raise RuntimeError(f"OpenRouter error {resp2.status}: {data}")
            elif resp.status >= 400:
                raise RuntimeError(f"LLM API error {resp.status}: {data}")

            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("Empty choices from LLM")
            return str(choices[0].get("message", {}).get("content", ""))


def _extract_json_object(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


async def generate_code_video_spec(
    prompt: str,
    *,
    style_key: str,
    width: int,
    height: int,
    duration_sec: int,
    api_key: str = "",
    model_override: str = "",
) -> GeneratedVideoSpec:
    """Генерирует уникальный код HTML5-анимации и дикторский текст через ИИ (с безотказным резервом)."""
    if not api_key.strip():
        spec = build_offline_video_spec(prompt, style_key=style_key, target_duration=duration_sec)
        return spec

    st = STYLE_PRESETS.get(style_key, STYLE_PRESETS["claude_dark"])
    system_prompt = (
        "Ты — ведущий креативный кодер моушн-дизайна (уровня Claude Artifacts и 3Blue1Brown). "
        "Твоя задача — по промпту пользователя написать самодостаточный HTML5 Canvas + JS код видео-анимации "
        "и живой дикторский текст озвучки.\n"
        "Верни СТРОГО валидный JSON без пояснений со следующими полями:\n"
        "{\n"
        '  "title": "Короткий цепляющий заголовок",\n'
        '  "subtitle": "Подзаголовок / рубрика",\n'
        '  "narration": "Естественный текст для озвучки диктором на русском языке (без эмодзи и спецсимволов, ровно под хронометраж)",\n'
        '  "slides": [{"badge": "ШАГ 1", "heading": "...", "body": "...", "metric_label": "...", "metric_value": 85}],\n'
        '  "html_code": "<!DOCTYPE html><html>...полный HTML5 код..."\n'
        "}\n\n"
        "ТРЕБОВАНИЯ К html_code:\n"
        f"1. Разрешение холста: {width}x{height} px. Палитра стиля '{st['label']}': фон {st['bg1']} -> {st['bg2']}, "
        f"акцент1 {st['accent']}, акцент2 {st['accent2']}, текст {st['text']}.\n"
        "2. ОБЯЗАТЕЛЬНО объяви глобальную функцию `window.renderFrame = function(t, totalDuration) { ... }`, "
        "которая полностью и детерминированно рисует кадр для момента времени `t` (в секундах от 0 до `totalDuration`).\n"
        "3. Не используй внешние картинки и внешние CDN-скрипты (всё рисуй через Canvas 2D / SVG / CSS, чтобы код работал 100% автономно без задержек загрузки).\n"
        "4. Рисуй наглядную визуализацию именно под тему запроса (графики, геометрию, формулы, схемы, векторы, частицы, плавные easeOut-переходы карточек). "
        "Оставляй нижние 16% экрана свободными от мелкого текста под субтитры.\n"
        "5. В конце скрипта добавь автозапуск через `if (!window.__HEADLESS_CAPTURE__) requestAnimationFrame(...)`, чтобы HTML красиво играл и в обычном браузере."
    )
    user_msg = (
        f"Запрос пользователя: {prompt}\n"
        f"Целевая длительность ролика: около {duration_sec} секунд (~{max(20, duration_sec * 2)} слов дикторского текста)."
    )

    try:
        raw = await call_llm(
            system_prompt,
            user_msg,
            api_key=api_key,
            model_override=model_override,
            max_tokens=4500,
        )
        data = _extract_json_object(raw)
        html_code = str(data.get("html_code", "")).strip()
        if "renderFrame" not in html_code or "<html" not in html_code.lower():
            raise ValueError("LLM HTML missing renderFrame")

        slides_raw = data.get("slides") or []
        slides = [
            SlideItem(
                badge=str(s.get("badge", f"0{idx}")),
                heading=str(s.get("heading", "")),
                body=str(s.get("body", "")),
                metric_label=str(s.get("metric_label", "")),
                metric_value=int(s.get("metric_value", 0) or 0),
            )
            for idx, s in enumerate(slides_raw[:5], start=1)
            if isinstance(s, dict)
        ]
        if not slides:
            fallback = build_offline_video_spec(prompt, style_key, duration_sec)
            slides = fallback.slides

        return GeneratedVideoSpec(
            title=str(data.get("title") or "AI Визуализация"),
            subtitle=str(data.get("subtitle") or st["label"]),
            narration=str(data.get("narration") or prompt),
            slides=slides,
            html_code=html_code,
            used_ai=True,
        )
    except Exception:
        return build_offline_video_spec(prompt, style_key=style_key, target_duration=duration_sec)


async def repair_html_code(
    broken_html: str,
    js_error: str,
    *,
    api_key: str,
    model_override: str = "",
) -> str | None:
    """Self-healing: если в сгенерированном JS возникла ошибка при рендере, просит ИИ починить код."""
    if not api_key.strip():
        return None
    sys_msg = (
        "Исправь ошибку JavaScript в HTML5 Canvas анимации. "
        "Сохрани глобальную функцию `window.renderFrame = function(t, totalDuration)`. "
        "Верни ТОЛЬКО полный исправленный HTML-документ начиная с <!DOCTYPE html> без пояснений."
    )
    usr_msg = f"Ошибка при вызове renderFrame:\n{js_error}\n\nИсходный HTML:\n{broken_html}"
    try:
        fixed = await call_llm(
            sys_msg,
            usr_msg,
            api_key=api_key,
            model_override=model_override,
            max_tokens=4500,
        )
        m = re.search(r"(<!DOCTYPE html>.*</html>)", fixed, re.DOTALL | re.IGNORECASE)
        return m.group(1) if m else (fixed if "<html" in fixed.lower() else None)
    except Exception:
        return None
