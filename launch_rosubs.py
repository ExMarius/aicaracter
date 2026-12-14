"""Punct de intrare pentru executabilul Windows (PyInstaller, --onefile --windowed)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "src"))

from ro_subs.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
