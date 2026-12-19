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
    # dreptunghiul textului original, in coordonate de ECRAN (pixeli fizici)
    rect: tuple[int, int, int, int] | None = None
    # eticheta scurta (nume NPC / buton): afisata ca atare, cu un punct colorat
    badge: bool = False
    # dreptunghiul numelui vorbitorului (in pixeli de ecran) - nu desenam peste el
    speaker_rect: tuple[int, int, int, int] | None = None
    # dreptunghiul exact al textului sursa, fara numele vorbitorului
    source_rect: tuple[int, int, int, int] | None = None

    def __post_init__(self) -> None:
        if self.source_rect is None:
            self.source_rect = self.rect
