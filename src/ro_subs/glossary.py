"""Dicționar de termeni Genshin Impact EN -> RO (nume proprii, meniuri, elemente).

Google Translate, singur, traduce „Gnosis" ca „Gnoza" si nume de personaje
greșit; aici avem variantele folosite de comunitatea romana de Genshin.
"""

from __future__ import annotations

import re

# Termeni care NU se traduc (nume proprii) - cel mai des intalniti.
KEEP = {
    # regiuni
    "Teyvat", "Mondstadt", "Liyue", "Inazuma", "Sumeru", "Fontaine", "Natlan",
    "Nod-Krai", "Khaenri'ah", "Snezhnaya", "Dragonspine", "Enkanomiya", "Chasm",
    "Sumeru City", "Celestia", "Abyss", "Fatui", "Harbinger", "Harbingers",
    # elemente / puteri
    "Gnosis", "Gnoses", "Vision", "Delusion", "Archon", "Archons", "Elemental",
    "Pyro", "Hydro", "Anemo", "Electro", "Dendro", "Cryo", "Geo",
    # personaje (cele cu nume care se traduc prost)
    "Paimon", "Traveler", "Lumine", "Aether", "Anastasya", "Katheryne",
    "Bennett", "Raiden", "Zhongli", "Venti", "Nahida", "Furina", "Neuvillette",
    "Arlecchino", "Childe", "Tartaglia", "Signora", "Scaramouche", "Wanderer",
    "Dottore", "Pantalone", "Sandrone", "Marionette", "Capitano", "Columbina",
    "Pulcinella", "La Signora", "Pantalone", "Pulcinella",
    "Abyss Order", "Abyss Herald", "Abyss Mage", "Ruin Guard", "Ruin Hunter",
    "Hilichurl", "Slime", "Lawachurl", "Whopperflower", "Bathysmal Vishap",
    "Ley Line", "Ley Line Outcrop", "Domain", "Domains", "Adventurer's Guild",
    "Statue of The Seven", "Statue of the Seven", "Teleport Waypoint",
    "Mora", "Primogems", "Primogem", "Intertwined Fate", "Acquaint Fate",
    "Starglitter", "Stardust", "Original Resin", "Fragile Resin",
}

# Inlocuiri de termeni comuni (en -> ro), cuvant intreg, case-insensitive.
GLOSSARY = {
    "the Seven Gnoses": "cei șapte Gnozi",
    "seven Gnoses": "șapte Gnozi",
    "Gnoses": "Gnozi",
    "Gnosis": "Gnosis",
    "Vision": "Vision",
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
    "Ley Line": "Linie Ley",
    "Original Resin": "Rășină originală",
    "Primogem": "Primogem",
    "Primogems": "Primogems",
}

_WORD_BOUNDARY = r"(?<![\w'’]){}(?![\w'’])"


def protect_terms(text: str) -> tuple[str, dict[str, str]]:
    """Inlocuieste numele proprii cu tokeni ca Google sa nu le strice.

    Pastreaza si posesivul englezesc (Traveler's / Harbingers’), altfel numele
    ramane expus traducerii tocmai in frazele cu gramatica mai complicata.
    """
    mapping: dict[str, str] = {}
    for i, term in enumerate(sorted(KEEP, key=len, reverse=True)):
        pattern = re.compile(
            rf"(?<![\\w'’])(?P<term>{re.escape(term)})(?P<poss>['’][sS]?)?(?![\\w'’])",
            re.IGNORECASE,
        )
        if pattern.search(text):
            token = f"⟦{i}⟧"

            def replace(match: re.Match, *, token=token, term=term) -> str:
                suffix = match.group("poss") or ""
                mapping[token] = term + suffix
                return token

            text = pattern.sub(replace, text)
    return text, mapping


def restore_terms(text: str, mapping: dict[str, str]) -> str:
    for token, term in mapping.items():
        text = text.replace(token, term)
    return text


def apply_glossary(text: str) -> str:
    """Corectii dupa traducere (ex: „Gnoza" -> „Gnosis")."""
    fixes = {
        r"\bGnoza\b": "Gnosis",
        r"\bGnozele\b": "Gnozele",
        r"\bGnozelor\b": "Gnozelor",
        r"\bArhont\b": "Arhon",
        r"\bThe Seven\b": "Cei Șapte",
    }
    for pat, rep in fixes.items():
        text = re.sub(pat, rep, text)
    for en, ro in GLOSSARY.items():
        if ro != en:
            text = re.sub(_WORD_BOUNDARY.format(re.escape(en)), ro, text, flags=re.IGNORECASE)
    return text


def postprocess(text: str) -> str:
    """Corecteaza termenii jocului si spatierea punctuatiei dupa traducere."""
    text = apply_glossary(text)
    # O elipsa poate avea intentionat un spatiu dupa cuvantul anterior; o
    # protejam cat timp corectam spatiile gresite dinaintea virgulelor/semnelor.
    ellipses: dict[str, str] = {}

    def keep_ellipsis(match: re.Match) -> str:
        token = f"\ue000{len(ellipses)}\ue001"
        ellipses[token] = match.group(0)
        return token

    text = re.sub(r"…|\.{3,}", keep_ellipsis, text)
    # „Da , sigur ! ” -> „Da, sigur!”; pastram ghilimelele si parantezele lipite.
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s+([”’»\)\]\}\"'])", r"\1", text)
    text = re.sub(r"([„“‘«(\[\{])\s+", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    for token, original in ellipses.items():
        text = text.replace(token, original)
    return text.strip()
