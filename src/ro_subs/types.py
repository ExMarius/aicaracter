"""Tipuri comune (fara tkinter, ca sa mearga si headless)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Block:
    """Un bloc de dialog gata de afisat."""

    speaker: str = ""
    original: str = ""
    translation: str = ""
    choice: bool = False
    y: int = 0
