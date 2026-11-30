from __future__ import annotations

import json
import os
import re
from typing import Any

import aiohttp

from video_bot.claude_kit import CLAUDE_ARTIFACTS_SYSTEM_PROMPT, CLAUDE_KIT_JS
from video_bot.config import STYLE_PRESETS
from video_bot.templates import (
    GeneratedVideoSpec,
    SlideItem,
    build_offline_video_spec,
    detect_visual_archetype,
)

FREE_CLOUD_ENDPOINT = "https://text.pollinations.ai/openai"


def resolve_provider(api_key: str, custom_model: str = "") -> tuple[str, str, str]:
    """Определяет (provider_type, endpoint_url, model) по ключу, отдавая приоритет моделям Claude."""
    key = api_key.strip()
    if not key:
        return ("free_cloud", FREE_CLOUD_ENDPOINT, custom_model or "openai")

    custom_base = os.getenv("AI_BASE_URL", "").strip()
    if custom_base:
        url = custom_base.rstrip("/")
        if not url.endswith("/chat/completions"):
            url += "/chat/completions"
        return ("openai", url, custom_model or "claude-sonnet-4-20250514")

    if key.startswith("sk-ant-"):
        return (
            "anthropic",
            "https://api.anthropic.com/v1/messages",
            custom_model or "claude-sonnet-4-20250514",
        )
    if key.startswith("sk-or-"):
        return (
            "openrouter",
            "https://openrouter.ai/api/v1/chat/completions",
            custom_model or "anthropic/claude-sonnet-4",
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
        custom_model or "gpt-4o",
    )


async def call_llm(
    system_prompt: str,
    user_prompt: str,
    *,
    api_key: str = "",
    model_override: str = "",
    max_tokens: int = 4200,
) -> str:
    if not api_key.strip() and os.getenv("DISABLE_FREE_CLOUD_AI") == "1":
        raise RuntimeError("Free cloud AI disabled in offline test mode")

    provider, url, model = resolve_provider(api_key, model_override)
    timeout_sec = 28 if provider == "free_cloud" else 75
    timeout = aiohttp.ClientTimeout(total=timeout_sec)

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

        headers = {"Content-Type": "application/json"}
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        if provider == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/sotriartem-cloud/literate-enigma"
            headers["X-Title"] = "Claude AI Video Studio Bot"

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.5,
            "max_tokens": max_tokens,
        }
        async with session.post(url, headers=headers, json=payload) as resp:
            if resp.status >= 400 and provider == "openrouter" and not model_override:
                # Каскад моделей на OpenRouter: Claude -> Gemini Flash -> Бесплатный DeepSeek V3
                for fallback_model in (
                    "google/gemini-2.5-flash",
                    "deepseek/deepseek-chat-v3-0324:free",
                ):
                    payload["model"] = fallback_model
                    async with session.post(url, headers=headers, json=payload) as r_fb:
                        if r_fb.status < 400:
                            data = await r_fb.json()
                            choices = data.get("choices") or []
                            if choices:
                                return str(choices[0].get("message", {}).get("content", ""))
                raise RuntimeError(f"OpenRouter status {resp.status}")

            if resp.status >= 400:
                body = await resp.text()
                raise RuntimeError(f"LLM status {resp.status}: {body[:300]}")

            data = await resp.json(content_type=None)
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("Empty LLM response")
            return str(choices[0].get("message", {}).get("content", ""))


def _extract_json_object(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _inject_claude_kit_into_html(html_code: str) -> str:
    if "window.ClaudeKit =" in html_code:
        return html_code
    script_tag = f"<script>{CLAUDE_KIT_JS}</script>"
    if "</head>" in html_code:
        return html_code.replace("</head>", f"{script_tag}\n</head>", 1)
    if "<body" in html_code:
        return script_tag + "\n" + html_code
    return html_code


async def generate_code_video_spec(
    prompt: str,
    *,
    style_key: str,
    width: int,
    height: int,
    duration_sec: int,
    api_key: str = "",
    model_override: str = "",
    previous_spec: GeneratedVideoSpec | None = None,
) -> GeneratedVideoSpec:
    """Создаёт экспертный сценарий и код анимации с системой знаний Claude Artifacts."""
    st = STYLE_PRESETS.get(style_key, STYLE_PRESETS["claude_dark"])
    system_prompt = (
        f"{CLAUDE_ARTIFACTS_SYSTEM_PROMPT}\n"
        f"ПАРАМЕТРЫ СЦЕНЫ:\n"
        f"• Размер холста: {width}×{height} px.\n"
        f"• Стиль '{st['label']}': фон {st['bg1']} -> {st['bg2']}, "
        f"акцент1 {st['accent']}, акцент2 {st['accent2']}, основной текст {st['text']}, второстепенный {st['muted']}.\n"
    )

    context_block = ""
    if previous_spec and _is_followup_edit(prompt):
        context_block = (
            f"\nКОНТЕКСТ ПРЕДЫДУЩЕГО РОЛИКА (пользователь просит доработать/изменить его):\n"
            f"Предыдущий заголовок: {previous_spec.title}\n"
            f"Предыдущая озвучка: {previous_spec.narration}\n"
        )

    user_msg = (
        f"Тема / запрос пользователя: {prompt}"
        f"{context_block}\n"
        f"Целевая длительность: ~{duration_sec} секунд (около {max(22, duration_sec * 2)} слов живой речи диктора с конкретными фактами)."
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
        html_code = _inject_claude_kit_into_html(str(data.get("html_code", "")).strip())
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
            slides = build_offline_video_spec(prompt, style_key, duration_sec).slides

        v_mode = str(data.get("visual_mode") or detect_visual_archetype(prompt))
        return GeneratedVideoSpec(
            title=str(data.get("title") or "Разбор темы"),
            subtitle=str(data.get("subtitle") or st["label"]),
            narration=str(data.get("narration") or prompt),
            visual_mode=v_mode,
            slides=slides,
            html_code=html_code,
            used_ai=True,
        )
    except Exception:
        return build_offline_video_spec(prompt, style_key=style_key, target_duration=duration_sec)


def _is_followup_edit(prompt: str) -> bool:
    p = prompt.lower().strip()
    triggers = (
        "добавь",
        "измени",
        "поменяй",
        "переделай",
        "убери",
        "сделай подробнее",
        "а теперь",
        "ещё добавь",
        "еще добавь",
        "в этом видео",
    )
    return any(p.startswith(t) or f" {t} " in f" {p} " for t in triggers)


async def ask_claude_expert(
    question: str,
    *,
    api_key: str = "",
    model_override: str = "",
) -> str:
    """Отвечает на любой вопрос в глубоком, ясном и структурированном стиле Claude."""
    sys_prompt = (
        "Ты — интеллектуальный ассистент с глубокими энциклопедическими, научными и инженерными знаниями уровня Claude. "
        "Отвечай на русском языке максимально понятно, точно, глубоко и структурированно: "
        "с конкретными фактами, примерами, формулами или шагами, без воды."
    )
    try:
        ans = await call_llm(
            sys_prompt,
            question,
            api_key=api_key,
            model_override=model_override,
            max_tokens=2200,
        )
        if ans.strip():
            return ans.strip()
    except Exception:
        pass

    spec = build_offline_video_spec(question, style_key="claude_dark")
    bullets = "\n".join(f"• {s.heading}: {s.body}" for s in spec.slides)
    return f"{spec.title}\n\n{bullets}"


async def repair_html_code(
    broken_html: str,
    js_error: str,
    *,
    api_key: str = "",
    model_override: str = "",
) -> str | None:
    sys_msg = (
        "Исправь ошибку JavaScript в HTML5 Canvas анимации. "
        "Объект window.ClaudeKit уже глобально доступен. "
        "Сохрани глобальную функцию `window.renderFrame = function(t, totalDuration)`. "
        "Верни ТОЛЬКО полный исправленный HTML-документ начиная с <!DOCTYPE html> без пояснений."
    )
    usr_msg = f"Ошибка JS:\n{js_error}\n\nКод:\n{broken_html}"
    try:
        fixed = await call_llm(
            sys_msg,
            usr_msg,
            api_key=api_key,
            model_override=model_override,
            max_tokens=4200,
        )
        m = re.search(r"(<!DOCTYPE html>.*</html>)", fixed, re.DOTALL | re.IGNORECASE)
        res = m.group(1) if m else (fixed if "<html" in fixed.lower() else None)
        return _inject_claude_kit_into_html(res) if res else None
    except Exception:
        return None
