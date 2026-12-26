"""PDF text extraction and chunking."""

import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass

import pdfplumber
import pymupdf

logger = logging.getLogger(__name__)

# Below this many characters in the whole document, try the second extractor.
MIN_EXPECTED_TEXT = 100

_REPLACEMENTS = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "--",
        "\u00a0": " ",  # no-break space
        "\u00ad": None,  # soft hyphen
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
    }
)


class PDFProcessingError(ValueError):
    """The PDF cannot be used. The message is safe to show to the user."""


@dataclass(frozen=True)
class Page:
    number: int  # 1-based position in the file, not the printed page label
    text: str


@dataclass(frozen=True)
class Chunk:
    text: str
    page: int


class PDFProcessor:
    """Extracts text from PDFs and splits it into overlapping chunks."""

    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 200):
        if chunk_size <= 0 or not 0 <= chunk_overlap <= chunk_size // 2:
            raise ValueError("chunk_overlap must be between 0 and half of chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def extract_pages(self, pdf_path: str) -> list[Page]:
        """Return the cleaned text of every page that has any.

        PyMuPDF is fast and handles most files. When it finds almost nothing,
        pdfplumber is tried as well and the richer result is used.

        Raises:
            PDFProcessingError: if the file is damaged, password protected or
                contains no extractable text.
        """
        pages = self._extract_with_pymupdf(pdf_path)
        if _text_length(pages) < MIN_EXPECTED_TEXT:
            logger.info("PyMuPDF found little text, trying pdfplumber")
            pages = max(pages, self._extract_with_pdfplumber(pdf_path), key=_text_length)

        if not pages:
            raise PDFProcessingError(
                "No text found in this PDF. It may be a scan: "
                "run OCR on it first, then upload the result."
            )
        logger.info("Extracted %d characters from %d pages", _text_length(pages), len(pages))
        return pages

    def _extract_with_pymupdf(self, pdf_path: str) -> list[Page]:
        try:
            with pymupdf.open(pdf_path, filetype="pdf") as document:
                if document.needs_pass:
                    raise PDFProcessingError("This PDF is password protected.")
                return _clean_pages(page.get_text() for page in document)
        except PDFProcessingError:
            raise
        except Exception as error:  # PyMuPDF raises several unrelated types
            logger.warning("PyMuPDF could not read the file: %s", error)
            raise PDFProcessingError("This file is damaged or is not a valid PDF.") from error

    def _extract_with_pdfplumber(self, pdf_path: str) -> list[Page]:
        try:
            with pdfplumber.open(pdf_path) as pdf:
                return _clean_pages(_plumber_page_text(page) for page in pdf.pages)
        except Exception as error:  # a fallback must not hide the first result
            logger.warning("pdfplumber could not read the file: %s", error)
            return []

    def create_chunks(self, pages: list[Page]) -> list[Chunk]:
        """Group sentences into chunks of at most ``chunk_size`` characters.

        A chunk never spans pages, so every citation names the right page.
        Consecutive chunks of a page share up to ``chunk_overlap`` characters.
        """
        chunks = [Chunk(text, page.number) for page in pages for text in self._split(page.text)]
        logger.info("Created %d chunks", len(chunks))
        return chunks

    def _split(self, text: str) -> Iterator[str]:
        current: list[str] = []
        for sentence in self._sentences(text):
            if current and _joined_length([*current, sentence]) > self.chunk_size:
                yield " ".join(current)
                current = self._overlap(current)
            current.append(sentence)
        if current:
            yield " ".join(current)

    def _sentences(self, text: str) -> Iterator[str]:
        """Yield sentences, splitting those that are too long at a word boundary.

        The limit leaves room for the overlap, so that overlap plus sentence
        always fits in one chunk.
        """
        limit = self.chunk_size - self.chunk_overlap - 1
        for sentence in re.split(r"(?<=[.!?])\s+|\n{2,}", text):
            sentence = sentence.strip()
            while len(sentence) > limit:
                cut = max(sentence.rfind(" ", 0, limit), sentence.rfind("\n", 0, limit))
                cut = cut if cut > 0 else limit
                yield sentence[:cut].rstrip()
                sentence = sentence[cut:].lstrip()
            if sentence:
                yield sentence

    def _overlap(self, sentences: list[str]) -> list[str]:
        """Return the trailing sentences that fit in ``chunk_overlap`` characters."""
        if not self.chunk_overlap:
            return []
        kept: list[str] = []
        for sentence in reversed(sentences):
            if _joined_length([sentence, *kept]) > self.chunk_overlap:
                break
            kept.insert(0, sentence)
        if kept:
            return kept

        # The last sentence alone is too long: keep its tail, from a word start.
        _, _, tail = sentences[-1][-self.chunk_overlap :].partition(" ")
        return [tail] if tail.strip() else []


def clean_text(text: str) -> str:
    """Normalise whitespace and punctuation and drop control characters."""
    text = text.translate(_REPLACEMENTS)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n", "\n\n", text)
    return text.strip()


def _clean_pages(texts: Iterator[str]) -> list[Page]:
    pages = (Page(number, clean_text(text)) for number, text in enumerate(texts, 1))
    return [page for page in pages if page.text]


def _plumber_page_text(page) -> str:
    parts = [page.extract_text() or ""]
    for table in page.extract_tables():
        parts.append("\n".join(" | ".join(cell or "" for cell in row) for row in table))
    return "\n\n".join(parts)


def _text_length(pages: list[Page]) -> int:
    return sum(len(page.text) for page in pages)


def _joined_length(sentences: list[str]) -> int:
    return sum(map(len, sentences)) + len(sentences) - 1
