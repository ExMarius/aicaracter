"""100 regresii offline pentru păstrarea numelor în contexte de dialog."""

from __future__ import annotations

import pytest

from ro_subs.glossary import protect_terms, restore_terms


_NAMES = (
    "Teyvat",
    "Mondstadt",
    "Liyue",
    "Inazuma",
    "Sumeru",
    "Fontaine",
    "Natlan",
    "Nod-Krai",
    "Khaenri'ah",
    "Snezhnaya",
    "Dragonspine",
    "Enkanomiya",
    "Chasm",
    "Celestia",
    "Fatui",
    "Paimon",
    "Lumine",
    "Aether",
    "Neuvillette",
    "Arlecchino",
)

_CONTEXTS = (
    "I met {name}.",
    "Did you hear {name}?",
    "“{name},” Paimon asked, “are you certain?”",
    "They returned from {name}—at dawn; nobody followed...",
    "No {name}, no victory?!",
)

_CASES = tuple(
    pytest.param(name, context, id=f"{name}-{index + 1}")
    for name in _NAMES
    for index, context in enumerate(_CONTEXTS)
)
assert len(_CASES) == 100


@pytest.mark.parametrize(("name", "context"), _CASES)
def test_game_name_survives_punctuation_and_dialogue_context(name: str, context: str):
    """Tokenii de nume se restaurează exact, inclusiv în contexte punctuate."""
    source = context.format(name=name)
    protected, mapping = protect_terms(source)

    assert mapping, f"termenul {name!r} nu a fost protejat în {source!r}"
    assert restore_terms(protected, mapping) == source
