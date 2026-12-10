"""STEM formula extraction: math-page detection, backend selection, fail-open behaviour."""
import httpx

from app.rag import formula_extraction as fx

PROSE = [("TimesNewRoman", "Hệ điều hành là phần mềm quản lý tài nguyên phần cứng và cung cấp dịch vụ.")]
MATH = [("CMMI10", "x"), ("CMSY10", "∑"), ("CMR10", "="), ("MathematicalPi", "∫")]


def test_prose_scores_low_and_math_scores_high():
    assert fx.math_score_from_spans(PROSE) < 0.15
    assert fx.math_score_from_spans(MATH) >= 0.15
    assert fx.math_score_from_spans([]) == 0.0


def test_unicode_math_symbols_raise_score():
    assert fx.math_score_from_spans([("Arial", "∑∫√≤≥ ±∞ α β")]) > 0.15


def test_split_paginated_markdown_and_fence_cleanup():
    pages = fx.split_paginated_markdown("\n\n{0}------------------------------------------------\n\nTrang 1 $x^2$\n\n{1}------------------------------------------------\n\nTrang 2\n")
    assert set(pages) == {0, 1} and "x^2" in pages[0]
    assert fx._clean_markdown("```markdown\n$$a^2+b^2=c^2$$\n```") == "$$a^2+b^2=c^2$$"


def test_get_extractor_off_by_default_and_unknown_backend(monkeypatch):
    monkeypatch.setattr(fx.settings, "stem_extraction_backend", "none")
    assert fx.get_extractor() is None
    monkeypatch.setattr(fx.settings, "stem_extraction_backend", "does-not-exist")
    assert fx.get_extractor() is None
    monkeypatch.setattr(fx.settings, "stem_extraction_backend", "vlm")
    assert isinstance(fx.get_extractor(), fx.VLMExtractor)


class _Fake:
    name = "fake"

    def __init__(self, out=None, boom=False):
        self.out, self.boom, self.asked = out or {}, boom, None

    def extract(self, file_path, page_indices):
        self.asked = list(page_indices)
        if self.boom:
            raise RuntimeError("backend down")
        return self.out


def test_extract_formula_pages_uses_detected_pages_and_filters_output(monkeypatch):
    monkeypatch.setattr(fx, "detect_math_pages", lambda path, threshold=None: [1, 3])
    monkeypatch.setattr(fx.settings, "stem_extract_all_pages", False)
    fake = _Fake({1: r"$\frac{a}{b}$", 3: "   ", 9: "out of range"})
    result = fx.extract_formula_pages("x.pdf", 5, extractor=fake)
    assert fake.asked == [1, 3]
    assert result == {1: r"$\frac{a}{b}$"}


def test_extract_formula_pages_fails_open(monkeypatch):
    monkeypatch.setattr(fx, "detect_math_pages", lambda path, threshold=None: [0])
    assert fx.extract_formula_pages("x.pdf", 2, extractor=_Fake(boom=True)) == {}
    monkeypatch.setattr(fx.settings, "stem_extraction_backend", "none")
    assert fx.extract_formula_pages("x.pdf", 2) == {}


def test_vlm_page_cap(monkeypatch):
    monkeypatch.setattr(fx, "detect_math_pages", lambda path, threshold=None: list(range(10)))
    monkeypatch.setattr(fx.settings, "vlm_max_pages", 3)
    fake = _Fake({0: "a"})
    fx.extract_formula_pages("x.pdf", 10, extractor=fake)
    assert fake.asked == [0, 1, 2]


def test_vlm_keeps_converted_pages_and_stops_after_consecutive_timeouts(tmp_path, monkeypatch):
    import fitz

    path = tmp_path / "pages.pdf"
    with fitz.open() as doc:
        for _ in range(5):
            doc.new_page(width=72, height=72)
        doc.save(str(path))

    transcriptions = iter([None, "Converted text", None, None, "Page should use OCR text"])
    calls = []

    def transcribe(_png):
        text = next(transcriptions)
        calls.append(text)
        if text is None:
            raise httpx.ReadTimeout("model took too long")
        return text

    extractor = fx.VLMExtractor()
    monkeypatch.setattr(extractor, "transcribe_png", transcribe)
    assert extractor.extract(str(path), range(5)) == {1: "Converted text"}
    assert calls == [None, "Converted text", None, None]


# --- Figure pages (pictures / diagrams described by the VLM) ---
def _pdf_with_figures(tmp_path):
    import fitz

    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Chỉ có chữ, không có hình.")
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), 0)
    pix.clear_with(200)
    big = doc.new_page()
    big.insert_text((72, 72), "Quan sát hình bên và trả lời câu hỏi.")
    big.insert_image(fitz.Rect(72, 100, 372, 400), pixmap=pix)
    icon = doc.new_page()
    icon.insert_image(fitz.Rect(10, 10, 20, 20), pixmap=pix)  # tiny decorative icon
    path = tmp_path / "figures.pdf"
    doc.save(str(path))
    doc.close()
    return str(path)


def test_detect_figure_pages_ignores_text_only_and_tiny_icons(tmp_path):
    assert fx.detect_figure_pages(_pdf_with_figures(tmp_path), threshold=0.05) == [1]


class _FakeVLM(_Fake):
    describes_images = True


def test_vlm_backend_also_gets_figure_pages(monkeypatch):
    monkeypatch.setattr(fx.settings, "stem_extract_all_pages", False)
    monkeypatch.setattr(fx.settings, "stem_include_image_pages", True)
    monkeypatch.setattr(fx, "detect_math_pages", lambda path, threshold=None: [3])
    monkeypatch.setattr(fx, "detect_figure_pages", lambda path, threshold=None: [0, 3])
    vlm = _FakeVLM({0: "[Hình: 3 quả táo đỏ]"})
    assert fx.extract_formula_pages("x.pdf", 5, extractor=vlm) == {0: "[Hình: 3 quả táo đỏ]"}
    assert vlm.asked == [0, 3]
    # Text-only backends (marker/nougat) never receive figure pages.
    plain = _Fake()
    fx.extract_formula_pages("x.pdf", 5, extractor=plain)
    assert plain.asked == [3]
    # Switch off.
    monkeypatch.setattr(fx.settings, "stem_include_image_pages", False)
    vlm = _FakeVLM()
    fx.extract_formula_pages("x.pdf", 5, extractor=vlm)
    assert vlm.asked == [3]


def test_vlm_prompt_asks_for_figure_descriptions_and_ollama_ctx(monkeypatch):
    assert "[Hình:" in fx.VLM_PROMPT and "COUNT" in fx.VLM_PROMPT
    monkeypatch.setattr(fx.settings, "vlm_num_ctx", 8192)
    _, payload, _ = fx.VLMExtractor(provider="ollama", base_url="http://x").\
        _request("aGk=")
    assert payload["options"]["num_ctx"] == 8192
