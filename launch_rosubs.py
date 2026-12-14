"""Punct de intrare pentru executabilul Windows (PyInstaller, --onefile --windowed).

Are si un mod de verificare (`RoSubs.exe --selftest`) folosit de CI, ca sa prindem
din timp lipsurile de împachetare (ex. tkinter, modele OCR).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))


def _write(text: str) -> None:
    """In --windowed nu exista stdout; scriem in fisier ca sa vedem rezultatul."""
    try:
        if sys.stdout is not None:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
    except Exception:  # noqa: BLE001
        pass
    paths = []
    exe_dir = Path(sys.executable).resolve().parent
    paths.append(exe_dir / "selftest-report.txt")  # langa exe (in CI: radacina repo)
    paths.append(Path.home() / "rosubs-selftest.txt")
    for out in paths:
        try:
            with out.open("a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except Exception:  # noqa: BLE001
            continue


def selftest() -> int:
    """Importa tot ce trebuie + incarca modelul OCR. Fara fereastra, fara joc."""
    import traceback

    ok = True
    checks: list[tuple[str, object]] = []

    def check(name: str, fn):
        nonlocal ok
        try:
            result = fn()
            checks.append((name, result))
        except Exception as exc:  # noqa: BLE001
            ok = False
            checks.append((name, f"EROARE: {exc.__class__.__name__}: {exc}"))
            traceback.print_exc()

    check("tkinter", lambda: __import__("tkinter").TkVersion)
    check("tkinter.ttk", lambda: __import__("tkinter.ttk", fromlist=["x"]).__name__)
    check("tkinter.font", lambda: __import__("tkinter.font", fromlist=["x"]).__name__)
    check("tkinter.messagebox", lambda: __import__("tkinter.messagebox", fromlist=["x"]).__name__)
    check("mss", lambda: __import__("mss").__name__)
    check("PIL", lambda: __import__("PIL").__version__)
    check("cv2", lambda: __import__("cv2").__version__)
    check("numpy", lambda: __import__("numpy").__version__)
    check("onnxruntime", lambda: __import__("onnxruntime").__version__)
    check("requests", lambda: __import__("requests").__version__)
    check("rapidocr", lambda: __import__("rapidocr").RapidOCR.__name__)
    check("ro_subs.config", lambda: __import__("ro_subs.config", fromlist=["Config"]).Config.__name__)
    check("ro_subs.app", lambda: __import__("ro_subs.app", fromlist=["main"]).main.__name__)
    check("ro_subs.overlay", lambda: __import__("ro_subs.overlay", fromlist=["Overlay"]).Overlay.__name__)

    def ocr_model():
        from ro_subs.ocr import OcrEngine

        engine = OcrEngine()
        # imagine mica, sintetica, ca sa nu depindem de fisiere externe
        import numpy as np

        img = np.full((80, 320, 3), 255, dtype=np.uint8)
        engine.read(img)
        return "model incarcat"

    check("OCR (PP-OCRv6)", ocr_model)

    for name, value in checks:
        _write(f"{'OK  ' if not str(value).startswith('EROARE') else 'FAIL'} {name}: {value}")

    _write("SELFTEST: " + ("OK" if ok else "ESUAT"))
    return 0 if ok else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()

    from ro_subs.app import main as app_main

    return app_main()


if __name__ == "__main__":
    sys.exit(main())
