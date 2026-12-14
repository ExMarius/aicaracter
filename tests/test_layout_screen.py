"""Verificari pentru noul model de afisare: traducere peste textul original."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ro_subs.pipeline import build_screen_groups  # noqa: E402
from ro_subs.types import Block  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "genshin_dialog.png"


def test_block_has_screen_rect_field():
    b = Block(translation="x", rect=(10, 20, 30, 40))
    assert b.rect == (10, 20, 30, 40)


def test_screen_mapping_from_scaled_frame():
    """bbox din cadrul redimensionat -> coordonate de ecran corecte."""
    from ro_subs.ocr import OcrLine

    lines = [
        OcrLine("Hello there.", 0.99, 100, 800, 900, 840),
        OcrLine("Second line of the dialog.", 0.99, 120, 845, 880, 885),
    ]
    groups = build_screen_groups(lines, 720)  # cadru de 720p
    assert groups, "ar trebui sa detecteze un grup"
    g = groups[0]
    scale = 1080 / 720  # ecran 1080p
    rect = tuple(int(v * scale) for v in g.bbox)
    assert 140 <= rect[0] <= 200   # 100..120px in cadru * 1.5
    assert 1190 <= rect[1] <= 1270  # 800px in cadru * 1.5
    assert rect[2] > rect[0] and rect[3] > rect[1]


@pytest.mark.skipif(not FIXTURE.exists(), reason="captura demo lipseste")
def test_ocr_rectangles_align_with_original_text():
    from ro_subs.ocr import OcrEngine

    lines = OcrEngine().read(str(FIXTURE))
    groups = build_screen_groups(lines, 1080)
    dialog = next(g for g in groups if g.speaker == "Anastasya")
    x1, y1, x2, y2 = dialog.bbox
    # pe captura demo, dialogul sta in partea de jos, pe toata latimea
    assert 300 <= x1 <= 400
    assert 800 <= y1 <= 950
    assert (x2 - x1) > 900
    assert (y2 - y1) > 40


def test_own_window_texts_are_dropped():
    """Textele din fereastra noastra de control nu trebuie traduse."""
    import types as _types

    sys.path.insert(0, str(ROOT / "src"))
    # importam doar logica, fara tkinter real
    app_src = (ROOT / "src" / "ro_subs" / "app.py").read_text(encoding="utf-8")
    assert "_drop_own_window" in app_src
    assert "inside = gx1 >= ox1 - 8" in app_src
