"""Curatare text, unire randuri in propozitii si chei de cache."""

from __future__ import annotations

import hashlib
import re
import unicodedata

# caractere frecvent confundate de OCR (in special cand jocul foloseste fonturi decorative)
_OCR_FIXUPS = {
    "|": "I",
    "l": "l",
    "\u2019": "'",
    "\u2018": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
}

_NOISE_RE = re.compile(r"^(uid\s*:?\s*\d+|v\d+\.\d+.*|ping\s*\d+.*|\d{1,3}\s*ms)$", re.I)


def clean_line(text: str) -> str:
    """Normalizeaza o linie OCR: spatii, caractere ciudate, artefacte."""
    text = unicodedata.normalize("NFKC", text)
    for bad, good in _OCR_FIXUPS.items():
        text = text.replace(bad, good)
    text = re.sub(r"[\u2500-\u257f\u2580-\u259f]", " ", text)  # box-drawing / blocks
    text = re.sub(r"\s+", " ", text).strip()
    return text


def is_noise(text: str) -> bool:
    """Textele care nu merita traduse (UID, versiune, ping)."""
    if not text or len(text) < 2:
        return True
    if _NOISE_RE.match(text):
        return True
    letters = sum(ch.isalpha() for ch in text)
    if letters < max(2, len(text) // 4):
        return True
    # litere izolate sau perechi (iconite de UI, taste: "RT", "Q", "LS")
    if letters <= 2 and len(text) <= 3:
        return True
    return False


def has_romanian_diacritics(text: str) -> bool:
    return any(ch in text for ch in "ăâîșțĂÂÎȘȚ")


def mostly_lowercase_or_caps(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return True
    return True  # nu excludem nimic pe baza majusculelor


_END_PUNCT = ".!?…\"'”’)"


def looks_like_sentence_end(text: str) -> bool:
    t = text.rstrip()
    return bool(t) and (t[-1] in _END_PUNCT)


_SPEAKER_RE = re.compile(r"^[A-Z][\w'’\- ]{1,30}$")


def looks_like_speaker(text: str) -> bool:
    """Numele vorbitorului: scurt, fara punctuatie finala, Title Case."""
    t = text.strip()
    if len(t) < 3 or len(t) > 30:
        return False
    if t.endswith((".", ",", ";", "!", "?", ":")):
        return False
    words = t.split()
    if len(words) > 4:
        return False
    return all(w[:1].isupper() for w in words if w[:1].isalpha()) and " " not in t.strip() or len(words) <= 3


def join_lines(lines: list[str]) -> str:
    """Lipește randurile unui dialog intr-un singur paragraf."""
    out = ""
    for line in lines:
        line = clean_line(line)
        if not line:
            continue
        if not out:
            out = line
        elif out.endswith("-"):
            out = out[:-1] + line
        else:
            out += " " + line
    return out


def cache_key(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()


def similarity(a: str, b: str) -> float:
    """Asemanare simpla (Levenshtein normalizat) pentru a evita retraducerea."""
    a = re.sub(r"\s+", " ", a.strip().lower())
    b = re.sub(r"\s+", " ", b.strip().lower())
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    # distanta doar pe prefixul comun de lungime (rapid, suficient pentru deduplicare)
    m = min(len(a), len(b))
    la, lb = a[: m + 8], b[: m + 8]
    prev = list(range(len(lb) + 1))
    for i, ca in enumerate(la, 1):
        cur = [i]
        for j, cb in enumerate(lb, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    dist = prev[-1]
    return 1.0 - dist / max(len(la), len(lb))
