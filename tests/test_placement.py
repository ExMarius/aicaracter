"""Geometria cutiei: centrata, in ecran, niciodata peste numele vorbitorului."""

from ro_subs.placement import place_box


def _overlaps(a, b):
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def test_box_is_above_text_and_centered():
    text = (400, 900, 1200, 940)
    x, y = place_box(text, 500, 60, 1920, 1080)
    assert y + 60 <= 900  # deasupra textului
    assert abs((x + 250) - 800) <= 2  # centrata pe text


def test_box_never_covers_speaker_name():
    # exact cazul din poza: numele "Chagin" sta lipit deasupra randului
    text = (154, 800, 1123, 846)
    name = (828, 780, 952, 801)  # numele vorbitorului, chiar deasupra textului
    x, y = place_box(text, 900, 70, 1920, 1080, speaker_rect=name)
    assert not _overlaps((x, y, x + 900, y + 70), name), (x, y)


def test_box_stays_on_screen_when_text_is_at_top():
    text = (100, 30, 800, 60)
    x, y = place_box(text, 700, 80, 1920, 1080)
    assert 0 <= x and x + 700 <= 1920
    assert y >= 0 and y + 80 <= 1080


def test_name_in_top_corner_does_not_push_box_offscreen():
    text = (20, 80, 700, 110)
    name = (10, 60, 120, 79)
    x, y = place_box(text, 680, 70, 1920, 1080, speaker_rect=name)
    assert x >= 0 and y >= 0 and x + 680 <= 1920 and y + 70 <= 1080


def test_fast_mode_latency_budget():
    """Viteza: un rand oprit din scris e tradus in ~0.4s, niciodata peste 1s."""
    import time

    from ro_subs.pipeline import LineStabilizer

    class G:
        def __init__(self, text, bbox):
            self.text, self.bbox = text, bbox

    st = LineStabilizer()  # implicit = modul rapid
    b = (300, 800, 900, 830)
    t = "un rand fara punct la final"
    assert st.filter([G(t, b)])[0] == []
    time.sleep(0.45)
    assert st.filter([G(t, b)])[0], "randul oprit din scris trebuia tradus in 0.45s"


def test_reserved_name_space_keeps_box_above_undetected_name():
    """Numele galben pe care OCR-ul nu-l vede: cutia sta oricum deasupra lui.

    Geometria din poza utilizatorului: dialogul incepe la y=179, numele
    'Luke' ocupa y=95..130 (deasupra, cu spatiu intre el si dialog).
    """
    text = (161, 179, 1384, 271)
    name = (1000, 95, 1140, 130)  # nedetectat de OCR, dar real pe ecran
    line_h = 48
    x, y = place_box(text, 860, 52, 1556, 351, name_space=int(line_h * 2.2))
    assert not _overlaps((x, y, x + 860, y + 52), name), (x, y)
    assert y + 52 <= 95, "cutia trebuie sa fie complet deasupra numelui"


def test_name_space_does_not_push_box_offscreen():
    text = (100, 60, 800, 110)
    x, y = place_box(text, 700, 60, 1920, 1080, name_space=110)
    assert y >= 0 and y + 60 <= 1080
