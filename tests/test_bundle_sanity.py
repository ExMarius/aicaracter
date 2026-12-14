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
