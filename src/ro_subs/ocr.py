"""Recunoastere de text (OCR) cu RapidOCR (PP-OCRv5/v6, model mic inclus in pachet).

Optional: pe Windows se poate folosi si OCR-ul nativ din Windows (winocr), dar
RapidOCR merge pe orice sistem si nu cere nimic in plus.
"""

from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger(__name__)


class OcrLine:
    __slots__ = ("text", "score", "x1", "y1", "x2", "y2")

    def __init__(self, text: str, score: float, x1: int, y1: int, x2: int, y2: int):
        self.text = text
        self.score = score
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2

    @property
    def height(self) -> int:
        return self.y2 - self.y1

    def __repr__(self) -> str:  # debug prietenos
        return f"OcrLine({self.text!r}, {self.score:.2f}, {self.y1}-{self.y2})"


class OcrEngine:
    def __init__(self, min_score: float = 0.35):
        from rapidocr import RapidOCR

        self.min_score = min_score
        self._engine = RapidOCR(
            params={
                "Global.use_cls": False,  # jocurile nu au text rotit la 180
                "Det.limit_side_len": 736,
                "Global.log_level": "error",
            }
        )

    def read(self, image_bgr: np.ndarray) -> list[OcrLine]:
        result = self._engine(image_bgr)
        boxes = getattr(result, "boxes", None)
        txts = getattr(result, "txts", None)
        scores = getattr(result, "scores", None)
        lines: list[OcrLine] = []
        if boxes is None or txts is None:
            return lines
        for box, text, score in zip(boxes, txts, scores):
            if not text or float(score) < self.min_score:
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            lines.append(
                OcrLine(
                    str(text).strip(),
                    float(score),
                    int(min(xs)),
                    int(min(ys)),
                    int(max(xs)),
                    int(max(ys)),
                )
            )
        return lines
