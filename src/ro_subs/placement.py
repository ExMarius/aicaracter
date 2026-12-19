"""Unde cade cutia de traducere: geometrie pura, testabila fara GUI.

Reguli (in ordinea importantei):
  1. cutia sta centrata orizontal pe textul original si deasupra lui;
  2. ramane in interiorul ecranului;
  3. NU acopera numele vorbitorului ("Chagin", "Paimon") - daca ar face-o,
     se muta deasupra numelui, apoi sub el, apoi lateral.
  4. numele e text galben mic pe care OCR-ul il rateaza des: deasupra unui
     dialog rezervam oricum spatiu pentru el (name_space), ca sa nu-l acoperim
     nici cand nu e detectat.
"""

from __future__ import annotations

Rect = tuple[int, int, int, int]


def _overlaps(a: Rect, b: Rect) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def place_box(
    text_rect: Rect,
    box_w: int,
    box_h: int,
    screen_w: int,
    screen_h: int,
    speaker_rect: Rect | None = None,
    gap: int = 2,
    name_space: int = 0,
) -> tuple[int, int]:
    """Intoarce (x, y) pentru cutia de traducere, in coordonate de ecran.

    name_space: spatiu rezervat deasupra textului pentru numele vorbitorului
    (chiar daca OCR-ul nu l-a detectat).
    """
    x1, y1, x2, y2 = text_rect
    x = (x1 + x2) // 2 - box_w // 2
    x = max(2, min(x, screen_w - box_w - 2))
    y = y1 - box_h - gap - name_space
    if y < 2:  # nu incape deasupra: o asezam peste text
        y = min(y1 - gap, screen_h - box_h - 2)
    y = max(2, min(y, screen_h - box_h - 2))

    if not speaker_rect:
        return x, y

    nx1, ny1, nx2, ny2 = speaker_rect
    # suprapunere? (cutia vs nume)
    for _ in range(3):
        if not _overlaps((x, y, x + box_w, y + box_h), (nx1, ny1, nx2, ny2)):
            return x, y
        # 1) deasupra numelui
        up = ny1 - box_h - gap
        if up >= 2:
            y = up
            continue
        # 2) sub nume
        down = ny2 + gap
        if down + box_h <= screen_h - 2:
            y = down
            continue
        # 3) lateral: la dreapta numelui, pe acelasi rand
        right = nx2 + 6
        if right + box_w <= screen_w - 2:
            return right, max(2, min(y, screen_h - box_h - 2))
        left = nx1 - box_w - 6
        return max(2, left), max(2, min(y, screen_h - box_h - 2))
    return x, y
