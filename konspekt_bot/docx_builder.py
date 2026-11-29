from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import datetime

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Mm, Pt, RGBColor
from docx.text.paragraph import Paragraph

from konspekt_bot.config import FormatSettings

# Запрещённые в XML 1.0 управляющие символы (часто встречаются при копировании из PDF)
_INVALID_XML_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]"
)

_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$")
_HR_RE = re.compile(r"^\s*(?:-\s*){3,}$|^\s*(?:\*\s*){3,}$|^\s*(?:_\s*){3,}$")
_BULLET_RE = re.compile(r"^(\s*)(?:[-*•●▪◦]|[—–](?=\s))\s+(.+)$")
_NUMBERED_RE = re.compile(
    r"^(\s*)((?:\d+(?:\.\d+)*[.)]|[а-яА-Яa-zA-Z]\))\s+)(.+)$"
)
_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")

# Паттерны для рекурсивного инлайн-парсера
_INLINE_TOKEN_RE = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|\*\*\*(?P<bold_italic>\S(?:.*?\S)?)\*\*\*"
    r"|\*\*(?P<bold>\S(?:.*?\S)?)\*\*"
    r"|__(?P<underline>\S(?:.*?\S)?)\__"
    r"|~~(?P<strike>\S(?:.*?\S)?)~~"
    r"|(?<!\*)\*(?P<italic_star>[^\s*](?:.*?[^\s*])?)\*(?!\*)"
    r"|(?<!\w)_(?P<italic_under>[^\s_](?:.*?[^\s_])?)_(?!\w)"
    r"|\[(?P<link_text>[^\]]+)\]\((?P<link_url>https?://[^\s)]+)\)"
)

_BLACK = RGBColor(0, 0, 0)


@dataclass
class InlineStyle:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False


def sanitize_text(text: str) -> str:
    """Очищает текст от невалидных XML-символов и нормализует переводы строк."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    return _INVALID_XML_RE.sub("", cleaned)


def suggest_filename(text: str) -> str:
    """Формирует аккуратное имя .docx файла по первой осмысленной строке текста."""
    cleaned = sanitize_text(text)
    first_meaningful = ""
    for raw_line in cleaned.split("\n"):
        line = raw_line.strip()
        if not line or _HR_RE.match(line) or line.startswith("```"):
            continue
        # Убираем Markdown-префиксы заголовков, списков и цитат
        line = re.sub(r"^\s*(?:#{1,6}|>|[-*•—–]|\d+[.)])\s*", "", line)
        line = re.sub(r"[*_`~#|\[\]]+", "", line).strip()
        if line:
            first_meaningful = line
            break

    if not first_meaningful:
        stamp = datetime.now().strftime("%d-%m-%Y")
        return f"Конспект_{stamp}.docx"

    # Берём первые слова до ~45 символов без обрыва слова посередине
    words = first_meaningful.split()
    picked: list[str] = []
    total_len = 0
    for word in words[:7]:
        if picked and total_len + len(word) + 1 > 45:
            break
        picked.append(word)
        total_len += len(word) + 1

    candidate = " ".join(picked).strip(" .,;:!?—–-")
    # Удаляем символы, недопустимые в именах файлов ОС
    candidate = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", candidate)
    candidate = re.sub(r"\s+", " ", candidate).strip()

    if len(candidate) < 2:
        stamp = datetime.now().strftime("%d-%m-%Y")
        return f"Конспект_{stamp}.docx"

    return f"Конспект — {candidate}.docx"


def build_konspekt_docx(
    text: str,
    settings: FormatSettings | None = None,
) -> bytes:
    """Генерирует Word-документ (.docx) из текста по стандарту конспекта / ГОСТ."""
    cfg = settings or FormatSettings()
    cleaned = sanitize_text(text).strip()

    doc = Document()
    _configure_page_and_defaults(doc, cfg)

    if cfg.page_numbers:
        _add_footer_page_numbers(doc, cfg)

    if not cleaned:
        p = _add_body_paragraph(doc, cfg)
        _append_styled_run(p, "", cfg, InlineStyle())
    else:
        _render_blocks(doc, cleaned, cfg)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _configure_page_and_defaults(doc: Document, cfg: FormatSettings) -> None:
    """Настраивает лист А4, поля по ГОСТу и шрифт Times New Roman 14 пт по всему документу."""
    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Mm(cfg.margin_left_mm)
    section.right_margin = Mm(cfg.margin_right_mm)
    section.top_margin = Mm(cfg.margin_top_mm)
    section.bottom_margin = Mm(cfg.margin_bottom_mm)

    # Обновляем docDefaults (чтобы Word не откатывался на шрифт темы Calibri / Aptos)
    styles_el = doc.styles.element
    doc_defaults = styles_el.find(qn("w:docDefaults"))
    if doc_defaults is not None:
        rpr_default = doc_defaults.find(qn("w:rPrDefault"))
        if rpr_default is not None:
            rpr = rpr_default.find(qn("w:rPr"))
            if rpr is None:
                rpr = OxmlElement("w:rPr")
                rpr_default.append(rpr)
            _set_rpr_font_and_lang(rpr, cfg.font_name, cfg.font_size_pt)

        ppr_default = doc_defaults.find(qn("w:pPrDefault"))
        if ppr_default is not None:
            ppr = ppr_default.find(qn("w:pPr"))
            if ppr is not None:
                spacing = ppr.find(qn("w:spacing"))
                if spacing is not None:
                    ppr.remove(spacing)

    # Настраиваем базовый стиль Normal
    normal = doc.styles["Normal"]
    normal.font.name = cfg.font_name
    normal.font.size = Pt(cfg.font_size_pt)
    normal.font.color.rgb = _BLACK
    normal_rpr = normal.element.get_or_add_rPr()
    _set_rpr_font_and_lang(normal_rpr, cfg.font_name, cfg.font_size_pt)

    pf = normal.paragraph_format
    pf.line_spacing = cfg.line_spacing
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Cm(cfg.first_line_indent_cm)
    pf.alignment = (
        WD_ALIGN_PARAGRAPH.JUSTIFY if cfg.justify else WD_ALIGN_PARAGRAPH.LEFT
    )


def _set_rpr_font_and_lang(rpr: OxmlElement, font_name: str, size_pt: int) -> None:
    """Жёстко прописывает Times New Roman во все слоты шрифта и язык ru-RU."""
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)

    for theme_attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if qn(theme_attr) in rfonts.attrib:
            del rfonts.attrib[qn(theme_attr)]

    for slot in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(slot), font_name)

    half_pts = str(int(size_pt * 2))
    for tag_name in ("w:sz", "w:szCs"):
        sz_el = rpr.find(qn(tag_name))
        if sz_el is None:
            sz_el = OxmlElement(tag_name)
            rpr.append(sz_el)
        sz_el.set(qn("w:val"), half_pts)

    lang = rpr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        rpr.append(lang)
    lang.set(qn("w:val"), "ru-RU")
    lang.set(qn("w:eastAsia"), "ru-RU")
    lang.set(qn("w:bidi"), "ar-SA")


def _add_footer_page_numbers(doc: Document, cfg: FormatSettings) -> None:
    """Добавляет нумерацию страниц внизу по центру шрифтом документа."""
    section = doc.sections[0]
    footer = section.footer
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0

    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    run = p.add_run()
    _format_run(run, cfg.font_name, cfg.font_size_pt, InlineStyle())
    fld.append(run._r)
    p._p.append(fld)


def _render_blocks(doc: Document, text: str, cfg: FormatSettings) -> None:
    lines = text.split("\n")
    n = len(lines)
    i = 0
    is_first_block = True

    while i < n:
        raw_line = lines[i]
        stripped = raw_line.strip()

        # Пустые строки пропускаем (в конспекте по ГОСТу абзацы разделяются красной строкой)
        if not stripped:
            i += 1
            continue

        # Горизонтальные разделители Markdown (---, ***) пропускаем
        if _HR_RE.match(stripped):
            i += 1
            continue

        # Блок кода / формул ```...```
        if stripped.startswith("```"):
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # закрывающие ```
            if code_lines:
                _add_code_block(doc, code_lines, cfg)
                is_first_block = False
            continue

        # Markdown-таблица
        if _looks_like_table_row(stripped):
            table_rows: list[list[str]] = []
            has_header = False
            j = i
            while j < n and _looks_like_table_row(lines[j].strip()):
                cells = _parse_table_cells(lines[j].strip())
                if len(table_rows) == 1 and all(
                    _TABLE_SEP_CELL_RE.match(c) for c in cells if c
                ) and any(cells):
                    has_header = True
                else:
                    table_rows.append(cells)
                j += 1

            if len(table_rows) >= 2 or (len(table_rows) == 1 and has_header):
                _add_table(doc, table_rows, has_header, cfg)
                is_first_block = False
                i = j
                continue

        # Markdown-заголовок (#, ##, ###)
        heading_match = _HEADING_RE.match(raw_line)
        if heading_match:
            level = len(heading_match.group(1))
            heading_text = heading_match.group(2).strip()
            _add_heading(doc, heading_text, level, cfg, is_first=is_first_block)
            is_first_block = False
            i += 1
            continue

        # Автоопределение заголовка конспекта по первой короткой строке
        if (
            is_first_block
            and cfg.auto_title
            and _is_probable_plain_title(raw_line, lines[i + 1 :])
        ):
            _add_heading(doc, stripped, 1, cfg, is_first=True)
            is_first_block = False
            i += 1
            continue

        # Цитата (> ...)
        quote_match = _QUOTE_RE.match(raw_line)
        if quote_match:
            quote_text = quote_match.group(1).strip()
            if quote_text:
                p = _add_body_paragraph(doc, cfg)
                p.paragraph_format.left_indent = Cm(cfg.first_line_indent_cm)
                p.paragraph_format.first_line_indent = Cm(0)
                _render_inline(p, quote_text, cfg, InlineStyle(italic=True))
                is_first_block = False
            i += 1
            continue

        # Маркированный список
        bullet_match = _BULLET_RE.match(raw_line)
        if bullet_match:
            indent_spaces = len(bullet_match.group(1).expandtabs(4))
            item_text = bullet_match.group(2).strip()
            _add_list_item(doc, "— ", item_text, indent_spaces, cfg)
            is_first_block = False
            i += 1
            continue

        # Нумерованный или буквенный список
        num_match = _NUMBERED_RE.match(raw_line)
        if num_match:
            indent_spaces = len(num_match.group(1).expandtabs(4))
            prefix = num_match.group(2)
            item_text = num_match.group(3).strip()
            _add_list_item(doc, prefix, item_text, indent_spaces, cfg)
            is_first_block = False
            i += 1
            continue

        # Обычный абзац конспекта
        p = _add_body_paragraph(doc, cfg)
        if stripped.endswith(":") and i + 1 < n:
            # Чтобы вводная фраза перед списком не отрывалась на предыдущей странице
            p.paragraph_format.keep_with_next = True
        _render_inline(p, stripped, cfg, InlineStyle())
        is_first_block = False
        i += 1


def _is_probable_plain_title(first_line: str, remaining_lines: list[str]) -> bool:
    """Проверяет, похожа ли первая строка обычного текста на тему/заголовок конспекта."""
    stripped = first_line.strip()
    if not stripped or len(stripped) > 85:
        return False
    if stripped[-1] in ".,;:":
        return False
    if _BULLET_RE.match(first_line) or _NUMBERED_RE.match(first_line) or _QUOTE_RE.match(first_line):
        return False
    # Должен быть хотя бы ещё один непустой абзац после заголовка
    return any(line.strip() for line in remaining_lines)


def _strip_heading_trailing_dot(text: str) -> str:
    """По ГОСТ 7.32 п. 6.2.3 заголовки печатаются без точки в конце."""
    stripped = text.rstrip()
    if stripped.endswith(".") and not stripped.endswith("..."):
        return stripped[:-1].rstrip()
    return stripped


def _add_heading(
    doc: Document,
    text: str,
    level: int,
    cfg: FormatSettings,
    *,
    is_first: bool,
) -> Paragraph:
    clean_heading = _strip_heading_trailing_dot(text)
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = cfg.line_spacing
    pf.keep_with_next = True

    if level == 1:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.first_line_indent = Cm(0)
        pf.space_before = Pt(0) if is_first else Pt(12)
        pf.space_after = Pt(6)
    else:
        p.alignment = (
            WD_ALIGN_PARAGRAPH.JUSTIFY if cfg.justify else WD_ALIGN_PARAGRAPH.LEFT
        )
        pf.first_line_indent = Cm(cfg.first_line_indent_cm)
        pf.space_before = Pt(0) if is_first else Pt(8)
        pf.space_after = Pt(4)

    _render_inline(p, clean_heading, cfg, InlineStyle(bold=True))
    return p


def _add_body_paragraph(doc: Document, cfg: FormatSettings) -> Paragraph:
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = cfg.line_spacing
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Cm(cfg.first_line_indent_cm)
    p.alignment = (
        WD_ALIGN_PARAGRAPH.JUSTIFY if cfg.justify else WD_ALIGN_PARAGRAPH.LEFT
    )
    return p


def _add_list_item(
    doc: Document,
    prefix: str,
    item_text: str,
    indent_spaces: int,
    cfg: FormatSettings,
) -> Paragraph:
    p = _add_body_paragraph(doc, cfg)
    nesting_level = min(indent_spaces // 2, 3)
    base_indent = cfg.first_line_indent_cm + nesting_level * 0.75
    p.paragraph_format.first_line_indent = Cm(base_indent)

    _append_styled_run(p, prefix, cfg, InlineStyle())
    _render_inline(p, item_text, cfg, InlineStyle())
    return p


def _add_code_block(
    doc: Document,
    code_lines: list[str],
    cfg: FormatSettings,
) -> None:
    for line in code_lines:
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = 1.15
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        pf.left_indent = Cm(cfg.first_line_indent_cm)
        pf.first_line_indent = Cm(0)
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _append_styled_run(p, line, cfg, InlineStyle())


def _looks_like_table_row(stripped: str) -> bool:
    return stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2


def _parse_table_cells(stripped: str) -> list[str]:
    inner = stripped[1:-1]
    return [cell.strip() for cell in inner.split("|")]


def _add_table(
    doc: Document,
    rows_data: list[list[str]],
    has_header: bool,
    cfg: FormatSettings,
) -> None:
    if not rows_data:
        return
    num_cols = max(len(r) for r in rows_data)
    if num_cols == 0:
        return

    table = doc.add_table(rows=len(rows_data), cols=num_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    _set_table_borders(table)

    # Для широких таблиц (4+ колонок) по ГОСТу допускается 12 пт
    cell_font_size = 12 if num_cols >= 4 and cfg.font_size_pt > 12 else cfg.font_size_pt

    cell_cfg = FormatSettings(
        font_name=cfg.font_name,
        font_size_pt=cell_font_size,
        line_spacing=1.15,
        first_line_indent_cm=0.0,
        justify=False,
    )

    for r_idx, row_values in enumerate(rows_data):
        is_hdr = has_header and r_idx == 0
        row_cells = table.rows[r_idx].cells
        for c_idx in range(num_cols):
            val = row_values[c_idx] if c_idx < len(row_values) else ""
            cell = row_cells[c_idx]
            p = cell.paragraphs[0]
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            p.alignment = (
                WD_ALIGN_PARAGRAPH.CENTER if is_hdr else WD_ALIGN_PARAGRAPH.LEFT
            )
            _render_inline(p, val, cell_cfg, InlineStyle(bold=is_hdr))

    # Небольшой отступ после таблицы
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(0)
    spacer.paragraph_format.line_spacing = 1.0
    spacer.paragraph_format.first_line_indent = Cm(0)
    run = spacer.add_run("")
    _format_run(run, cfg.font_name, 6, InlineStyle())


def _set_table_borders(table: object) -> None:
    tbl = table._tbl  # type: ignore[attr-defined]
    tbl_pr = tbl.tblPr
    borders = parse_xml(
        f"<w:tblBorders {nsdecls('w')}>"
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        "</w:tblBorders>"
    )
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    tbl_pr.append(borders)


def _render_inline(
    paragraph: Paragraph,
    text: str,
    cfg: FormatSettings,
    style: InlineStyle,
) -> None:
    """Рекурсивно разбирает инлайн-разметку (**жирный**, *курсив*, __подчёркивание__, `код`)."""
    pos = 0
    for match in _INLINE_TOKEN_RE.finditer(text):
        if match.start() > pos:
            _append_styled_run(paragraph, text[pos : match.start()], cfg, style)

        if match.group("code") is not None:
            _append_styled_run(paragraph, match.group("code"), cfg, style)
        elif match.group("bold_italic") is not None:
            nested = InlineStyle(
                bold=True,
                italic=True,
                underline=style.underline,
                strike=style.strike,
            )
            _render_inline(paragraph, match.group("bold_italic"), cfg, nested)
        elif match.group("bold") is not None:
            nested = InlineStyle(
                bold=True,
                italic=style.italic,
                underline=style.underline,
                strike=style.strike,
            )
            _render_inline(paragraph, match.group("bold"), cfg, nested)
        elif match.group("underline") is not None:
            nested = InlineStyle(
                bold=style.bold,
                italic=style.italic,
                underline=True,
                strike=style.strike,
            )
            _render_inline(paragraph, match.group("underline"), cfg, nested)
        elif match.group("strike") is not None:
            nested = InlineStyle(
                bold=style.bold,
                italic=style.italic,
                underline=style.underline,
                strike=True,
            )
            _render_inline(paragraph, match.group("strike"), cfg, nested)
        elif match.group("italic_star") is not None:
            nested = InlineStyle(
                bold=style.bold,
                italic=True,
                underline=style.underline,
                strike=style.strike,
            )
            _render_inline(paragraph, match.group("italic_star"), cfg, nested)
        elif match.group("italic_under") is not None:
            nested = InlineStyle(
                bold=style.bold,
                italic=True,
                underline=style.underline,
                strike=style.strike,
            )
            _render_inline(paragraph, match.group("italic_under"), cfg, nested)
        elif match.group("link_text") is not None:
            _render_inline(paragraph, match.group("link_text"), cfg, style)

        pos = match.end()

    if pos < len(text):
        _append_styled_run(paragraph, text[pos:], cfg, style)


def _append_styled_run(
    paragraph: Paragraph,
    text: str,
    cfg: FormatSettings,
    style: InlineStyle,
) -> None:
    if not text:
        return
    run = paragraph.add_run(text)
    _format_run(run, cfg.font_name, cfg.font_size_pt, style)


def _format_run(
    run: object,
    font_name: str,
    size_pt: int,
    style: InlineStyle,
) -> None:
    font = run.font  # type: ignore[attr-defined]
    font.name = font_name
    font.size = Pt(size_pt)
    font.color.rgb = _BLACK
    if style.bold:
        font.bold = True
    if style.italic:
        font.italic = True
    if style.underline:
        font.underline = True
    if style.strike:
        font.strike = True

    rpr = run._r.get_or_add_rPr()  # type: ignore[attr-defined]
    _set_rpr_font_and_lang(rpr, font_name, size_pt)
