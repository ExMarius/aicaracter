"""Pipeline: captura -> OCR -> grupuri -> traducere -> blocuri pentru overlay."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass

import numpy as np

from .glossary import postprocess, protect_terms, restore_terms
from .layout import group_bbox, group_lines, group_text
from .ocr import OcrEngine, OcrLine
from .textutil import cache_key, clean_line, is_noise, similarity
from .translator import TranslateError, Translator
from .types import Block

log = logging.getLogger(__name__)

_CHOICE_RE = re.compile(r"^(?:[A-Z][a-z]+ )?[^\n]{0,80}\.\.\.$")


@dataclass
class TextGroup:
    lines: list[OcrLine]
    text: str
    bbox: tuple[int, int, int, int]
    speaker: str = ""
    choice: bool = False
    # unde se afla numele vorbitorului (ca traducerea sa NU-l acopere)
    speaker_rect: tuple[int, int, int, int] | None = None
    # textul-sursa, separat de nume; modul in-place acopera doar aceasta zona
    source_rect: tuple[int, int, int, int] | None = None

    def __post_init__(self) -> None:
        if self.source_rect is None:
            self.source_rect = self.bbox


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
        groups.append(TextGroup(lines=g, text=text, bbox=bbox, source_rect=bbox))

    # 1) numele vorbitorului lipit ca primul rand al dialogului („Anastasya")
    for grp in groups:
        if len(grp.lines) >= 2 and _is_speaker_candidate(grp.lines[0].text):
            first = grp.lines[0]
            grp.speaker = clean_line(first.text)
            rest = grp.lines[1:]
            grp.lines = rest
            grp.text = group_text(rest)
            grp.bbox = group_bbox(rest)
            grp.source_rect = grp.bbox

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
                below.speaker_rect = grp.bbox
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
        show_original: bool = False,
        min_group_score: float = 0.5,
        max_groups: int = 5,
        max_new_per_frame: int = 3,
    ):
        self.ocr = OcrEngine()
        self.translator = translator
        self.show_original = show_original
        self.min_group_score = min_group_score
        self.max_groups = max_groups
        self.max_new_per_frame = max_new_per_frame
        # Pool-ul ramane cald: foloseste aceleasi conexiuni HTTP intre cadre,
        # fara costul de a crea/distruge fire la fiecare ciclu OCR.
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, max_new_per_frame), thread_name_prefix="rosubs-translate"
        )

    # ------------------------------------------------------------------ ocr
    def read(self, frame_bgr: np.ndarray) -> list[OcrLine]:
        return self.ocr.read(frame_bgr)

    # -------------------------------------------------------------- traducere
    def _translate_prepared(
        self, original: str, protected: str, mapping: dict[str, str]
    ) -> str:
        """Traduce text deja protejat, fără a scana din nou dicționarul mare."""
        try:
            out = self.translator.translate(protected)
        except TranslateError as exc:
            log.warning("traducere eșuată: %s", exc)
            # Arătăm originalul în cutie, ca utilizatorul să știe că OCR-ul merge.
            return original
        return postprocess(restore_terms(out, mapping))

    def translate_group(self, text: str) -> str:
        protected, mapping = protect_terms(text)
        return self._translate_prepared(text, protected, mapping)

    def _label_block(self, grp: TextGroup) -> Block:
        """Eticheta scurta (nume NPC, buton de UI): o aratam ca atare.

        Nu are rost sa traducem "Anastasya" sau "Auto" - Google poate intoarce
        ceva aiurea si ar consuma si o cerere. Numele proprii ramanand neschimbate
        e exact ce face si jocul oficial in alte limbi.
        """
        return Block(
            speaker="",
            original=grp.text,
            translation=grp.text,
            choice=grp.choice,
            y=grp.bbox[1],
            rect=grp.bbox,
            badge=True,
            source_rect=grp.source_rect or grp.bbox,
        )

    def blocks_for(
        self,
        groups: list[TextGroup],
        on_partial: Callable[[list[Block]], None] | None = None,
    ) -> list[Block]:
        """Pregătește blocuri și publică incremental răspunsurile gata.

        Cache-hit-urile și etichetele pot apărea imediat. Cererile noi rulează
        în paralel, iar primul rezultat se afișează fără să aștepte traducerea
        cea mai lentă din același cadru. Fără ``on_partial``, comportamentul
        rămâne sincron și întoarce lista completă ca înainte.
        """
        plan: list[tuple[TextGroup, str | None, str | None]] = []
        to_translate: dict[str, tuple[TextGroup, str, dict[str, str]]] = {}
        key_for = getattr(self.translator, "cache_key_for", None)
        new_count = 0
        for grp in groups[: self.max_groups]:
            if _is_label_group(grp):
                plan.append((grp, grp.text, None))
                continue
            protected, mapping = protect_terms(grp.text)
            key = key_for(protected) if callable(key_for) else cache_key(protected)
            cached = self.translator._cache_get(key)
            if cached is not None:
                plan.append((grp, postprocess(restore_terms(cached, mapping)), None))
                continue
            if key not in to_translate:
                if new_count >= self.max_new_per_frame:
                    # Cache-hit-urile și etichetele de mai jos rămân eligibile.
                    continue
                to_translate[key] = (grp, protected, mapping)
                new_count += 1
            plan.append((grp, None, key))

        def assemble(results: dict[str, str]) -> list[Block]:
            blocks: list[Block] = []
            for grp, translation, key in plan:
                if translation is None:
                    translation = results.get(key, "")
                if not translation:
                    continue
                blocks.append(
                    Block(
                        speaker=grp.speaker,
                        original=grp.text,
                        translation=translation,
                        choice=grp.choice,
                        y=grp.bbox[1],
                        rect=grp.bbox,
                        speaker_rect=grp.speaker_rect,
                        source_rect=grp.source_rect or grp.bbox,
                        badge=_is_label_group(grp),
                    )
                )
            return blocks

        results: dict[str, str] = {}
        if to_translate:
            futures = {
                self._executor.submit(
                    self._translate_prepared, grp.text, protected, mapping
                ): key
                for key, (grp, protected, mapping) in to_translate.items()
            }

            def emit_partial() -> None:
                if on_partial is None:
                    return
                blocks = assemble(results)
                if blocks:
                    try:
                        on_partial(blocks)
                    except Exception:  # noqa: BLE001 - UI-ul nu trebuie să oprească traducerea
                        log.debug("callback de traducere parțială eșuat", exc_info=True)

            # Nu ținem ascunse etichetele sau traducerile deja din cache în timp
            # ce așteptăm primul răspuns online.
            emit_partial()
            for future in as_completed(futures):
                key = futures[future]
                try:
                    results[key] = future.result()
                except Exception:  # noqa: BLE001 - un grup ratat nu strică restul
                    log.warning("traducere eșuată pentru un grup", exc_info=True)
                    results[key] = to_translate[key][0].text
                emit_partial()

        return assemble(results)

    def close(self) -> None:
        """Opreste worker-ele cand se inchide aplicatia."""
        self._executor.shutdown(wait=False, cancel_futures=True)


# ====================================================== grupare „tot ecranul"
def build_screen_groups(
    lines: list[OcrLine], frame_height: int, max_blocks: int = 5
) -> list["TextGroup"]:
    """Traduce tot ecranul, nu doar caseta de dialog.

    Apropiem liniile care stau pe acelasi rand (coloane de meniu, obiecte) si
    grupam pe verticala ce e foarte aproape. Mergem de sus in jos, ca sa rămână
    in panou textele principale.
    """
    usable = [l for l in lines if not is_noise(l.text.strip())]
    # ignoram zona de sus (bara de sus a jocului: RT, Q, ping)
    usable = [l for l in usable if l.y1 > frame_height * 0.04]

    groups = group_lines(usable)
    out = []
    for g in groups:
        text = group_text(g)
        if not text or len(text) < 3:
            continue
        # daca primul rand e un nume (vorbitor), il scoatem din text,
        # dar pastram dreptunghiul complet (inclusiv numele) pentru plasare
        full_bbox = group_bbox(g)
        speaker = ""
        speaker_rect = None
        if len(g) >= 2 and _is_speaker_candidate(g[0].text):
            speaker = clean_line(g[0].text)
            first = g[0]
            speaker_rect = (first.x1, first.y1, first.x2, first.y2)
            g = g[1:]
            text = group_text(g)
        source_bbox = group_bbox(g)
        grp = TextGroup(
            lines=g,
            text=text,
            bbox=full_bbox,
            speaker=speaker,
            speaker_rect=speaker_rect,
            source_rect=source_bbox,
        )
        if _CHOICE_RE.match(text) and len(text) < 90:
            grp.choice = True
        out.append(grp)

    # cele mai relevante: blocurile mari (dialog, descrieri) intai
    def score(grp) -> float:
        h = grp.bbox[3] - grp.bbox[1]
        return h + min(len(grp.text), 200) * 0.6

    out.sort(key=score, reverse=True)
    # pastram blocurile mari, dar si numele scurte de deasupra NPC-urilor
    keep = out[:max_blocks]
    for grp in out[max_blocks:]:
        if _is_label_group(grp) and len(keep) < max_blocks + 6:
            keep.append(grp)
    return keep


# finalurile de propozitie: daca randul se termina asa, textul e complet
_SENTENCE_END = ".!?…:;\"”»)\u2026"


def looks_complete(text: str) -> bool:
    """Textul pare terminat? (nu mai apare litera cu litera)"""
    t = (text or "").strip()
    if not t:
        return False
    return t[-1] in _SENTENCE_END


def is_label(text: str) -> bool:
    """Text scurt, fara punctuatie finala: nume deasupra NPC, etichete de UI.

    Important: un rand care INCEPE cu "..." sau se termina cu "..." e dialog
    in curs de scriere, nu eticheta - altfel l-am traduce pe jumatate.
    """
    t = (text or "").strip()
    if not (2 <= len(t) <= 40):
        return False
    if t[-1] in _SENTENCE_END or t.endswith("..."):
        return False
    if t.startswith((".", "...", "-", "_", "*")):
        return False
    if not t[0].isalpha():
        return False
    return len(t.split()) <= 4


def _is_label_group(group) -> bool:
    """Un corp scurt cu vorbitor/flag de alegere este dialog, nu eticheta UI."""
    return (
        is_label(group.text)
        and not getattr(group, "speaker", "")
        and not getattr(group, "choice", False)
    )


def _same_slot(a: tuple, b: tuple) -> bool:
    """Sunt doua dreptunghiuri acelasi 'rand de text'? (textul creste in timp)"""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    h = max(12, min(ay2 - ay1, by2 - by1))
    if abs(ay1 - by1) > h:
        return False
    ov = min(ax2, bx2) - max(ax1, bx1)
    if ov > 0.25 * max(1, min(ax2 - ax1, bx2 - bx1)):
        return True
    return abs((ax1 + ax2) // 2 - (bx1 + bx2) // 2) < 260


def _source_key(text: str) -> str:
    """Normalizeaza textul sursa pentru comparatii intre cadre OCR."""
    return " ".join(re.findall(r"[^\W_]+", (text or "").casefold()))


def same_source_text(previous: str, current: str) -> bool:
    """Aceeasi replica, inclusiv prefixele produse cat timp jocul tasteaza.

    Un text nou, fara legatura, nu trebuie sa mentina vizibila traducerea
    replicii anterioare pana cand traducerea noua termina de venit.
    """
    old, new = _source_key(previous), _source_key(current)
    if not old or not new:
        return False
    if old == new:
        return True

    shorter, longer = sorted((old, new), key=len)
    # Un text care e un prefix complet, punctuat, al replicii vechi e probabil
    # o replica noua scurta, nu un cadru intermediar de typewriter.
    if len(new) < len(old) and old.startswith(new) and looks_complete(current):
        return False
    # Randul se poate extinde sau OCR-ul poate vedea temporar doar un prefix.
    if len(shorter) >= 3 and longer.startswith(shorter):
        return True
    # Toleram mici erori OCR, dar doar dupa ce exista suficient text pentru
    # a deosebi o varianta a aceleiasi replici de un inceput comun scurt.
    if len(shorter) >= 8 and similarity(old, new) >= 0.82:
        return True
    if len(shorter) >= 6:
        prefix = longer[: len(shorter)]
        return similarity(shorter, prefix) >= 0.82
    return False


def matching_source_blocks(blocks: list[Block], groups) -> list[Block]:
    """Pastram doar traducerile al caror text-sursa inca apare in acelasi slot."""
    if not blocks or not groups:
        return []

    retained: list[Block] = []
    used_groups: set[int] = set()
    for block in blocks:
        old_rect = block.source_rect or block.rect
        for i, group in enumerate(groups):
            if i in used_groups or not same_source_text(block.original, group.text):
                continue
            new_rect = getattr(group, "source_rect", None) or group.bbox
            if (old_rect is None) != (new_rect is None):
                continue
            if old_rect is not None and not _same_slot(old_rect, new_rect):
                continue
            retained.append(block)
            used_groups.add(i)
            break
    return retained


class EmptyTextDebounce:
    """Nu sterge subtitrarea la o singura ratare OCR; expireaza dupa o pauza scurta."""

    def __init__(self, grace: float = 1.0):
        self.grace = max(0.0, float(grace))
        self._empty_since: float | None = None

    def observe(self, text_present: bool, now: float | None = None) -> bool:
        """Inregistreaza un cadru si intoarce True daca lipsa textului a expirat."""
        now = time.monotonic() if now is None else now
        if text_present:
            self._empty_since = None
            return False
        if self._empty_since is None:
            self._empty_since = now
        return self.expired(now)

    def expired(self, now: float | None = None, grace: float | None = None) -> bool:
        """Indica daca textul lipseste continuu cel putin `grace` secunde."""
        if self._empty_since is None:
            return False
        now = time.monotonic() if now is None else now
        threshold = self.grace if grace is None else max(0.0, float(grace))
        return now - self._empty_since >= threshold


class LineStabilizer:
    """Nu lasa traducerea sa apara pana cand randul original nu e COMPLET.

    Jocul scrie dialogul litera cu litera. Daca traducem la primele litere,
    cutia romaneasca se umple treptat si se retraduce de zeci de ori (palpaie).
    Asa ca:
      - randul e gata imediat daca se termina cu punct/semn de punctuatie;
      - etichetele scurte fara vorbitor atasat sunt gata imediat;
      - o replica scurta cu numele vorbitorului atasat ramane in regimul de dialog;
      - altfel, asteptam intervalul `settle` dupa ultima schimbare.
    """

    def __init__(self, settle: float = 0.4, hard_limit: float = 0.9):
        self.settle = settle
        self.hard_limit = max(hard_limit, settle)
        self._entries: list[dict] = []

    def filter(self, groups, now: float | None = None):
        """Intoarce (grupe gata de tradus, cate randuri sunt pe ecran)."""
        now = time.time() if now is None else now
        if self.settle <= 0:
            return list(groups), len(groups)
        ready, used = [], set()
        entries: list[dict] = []
        for grp in groups:
            hit = None
            for i, e in enumerate(self._entries):
                if i in used:
                    continue
                if _same_slot(e["rect"], grp.bbox):
                    hit = i
                    break
            if hit is None:
                e = {"rect": grp.bbox, "text": grp.text, "since": now}
            else:
                used.add(hit)
                e = self._entries[hit]
                if e["text"] != grp.text:
                    e["text"] = grp.text
                    e["since"] = now
                e["rect"] = grp.bbox
            entries.append(e)
            # gata imediat daca: are punct final / e nume scurt / nu s-a mai
            # schimbat 0.8s (jocul a terminat de scris) / a trecut limita dura
            still = now - e["since"]
            if looks_complete(grp.text) or _is_label_group(grp) or still >= self.settle:
                ready.append(grp)
            elif still >= self.hard_limit:
                log.debug("text fara punct, tradus dupa limita: %r", grp.text[:40])
                ready.append(grp)
        self._entries = entries
        return ready, len(entries)

    def pending_rects(self) -> list[tuple]:
        """Randurile care inca se scriu (nu au traducere inca)."""
        return [e["rect"] for e in self._entries if not looks_complete(e["text"])]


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
        self.signature: tuple = ()
        # O scenă veche lentă nu trebuie să blocheze complet replica nouă.
        # Ținem cel mult două cadre în lucru și abandonăm cadrele încă neîncepute.
        self._max_scenes = 2
        self._scene_executor = ThreadPoolExecutor(
            max_workers=self._max_scenes, thread_name_prefix="rosubs-scenes"
        )
        self._scene_futures: set[Future] = set()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="translator")
        self._thread.start()

    @staticmethod
    def _rect_key(rect: tuple[int, int, int, int] | None, quantum: int = 8):
        if rect is None:
            return None
        return tuple(value // quantum for value in rect)

    @classmethod
    def _groups_key(cls, groups: list[TextGroup], signature: tuple = ()) -> tuple:
        # O schimbare reala de pozitie trebuie sa redeseneze traducerea, dar
        # rotunjim la 8px ca sa ignoram tremurul OCR de unu-doi pixeli.
        return (
            signature,
            tuple(
                (
                    g.text,
                    g.speaker,
                    g.choice,
                    cls._rect_key(g.bbox),
                    cls._rect_key(g.source_rect),
                    cls._rect_key(g.speaker_rect),
                )
                for g in groups
            ),
        )

    def submit(self, groups: list[TextGroup], signature: tuple = ()) -> None:
        key = self._groups_key(groups, signature)
        with self._cv:
            if key == self._last_key:
                return
            self.signature = signature
            self._last_key = key
            # Cache-ul este doar pentru scena activa; nu-l lasa sa reactiveze
            # traducerea veche in timp ce noul cadru se traduce sau e gol.
            self._last_blocks = []
            self._queue = [(groups, key)]  # pastram doar cel mai recent cadru
            self._cv.notify()

    def _publish(self, key: tuple, blocks: list[Block]) -> None:
        """Afișează doar progresul scenei celei mai noi."""
        with self._cv:
            if key != self._last_key or self._stop:
                return
            self._last_blocks = list(blocks)
        self.on_blocks(list(blocks))

    def _translate_scene(self, groups: list[TextGroup], key: tuple) -> None:
        try:
            blocks = self.pipeline.blocks_for(
                groups, on_partial=lambda partial: self._publish(key, partial)
            )
            self._publish(key, blocks)
        except Exception:  # noqa: BLE001 - o scenă defectă nu omoară worker-ul
            log.warning("traducerea scenei a eșuat", exc_info=True)

    def _scene_done(self, future: Future) -> None:
        with self._cv:
            self._scene_futures.discard(future)
            self._cv.notify_all()
        if not future.cancelled():
            error = future.exception()
            if error:
                log.warning("worker de scenă eșuat: %s", error, exc_info=error)

    def _loop(self) -> None:
        while True:
            with self._cv:
                # Un cadru nou face inutile sarcinile care încă n-au pornit.
                for future in tuple(self._scene_futures):
                    if not future.running() and future.cancel():
                        self._scene_futures.discard(future)
                while not self._stop and (
                    not self._queue or len(self._scene_futures) >= self._max_scenes
                ):
                    self._cv.wait(timeout=0.5)
                    for future in tuple(self._scene_futures):
                        if not future.running() and future.cancel():
                            self._scene_futures.discard(future)
                if self._stop:
                    return
                groups, key = self._queue[-1]
                self._queue.clear()
                future = self._scene_executor.submit(self._translate_scene, groups, key)
                self._scene_futures.add(future)
                future.add_done_callback(self._scene_done)

    @property
    def last_blocks(self) -> list[Block]:
        with self._cv:
            return list(self._last_blocks)

    def stop(self) -> None:
        with self._cv:
            self._stop = True
            self._queue.clear()
            self._cv.notify_all()
        self._scene_executor.shutdown(wait=False, cancel_futures=True)


def same_scene(
    a: list[Block], b: list[Block], text_threshold: float = 0.82, rect_tolerance: int = 12
) -> bool:
    """Compara continutul SI pozitia, tolerant la zgomot mic OCR.

    Daca aceeasi replica ajunge intr-o alta zona/monitor, trebuie redesenata;
    doar compararea textului ar lasa caseta agatata la vechea pozitie.
    """
    if len(a) != len(b) or not a:
        return False

    unmatched = list(b)
    for old in a:
        old_rect = old.source_rect or old.rect
        match_index = None
        for i, new in enumerate(unmatched):
            new_rect = new.source_rect or new.rect
            if similarity(old.translation, new.translation) < text_threshold:
                continue
            if (old_rect is None) != (new_rect is None):
                continue
            if old_rect is not None and new_rect is not None:
                if max(abs(x - y) for x, y in zip(old_rect, new_rect)) > rect_tolerance:
                    continue
            match_index = i
            break
        if match_index is None:
            return False
        unmatched.pop(match_index)
    return not unmatched
