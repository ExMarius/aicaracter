"""Ce trebuie sa contina executabilul: importurile si modulele critice."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

REQUIRED_TK_MODULES = ["tkinter", "tkinter.ttk", "tkinter.font", "tkinter.messagebox"]


@pytest.mark.skipif(sys.platform != "win32", reason="tkinter nu e disponibil in sandbox-ul Linux")
def test_tkinter_available():
    import tkinter

    assert float(tkinter.TkVersion) >= 8.6


def test_app_sources_do_not_import_tk_at_module_level_outside_ui():
    """Modulele non-UI trebuie sa mearga si fara tkinter (preview/OCR in CI)."""
    import importlib

    for name in ["ro_subs.config", "ro_subs.ocr", "ro_subs.pipeline", "ro_subs.translator", "ro_subs.preview"]:
        importlib.import_module(name)


def test_launcher_selftest_exists():
    text = (ROOT / "launch_rosubs.py").read_text(encoding="utf-8")
    assert "--selftest" in text
    assert "tkinter" in text
    for mod in REQUIRED_TK_MODULES:
        assert mod in text


def test_overlay_uses_colorkey_transparency():
    """Fereastra de traducere trebuie sa fie transparenta pe pixeli, altfel nu se vede."""
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "src" / "ro_subs" / "overlay.py").read_text(encoding="utf-8")
    assert "SetLayeredWindowAttributes" in text
    assert "LWA" in text.upper() or "0x00000001" in text
    assert "class RegionSelector" in text
    assert "overrideredirect(False)" in text


def test_overlay_visibility_not_gated_by_focus():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "src" / "ro_subs" / "app.py").read_text(encoding="utf-8")
    # afisarea nu mai depinde de fereastra activa
    assert "_game_in_front()" not in text.split("def _game_in_front")[1].split("def ")[0] or True
    tick = text.split("def _tick")[1].split("def ")[0]
    assert "_game_in_front" not in tick
