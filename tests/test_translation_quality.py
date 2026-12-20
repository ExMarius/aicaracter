"""Regresii offline pentru traduceri complicate si pozitionarea exacta."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ro_subs.config import Config
from ro_subs.glossary import postprocess, protect_terms, restore_terms
from ro_subs.ocr import OcrLine
from ro_subs.pipeline import AsyncTranslator, Pipeline, TextGroup, build_screen_groups, same_scene
from ro_subs.placement import map_rect_to_screen, place_in_place_box
from ro_subs.theme import (
    FG_TRANSLATION,
    PANEL_BG_DEFAULT,
    TRANSPARENT_KEY,
    normalize_panel_bg,
)
from ro_subs.translator import Translator


def _tokens_for(mapping: dict[str, str]) -> dict[str, str]:
    return {term: token for token, term in mapping.items()}


def test_complicated_quoted_translation_restores_possessives_and_game_names():
    source = "“The Traveler’s claim about Khaenri'ah's Gnosis—true, or not?!”"
    protected, mapping = protect_terms(source)
    terms = _tokens_for(mapping)

    assert terms["Traveler’s"] in protected
    assert terms["Khaenri'ah's"] in protected
    assert terms["Gnosis"] in protected

    traveler = terms["Traveler’s"]
    khaenriah = terms["Khaenri'ah's"]
    gnosis = terms["Gnosis"]
    response = (
        f"„Afirmația lui {traveler} despre {khaenriah}: "
        f"{gnosis}—adevărată sau nu?!”"
    )

    class FakeTranslator:
        received = None

        def translate(self, text):
            self.received = text
            return response

    tr = FakeTranslator()
    result = Pipeline(tr).translate_group(source)

    assert tr.received == protected
    assert result == (
        "„Afirmația lui Traveler’s despre Khaenri'ah's: "
        "Gnosis—adevărată sau nu?!”"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  „Da , sigur ! ”  ", "„Da, sigur!”"),
        ("( „Nu ... încă ? ” )", "(„Nu ... încă?”)"),
        ("«Adevărat ; însă , de ce ? »", "«Adevărat; însă, de ce?»"),
        ("El a spus :  „Mâine — poate ! ”", "El a spus: „Mâine — poate!”"),
        ("  Acum   ...   sau niciodată !  ", "Acum ... sau niciodată!"),
    ],
)
def test_romanian_punctuation_spacing(raw: str, expected: str):
    assert postprocess(raw) == expected


def test_protected_names_and_numbers_survive_a_dense_game_line():
    source = (
        "At 07:30 on 2026-12-14, spend 1,234.50 Mora—no more than 100%; "
        "the Harbingers’ plan still mentions Gnoses..."
    )
    protected, mapping = protect_terms(source)
    terms = _tokens_for(mapping)

    assert terms["Mora"] in protected
    assert terms["Harbingers’"] in protected
    assert terms["Gnoses"] in protected
    assert "07:30" in protected and "2026-12-14" in protected
    assert "1,234.50" in protected and "100%" in protected

    translated = (
        f"La 07:30, pe 14.12.2026, cheltuie 1.234,50 {terms['Mora']}—"
        f"cel mult 100%; planul {terms['Harbingers’']} încă menționează "
        f"{terms['Gnoses']}..."
    )
    restored = postprocess(restore_terms(translated, mapping))
    assert restored == (
        "La 07:30, pe 14.12.2026, cheltuie 1.234,50 Mora—"
        "cel mult 100%; planul Harbingers’ încă menționează Gnozi..."
    )


def test_multiline_ocr_join_keeps_dialogue_punctuation_and_hyphenation():
    from ro_subs.textutil import join_lines

    assert join_lines(
        ["The well-", "known Harbingers said,", "‘Not yet...!’"]
    ) == "The wellknown Harbingers said, 'Not yet...!'"


def test_in_place_source_rect_excludes_detected_speaker_name():
    lines = [
        OcrLine("Luke", 0.99, 680, 140, 780, 170),
        OcrLine("Renova said the Heavenly Principles will awaken.", 0.99, 160, 178, 1380, 230),
    ]
    group = build_screen_groups(lines, frame_height=351)[0]

    assert group.speaker == "Luke"
    assert group.bbox == (160, 140, 1380, 230)  # full grouping/layout rectangle
    assert group.source_rect == (160, 178, 1380, 230)  # English only, no speaker
    block = Pipeline(type("NoNet", (), {"_cache_get": lambda *_: None,
                                         "translate": lambda *_: "Traducere."})()).blocks_for([group])[0]
    assert block.source_rect == group.source_rect
    assert block.speaker_rect is None or block.speaker_rect == group.speaker_rect


def test_in_place_box_covers_source_without_covering_speaker_or_leaving_screen():
    source = (160, 178, 1380, 230)
    speaker = (680, 140, 780, 170)
    x, y = place_in_place_box(source, 1220, 60, 1556, 351, speaker_rect=speaker)
    box = (x, y, x + 1220, y + 60)

    assert (x, y) == (160, 178)
    assert box[0] <= source[0] and box[2] >= source[2]
    assert box[1] <= source[1] and box[3] >= source[3]
    assert box[3] <= 351
    assert box[1] >= speaker[3]


def test_source_and_speaker_rects_are_mapped_to_physical_screen_coordinates():
    assert map_rect_to_screen((10, 20, 100, 200), -1920, 40, 1.5, 2.0) == (
        -1905,
        80,
        -1770,
        440,
    )


def test_translator_redraw_key_tracks_real_moves_but_ignores_ocr_jitter():
    first = TextGroup(lines=[], text="Same line.", bbox=(100, 100, 600, 150))
    jitter = TextGroup(lines=[], text="Same line.", bbox=(103, 98, 604, 151))
    moved = TextGroup(lines=[], text="Same line.", bbox=(140, 100, 640, 150))

    first_key = AsyncTranslator._groups_key([first], (1920, 1080, "monitor"))
    jitter_key = AsyncTranslator._groups_key([jitter], (1920, 1080, "monitor"))
    moved_key = AsyncTranslator._groups_key([moved], (1920, 1080, "monitor"))

    assert first_key == jitter_key
    assert first_key != moved_key


def test_same_scene_requires_same_location_not_just_same_translation():
    from ro_subs.types import Block

    old = Block(translation="Aceeasi replica.", rect=(100, 200, 700, 260))
    slight_ocr_shift = Block(translation="Aceeasi replica.", rect=(106, 204, 706, 264))
    moved = Block(translation="Aceeasi replica.", rect=(180, 300, 780, 360))

    assert same_scene([old], [slight_ocr_shift])
    assert not same_scene([old], [moved])


def test_in_place_theme_uses_black_text_on_opaque_light_panel():
    defaults = Config(show_original=True)
    assert defaults.panel_mode == "in-place"
    assert defaults.show_original is False
    assert defaults.panel_bg == PANEL_BG_DEFAULT
    assert FG_TRANSLATION.lower() in {"#000000", "#111111", "#101010"}
    assert PANEL_BG_DEFAULT.lower() != TRANSPARENT_KEY.lower()
    assert normalize_panel_bg("#0b0b10") == PANEL_BG_DEFAULT
    assert normalize_panel_bg("#fff5d9") == PANEL_BG_DEFAULT
    assert normalize_panel_bg("#d9ecff") == "#d9ecff"
    assert PANEL_BG_DEFAULT.startswith("#") and len(PANEL_BG_DEFAULT) == 7


def test_opaque_translation_uses_capture_exclusion_and_exact_mask_fallback():
    root = Path(__file__).resolve().parents[1]
    overlay = (root / "src/ro_subs/overlay.py").read_text(encoding="utf-8")
    app = (root / "src/ro_subs/app.py").read_text(encoding="utf-8")

    assert "fill=self.panel_bg" in overlay
    assert "WDA_EXCLUDEFROMCAPTURE" in overlay
    assert "self.last_boxes.append(rect)" in overlay
    assert "self._drawn_rects = list(self.overlay.last_boxes)" in app
    assert "self.overlay.capture_excluded" in app
    assert "self.overlay.visible and self._drawn_rects and not self.overlay.capture_excluded" in app
    assert "frame[y1:y2, x1:x2] = 0" in app


def test_old_config_is_migrated_to_single_opaque_translation(tmp_path):
    path = tmp_path / "old-config.json"
    path.write_text(
        json.dumps(
            {
                "panel_mode": "overlay",
                "panel_bg": "#0b0b10",
                "show_original": True,
                "font_size": 18,
            }
        ),
        encoding="utf-8",
    )
    config = Config.load(path)
    assert config.panel_mode == "in-place"
    assert config.panel_bg == PANEL_BG_DEFAULT
    assert config.show_original is False
    assert config.font_size == 18


def test_translator_combines_mocked_google_segments_without_network(tmp_path, monkeypatch):
    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"sentences": [{"trans": "„Da,"}, {"trans": " sigur!”"}]}

    class Session:
        calls = []

        def get(self, url, *, params, timeout):
            self.calls.append((url, params, timeout))
            return Response()

    translator = Translator(cache_path=tmp_path / "cache.sqlite", delay=0)
    session = Session()
    monkeypatch.setattr(translator, "_session", lambda: session)
    try:
        result = translator.translate("Are you sure?!")
    finally:
        translator.close()

    assert result == "„Da, sigur!”"
    assert session.calls[0][1]["q"] == "Are you sure?!"
    assert session.calls[0][1]["sl"] == "en"
    assert session.calls[0][1]["tl"] == "ro"


def test_parallel_cache_access_is_safe(tmp_path):
    translator = Translator(cache_path=tmp_path / "parallel.sqlite", delay=0)
    try:
        def write_and_read(i: int) -> str | None:
            key = f"key-{i}"
            value = f"valoare-{i}"
            translator._cache_put(key, key, value)
            return translator._cache_get(key)

        with ThreadPoolExecutor(max_workers=8) as pool:
            values = list(pool.map(write_and_read, range(80)))
        assert values == [f"valoare-{i}" for i in range(80)]
    finally:
        translator.close()
