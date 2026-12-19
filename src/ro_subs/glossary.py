"""Dicționar de termeni Genshin EN -> RO și protecție deterministă.

Numele proprii sunt păstrate, iar expresiile de joc cu traducere consacrată
sunt înlocuite cu tokeni stabili înaintea cererii online. Tokenii sunt
reversibili și nu depind de ordinea aleatoare a unui ``set`` Python.
"""

from __future__ import annotations

import hashlib
import re

# Nume proprii și termeni care nu trebuie traduși de serviciul online.
KEEP = {
    # regiuni
    "Teyvat", "Mondstadt", "Liyue", "Inazuma", "Sumeru", "Fontaine", "Natlan",
    "Nod-Krai", "Khaenri'ah", "Snezhnaya", "Dragonspine", "Enkanomiya", "Chasm",
    "Sumeru City", "Celestia", "Abyss", "Fatui", "Harbinger", "Harbingers",
    # elemente / puteri
    "Gnosis", "Gnoses", "Vision", "Delusion", "Archon", "Archons", "Elemental",
    "Pyro", "Hydro", "Anemo", "Electro", "Dendro", "Cryo", "Geo",
    # personaje
    "Paimon", "Traveler", "Lumine", "Aether", "Anastasya", "Katheryne",
    "Bennett", "Raiden", "Zhongli", "Venti", "Nahida", "Furina", "Neuvillette",
    "Arlecchino", "Childe", "Tartaglia", "Signora", "Scaramouche", "Wanderer",
    "Dottore", "Pantalone", "Sandrone", "Marionette", "Capitano", "Columbina",
    "Pulcinella", "La Signora",
    # creaturi / grupuri
    "Abyss Order", "Abyss Herald", "Abyss Mage", "Ruin Guard", "Ruin Hunter",
    "Hilichurl", "Slime", "Lawachurl", "Whopperflower", "Bathysmal Vishap",
    # obiecte și termeni de joc păstrați în engleză
    "Ley Line", "Ley Line Outcrop", "Domain", "Domains", "Adventurer's Guild",
    "Statue of The Seven", "Statue of the Seven", "Teleport Waypoint",
    "Mora", "Primogems", "Primogem", "Intertwined Fate", "Acquaint Fate",
    "Starglitter", "Stardust", "Original Resin", "Fragile Resin",
}

# Înlocuiri de termeni EN -> RO. Se folosesc și după traducere pentru a repara
# forme rămase în engleză sau variante greșite returnate de serviciu.
GLOSSARY = {
    "the Seven Gnoses": "cei șapte Gnozi",
    "seven Gnoses": "șapte Gnozi",
    "Gnoses": "Gnozi",
    "Gnosis": "Gnosis",
    "Vision Hunt Decree": "Decretul Vânătorii de Viziuni",
    "Archon": "Arhon",
    "Archons": "Arhoni",
    "Elemental Resonance": "Rezonanță elementară",
    "Pyro": "Pyro",
    "Hydro": "Hydro",
    "Anemo": "Anemo",
    "Electro": "Electro",
    "Dendro": "Dendro",
    "Cryo": "Cryo",
    "Geo": "Geo",
    "Slime": "Slime",
    "Hilichurl": "Hilichurl",
    "Adventurer's Guild": "Breasla Aventurierilor",
    "Statue of the Seven": "Statuia celor Șapte",
    "Teleport Waypoint": "Punct de teleportare",
    "Domain": "Domeniu",
    "Domains": "Domenii",
    "Ley Line": "Linie Ley",
    "Original Resin": "Rășină originală",
    "Primogem": "Primogem",
    "Primogems": "Primogems",
}

# Expresii întregi protejate ÎNAINTE de traducerea online. Astfel, de exemplu,
# „Elemental Resonance” nu ajunge la serviciu ca „Elemental + Resonance”, iar
# ordinea cuvintelor din „Statue of the Seven” nu poate fi stricată.
_SOURCE_GLOSSARY = {
    "the Seven Gnoses": "cei șapte Gnozi",
    "seven Gnoses": "șapte Gnozi",
    "the Vision Hunt Decree": "Decretul Vânătorii de Viziuni",
    "Vision Hunt Decree": "Decretul Vânătorii de Viziuni",
    "Elemental Resonance": "Rezonanță elementară",
    "the Adventurer's Guild": "Breasla Aventurierilor",
    "Adventurer's Guild": "Breasla Aventurierilor",
    "the Statue of the Seven": "Statuia celor Șapte",
    "Statue of the Seven": "Statuia celor Șapte",
    "the Teleport Waypoint": "Punctul de teleportare",
    "Teleport Waypoint": "Punct de teleportare",
    "the Original Resin": "Rășina originală",
    "Original Resin": "Rășină originală",
}


def _flexible_literal(text: str) -> str:
    """Escapează textul, acceptând apostrof drept sau tipografic și spații OCR."""
    out: list[str] = []
    for char in text:
        if char in "'’":
            out.append(r"['’]")
        elif char.isspace():
            out.append(r"\s+")
        else:
            out.append(re.escape(char))
    return "".join(out)


def _bounded_pattern(text: str, *, possessive: bool = False) -> str:
    suffix = r"(?P<poss>['’][sS]?)?" if possessive else ""
    return rf"(?<![\w'’])(?P<term>{_flexible_literal(text)}){suffix}(?![\w'’])"


def _stable_token(kind: str, identity: str, value: str) -> str:
    payload = f"{kind}\0{identity.casefold()}\0{value}".encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:12].upper()
    return f"⟦RO{digest}⟧"


def _match_initial_case(value: str, source: str) -> str:
    """Păstrează majuscula de început pentru termenii aflați la început de frază."""
    if not value or not source:
        return value
    if source.isupper():
        return value.upper()
    if source[0].isupper():
        return value[0].upper() + value[1:]
    return value[0].lower() + value[1:]


_SOURCE_PATTERNS = tuple(
    (
        re.compile(_bounded_pattern(source), re.IGNORECASE),
        source,
        target,
    )
    for source, target in sorted(
        _SOURCE_GLOSSARY.items(),
        key=lambda pair: (-len(pair[0]), pair[0].casefold(), pair[0]),
    )
)

# Un singur regex precompilat înlocuiește câte o scanare și compilare per nume.
# Ordinea deterministă + termenii mai lungi primii evită potrivirile parțiale.
_KEEP_ITEMS = tuple(sorted(KEEP, key=lambda term: (-len(term), term.casefold(), term)))
_KEEP_ALTERNATIVES = "|".join(
    f"(?P<T{index}>{_flexible_literal(term)})(?P<P{index}>['’][sS]?)?"
    for index, term in enumerate(_KEEP_ITEMS)
)
_KEEP_RE = re.compile(
    rf"(?<![\w'’])(?:{_KEEP_ALTERNATIVES})(?![\w'’])",
    re.IGNORECASE,
)

_WORD_BOUNDARY = r"(?<![\w'’]){}(?![\w'’])"
_GLOSSARY_PATTERNS = tuple(
    (
        re.compile(_WORD_BOUNDARY.format(_flexible_literal(source)), re.IGNORECASE),
        target,
    )
    for source, target in sorted(
        GLOSSARY.items(),
        key=lambda pair: (-len(pair[0]), pair[0].casefold(), pair[0]),
    )
)
_COMMON_FIXES = tuple(
    (re.compile(pattern, re.IGNORECASE), replacement)
    for pattern, replacement in (
        (r"(?<!\w)Gnoza(?!\w)", "Gnosis"),
        (r"(?<!\w)Gnozele(?!\w)", "Gnozele"),
        (r"(?<!\w)Gnozelor(?!\w)", "Gnozelor"),
        (r"(?<!\w)Arhont(?!\w)", "Arhon"),
    )
)
_THE_SEVEN_RE = re.compile(r"(?<!\w)the Seven(?!\w)", re.IGNORECASE)


def protect_terms(text: str) -> tuple[str, dict[str, str]]:
    """Protejează termeni de joc cu tokeni stabili, reversibili.

    Tokenul include identitatea termenului și forma posesivă: „Traveler's” și
    „Traveler” nu se mai pot suprascrie unul pe altul în aceeași propoziție.
    """
    mapping: dict[str, str] = {}

    for pattern, source, target in _SOURCE_PATTERNS:
        def replace_phrase(match: re.Match, *, source=source, target=target) -> str:
            original = match.group("term")
            translated = _match_initial_case(target, original)
            token = _stable_token("glossary", source, translated)
            mapping[token] = translated
            return token

        text = pattern.sub(replace_phrase, text)

    def replace_name(match: re.Match) -> str:
        group = match.lastgroup or ""
        index = int(group[1:])
        term = _KEEP_ITEMS[index]
        suffix = match.group(f"P{index}") or ""
        value = term + suffix
        token = _stable_token("keep", term, value)
        mapping[token] = value
        return token

    return _KEEP_RE.sub(replace_name, text), mapping


def restore_terms(text: str, mapping: dict[str, str]) -> str:
    for token, term in mapping.items():
        text = text.replace(token, term)
    return text


def apply_glossary(text: str) -> str:
    """Corectează întâi expresiile lungi, apoi termenii individuali."""
    for pattern, replacement in _COMMON_FIXES:
        text = pattern.sub(replacement, text)
    # Și răspunsurile providerului pot conține articolul englezesc; îl includem
    # în regula precisă ca să evităm forme ca „The Decretul...”.
    for pattern, _source, target in _SOURCE_PATTERNS:
        text = pattern.sub(
            lambda match, target=target: _match_initial_case(target, match.group("term")),
            text,
        )
    for pattern, replacement in _GLOSSARY_PATTERNS:
        text = pattern.sub(replacement, text)
    # Regula generală vine ultima; altfel strica expresii precum
    # „Statue of the Seven” înainte ca regula mai precisă să le poată repara.
    return _THE_SEVEN_RE.sub("Cei Șapte", text)


def postprocess(text: str) -> str:
    """Corectează termenii jocului și spațierea punctuației după traducere."""
    text = apply_glossary(text)
    # O elipsă poate avea intenționat un spațiu după cuvântul anterior; o
    # protejăm cât timp corectăm spațiile greșite dinaintea virgulelor/semnelor.
    ellipses: dict[str, str] = {}

    def keep_ellipsis(match: re.Match) -> str:
        token = f"\ue000{len(ellipses)}\ue001"
        ellipses[token] = match.group(0)
        return token

    text = re.sub(r"…|\.{3,}", keep_ellipsis, text)
    # „Da , sigur ! ” -> „Da, sigur!”; păstrăm ghilimelele și parantezele lipite.
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s+([”’»\)\]\}\"'])", r"\1", text)
    text = re.sub(r"([„“‘«(\[\{])\s+", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    for token, original in ellipses.items():
        text = text.replace(token, original)
    return text.strip()
