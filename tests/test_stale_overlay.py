"""Regressions for clearing stale subtitles without flickering a live line."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ro_subs.pipeline import (  # noqa: E402
    AsyncTranslator,
    EmptyTextDebounce,
    TextGroup,
    matching_source_blocks,
)
from ro_subs.types import Block  # noqa: E402


RECT = (300, 800, 1000, 850)


def _block(original: str) -> Block:
    return Block(
        original=original,
        translation="Traducerea veche",
        rect=RECT,
        source_rect=RECT,
    )


def _group(text: str, rect=RECT) -> TextGroup:
    return TextGroup([], text, rect, source_rect=rect)


def test_same_source_prefix_keeps_translation_while_typewriter_finishes():
    """Un prefix al aceleiasi replici nu trebuie sa stearga traducerea valida."""
    block = _block("The answer is hidden beneath the ancient ruins.")
    partial = _group("The answer is hidden beneath")

    assert matching_source_blocks([block], [partial]) == [block]


def test_new_dialogue_in_the_same_slot_drops_the_old_translation():
    """Un rand nou nu trebuie tinut ascuns in spatele traducerii precedente."""
    block = _block("The answer is hidden beneath the ancient ruins.")
    next_line = _group("A stranger has already arrived at the harbor.")

    assert matching_source_blocks([block], [next_line]) == []


def test_short_complete_line_is_not_mistaken_for_a_typewriter_prefix():
    block = _block("I will ask the guide to wait by the gate.")
    next_line = _group("I will.")

    assert matching_source_blocks([block], [next_line]) == []


def test_a_brief_ocr_miss_is_debounced_but_disappearance_expires():
    timer = EmptyTextDebounce(grace=1.0)

    assert not timer.observe(True, now=10.0)
    assert not timer.observe(False, now=10.1)
    assert not timer.expired(now=10.9)
    assert timer.expired(now=11.1)

    # Textul reapare si incepe un nou interval doar la urmatoarea absenta.
    assert not timer.observe(True, now=11.2)
    assert not timer.expired(now=20.0)


def test_app_wires_source_reconciliation_and_empty_timeout_into_live_loops():
    source = (ROOT / "src" / "ro_subs" / "app.py").read_text(encoding="utf-8")
    process_loop = source.split("def _process_loop")[1].split("def _debug_dump_once")[0]
    tick = source.split("def _tick")[1].split("def _ensure_capturer")[0]
    fallback = source.split("def _draw_fallback")[1].split("def _log_placement")[0]

    assert "self._reconcile_blocks_with_ocr(groups_all)" in process_loop
    assert "self._empty_text.observe(bool(groups_all))" in process_loop
    assert "self._empty_text.expired" in tick
    assert "self._clear_overlay_blocks()" in tick
    assert "self._last_blocks" in fallback
    assert "same_scene(self._last_blocks, blocks)" in fallback
    assert "_no_text_rounds" not in process_loop + tick


def test_new_async_scene_does_not_retain_the_previous_scene_cache():
    published = threading.Event()

    class ScenePipeline:
        def blocks_for(self, groups, on_partial=None):
            if not groups:
                return []
            return [Block(original=groups[0].text, translation="RO", rect=RECT)]

    def on_blocks(blocks):
        if blocks:
            published.set()

    translator = AsyncTranslator(ScenePipeline(), on_blocks)
    try:
        translator.submit([_group("The first line.")])
        assert published.wait(timeout=2)
        assert translator.last_blocks[0].original == "The first line."

        # Chiar inainte ca cadrul gol sa fie procesat, fallback-ul nu mai are
        # voie sa citeasca blocurile scenei precedente din cache.
        translator.submit([])
        assert translator.last_blocks == []
    finally:
        translator.stop()
        translator._thread.join(timeout=2)
        translator._scene_executor.shutdown(wait=True, cancel_futures=True)
