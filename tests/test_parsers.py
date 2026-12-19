from pathlib import Path

import pytest
from docx import Document
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from pixelpet.errors import PetError
from pixelpet.parsers import MAX_FILE_BYTES, MAX_TEXT_CHARS, _readers, extract_text, validate_file


@pytest.mark.parametrize(
    ("name", "encoding"),
    [("текст.txt", "cp1251"), ("план.MD", "utf-8-sig"), ("дата.TXT", "utf-16")],
)
def test_plain_text(tmp_path: Path, name: str, encoding: str) -> None:
    path = tmp_path / name
    content = "# Цели\n- Прочитать документ"
    original = content.replace("\n", "\r\n").encode(encoding)
    path.write_bytes(original)
    assert extract_text(path) == content
    assert path.read_bytes() == original


def test_docx_in_order(tmp_path: Path) -> None:
    path = tmp_path / "таблица.docx"
    document = Document()
    document.add_paragraph("План")
    table = document.add_table(rows=2, cols=2)
    cell = table.cell(0, 0).merge(table.cell(1, 1))
    cell.text = "Этап"
    cell.add_table(rows=1, cols=1).cell(0, 0).text = "Разработка"
    document.add_paragraph("Итог")
    document.save(str(path))
    assert extract_text(path) == "План\nЭтап\nРазработка\nИтог"


def test_long_docx_keeps_last_paragraph(tmp_path: Path) -> None:
    path = tmp_path / "длинный.docx"
    paragraphs = ["Вводная часть. " * 1000] * 4 + ["Срок сдачи отчёта — 17 ноября."]
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    document.save(str(path))
    assert extract_text(path) == "\n".join(paragraphs)


def test_presentation(tmp_path: Path) -> None:
    path = tmp_path / "доклад.pptx"
    deck = Presentation()
    layout = deck.slide_layouts[6]
    slide = deck.slides.add_slide(layout)
    group = slide.shapes.add_group_shape()
    left, top, width, height = Inches(1), Inches(1), Inches(4), Inches(1)
    group.shapes.add_textbox(left, top, width, height).text = "Группа"
    table = slide.shapes.add_table(1, 2, left, Inches(3), width, height).table
    table.cell(0, 0).text = "Срок"
    table.cell(0, 1).text = "Май"
    second = deck.slides.add_slide(layout)
    second.shapes.add_textbox(left, top, width, height).text = "Итоги"
    deck.save(str(path))
    assert extract_text(path) == "Группа\nСрок\tМай\nИтоги"


def test_pdf_text_layer(tmp_path: Path) -> None:
    path = tmp_path / "отчёт.pdf"
    pdf = PdfWriter()
    page = pdf.add_blank_page(220, 200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 14 Tf 12 70 Td (PixelPet report) Tj ET")
    page[NameObject("/Contents")] = stream
    pdf.write(path)
    assert extract_text(path) == "PixelPet report"


def test_pdf_without_text(tmp_path: Path) -> None:
    path = tmp_path / "пустой.pdf"
    pdf = PdfWriter()
    pdf.add_blank_page(200, 200)
    pdf.write(path)
    with pytest.raises(PetError, match="текстового слоя"):
        extract_text(path)


def test_pdf_page_limit(tmp_path: Path) -> None:
    path = tmp_path / "длинный.pdf"
    pdf = PdfWriter()
    for _ in range(501):
        pdf.add_blank_page(200, 200)
    pdf.write(path)
    with pytest.raises(PetError, match="500 страниц"):
        extract_text(path)


def test_pdf_encrypted(tmp_path: Path) -> None:
    path = tmp_path / "защищённый.pdf"
    pdf = PdfWriter()
    pdf.add_blank_page(100, 100)
    pdf.encrypt("demo")
    pdf.write(path)
    with pytest.raises(PetError, match="без пароля"):
        extract_text(path)


@pytest.mark.parametrize("suffix", [".pdf", ".docx", ".pptx", ".txt"])
def test_damaged_document(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / ("broken" + suffix)
    path.write_bytes(b"\x00broken")
    with pytest.raises(PetError, match="Не удалось прочитать"):
        extract_text(path)


@pytest.mark.parametrize("data", [b"", b" \t\r\n "])
def test_empty(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / "blank.txt"
    path.write_bytes(data)
    with pytest.raises(PetError, match="пуст|нет текста"):
        extract_text(path)


def test_invalid_path(tmp_path: Path) -> None:
    invalid = tmp_path / "image.png"
    invalid.write_bytes(b"image")
    with pytest.raises(PetError, match="Поддерживаются"):
        validate_file(invalid)
    path = tmp_path / "file.pdf"
    with pytest.raises(PetError, match="недоступен"):
        validate_file(path)
    path.mkdir()
    with pytest.raises(PetError, match="отдельный файл"):
        validate_file(path)


def test_file_limit(tmp_path: Path) -> None:
    path = tmp_path / "large.txt"
    with path.open("wb") as file:
        file.truncate(MAX_FILE_BYTES)
    validate_file(path)
    with path.open("ab") as file:
        file.write(b"x")
    with pytest.raises(PetError, match="10 МиБ"):
        extract_text(path)


def test_text_limit(tmp_path: Path) -> None:
    path = tmp_path / "large.md"
    assert MAX_TEXT_CHARS == 200_000
    text = "я" * MAX_TEXT_CHARS
    path.write_text(text, encoding="utf-8")
    assert extract_text(path) == text
    path.write_text(text + "!", encoding="utf-8")
    with pytest.raises(PetError, match="200 000"):
        extract_text(path)


def test_archive_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "compressed.docx"
    doc = Document()
    doc.add_paragraph("Документ")
    doc.save(str(path))
    monkeypatch.setattr(_readers, "_MAX_UNPACKED_BYTES", path.stat().st_size)
    with pytest.raises(PetError, match="распаковки"):
        extract_text(path)
