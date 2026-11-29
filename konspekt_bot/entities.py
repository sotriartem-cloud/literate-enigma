from __future__ import annotations

from typing import Protocol


class EntityLike(Protocol):
    type: str
    offset: int
    length: int


FORMATTING_ENTITY_TYPES = frozenset(
    {"bold", "italic", "underline", "strikethrough", "code", "pre", "blockquote", "expandable_blockquote"}
)


def extract_formatted_text(text: str, entities: list[EntityLike] | None = None) -> str:
    """Преобразует текст сообщения Telegram с учётом форматирования (entities).

    Если в сообщении нет стилевых entities (например, отправлен чистый текст или
    скопированный Markdown из ChatGPT), возвращает исходный текст без изменений.
    """
    if not text or not entities:
        return text

    relevant = [e for e in entities if e.type in FORMATTING_ENTITY_TYPES and e.length > 0]
    if not relevant:
        return text

    # Строим таблицу соответствия: UTF-16 offset -> индекс символа в Python str
    utf16_to_py: dict[int, int] = {0: 0}
    u16_pos = 0
    for py_idx, ch in enumerate(text):
        u16_len = 2 if ord(ch) > 0xFFFF else 1
        u16_pos += u16_len
        utf16_to_py[u16_pos] = py_idx + 1

    n = len(text)
    char_styles: list[set[str]] = [set() for _ in range(n)]

    for ent in relevant:
        start_u16 = ent.offset
        end_u16 = ent.offset + ent.length
        start_py = utf16_to_py.get(start_u16)
        end_py = utf16_to_py.get(end_u16)
        if start_py is None or end_py is None or start_py >= end_py:
            continue
        etype = "blockquote" if ent.type == "expandable_blockquote" else ent.type
        for idx in range(start_py, min(end_py, n)):
            char_styles[idx].add(etype)

    # Обрабатываем построчно, чтобы маркеры никогда не разрывались переносом строки
    out_lines: list[str] = []
    in_pre_block = False

    pos = 0
    lines = text.split("\n")
    for line in lines:
        line_len = len(line)
        line_styles = char_styles[pos : pos + line_len]
        pos += line_len + 1  # +1 за символ '\n'

        has_pre = line_len > 0 and all("pre" in s for s in line_styles)
        if has_pre and not in_pre_block:
            out_lines.append("```")
            in_pre_block = True
        elif not has_pre and in_pre_block:
            out_lines.append("```")
            in_pre_block = False

        if has_pre:
            out_lines.append(line)
            continue

        is_quote = line_len > 0 and any("blockquote" in s for s in line_styles)
        rendered = _render_inline_line(line, line_styles)
        if is_quote and not rendered.lstrip().startswith(">"):
            rendered = f"> {rendered}"
        out_lines.append(rendered)

    if in_pre_block:
        out_lines.append("```")

    return "\n".join(out_lines)


def _render_inline_line(line: str, styles: list[set[str]]) -> str:
    if not line:
        return ""

    inline_keys = ("code", "bold", "italic", "underline", "strikethrough")
    filtered = [frozenset(s.intersection(inline_keys)) for s in styles]

    if not any(filtered):
        return line

    # Группируем соседние символы с одинаковым набором инлайн-стилей
    segments: list[tuple[str, frozenset[str]]] = []
    cur_chars = [line[0]]
    cur_style = filtered[0]
    for ch, st in zip(line[1:], filtered[1:]):
        if st == cur_style:
            cur_chars.append(ch)
        else:
            segments.append(("".join(cur_chars), cur_style))
            cur_chars = [ch]
            cur_style = st
    segments.append(("".join(cur_chars), cur_style))

    parts: list[str] = []
    for chunk, st in segments:
        if not st or not chunk.strip():
            parts.append(chunk)
            continue

        # Выносим крайние пробелы наружу от маркеров, чтобы Markdown оставался валидным
        leading_len = len(chunk) - len(chunk.lstrip(" \t"))
        trailing_len = len(chunk) - len(chunk.rstrip(" \t"))
        leading = chunk[:leading_len]
        trailing = chunk[len(chunk) - trailing_len :] if trailing_len else ""
        core = chunk[leading_len : len(chunk) - trailing_len if trailing_len else len(chunk)]

        if "code" in st:
            core = f"`{core}`"
        else:
            if "strikethrough" in st:
                core = f"~~{core}~~"
            if "underline" in st:
                core = f"__{core}__"
            if "italic" in st:
                core = f"*{core}*"
            if "bold" in st:
                core = f"**{core}**"

        parts.append(f"{leading}{core}{trailing}")

    return "".join(parts)
