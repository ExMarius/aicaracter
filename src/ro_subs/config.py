"""Setarile aplicatiei, salvate in %APPDATA%\\RoSubsGenshin\\config.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .theme import PANEL_BG_DEFAULT, normalize_panel_bg

APP_NAME = "RoSubsGenshin"


def config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULT_CONFIG_PATH = config_dir() / "config.json"


@dataclass
class Config:
    # sursa: "monitor" (tot ecranul), "window" (urmarim aplicatia) sau "region"
    source: str = "auto"
    window_title: str = ""
    # zona de captura (coordonate fizice). None = tot ecranul principal
    region: list[int] | None = None
    monitor: int = 1
    # procesare
    interval: float = 0.35         # secunde intre capturi (mai rapid)
    process_scale: float = 0.67    # redimensionare inainte de OCR (viteza)
    show_original: bool = False    # textul englez sub traducere (implicit: doar romana)
    settle_seconds: float = 0.4    # cat asteptam randul sa se termine (jocul scrie litera cu litera)
    quick_translate: bool = True   # traduce si numele/etichetele mici (mai rapid)
    speed_mode: str = "fast"       # "fast" (implicit) sau "normal"
    auto_hide: bool = True         # ascunde overlay-ul cand nu e text
    panel_mode: str = "in-place"  # acopera engleza si afiseaza o singura traducere
    panel_bg: str = PANEL_BG_DEFAULT  # panou opac, deschis, pentru text negru
    panel_opacity: float = 0.78    # pastrat pentru compatibilitate; textul in-place e opac
    mirror_fix: bool = True        # corecteaza capturile oglindite (DXGI flip)
    font_size: int = 18
    # traducere
    source_lang: str = "en"
    target_lang: str = "ro"
    proxy: str | None = None
    max_groups: int = 5
    max_new_translations: int = 6   # cate texte noi traducem pe cadru (restul din cache)
    # hotkeys (virtual key codes Windows)
    toggle_key: int = 0x77         # F8
    region_key: int = 0x76         # F7
    show_key: int = 0x75           # F6
    quit_key: int = 0x1B           # Esc (cu Ctrl)
    start_paused: bool = False
    # fereastra jocului; daca e gasita, captura o urmareste automat
    follow_game_window: bool = True
    game_window_titles: list[str] = field(default_factory=lambda: ["Genshin Impact"])

    def __post_init__(self) -> None:
        if self.panel_mode == "in-place":
            self.show_original = False

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        p = path or DEFAULT_CONFIG_PATH
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                known = {f for f in cls.__dataclass_fields__}
                data = {k: v for k, v in data.items() if k in known}

                # Migrare automata de la vechiul stil: cutii transparente albe
                # pe textul englez au lasat originalul vizibil si OCR-ul il
                # putea citi din nou. Inlocuim vechiul default cu panou opac.
                if data.get("panel_mode", "overlay") == "overlay":
                    data["panel_mode"] = "in-place"
                if data.get("panel_mode") not in {"in-place", "overlay"}:
                    data["panel_mode"] = "in-place"
                data["panel_bg"] = normalize_panel_bg(
                    data.get("panel_bg", "#0b0b10")
                )
                if data.get("panel_mode", "in-place") == "in-place":
                    data["show_original"] = False
                return cls(**data)
            except Exception:  # noqa: BLE001 - config corupt -> default
                pass
        return cls()

    def save(self, path: Path | None = None) -> None:
        p = path or DEFAULT_CONFIG_PATH
        p.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
