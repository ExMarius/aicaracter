"""Reconstruim blocurile de text din liniile OCR (dialoguri de 2-3 randuri)."""

from __future__ import annotations

from .ocr import OcrLine
from .textutil import clean_line, is_noise, join_lines, looks_like_sentence_end


def group_lines(lines: list[OcrLine], max_gap_ratio: float = 1.15) -> list[list[OcrLine]]:
    """Grupeaza liniile pe verticala: aceeasi inaltime, apropiate, aliniate.

    max_gap_ratio: distanta maxima intre doua linii, ca multiplu al inaltimii textului.
    """
    cand = [l for l in lines if not is_noise(clean_line(l.text))]
    cand.sort(key=lambda l: (l.y1, l.x1))
    groups: list[list[OcrLine]] = []
    for line in cand:
        if not groups:
            groups.append([line])
            continue
        group = groups[-1]
        last = group[-1]
        gap = line.y1 - last.y2
        same_size = 0.55 <= (line.height / max(1, last.height)) <= 1.8
        x_overlap = min(line.x2, last.x2) - max(line.x1, last.x1)
        aligned = x_overlap > 0 or abs(line.x1 - last.x1) < max(40, last.height * 2.5)
        close = gap <= max_gap_ratio * last.height
        # acelasi paragraf: randurile sunt lipite SAU continue propozitia
        same_paragraph = close and same_size and aligned and (
            x_overlap > 0 or not looks_like_sentence_end(last.text)
        )
        if same_paragraph and not looks_like_sentence_end(last.text):
            group.append(line)
        else:
            groups.append([line])
    return groups


def group_text(group: list[OcrLine]) -> str:
    return join_lines([l.text for l in group])


def group_bbox(group: list[OcrLine]) -> tuple[int, int, int, int]:
    return (
        min(l.x1 for l in group),
        min(l.y1 for l in group),
        max(l.x2 for l in group),
        max(l.y2 for l in group),
    )
