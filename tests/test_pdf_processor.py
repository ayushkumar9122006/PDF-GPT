import pymupdf
import pytest

from pdf_gpt.pdf_processor import Chunk, Page, PDFProcessingError, PDFProcessor, clean_text

SENTENCES = " ".join(f"Sentence number {n} talks about subject {n}." for n in range(200))


def test_extracts_each_page_with_its_number(make_pdf):
    path = make_pdf(["First page about apples. " * 5, "", "Third page about pears. " * 5])
    pages = PDFProcessor().extract_pages(str(path))
    assert [page.number for page in pages] == [1, 3]
    assert "apples" in pages[0].text
    assert "pears" in pages[1].text


def test_short_document_is_kept(make_pdf):
    processor = PDFProcessor()
    chunks = processor.create_chunks(processor.extract_pages(str(make_pdf(["Code: 4471."]))))
    assert [chunk.text for chunk in chunks] == ["Code: 4471."]


def test_document_without_text_is_rejected(make_pdf):
    # Ten pages: version 1.0 accepted these, indexing only its own page markers.
    with pytest.raises(PDFProcessingError, match="OCR"):
        PDFProcessor().extract_pages(str(make_pdf([""] * 10)))


def test_damaged_file_is_rejected(tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7 nothing else")
    with pytest.raises(PDFProcessingError):
        PDFProcessor().extract_pages(str(path))


def test_password_protected_file_is_rejected(make_pdf):
    path = make_pdf(["Secret"], encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    with pytest.raises(PDFProcessingError, match="password"):
        PDFProcessor().extract_pages(str(path))


def test_pdfplumber_result_is_used_when_richer(make_pdf, monkeypatch):
    processor = PDFProcessor()
    better = [Page(1, "Much more text than before.")]
    monkeypatch.setattr(processor, "_extract_with_pdfplumber", lambda path: better)
    assert processor.extract_pages(str(make_pdf(["Tiny"]))) == better


def test_clean_text_keeps_unicode():
    text = "café naïve £5 20°C Müller Привет 日本語"
    assert clean_text(text) == text


def test_clean_text_normalises_noise():
    assert clean_text(" a\u00a0 b\x00\n \n\n\u201cc\u201d ef\ufb01cient ") == 'a b\n\n"c" efficient'


@pytest.mark.parametrize(("size", "overlap"), [(1000, 200), (300, 150), (100, 0)])
@pytest.mark.parametrize("text", [SENTENCES, "word " * 2000, "x" * 5000])
def test_chunks_never_exceed_the_limit(size, overlap, text):
    chunks = PDFProcessor(size, overlap).create_chunks([Page(1, text.strip())])
    assert max(len(chunk.text) for chunk in chunks) <= size


def test_chunks_lose_nothing_and_overlap():
    chunks = PDFProcessor(300, 100).create_chunks([Page(1, SENTENCES)])
    combined = " ".join(chunk.text for chunk in chunks)
    assert all(f"subject {n}." in combined for n in range(200))
    for previous, following in zip(chunks, chunks[1:], strict=False):
        first_sentence = following.text.split(". ")[0]
        assert first_sentence in previous.text


def test_chunks_never_span_pages():
    pages = [Page(4, "End of page four."), Page(5, "Start of page five.")]
    assert PDFProcessor().create_chunks(pages) == [
        Chunk("End of page four.", 4),
        Chunk("Start of page five.", 5),
    ]


def test_no_pages_give_no_chunks():
    assert PDFProcessor().create_chunks([]) == []


def test_invalid_overlap_is_rejected():
    with pytest.raises(ValueError, match="chunk_overlap"):
        PDFProcessor(100, 80)
