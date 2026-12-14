"""Pipeline: captura -> OCR -> grupuri -> traducere -> blocuri pentru overlay."""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass

import numpy as np

from .glossary import postprocess, protect_terms, restore_terms
from .layout import group_bbox, group_lines, group_text
from .ocr import OcrEngine, OcrLine
from .types import Block
from .textutil import clean_line, is_noise, looks_like_sentence_end, similarity
from .translator import Translator, TranslateError

log = logging.getLogger(__name__)

_CHOICE_RE = re.compile(r"^(?:[A-Z][a-z]+ )?[^\n]{0,80}\.\.\.$")


@dataclass
class TextGroup:
    lines: list[OcrLine]
    text: str
    bbox: tuple[int, int, int, int]
    speaker: str = ""
    choice: bool = False


def _is_speaker_candidate(text: str) -> bool:
    """Un nume de vorbitor: scurt, Title Case, fara punctuatie finala."""
    t = text.strip()
    if not (2 <= len(t) <= 30):
        return False
    if t[-1] in ".,;:!?\u2026\"'":
        return False
    words = t.split()
    if len(words) > 3:
        return False
    return all(w[:1].isupper() for w in words if w[:1].isalpha())


def build_groups(lines: list[OcrLine], frame_height: int) -> list[TextGroup]:
    """Grupeaza liniile OCR in dialoguri si detecteaza numele vorbitorului."""
    raw_groups = group_lines(lines)
    groups: list[TextGroup] = []
    for g in raw_groups:
        text = group_text(g)
        if is_noise(text) or len(text) < 3:
            continue
        bbox = group_bbox(g)
        groups.append(TextGroup(lines=g, text=text, bbox=bbox))

    # 1) numele vorbitorului lipit ca primul rand al dialogului („Anastasya")
    for grp in groups:
        if len(grp.lines) >= 2 and _is_speaker_candidate(grp.lines[0].text):
            first = grp.lines[0]
            grp.speaker = clean_line(first.text)
            rest = grp.lines[1:]
            grp.lines = rest
            grp.text = group_text(rest)
            grp.bbox = group_bbox(rest)

    # 2) numele vorbitorului ca bloc separat, lipit de dialogul de dedesubt
    for i, grp in enumerate(groups):
        if grp.speaker:
            continue
        if _is_speaker_candidate(grp.text) and len(grp.lines) == 1 and i + 1 < len(groups):
            below = groups[i + 1]
            gap = below.bbox[1] - grp.bbox[3]
            h = max(1, grp.bbox[3] - grp.bbox[1])
            if -2 <= gap <= h * 5 and not below.speaker:
                below.speaker = grp.text
                grp.text = ""
    groups = [g for g in groups if g.text.strip()]
    for grp in groups:
        if _CHOICE_RE.match(grp.text) and len(grp.text) < 90:
            grp.choice = True
    return groups


class Pipeline:
    """Ruleaza OCR pe cadre si pregateste blocurile traduse pentru overlay."""

    def __init__(
        self,
        translator: Translator,
        show_original: bool = True,
        min_group_score: float = 0.5,
    ):
        self.ocr = OcrEngine()
        self.translator = translator
        self.show_original = show_original
        self.min_group_score = min_group_score

    # ------------------------------------------------------------------ ocr
    def read(self, frame_bgr: np.ndarray) -> list[OcrLine]:
        return self.ocr.read(frame_bgr)

    # -------------------------------------------------------------- traducere
    def translate_group(self, text: str) -> str:
        protected, mapping = protect_terms(text)
        try:
            out = self.translator.translate(protected)
        except TranslateError as exc:
            log.warning("traducere esuata: %s", exc)
            return ""
        out = restore_terms(out, mapping)
        return postprocess(out)

    def blocks_for(self, groups: list[TextGroup]) -> list[Block]:
        blocks: list[Block] = []
        for grp in groups[:3]:
            tr = self.translate_group(grp.text)
            if not tr:
                continue
            blocks.append(
                Block(
                    speaker=grp.speaker,
                    original=grp.text,
                    translation=tr,
                    choice=grp.choice,
                    y=grp.bbox[1],
                )
            )
        return blocks


class AsyncTranslator:
    """Traduce in fundal; UI-ul nu se blocheaza niciodata."""

    def __init__(self, pipeline: Pipeline, on_blocks):
        self.pipeline = pipeline
        self.on_blocks = on_blocks  # callback(blocks) - chemat din thread-ul worker
        self._queue: list[tuple[list[TextGroup], tuple]] = []
        self._cv = threading.Condition()
        self._stop = False
        self._last_key: tuple = ()
        self._last_blocks: list[Block] = []
        self._thread = threading.Thread(target=self._loop, daemon=True, name="translator")
        self._thread.start()

    def submit(self, groups: list[TextGroup]) -> None:
        key = tuple((g.text, g.speaker) for g in groups)
        if key == self._last_key:
            return
        self._last_key = key
        with self._cv:
            self._queue = [(groups, key)]  # pastram doar cel mai recent cadru
            self._cv.notify()

    def _loop(self) -> None:
        while True:
            with self._cv:
                while not self._queue and not self._stop:
                    self._cv.wait(timeout=0.5)
                if self._stop:
                    return
                groups, key = self._queue.pop(0)
                self._queue = []
            blocks = self.pipeline.blocks_for(groups)
            if blocks:
                self._last_blocks = blocks
            self.on_blocks(blocks)

    def stop(self) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify_all()


def same_scene(a: list[Block], b: list[Block]) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if similarity(x.translation, y.translation) < 0.9:
            return False
    return True
