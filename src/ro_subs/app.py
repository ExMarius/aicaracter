"""Aplicatia principala: fereastra mica de control + overlay de subtitrari.

Rulare:
    pythonw -m ro_subs.app            # fara consola (dublu-click pe start.bat)
    python  -m ro_subs.app --console  # cu log in consola
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from .capture import Region, ScreenCapturer
from .config import Config
from .types import Block
from .overlay import Overlay, RegionSelector, enable_dpi_awareness
from .pipeline import AsyncTranslator, Pipeline, build_groups
from .translator import Translator
from .win_util import (
    IS_WINDOWS,
    Hotkeys,
    active_window_title,
    find_window,
    is_foreground,
    window_rect,
)

log = logging.getLogger("ro_subs")


class RoSubsApp:
    def __init__(self, cfg: Config, root: tk.Tk):
        self.cfg = cfg
        self.root = root
        self.paused = cfg.start_paused
        self.running = True
        self._frame_lock = threading.Lock()
        self._latest_frame = None
        self._latest_frame_ts = 0.0
        self._busy = False
        self._idle_rounds = 0
        self._base_interval = max(0.25, cfg.interval)
        self._last_blocks: list[Block] = []
        self._last_blocks_ts = 0.0
        self._want_visible = False
        self._manual_override = False

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()

        self.overlay = Overlay(
            root,
            sw,
            sh,
            width_ratio=cfg.overlay_width_ratio,
            bottom_margin=cfg.overlay_bottom_margin,
        )
        self.overlay.f_ro.configure(size=cfg.font_size)
        self.overlay.f_speaker.configure(size=max(12, cfg.font_size - 5))
        self.overlay.f_orig.configure(size=max(10, cfg.font_size - 8))

        self.translator = Translator(
            source=cfg.source_lang,
            target=cfg.target_lang,
            cache_path=_cache_path(),
            proxy=cfg.proxy,
        )
        self.pipeline = Pipeline(self.translator, show_original=cfg.show_original)
        self.async_tr = AsyncTranslator(self.pipeline, self._on_blocks)

        self.capturer: ScreenCapturer | None = None
        self.game_hwnd: int | None = None
        self.region = Region(*cfg.region) if cfg.region else None

        self._build_panel()
        self._register_hotkeys()

        threading.Thread(target=self._capture_loop, daemon=True, name="capture").start()
        self.root.after(100, self._tick)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    # ------------------------------------------------------------------ UI
    def _build_panel(self) -> None:
        self.root.title("RoSubs - subtitrari Genshin in romana")
        self.root.geometry("420x200+40+40")
        self.root.configure(bg="#12151c")
        self.root.lift()

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TButton", padding=6)
        style.configure("TLabel", background="#12151c", foreground="#e8e8e8")
        style.configure("TCheckbutton", background="#12151c", foreground="#e8e8e8")

        title = tk.Label(
            self.root,
            text="RoSubs  •  EN ➜ RO",
            font=("Segoe UI", 14, "bold"),
            bg="#12151c",
            fg="#ffd257",
        )
        title.pack(pady=(10, 2))

        self.status_var = tk.StringVar(value="Pornesc...")
        tk.Label(
            self.root, textvariable=self.status_var, bg="#12151c", fg="#9aa0aa", font=("Segoe UI", 9)
        ).pack()

        row = tk.Frame(self.root, bg="#12151c")
        row.pack(pady=8)
        self.btn_toggle = ttk.Button(row, text="⏸  Pauza (F8)", command=self.toggle_pause)
        self.btn_toggle.pack(side="left", padx=4)
        ttk.Button(row, text="Zona (F7)", command=self.select_region).pack(side="left", padx=4)
        ttk.Button(row, text="Ieșire", command=self.quit).pack(side="left", padx=4)

        row2 = tk.Frame(self.root, bg="#12151c")
        row2.pack()
        self.var_orig = tk.BooleanVar(value=self.cfg.show_original)
        ttk.Checkbutton(
            row2, text="Arata și textul original", variable=self.var_orig, command=self._toggle_original
        ).pack(side="left", padx=4)

        tk.Label(
            self.root,
            text="F6 = arată/ascunde   •   F8 = pauză   •   F7 = zona dialogului   •   Ctrl+Esc = ieșire",
            bg="#12151c",
            fg="#6f7683",
            font=("Segoe UI", 8),
        ).pack(side="bottom", pady=6)

    def _toggle_original(self) -> None:
        self.cfg.show_original = bool(self.var_orig.get())
        self.pipeline.show_original = self.cfg.show_original

    def _register_hotkeys(self) -> None:
        self.hotkeys = Hotkeys()
        self.hotkeys.register(self.cfg.toggle_key, 0, "pauza")          # F8
        self.hotkeys.register(self.cfg.region_key, 0, "zona")           # F7
        self.hotkeys.register(self.cfg.show_key, 0, "afiseaza")         # F6
        self.hotkeys.register(self.cfg.quit_key, Hotkeys.MOD_CONTROL, "iesire")

    def _poll_hotkeys(self) -> None:
        for hid in self.hotkeys.poll():
            # inregistrate in ordine: 1 = pauza, 2 = zona, 3 = arata/ascunde, 4 = iesire
            if hid == 1:
                self.toggle_pause()
            elif hid == 2:
                self.select_region()
            elif hid == 3:
                self.toggle_overlay()
            elif hid == 4:
                self.quit()

    # -------------------------------------------------------------- control
    def toggle_pause(self) -> None:
        self.paused = not self.paused
        self.btn_toggle.configure(text="▶  Reia (F8)" if self.paused else "⏸  Pauza (F8)")
        if self.paused:
            self.overlay.update_blocks([])
            self.overlay.show(False)

    def toggle_overlay(self) -> None:
        """F6: arata/ascunde manual subtitrarea (ignora regula „doar peste joc")."""
        self._manual_override = not self._manual_override
        self.overlay.show(self._manual_override)

    def select_region(self) -> None:
        self.region = None  # capturam tot ecranul cat timp selecteaza
        box = RegionSelector(self.root, self.root.winfo_screenwidth(), self.root.winfo_screenheight()).run()
        if box:
            self.region = Region(*box)
            self.cfg.region = list(box)
            self.cfg.save()
            self.status_var.set(f"Zona setata: {box[2]}×{box[3]} la ({box[0]},{box[1]})")
            self._idle_rounds = 0

    def _on_blocks(self, blocks: list[Block]) -> None:
        self.root.after(0, self._apply_blocks, blocks)

    def _apply_blocks(self, blocks: list[Block]) -> None:
        self._last_blocks = blocks
        self.overlay.update_blocks(blocks, show_original=self.cfg.show_original)
        if blocks:
            self._last_blocks_ts = time.time()
        # vizibilitatea e decisa in _tick (doar cand jocul e in fata)

    def _game_in_front(self) -> bool:
        if not IS_WINDOWS:
            return True  # fara Windows nu avem cum sa stim
        if active_window_title().lower() in ("rosubs - subtitrari genshin in romana", "rosubs"):
            return False
        if self.game_hwnd is None:
            return True
        return is_foreground(self.game_hwnd)

    def _tick(self) -> None:
        if not self.running:
            return
        self._poll_hotkeys()
        # subtitrarea se ascunde cand jocul nu e activ, dialogul a disparut
        # de pe ecran sau suntem in pauza
        fresh = bool(self._last_blocks) and (time.time() - self._last_blocks_ts) < 4.0
        self._want_visible = fresh and not self.paused and self._game_in_front()
        if self._want_visible != self.overlay.visible and not self._manual_override:
            self.overlay.show(self._want_visible)
        if self._manual_override and not self._want_visible and not self._last_blocks:
            self._manual_override = False  # dialog nou/ disparut -> revenim la automat
        self.root.after(250, self._tick)

    # ---------------------------------------------------------------- loop
    def _ensure_capturer(self) -> ScreenCapturer | None:
        if self.capturer is None:
            try:
                self.capturer = ScreenCapturer(monitor=self.cfg.monitor)
            except Exception as exc:  # noqa: BLE001
                log.error("captura de ecran indisponibila: %s", exc)
                self.status_var_async("Captura de ecran indisponibila! Vezi consola.")
                return None
        return self.capturer

    def _current_region(self) -> Region | None:
        if self.game_hwnd and IS_WINDOWS and self.cfg.follow_game_window and self.region is None:
            rect = window_rect(self.game_hwnd)
            if rect and rect[2] > 200 and rect[3] > 200:
                return Region(*rect)
        return self.region

    def _capture_loop(self) -> None:
        while self.running:
            t0 = time.time()
            try:
                if self.paused:
                    time.sleep(0.2)
                    continue
                cap = self._ensure_capturer()
                if cap is None:
                    time.sleep(2)
                    continue
                if self.game_hwnd is None and IS_WINDOWS:
                    found = find_window("Genshin")
                    if found:
                        self.game_hwnd = found[0]
                        log.info("fereastra jocului: %s", found[1])
                region = self._current_region() or cap.monitor_region()
                frame = cap.grab(region)
                if self.cfg.process_scale != 1.0:
                    import cv2

                    frame = cv2.resize(
                        frame, None, fx=self.cfg.process_scale, fy=self.cfg.process_scale,
                        interpolation=cv2.INTER_AREA,
                    )
                with self._frame_lock:
                    self._latest_frame = frame
                    self._latest_frame_ts = time.time()
            except Exception as exc:  # noqa: BLE001
                log.debug("captura: %s", exc)
                time.sleep(0.5)
            elapsed = time.time() - t0
            time.sleep(max(0.0, self.cfg.interval - elapsed))

    def _process_loop(self) -> None:
        """OCR ruleaza in alt thread decat captura, ca sa nu pierdem cadre."""
        while self.running:
            if self.paused or self._busy:
                time.sleep(0.1)
                continue
            with self._frame_lock:
                frame = self._latest_frame
                ts = self._latest_frame_ts
            if frame is None or time.time() - ts > 3:
                time.sleep(0.1)
                continue
            self._busy = True
            t0 = time.time()
            try:
                lines = self.pipeline.read(frame)
                groups = build_groups(lines, frame.shape[0])
                self.async_tr.submit(groups)
                if groups:
                    self._idle_rounds = 0
                    self.status_var_async(f"Text detectat: {groups[0].text[:38]}...")
                else:
                    self._idle_rounds += 1
                    self.status_var_async("Fara text pe ecran")
            except Exception as exc:  # noqa: BLE001
                log.debug("OCR: %s", exc)
            finally:
                self._busy = False
            # cand ecranul e gol, rarim OCR-ul ca sa nu incarcam calculatorul
            spent = time.time() - t0
            idle_extra = 0.0 if self._idle_rounds < 2 else min(1.2, 0.2 * self._idle_rounds)
            time.sleep(max(0.0, self._base_interval - spent + idle_extra))

    def status_var_async(self, text: str) -> None:
        self.root.after(0, self.status_var.set, text)

    # ----------------------------------------------------------------- quit
    def quit(self) -> None:
        self.running = False
        try:
            self.async_tr.stop()
        except Exception:  # noqa: BLE001
            pass
        if self.capturer:
            self.capturer.close()
        self.cfg.save()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def _cache_path():
    from .config import DEFAULT_CONFIG_PATH

    return DEFAULT_CONFIG_PATH.parent / "subs_cache.sqlite"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Subtitrari live EN->RO pentru Genshin Impact")
    ap.add_argument("--console", action="store_true", help="log in consola")
    ap.add_argument("--debug", action="store_true", help="log detaliat")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    enable_dpi_awareness()
    cfg = Config.load()
    root = tk.Tk()
    app = RoSubsApp(cfg, root)
    threading.Thread(target=app._process_loop, daemon=True, name="ocr").start()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
