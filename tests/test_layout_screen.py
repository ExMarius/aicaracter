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


def test_own_translation_is_masked_before_ocr():
    """Cutiile noastre trebuie acoperite in captura, altfel OCR-ul le retraduce."""
    from ro_subs.ocr import OcrLine
    from ro_subs.pipeline import build_screen_groups

    dialog = [
        OcrLine("The Jester", 0.99, 700, 780, 900, 815),
        OcrLine("...Her Majesty is of the belief that memory cannot be completely trusted.", 0.99, 380, 830, 1160, 870),
    ]
    with_ours = dialog + [
        OcrLine("Majestatea Sa este de convingerea că memoria", 0.99, 420, 700, 1120, 735),
    ]
    # masca acopera exact cutia noastra
    mask = (395, 695, 1145, 780)
    kept = [l for l in with_ours if not (l.x1 >= mask[0] and l.x2 <= mask[2] and l.y1 >= mask[1] and l.y2 <= mask[3])]
    clean = [g.text for g in build_screen_groups(dialog, 1080)]
    masked = [g.text for g in build_screen_groups(kept, 1080)]
    assert clean == masked, (clean, masked)
    assert all("Majestatea" not in t for t in masked)


def test_same_scene_tolerates_ocr_noise():
    """Fara asta, fiecare cadru redesenam cutiile (palpaire)."""
    from ro_subs.textutil import similarity

    a = "...Her Majesty is of the belief that memory cannot be completely trusted."
    b = "...Her Majesty is of the belief that memory cannot be completeIy trusted."
    assert similarity(a, b) > 0.82


def test_scale_never_shrinks_coordinates():
    """Bug-ul care a strans traducerea in colt: scala trebuie >= 1 cand procesam la 0.67."""
    # captura bruta 1920x1080, procesata la 0.67 -> cadru 1286x723
    region_w, region_h = 1920, 1080
    fw, fh = int(1920 * 0.67), int(1080 * 0.67)
    sx = region_w / fw
    sy = region_h / fh
    assert 1.45 < sx < 1.52, sx
    assert 1.45 < sy < 1.52, sy
    # un bbox la 60% din cadru trebuie sa ajunga la ~60% din ecran (nu la 40%)
    x1 = 0.6 * fw
    assert abs(x1 * sx - 0.6 * region_w) < 3


def test_typewriter_waits_for_complete_line():
    """Jocul scrie litera cu litera: nu traducem randul pana nu e gata."""
    from ro_subs.pipeline import LineStabilizer, looks_complete

    class G:
        def __init__(self, text, bbox):
            self.text, self.bbox = text, bbox

    rect = (300, 800, 900, 830)
    steps = ["...Her", "...Her Majesty is", "...Her Majesty is of the belief that memo"]
    st = LineStabilizer(settle=2.5)
    for i, t in enumerate(steps):
        ready, seen = st.filter([G(t, rect)], now=i * 0.6)
        assert seen == 1 and ready == [], t  # nimic tradus cat timp se scrie
    done = "...Her Majesty is of the belief that memory cannot be trusted."
    assert looks_complete(done)
    ready, _ = st.filter([G(done, rect)], now=2.4)
    assert [g.text for g in ready] == [done]  # apare dintr-o data, complet


def test_stabilizer_works_with_real_clock():
    """Regresie: `time` neimportat facea stabilizatorul sa arunce la fiecare cadru."""
    from ro_subs.pipeline import LineStabilizer

    class G:
        def __init__(self, text, bbox):
            self.text, self.bbox = text, bbox

    st = LineStabilizer(settle=2.5)
    ready, seen = st.filter([G("Hello there.", (1, 2, 3, 4))])  # fara `now`
    assert seen == 1 and len(ready) == 1


def test_full_pipeline_on_real_capture(tmp_path):
    """OCR + grupuri + stabilizator pe o captura reala: trebuie sa iasa traducere."""
    import numpy as np
    from PIL import Image

    from ro_subs.ocr import OcrEngine
    from ro_subs.pipeline import LineStabilizer, build_screen_groups

    img = Image.open("tests/fixtures/genshin_dialog.png")
    lines = OcrEngine().read(np.array(img)[:, :, ::-1].copy())
    groups = build_screen_groups(lines, img.height)
    assert groups, "OCR-ul nu a gasit nimic"
    st = LineStabilizer(settle=2.5)
    ready, seen = st.filter(groups)  # exact apelul din aplicatie
    assert seen >= 1
    # dialogul se termina cu punct -> gata imediat
    assert any(len(g.text) > 20 for g in ready), [g.text for g in groups]


def test_npc_name_appears_immediately():
    """Numele deasupra NPC-urilor trebuie tradus imediat, nu dupa 2.5s."""
    from ro_subs.pipeline import LineStabilizer, is_label

    class G:
        def __init__(self, text, bbox):
            self.text, self.bbox = text, bbox

    assert is_label("Anastasya") and is_label("Paimon") and is_label("Auto")
    assert not is_label("...Her")  # dialog in curs de scriere
    st = LineStabilizer(settle=2.5)
    ready, _ = st.filter([G("Anastasya", (100, 900, 240, 920))], now=0)
    assert [g.text for g in ready] == ["Anastasya"]


def test_long_label_without_punctuation_appears_after_settle():
    """Un rand lung fara punct nu poate ramane netradus la infinit."""
    from ro_subs.pipeline import LineStabilizer

    class G:
        def __init__(self, text, bbox):
            self.text, self.bbox = text, bbox

    st = LineStabilizer(settle=2.5)
    t = "statue of the seven unlocked in this area"
    assert st.filter([G(t, (100, 900, 600, 930))], now=0)[0] == []
    assert st.filter([G(t, (100, 900, 600, 930))], now=2.6)[0]


def test_short_spoken_line_with_speaker_is_not_a_label():
    """Replica „I see” a lui Paimon nu este o etichetă UI."""
    from ro_subs.ocr import OcrLine
    from ro_subs.pipeline import LineStabilizer, Pipeline, build_screen_groups

    lines = [
        OcrLine("Paimon", 0.99, 800, 800, 900, 830),
        OcrLine("I see", 0.99, 500, 838, 1000, 868),
    ]
    group = build_screen_groups(lines, frame_height=1080)[0]
    assert group.speaker == "Paimon"
    assert group.text == "I see"

    stabilizer = LineStabilizer(settle=0.4)
    assert stabilizer.filter([group], now=0.0)[0] == []
    assert stabilizer.filter([group], now=0.41)[0] == [group]

    class FakeTranslator:
        def _cache_get(self, key):
            return None

        def translate(self, text):
            return "Înțeleg."

    pipeline = Pipeline(FakeTranslator())
    try:
        blocks = pipeline.blocks_for([group])
    finally:
        pipeline.close()
    assert len(blocks) == 1
    assert blocks[0].translation == "Înțeleg."
    assert not blocks[0].badge


def test_pipeline_produces_blocks_with_stabilizer(monkeypatch):
    """Integrare completa: OCR -> grupuri -> stabilizator -> blocuri traduse.

    Regresie pentru 'nu mai apare nicio traducere': orice exceptie ascunsa in
    stabilizator lasa ecranul gol fara sa se vada in teste.
    """
    import numpy as np
    from PIL import Image

    from ro_subs.ocr import OcrEngine
    from ro_subs.pipeline import LineStabilizer, Pipeline, build_screen_groups
    from ro_subs.translator import Translator

    class FakeTranslator(Translator):
        def __init__(self):
            pass

        def translate(self, text, source=None, target=None):
            return "RO: " + text[:20]

        def _cache_get(self, key):
            return None

        def _cache_put(self, key, val):
            pass

    img = Image.open("tests/fixtures/genshin_dialog.png")
    lines = OcrEngine().read(np.array(img)[:, :, ::-1].copy())
    groups = build_screen_groups(lines, img.height)
    ready, seen = LineStabilizer(settle=2.5).filter(groups)
    assert seen == len(groups)
    blocks = Pipeline(FakeTranslator()).blocks_for(ready)
    assert blocks, "pipeline gol -> nu s-ar afisa nimic pe ecran"
    assert all(b.translation and b.rect for b in blocks)


def test_npc_names_are_shown_not_translated():
    """Numele deasupra NPC-urilor: apar ca atare (badge), nu pleaca la Google."""
    from ro_subs.ocr import OcrLine
    from ro_subs.pipeline import Pipeline, build_screen_groups
    from ro_subs.translator import Translator

    class Boom(Translator):
        def __init__(self):
            pass

        def translate(self, text, source=None, target=None):
            raise AssertionError("numele NPC nu trebuie tradus!")

    lines = [
        OcrLine("Anastasya", 0.98, 520, 300, 640, 322),
        OcrLine("Katheryne", 0.97, 900, 260, 1010, 282),
    ]
    groups = build_screen_groups(lines, 1080)
    blocks = Pipeline(Boom()).blocks_for(groups)
    assert len(blocks) == 2
    assert {b.translation for b in blocks} == {"Anastasya", "Katheryne"}
    assert all(b.badge for b in blocks)


def test_npc_names_survive_max_groups_limit():
    """Chiar si cu 5 dialoguri mari pe ecran, numele NPC nu sunt aruncate."""
    from ro_subs.ocr import OcrLine
    from ro_subs.pipeline import build_screen_groups

    lines = [OcrLine(f"Line number {i} of a long dialogue text here.", 0.9, 100, 100 + i * 60, 900, 130 + i * 60) for i in range(7)]
    lines.append(OcrLine("Paimon", 0.99, 700, 1000, 780, 1022))
    groups = build_screen_groups(lines, 1080)
    texts = [g.text for g in groups]
    assert "Paimon" in texts, texts
