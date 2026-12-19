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


def map_rect_to_screen(
    rect: Rect,
    origin_x: int,
    origin_y: int,
    scale_x: float,
    scale_y: float,
) -> Rect:
    """Converteste un dreptunghi din cadrul OCR in pixeli fizici de ecran."""
    x1, y1, x2, y2 = rect
    return (
        int(origin_x + x1 * scale_x),
        int(origin_y + y1 * scale_y),
        int(origin_x + x2 * scale_x),
        int(origin_y + y2 * scale_y),
    )


def place_in_place_box(
    source_rect: Rect,
    box_w: int,
    box_h: int,
    screen_w: int,
    screen_h: int,
    speaker_rect: Rect | None = None,
    gap: int = 2,
) -> tuple[int, int]:
    """Pune cutia opaca exact peste textul sursa, fara sa atinga numele.

    Coordonatele sunt locale ferestrei overlay. Daca traducerea trebuie sa fie
    mai inalta decat zona OCR si nu incape jos, o ridicam doar cat e necesar;
    daca asta ar acoperi un nume detectat, o asezam imediat sub nume.
    """
    x1, y1, x2, y2 = source_rect
    box_w = min(max(1, box_w), max(1, screen_w - 4))
    box_h = min(max(1, box_h), max(1, screen_h - 4))
    x = max(2, min((x1 + x2) // 2 - box_w // 2, screen_w - box_w - 2))
    y = max(2, min(y1, screen_h - box_h - 2))

    if not speaker_rect:
        return x, y

    nx1, ny1, nx2, ny2 = speaker_rect
    current = (x, y, x + box_w, y + box_h)
    if not _overlaps(current, speaker_rect):
        return x, y

    # In mod normal sursa incepe sub nume; daca panoul a fost mutat la margine,
    # il pastram sub speaker inainte sa incercam orice deplasare laterala.
    below = max(y1, ny2 + gap)
    if below + box_h <= screen_h - 2:
        return x, below

    right = nx2 + 6
    if right + box_w <= screen_w - 2:
        return right, y
    left = nx1 - box_w - 6
    if left >= 2:
        return left, y
    return x, y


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
