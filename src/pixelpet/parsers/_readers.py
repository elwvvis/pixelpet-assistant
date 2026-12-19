import codecs
import re
from collections.abc import Iterable, Iterator
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from pptx import Presentation
from pptx.shapes.autoshape import Shape
from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.group import GroupShape
from pypdf import PdfReader

from pixelpet.errors import PetError

_MAX_UNPACKED_BYTES = 64 * 1024 * 1024
_MAX_ARCHIVE_ENTRIES = 2048
_MAX_PDF_PAGES = 500


def read_plain(stream: BytesIO) -> Iterator[str]:
    data = stream.getvalue()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1251")
    if re.search(r"[\x00-\x08\x0e-\x1f]", text):
        raise PetError("Не удалось прочитать текст. Сохраните файл в UTF-8.")
    yield text.replace("\r\n", "\n").replace("\r", "\n")


def read_pdf(stream: BytesIO) -> Iterator[str]:
    if not stream.getvalue().startswith(b"%PDF-"):
        raise PetError("Не удалось прочитать PDF. Проверьте формат файла.")
    with PdfReader(stream) as reader:
        if reader.is_encrypted:
            raise PetError("PDF защищён. Выберите документ без пароля.")
        if len(reader.pages) > _MAX_PDF_PAGES:
            raise PetError(f"В PDF больше {_MAX_PDF_PAGES} страниц. Разделите документ на части.")
        for page in reader.pages:
            yield page.extract_text()


def _check_archive(stream: BytesIO) -> None:
    with ZipFile(stream) as archive:
        files = archive.infolist()
        if (
            len(files) > _MAX_ARCHIVE_ENTRIES
            or sum(f.file_size for f in files) > _MAX_UNPACKED_BYTES
        ):
            raise PetError("Слишком большой документ после распаковки. Разделите его на части.")
    stream.seek(0)


def _word_blocks(blocks: Iterable[Paragraph | Table]) -> Iterator[str]:
    for block in blocks:
        if isinstance(block, Paragraph):
            yield block.text
        else:
            for row in block._tbl.tr_lst:
                for cell in row.tc_lst:
                    yield from _word_blocks(_Cell(cell, block).iter_inner_content())


def read_docx(stream: BytesIO) -> Iterator[str]:
    _check_archive(stream)
    yield from _word_blocks(Document(stream).iter_inner_content())


def _slide_text(shapes: Iterable[BaseShape]) -> Iterator[str]:
    for shape in shapes:
        if isinstance(shape, GroupShape):
            yield from _slide_text(shape.shapes)
        elif isinstance(shape, Shape):
            yield shape.text
        elif isinstance(shape, GraphicFrame) and shape.has_table:
            for row in shape.table.rows:
                yield "\t".join(cell.text for cell in row.cells)


def read_pptx(stream: BytesIO) -> Iterator[str]:
    _check_archive(stream)
    for slide in Presentation(stream).slides:
        yield from _slide_text(slide.shapes)
