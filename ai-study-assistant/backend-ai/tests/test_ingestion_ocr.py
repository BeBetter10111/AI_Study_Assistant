"""Test the OCR fallback in ingestion.py — uses REAL tesseract (no mock),
because this is exactly the part most likely to break silently (changed thresholds, changed pytesseract API,
missing tesseract-ocr binary on the CI/production machine) which a mock would
never catch. The CI workflow (ci.yml) installs tesseract-ocr +
tesseract-ocr-vie via apt before running this test suite.
"""
import docx
import fitz
import pytesseract
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches

from app.rag.ingestion import extract_text


def _make_text_image(path: str, text: str) -> None:
    image = Image.new("RGB", (600, 100), color="white")
    draw = ImageDraw.Draw(image)
    draw.text((10, 30), text, fill="black")
    image.save(path)


def test_pdf_with_real_text_layer_skips_ocr(tmp_path):
    pdf_path = tmp_path / "text.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), "Dinh luat 2 Newton: F = m * a")
    doc.save(str(pdf_path))
    doc.close()

    result = extract_text(str(pdf_path), "application/pdf")
    assert "Newton" in result


def test_pdf_with_no_text_layer_falls_back_to_ocr(tmp_path):
    image_path = tmp_path / "source.png"
    _make_text_image(str(image_path), "Cong thuc hoa hoc NaCl")

    pdf_path = tmp_path / "scanned.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(50, 50, 550, 150), filename=str(image_path))
    doc.save(str(pdf_path))
    doc.close()

    result = extract_text(str(pdf_path), "application/pdf")
    # Do not require 100% OCR accuracy (it depends on the font/image quality —
    # PIL's default bitmap font at small sizes may misread a few
    # characters, e.g. "hoa" -> "hea"). Just verify that the pipeline ACTUALLY
    # runs OCR and returns relevant content instead of an empty "final_text"
    # as it did before the fallback. "NaCl" has clear capitalization,
    # making it less likely to be misread than unaccented Vietnamese words.
    assert result.strip() != ""
    assert "nacl" in result.lower()


def test_docx_paragraph_and_embedded_image_both_extracted(tmp_path):
    image_path = tmp_path / "diagram.png"
    _make_text_image(str(image_path), "Luc ma sat")

    docx_path = tmp_path / "notes.docx"
    d = docx.Document()
    d.add_paragraph("Ly thuyet co hoc co ban")
    d.add_picture(str(image_path))
    d.save(str(docx_path))

    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    result = extract_text(str(docx_path), mime)

    assert "Ly thuyet co hoc co ban" in result
    assert result.strip() != "Ly thuyet co hoc co ban"  # OCR text must be present too.


def test_pptx_slide_text_and_embedded_image_both_extracted(tmp_path):
    image_path = tmp_path / "diagram.png"
    _make_text_image(str(image_path), "Dinh luat bao toan")

    pptx_path = tmp_path / "slides.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    textbox = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
    textbox.text_frame.text = "Vat ly dai cuong"
    slide.shapes.add_picture(str(image_path), Inches(1), Inches(2.5), width=Inches(5))
    prs.save(str(pptx_path))

    mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    result = extract_text(str(pptx_path), mime)

    assert "Vat ly dai cuong" in result
    assert result.strip() != "Vat ly dai cuong"  # OCR text must be present too.


def test_ocr_failure_degrades_gracefully_without_crashing(tmp_path, monkeypatch):
    """If the tesseract-ocr binary is not on the machine (missing OS
    install), the pipeline must not crash the whole document — it should return little/no
    OCR text, so worker/tasks.py handles it as "could not extract any
    content" (status=failed) instead of a confusing 500 error.
    """
    monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "/nonexistent/tesseract")

    image_path = tmp_path / "source.png"
    _make_text_image(str(image_path), "Bat ky noi dung gi")

    pdf_path = tmp_path / "scanned.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(50, 50, 550, 150), filename=str(image_path))
    doc.save(str(pdf_path))
    doc.close()

    # Do not raise an exception — this is the most important behavior to test.
    result = extract_text(str(pdf_path), "application/pdf")
    assert result == ""


def test_markdown_is_extracted_and_chunked(tmp_path):
    """.md is an allowed upload type; it must not fail the ingestion worker."""
    from app.rag.ingestion import extract_and_chunk

    md_path = tmp_path / "notes.md"
    md_path.write_text(
        "# OOP\nClasses are blueprints for objects in Java programs.\n"
        "```python\n# not a heading\n```\n"
        "## Inheritance\nA subclass extends a superclass and reuses behaviour.\n",
        encoding="utf-8",
    )
    # Browsers may send .md as text/markdown or application/octet-stream.
    for mime in ("text/markdown", "application/octet-stream"):
        chunks = extract_and_chunk(str(md_path), mime)
        assert chunks
        assert {c.section_title for c in chunks} >= {"OOP", "Inheritance"}
