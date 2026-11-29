from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from konspekt_bot.config import FormatSettings
from konspekt_bot.docx_builder import build_konspekt_docx, suggest_filename


def _load_docx(data: bytes) -> Document:
    return Document(io.BytesIO(data))


def test_gost_page_and_style_defaults() -> None:
    text = (
        "Клеточная теория\n\n"
        "Клеточная теория — одно из общепризнанных биологических обобщений, "
        "утверждающих единство принципа строения живых организмов.\n"
        "Второй абзац конспекта проверяет красную строку и выравнивание по ширине."
    )
    raw = build_konspekt_docx(text)
    doc = _load_docx(raw)

    sec = doc.sections[0]
    assert round(sec.page_width.mm) == 210
    assert round(sec.page_height.mm) == 297
    assert round(sec.left_margin.mm) == 30
    assert round(sec.right_margin.mm) == 15
    assert round(sec.top_margin.mm) == 20
    assert round(sec.bottom_margin.mm) == 20

    # Первая короткая строка стала заголовком по центру, жирным, 14 пт Times New Roman
    title_p = doc.paragraphs[0]
    assert title_p.text == "Клеточная теория"
    assert title_p.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert round(title_p.paragraph_format.first_line_indent.cm, 2) == 0.0
    assert all(r.font.bold for r in title_p.runs)
    assert all(r.font.name == "Times New Roman" for r in title_p.runs)
    assert all(round(r.font.size.pt) == 14 for r in title_p.runs)

    # Основной абзац: Times New Roman 14 пт, интервал 1.5, отступ 1.25 см, по ширине
    body_p = doc.paragraphs[1]
    assert body_p.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
    assert round(body_p.paragraph_format.line_spacing, 2) == 1.5
    assert round(body_p.paragraph_format.first_line_indent.cm, 2) == 1.25

    for p in doc.paragraphs:
        for run in p.runs:
            assert run.font.name == "Times New Roman"
            assert round(run.font.size.pt) == 14
            rfonts = run._r.rPr.find(qn("w:rFonts"))
            assert rfonts is not None
            assert rfonts.get(qn("w:ascii")) == "Times New Roman"
            assert rfonts.get(qn("w:hAnsi")) == "Times New Roman"
            assert rfonts.get(qn("w:cs")) == "Times New Roman"
            assert qn("w:asciiTheme") not in rfonts.attrib


def test_markdown_headings_lists_inline_and_tables() -> None:
    md_text = (
        "# Тема 1. Основы механики.\n\n"
        "## Законы Ньютона.\n"
        "**Инерция** — явление сохранения *скорости* тела, формула `F = m * a`, а 2 * 3 = 6.\n"
        "- Первый пункт списка\n"
        "- Второй пункт с **выделением**\n"
        "1. Нумерованный шаг\n"
        "---\n"
        "| Величина | Единица |\n"
        "| --- | --- |\n"
        "| Сила | Ньютон |\n"
        "| Масса | Килограмм |\n"
    )
    doc = _load_docx(build_konspekt_docx(md_text))

    # Точка в конце заголовков удаляется по ГОСТу
    assert doc.paragraphs[0].text == "Тема 1. Основы механики"
    assert doc.paragraphs[1].text == "Законы Ньютона"

    # Проверка сохранения знака умножения 2 * 3 = 6 и разбора жирного/курсива
    body = doc.paragraphs[2]
    assert "Инерция" in body.text
    assert "**" not in body.text
    assert "2 * 3 = 6" in body.text
    bold_texts = [r.text for r in body.runs if r.font.bold]
    italic_texts = [r.text for r in body.runs if r.font.italic]
    assert "Инерция" in bold_texts
    assert "скорости" in italic_texts

    # Маркированный список начинается с тире «— » по ГОСТу
    assert doc.paragraphs[3].text == "— Первый пункт списка"
    assert doc.paragraphs[4].text == "— Второй пункт с выделением"
    assert doc.paragraphs[5].text == "1. Нумерованный шаг"

    # Таблица создана как настоящая таблица Word
    assert len(doc.tables) == 1
    tbl = doc.tables[0]
    assert len(tbl.rows) == 3
    assert tbl.cell(0, 0).text == "Величина"
    assert tbl.cell(1, 0).text == "Сила"
    assert tbl.cell(2, 1).text == "Килограмм"


def test_control_chars_and_page_numbers() -> None:
    dirty = "Заголовок\x0b\x0c\x00\nТекст с управляющими символами из PDF\x07."
    cfg = FormatSettings(page_numbers=True)
    doc = _load_docx(build_konspekt_docx(dirty, cfg))
    assert doc.paragraphs[0].text == "Заголовок"
    assert "управляющими символами" in doc.paragraphs[1].text

    footer_xml = doc.sections[0].footer._element.xml
    assert "PAGE" in footer_xml


def test_suggest_filename() -> None:
    assert (
        suggest_filename("# **История Древнего Рима**?\nТекст...")
        == "Конспект — История Древнего Рима.docx"
    )
    assert suggest_filename("   \n---\n  ").startswith("Конспект_")
