"""Teste pentru pipeline-ul de subtitrari (ruleaza fara internet, pe captura demo)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ro_subs.glossary import postprocess, protect_terms, restore_terms  # noqa: E402
from ro_subs.ocr import OcrLine  # noqa: E402
from ro_subs.pipeline import build_groups  # noqa: E402
from ro_subs.textutil import clean_line, is_noise, join_lines, similarity  # noqa: E402

DEMO_IMAGE = ROOT / "tests" / "fixtures" / "genshin_dialog.png"


# ---------------------------------------------------------------- text utils
def test_clean_line_normalizes_spaces():
    assert clean_line("  It   is   fine. \n") == "It is fine."


@pytest.mark.parametrize("text", ["UID:788256219", "uid 123", "1.2.3", "xx"])
def test_is_noise_filters_ui_junk(text):
    assert is_noise(text)


def test_join_lines_hyphenation():
    assert join_lines(["well-", "known"]) == "wellknown"
    assert join_lines(["It is", "fine."]) == "It is fine."


def test_similarity():
    assert similarity("Hello world", "hello   world") == 1.0
    assert similarity("Hello world", "Goodbye world") < 0.7


# ------------------------------------------------------------------ glossary
def test_protect_and_restore_names():
    text = "The Pyro Gnosis belongs to Anastasya in Snezhnaya."
    protected, mapping = protect_terms(text)
    assert "Anastasya" not in protected
    assert "Pyro" not in protected
    restored = restore_terms(protected, mapping)
    assert restored == text


def test_postprocess_fixes_gnosis():
    assert "Gnosis" in postprocess("Gnoza Pyro.")


# ---------------------------------------------------------------- grouping
def _line(text: str, y: int, h: int = 34, x: int = 360) -> OcrLine:
    return OcrLine(text, 0.99, x, y, x + 1180, y + h)


def test_build_groups_merges_two_line_dialog_and_speaker():
    lines = [
        _line("The Pyro Gnosis...", 700, 33, 1317),
        _line("I... um...", 740, 33, 1317),
        _line("Anastasya", 818, 34, 883),
        _line("It is the only one of the seven Gnoses whose whereabouts are unknown. And reportedly,", 863),
        _line("you were the last to see it.", 897),
        _line("UID:788256219", 1050, 27, 1687),
    ]
    groups = build_groups(lines, 1080)
    texts = [g.text for g in groups]
    assert not any("UID" in t for t in texts)
    assert any(g.speaker == "Anastasya" for g in groups), texts


# -------------------------------------------------------------------- OCR
@pytest.mark.skipif(not DEMO_IMAGE.exists(), reason="captura demo lipseste")
def test_ocr_reads_demo_dialog():
    from ro_subs.ocr import OcrEngine

    engine = OcrEngine()
    lines = engine.read(str(DEMO_IMAGE))
    joined = " ".join(line.text for line in lines)
    assert "Gnosis" in joined
    assert "Anastasya" in joined


def test_pipeline_translates_new_groups_concurrently():
    """Noile cereri de retea ruleaza simultan, nu una dupa alta."""
    import threading

    from ro_subs.pipeline import Pipeline, TextGroup
    from ro_subs.translator import Translator

    worker_count = 4
    barrier = threading.Barrier(worker_count)

    class ParallelTranslator(Translator):
        def __init__(self):
            self.active = 0
            self.max_active = 0
            self.lock = threading.Lock()

        def _cache_get(self, key):
            return None

        def translate(self, text, source=None, target=None):
            with self.lock:
                self.active += 1
                self.max_active = max(self.max_active, self.active)
            try:
                barrier.wait(timeout=1.5)
            finally:
                with self.lock:
                    self.active -= 1
            return "RO: " + text

    groups = [
        TextGroup(
            lines=[],
            text=f"A complete dialogue sentence number {i}.",
            bbox=(100, 100 + i * 50, 800, 140 + i * 50),
        )
        for i in range(worker_count)
    ]
    translator = ParallelTranslator()
    blocks = Pipeline(
        translator, max_groups=worker_count, max_new_per_frame=worker_count
    ).blocks_for(groups)

    assert translator.max_active == worker_count
    assert [block.translation for block in blocks] == [
        "RO: " + group.text for group in groups
    ]


def test_pipeline_restores_glossary_terms_from_cache():
    """Raspunsurile cache-uite primesc aceeasi restaurare ca cele noi."""
    from ro_subs.glossary import protect_terms
    from ro_subs.pipeline import Pipeline, TextGroup

    source = "The Gnosis is here."
    _, mapping = protect_terms(source)
    token = next(token for token, term in mapping.items() if term == "Gnosis")

    class CachedTranslator:
        def _cache_get(self, key):
            return "The " + token + " is here."

        def translate(self, text):
            raise AssertionError("cache hit must not call the translator")

    group = TextGroup(
        lines=[], text=source, bbox=(100, 100, 800, 140)
    )
    block = Pipeline(CachedTranslator()).blocks_for([group])[0]
    assert block.translation == "The Gnosis is here."


def test_pipeline_deduplicates_identical_new_dialogue_in_one_frame():
    """Doua blocuri identice folosesc o singura cerere de traducere."""
    from ro_subs.pipeline import Pipeline, TextGroup
    from ro_subs.translator import Translator

    class CountingTranslator(Translator):
        def __init__(self):
            self.calls = []

        def _cache_get(self, key):
            return None

        def translate(self, text, source=None, target=None):
            self.calls.append(text)
            return "RO: " + text

    text = "This complete dialogue line is repeated."
    groups = [
        TextGroup(lines=[], text=text, bbox=(100, 100, 700, 140)),
        TextGroup(lines=[], text=text, bbox=(100, 300, 700, 340)),
    ]
    translator = CountingTranslator()
    blocks = Pipeline(
        translator, max_groups=2, max_new_per_frame=2
    ).blocks_for(groups)

    assert translator.calls == [text]
    assert len(blocks) == 2
    assert [block.translation for block in blocks] == ["RO: " + text] * 2
