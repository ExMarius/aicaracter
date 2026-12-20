"""Aplicatia principala: fereastra mica de control + overlay de subtitrari.

Rulezi dublu-click pe RoSubs si aplicatia:
  - iti arata monitoarele si aplicatiile deschise (ca sa alegi sursa),
  - daca gaseste fereastra jocului, o alege singura,
  - traduce TOT ce apare pe ecranul ales: dialoguri, meniuri, obiecte, quest-uri,
  - scrie traducerea intr-un panou peste joc, fara sa atinga jocul.

Rulare:
    Rosubs.exe                      # executabilul (fara instalare)
    python -m ro_subs.app --list    # ce monitoare / aplicatii vede
    python -m ro_subs.app --quick   # fara fereastra de configurare
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk

from .capture import Region, ScreenCapturer
from .config import Config
from .overlay import Overlay, RegionSelector, enable_dpi_awareness
from .pipeline import (
    AsyncTranslator,
    EmptyTextDebounce,
    LineStabilizer,
    Pipeline,
    build_screen_groups,
    matching_source_blocks,
    same_scene,
)
from .placement import map_rect_to_screen
from .translator import Translator
from .types import Block
from .win_util import (
    IS_WINDOWS,
    Hotkeys,
    active_window_title,
    find_window,
    foreground_hwnd,
    is_foreground,
    is_window_mirrored,
    list_windows,
    monitor_rects,
    window_rect,
)

log = logging.getLogger("ro_subs")

GAME_TITLES = ("genshin",)


# =========================================================== surse de captura
@dataclass
class Source:
    """Ce capturam: un monitor intreg, o fereastra (aplicatie) sau o zona libera."""

    kind: str  # "monitor" | "window" | "region"
    monitor: int = 1
    hwnd: int | None = None
    title: str = ""
    region: Region | None = None

    def label(self) -> str:
        if self.kind == "monitor":
            return f"{self.title or 'Monitor'} (toate aplicatiile)"
        if self.kind == "window":
            return f"{self.title}"
        if self.region:
            r = self.region
            return f"Zona {r.width}×{r.height} la ({r.x},{r.y})"
        return "Zona"


def available_monitors() -> list[Source]:
    """Monitoarele reale, ca surse de captura."""
    out: list[Source] = []
    rects = monitor_rects()
    if rects:
        for idx, (left, top, width, height) in enumerate(rects):
            out.append(
                Source(
                    kind="monitor",
                    monitor=idx + 1,
                    title=f"Monitor {idx + 1} · {width}×{height}",
                )
            )
        return out
    try:
        import mss

        with mss.mss() as sct:
            for idx, mon in enumerate(sct.monitors[1:], start=1):
                out.append(
                    Source(
                        kind="monitor",
                        monitor=idx,
                        title=f"Monitor {idx} · {mon['width']}×{mon['height']}",
                    )
                )
    except Exception as exc:  # noqa: BLE001
        log.debug("nu pot citi monitoarele: %s", exc)
    return out or [Source(kind="monitor", monitor=1, title="Ecranul principal")]


def pick_default_source(cfg: Config) -> Source:
    """Alege automat sursa: fereastra jocului > monitorul salvat > monitorul 1."""
    if cfg.source == "window" and cfg.window_title:
        found = find_window(cfg.window_title)
        if found:
            return Source(kind="window", hwnd=found[0], title=found[1])
    for title in GAME_TITLES:
        found = find_window(title)
        if found:
            return Source(kind="window", hwnd=found[0], title=found[1])
    if cfg.source == "region" and cfg.region:
        return Source(kind="region", region=Region(*cfg.region))
    monitors = available_monitors()
    for mon in monitors:
        if mon.monitor == cfg.monitor:
            return mon
    return monitors[0] if monitors else Source(kind="monitor")


# ================================================================ aplicatia
class RoSubsApp:
    def __init__(self, cfg: Config, root: tk.Tk, source: Source | None = None):
        self.cfg = cfg
        self.root = root
        self.paused = cfg.start_paused
        self.running = True
        self._frame_lock = threading.Lock()
        self._latest_frame = None
        self._latest_frame_ts = 0.0
        self._busy = False
        self._idle_rounds = 0
        self._base_interval = max(0.2, cfg.interval)
        self._last_blocks: list[Block] = []
        self._last_blocks_ts = 0.0
        self._want_visible = False
        self._manual_override = False
        self._overlay_hold_until = 0.0
        self._translate_ok: bool | None = None
        self._empty_text = EmptyTextDebounce(grace=1.0)
        self._last_draw_ts = 0.0
        self._last_groups_seen = 0
        self._last_group_ts = 0.0
        self._stabilizer_disabled = False
        self._mirror_checked_for: int | None = None
        self._frame_size_for_ocr: tuple[int, int] | None = None
        self._region_mask: tuple[int, int, int, int] | None = None
        self._own_window_rect: tuple[int, int, int, int] | None = None
        self._drawn_rects: list[tuple[int, int, int, int]] = []
        self._last_frame_size: tuple[int, int] = (0, 0)
        self.mirrored = False

        self.source = source or pick_default_source(cfg)
        self.region = self.source.region

        dx, dy, dw, dh = self._desktop_size()
        self.overlay = Overlay(
            root,
            dx,
            dy,
            dw,
            dh,
            mode=cfg.panel_mode,
            bg=cfg.panel_bg,
            alpha=cfg.panel_opacity,
        )
        self.overlay.set_font_size(cfg.font_size)

        self.translator = Translator(
            source=cfg.source_lang,
            target=cfg.target_lang,
            cache_path=_cache_path(),
            proxy=cfg.proxy,
        )
        self.pipeline = Pipeline(
            self.translator,
            show_original=cfg.show_original,
            max_groups=cfg.max_groups,
            max_new_per_frame=cfg.max_new_translations,
        )
        self.stabilizer = LineStabilizer(settle=float(self.cfg.settle_seconds))
        self.async_tr = AsyncTranslator(self.pipeline, self._on_blocks)

        self.capturer: ScreenCapturer | None = None

        self._build_panel()
        self._register_hotkeys()

        threading.Thread(target=self._capture_loop, daemon=True, name="capture").start()
        threading.Thread(target=self._process_loop, daemon=True, name="ocr").start()
        threading.Thread(target=self._check_translation, daemon=True, name="health").start()
        self.root.after(100, self._tick)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    def _desktop_size(self) -> tuple[int, int, int, int]:
        """Tot desktopul virtual: (x, y, latime, inaltime)."""
        mons = monitor_rects()
        if mons:
            x0 = min(m[0] for m in mons)
            y0 = min(m[1] for m in mons)
            x1 = max(m[0] + m[2] for m in mons)
            y1 = max(m[1] + m[3] for m in mons)
            return x0, y0, x1 - x0, y1 - y0
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        return 0, 0, sw, sh

    # ------------------------------------------------------------------ UI
    def _build_panel(self) -> None:
        self.root.title("RoSubs - traducere in romana")
        self.root.geometry("480x360+40+40")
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
        style.configure("TLabelframe", background="#12151c", foreground="#ffd257")
        style.configure("TLabelframe.Label", background="#12151c", foreground="#ffd257")
        style.configure("TCombobox", padding=3)

        tk.Label(
            self.root, text="RoSubs  •  EN ➜ RO", font=("Segoe UI", 14, "bold"),
            bg="#12151c", fg="#ffd257",
        ).pack(pady=(10, 0))

        # --- alegerea sursei
        box = ttk.LabelFrame(self.root, text=" Ce traduc? ")
        box.pack(fill="x", padx=12, pady=8)

        row = tk.Frame(box, bg="#12151c")
        row.pack(fill="x", padx=8, pady=6)
        self.combo_sources: dict[str, Source] = {}
        self.source_var = tk.StringVar()
        self.combo = ttk.Combobox(row, textvariable=self.source_var, state="readonly", width=38)
        self.combo.pack(side="left", fill="x", expand=True)
        self.combo.bind("<<ComboboxSelected>>", self._on_source_selected)
        ttk.Button(row, text="↻", width=3, command=self.refresh_sources).pack(side="left", padx=(6, 0))

        row2 = tk.Frame(box, bg="#12151c")
        row2.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(row2, text="Alege zona (F7)", command=self.select_region).pack(side="left")
        ttk.Button(row2, text="Tot ecranul", command=self.use_full_monitor).pack(side="left", padx=6)
        self.var_auto = tk.BooleanVar(value=self.cfg.follow_game_window)
        ttk.Checkbutton(
            row2, text="Urmeaza jocul automat", variable=self.var_auto, command=self._toggle_follow
        ).pack(side="left", padx=6)

        # --- status + controale
        self.status_var = tk.StringVar(value="Pornesc...")
        tk.Label(
            self.root, textvariable=self.status_var, bg="#12151c", fg="#9aa0aa", font=("Segoe UI", 9),
            wraplength=440, justify="left",
        ).pack(fill="x", padx=16)

        row3 = tk.Frame(self.root, bg="#12151c")
        row3.pack(pady=8)
        self.btn_toggle = ttk.Button(row3, text="⏸  Pauza (F8)", command=self.toggle_pause)
        self.btn_toggle.pack(side="left", padx=4)
        ttk.Button(row3, text="Arata/ascunde (F6)", command=self.toggle_overlay).pack(side="left", padx=4)
        ttk.Button(row3, text="Ieșire", command=self.quit).pack(side="left", padx=4)

        row4 = tk.Frame(self.root, bg="#12151c")
        row4.pack(pady=(0, 6))
        ttk.Button(row4, text="Test traducere", command=self.show_test).pack(side="left", padx=4)
        ttk.Button(row4, text="Preview 5s", command=self.show_preview).pack(side="left", padx=4)
        ttk.Button(row4, text="Test desenare", command=self.show_draw_test).pack(side="left", padx=4)
        ttk.Button(row4, text="Diagnostic", command=self.show_diagnostic).pack(side="left", padx=4)

        row5 = tk.Frame(self.root, bg="#12151c")
        row5.pack(pady=(0, 4))
        tk.Label(row5, text="Viteză:", bg="#12151c", fg="#9aa0aa",
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        self.var_speed = tk.StringVar(value=self.cfg.speed_mode)
        for label, val in (("Rapidă", "fast"), ("Normală", "normal")):
            ttk.Radiobutton(
                row5, text=label, value=val, variable=self.var_speed,
                command=self._set_speed,
            ).pack(side="left", padx=4)

        self.var_settle = tk.BooleanVar(value=self.cfg.settle_seconds > 0)
        ttk.Checkbutton(
            self.root,
            text="Traduc doar când rândul e complet (nu literă cu literă)",
            variable=self.var_settle, command=self._toggle_settle,
        ).pack()

        self.var_orig = tk.BooleanVar(value=self.cfg.show_original)
        if self.cfg.panel_mode == "in-place":
            self.var_orig.set(False)
            tk.Label(
                self.root,
                text="Textul englez este acoperit; pe ecran rămâne o singură traducere.",
                bg="#12151c",
                fg="#9aa0aa",
                font=("Segoe UI", 8),
            ).pack()
        else:
            ttk.Checkbutton(
                self.root,
                text="Arata și textul original sub traducere",
                variable=self.var_orig,
                command=self._toggle_original,
            ).pack()

        # zona de mesaje (test / preview / erori) - mereu vizibila in fereastra
        self.toast_var = tk.StringVar(value="")
        self.toast = tk.Label(
            self.root, textvariable=self.toast_var, bg="#1d2430", fg="#ffd257",
            font=("Segoe UI", 10), wraplength=430, justify="left", padx=8, pady=6,
        )
        self.toast.pack(fill="x", padx=12, pady=(6, 2))

        tk.Label(
            self.root,
            text="F6 = arată/ascunde   •   F8 = pauză   •   F7 = zona   •   Ctrl+Esc = ieșire",
            bg="#12151c", fg="#6f7683", font=("Segoe UI", 8),
        ).pack(side="bottom", pady=6)

        self.refresh_sources(keep_selection=True)

    # ------------------------------------------------------- sursa de captura
    def refresh_sources(self, keep_selection: bool = False) -> None:
        """Reincarca lista de monitoare + aplicatii deschise."""
        items: list[Source] = []
        monitors = available_monitors()
        items.extend(monitors)

        windows = [
            (h, t) for h, t in (list_windows() if IS_WINDOWS else [])
            if "rosubs" not in t.lower() and t.lower() not in ("default ime", "msctfime ui")
        ]
        game_windows = [(h, t) for h, t in windows if any(g in t.lower() for g in GAME_TITLES)]
        other = [(h, t) for h, t in windows if (h, t) not in game_windows]
        # fereastra activa o punem prima intre „celelalte", e cel mai probabil ce vrei
        fg = foreground_hwnd()
        other.sort(key=lambda pair: (pair[0] != fg, pair[1].lower()))
        for hwnd, title in (game_windows + other)[:14]:
            label = f"🪟 {title[:46]}"
            items.append(Source(kind="window", hwnd=hwnd, title=title))
            items[-1].label = lambda s=items[-1], label=label: label  # type: ignore[method-assign]

        if self.region:
            items.append(Source(kind="region", region=self.region, title="Zona aleasa"))

        current_label = None
        self.combo_sources = {}
        values = []
        for src in items:
            label = src.label()
            base, n = label, 1
            while label in self.combo_sources:
                n += 1
                label = f"{base} ({n})"
            self.combo_sources[label] = src
            values.append(label)
            same = False
            if src.kind == self.source.kind == "monitor":
                same = src.monitor == self.source.monitor
            elif src.kind == self.source.kind == "window":
                same = src.hwnd == self.source.hwnd
            elif src.kind == self.source.kind == "region":
                same = True
            if same:
                current_label = label
        self.combo["values"] = values
        if keep_selection or not self.source_var.get():
            self.source_var.set(current_label or (values[0] if values else ""))
        self._update_status_for_source()

    def _on_source_selected(self, _event=None) -> None:
        src = self.combo_sources.get(self.source_var.get())
        if not src:
            return
        self.source = src
        self.region = src.region
        self.cfg.source = src.kind
        if src.kind == "monitor":
            self.cfg.monitor = src.monitor
            self.cfg.region = None
        elif src.kind == "window":
            self.cfg.window_title = src.title
        elif src.kind == "region" and src.region:
            self.cfg.region = [src.region.x, src.region.y, src.region.width, src.region.height]
        self.cfg.save()
        self._update_status_for_source()

    def _update_status_for_source(self) -> None:
        src = self.source
        if src.kind == "window":
            box = self._window_region()
            where = f" · fereastra {box.width}×{box.height}" if box else " · fereastra nu e vizibila"
            self.status_var.set(f"Traduc: {src.title[:50]}{where}")
        elif src.kind == "monitor":
            mons = available_monitors()
            title = next((m.title for m in mons if m.monitor == src.monitor), "")
            self.status_var.set(f"Traduc tot ce apare pe {title}")

    def _toggle_follow(self) -> None:
        self.cfg.follow_game_window = bool(self.var_auto.get())
        self.cfg.save()

    def use_full_monitor(self) -> None:
        monitors = available_monitors()
        src = next((m for m in monitors if m.monitor == self.source.monitor), monitors[0])
        self.source = src
        self.region = None
        self.cfg.source = "monitor"
        self.cfg.region = None
        self.cfg.monitor = src.monitor
        self.cfg.save()
        self.refresh_sources(keep_selection=True)

    def _selection_rect(self) -> tuple[int, int, int, int]:
        """Zona in care se poate desena cu F7: monitorul ales sau tot desktopul."""
        mons = monitor_rects()
        if self.source.kind == "monitor" and mons:
            idx = max(0, min(self.source.monitor - 1, len(mons) - 1))
            return mons[idx]
        if mons:
            x0 = min(m[0] for m in mons)
            y0 = min(m[1] for m in mons)
            x1 = max(m[0] + m[2] for m in mons)
            y1 = max(m[1] + m[3] for m in mons)
            return (x0, y0, x1 - x0, y1 - y0)
        return (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())

    def select_region(self) -> None:
        rect = self._selection_rect()  # (x, y, w, h) in pixeli fizici
        log.info("selectie zona pe rect=%s", rect)
        box = RegionSelector(self.root, *rect).run()
        if not box:
            return
        self.region = Region(*box)
        self.source = Source(kind="region", region=self.region)
        self.cfg.source = "region"
        self.cfg.region = list(box)
        self.cfg.save()
        self.status_var.set(f"Zona setata: {box[2]}×{box[3]} la ({box[0]},{box[1]})")
        self._idle_rounds = 0
        self.refresh_sources(keep_selection=True)

    def _window_region(self) -> Region | None:
        if self.source.kind != "window" or not self.source.hwnd:
            return None
        rect = window_rect(self.source.hwnd)
        if rect:
            return Region(*rect)
        return None

    def _current_region(self) -> Region | None:
        """Zona de captura acum: fereastra urmarita sau zona/monitorul fix."""
        box = self._window_region()
        if box and box.width > 200 and box.height > 200:
            return box
        if self.source.kind == "window":
            return None  # fereastra e inchisa -> nu capturam nimic
        if self.region:
            return self.region
        if self.source.kind == "monitor":
            cap = self.capturer
            if cap:
                mon = cap._sct.monitors[self.source.monitor]  # type: ignore[attr-defined]
                return Region(mon["left"], mon["top"], mon["width"], mon["height"])
        return None

    # -------------------------------------------------------------- hotkeys
    def _register_hotkeys(self) -> None:
        self.hotkeys = Hotkeys()
        self.hotkeys.register(self.cfg.toggle_key, 0, "pauza")          # F8
        self.hotkeys.register(self.cfg.region_key, 0, "zona")           # F7
        self.hotkeys.register(self.cfg.show_key, 0, "afiseaza")         # F6
        self.hotkeys.register(self.cfg.quit_key, Hotkeys.MOD_CONTROL, "iesire")

    def _poll_hotkeys(self) -> None:
        for hid in self.hotkeys.poll():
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
        """F6: arata/ascunde manual cutiile de traducere."""
        self._manual_override = not self.overlay.visible
        self.overlay.show(not self.overlay.visible)
        self.status_var.set(
            "Traducere: ARATATA" if self.overlay.visible else "Traducere: ASCUNSA (F6)"
        )

    def _demo_blocks(self) -> list[Block]:
        """Un text de test, asezat in mijlocul monitorului ales."""
        region = self._current_region()
        if region is None:
            dx, dy, dw, dh = self._desktop_size()
            region = Region(dx, dy, dw, dh)
        w = int(min(region.width * 0.6, 900))
        x = region.x + (region.width - w) // 2
        y = region.y + int(region.height * 0.42)
        return [
            Block(
                speaker="RoSubs · TEST",
                original="When Irmsinul was burned... the Pyro Gnosis was reduced to ashes along with it.",
                translation="TEST RoSubs — Când a fost ars Irmsinul... Gnosisul Pyro a fost redus la cenușă odată cu el.",
                rect=(x, y, x + w, y + 60),
            )
        ]

    def show_draw_test(self) -> None:
        """Arata 3 cutii de proba 6 secunde: izoleaza 'desenarea' de OCR/traducere."""
        try:
            from .types import Block as _B

            region = self._current_region() or self.region
            if region is not None:
                cx = region.x + region.width // 2
                cy = region.y + region.height // 2
            else:
                cx, cy = 800, 600
            demo = [
                _B(speaker="RoSubs", original="Demo", translation="TEST DESENARE - sus",
                   y=cy - 220, rect=(cx - 160, cy - 200, cx + 160, cy - 176)),
                _B(original="Demo", translation="TEST DESENARE - centru", badge=True,
                   y=cy, rect=(cx - 160, cy, cx + 160, cy + 24)),
                _B(original="Demo", translation="TEST DESENARE - jos", speaker="RoSubs",
                   y=cy + 220, rect=(cx - 160, cy + 220, cx + 160, cy + 244)),
            ]
            self.overlay.update_blocks(demo, show_original=False, mirror=self.mirrored)
            self.overlay.show(True)
            self._manual_override = True
            self._drawn_rects = []
            self.root.after(6000, self._end_draw_test)
            log.info("test desenare: overlay=%sx%s", self.overlay.width, self.overlay.height)
            self.toast_msg("Ar trebui sa vezi 3 cutii (sus, centru, jos) timp de 6 secunde. "
                           "Daca NU le vezi, e o problema de desenare - apasa Diagnostic.", 10)
        except Exception as exc:  # noqa: BLE001
            log.exception("test desenare esuat")
            self.toast_msg(f"Test desenare esuat: {exc}", 20)

    def _end_draw_test(self) -> None:
        self._manual_override = False
        self.overlay.show(False)

    def show_diagnostic(self) -> None:
        """Scrie in log tot ce ne trebuie ca sa repar o deplasare: captura + metrici."""
        try:
            region = self._current_region()
            cap = self._ensure_capturer()
            if region is None or cap is None:
                self.toast_msg("Nu am sursa de captura aleasa.")
                return
            frame = cap.grab(region)
            self._debug_dump_once(frame)
            log.info(
                "DIAGNOSTIC: sursa=%s region=%s frame=%sx%s process_scale=%.2f "
                "overlay=(%s,%s %sx%s) vizibil=%s capture_excluded=%s mirrored=%s dpi_scale=%.2f",
                self.source.kind, region, frame.shape[1], frame.shape[0],
                self.cfg.process_scale, *self.overlay._real_origin(),
                self.overlay.width, self.overlay.height, self.overlay.visible,
                self.overlay.capture_excluded, self.mirrored,
                self.root.winfo_fpixels("1i") / 96.0,
            )
            # unde s-a oprit lantul OCR -> traducere -> desen
            lines = self.pipeline.read(frame)
            groups = build_screen_groups(lines, frame.shape[0])
            log.info(
                "DIAGNOSTIC lant: ocr_linii=%d grupuri=%d ultimele_blocuri=%d "
                "grupe_asteptate=%d traducere_ok=%s pause=%s stabilizator_settle=%.1f",
                len(lines), len(groups), len(self._last_blocks),
                self._last_groups_seen, self._translate_ok, self.paused,
                self.stabilizer.settle,
            )
            for ln in lines[:12]:
                log.info("  OCR: %r %.2f y=%s-%s", ln.text[:60], ln.score, ln.y1, ln.y2)
            from .config import DEFAULT_CONFIG_PATH
            self.toast_msg(
                f"Diagnostic scris. Trimite fișierele din {DEFAULT_CONFIG_PATH.parent} "
                "(rosubs.log + captura_debug.png).", 20,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("diagnostic esuat")
            self.toast_msg(f"Diagnostic esuat: {exc}")

    def show_test(self) -> None:
        """Verifica TOT: desenarea cutiei + traducerea Google, si scrie rezultatul aici."""
        self.overlay.show(True)
        self.overlay.update_blocks(self._demo_blocks(), show_original=False, mirror=False)
        self.status_var.set("TEST: vezi cutia «TEST RoSubs» pe monitorul ales?")

        def worker():
            ok, info = self.translator.health_check()
            self._translate_ok = ok
            if ok:
                msg = f"✓ Desenarea merge (cutia TEST). ✓ Traducerea merge: „{info}”"
            else:
                msg = f"Desenarea merge? Cutia TEST ar trebui sa fie pe ecran. ✗ Traducerea NU merge: {info[:90]}"
            self.root.after(0, self.toast_msg, msg, 20)

        threading.Thread(target=worker, daemon=True, name="test").start()

    def show_preview(self) -> None:
        """O captura ACUM: OCR + traducere + afisare (test complet, sincron)."""
        region = self._current_region()
        if region is None:
            self.status_var.set("Alege intai un monitor sau o aplicatie.")
            return
        cap = self._ensure_capturer()
        if cap is None:
            return
        try:
            import cv2

            frame = cap.grab(region)
            if self.cfg.process_scale != 1.0:
                frame = cv2.resize(frame, None, fx=self.cfg.process_scale, fy=self.cfg.process_scale,
                                   interpolation=cv2.INTER_AREA)
            lines = self.pipeline.read(frame)
            groups = build_screen_groups(lines, frame.shape[0])
            self._last_frame_size = (frame.shape[1], frame.shape[0])
            self._to_screen_coords(groups)
            blocks = self.pipeline.blocks_for(groups)
            if not blocks:
                self.status_var.set("Nu am gasit text de tradus pe ecran.")
                return
            self.overlay.show(True)
            self.overlay.update_blocks(blocks, show_original=self.cfg.show_original, mirror=self.mirrored)
            self._log_placement(blocks)
            first = blocks[0]
            self.toast_msg(
                f"PREVIEW ({len(blocks)} texte):  „{first.original[:90]}”  →  „{first.translation[:160]}”",
                20,
            )
            self.status_var.set(f"Preview: {len(blocks)} texte traduse.")
            self.root.after(10000, lambda: self.overlay.update_blocks([], False, False))
        except Exception as exc:  # noqa: BLE001
            log.exception("preview esuat")
            self.status_var.set(f"Preview esuat: {exc}")

    def toast_msg(self, text: str, seconds: int = 12) -> None:
        """Mesaj vizibil in fereastra noastra (nu depinde de overlay)."""
        try:
            self.toast_var.set(text)
            self.root.after(seconds * 1000, lambda: self.toast_var.set(""))
        except tk.TclError:
            pass

    def _set_speed(self) -> None:
        """Rapida: traduce imediat ce randul s-a oprit din scris (~0.4s)."""
        fast = self.var_speed.get() == "fast"
        self.cfg.speed_mode = self.var_speed.get()
        self.cfg.settle_seconds = 0.4 if fast else 0.9
        self.cfg.interval = 0.35 if fast else 0.5
        self.stabilizer.settle = self.cfg.settle_seconds if self.var_settle.get() else 0.0
        self._base_interval = self.cfg.interval
        self.cfg.save()
        self.toast_msg(
            "Viteză rapidă: traducerea apare în ~0,4s după ce rândul s-a terminat."
            if fast else "Viteză normală (mai stabilă).", 8,
        )

    def _toggle_settle(self) -> None:
        self.cfg.settle_seconds = (0.4 if self.cfg.speed_mode == "fast" else 0.9) \
            if self.var_settle.get() else 0.0
        self.stabilizer.settle = self.cfg.settle_seconds
        self.cfg.save()
        self.toast_msg(
            "Traduc când rândul s-a oprit din scris (~1s)." if self.var_settle.get()
            else "Traduc imediat ce apare text (poate pâlpâi).", 8,
        )

    def _toggle_original(self) -> None:
        if self.cfg.panel_mode == "in-place":
            self.var_orig.set(False)
            self.cfg.show_original = False
        else:
            self.cfg.show_original = bool(self.var_orig.get())
        self.pipeline.show_original = self.cfg.show_original
        self.cfg.save()

    def _on_blocks(self, blocks: list[Block]) -> None:
        if not blocks:
            # Cadrele fara text sunt debounced pe firul OCR; un callback gol
            # izolat nu trebuie sa palpaie overlay-ul.
            return
        try:
            self.root.after(0, self._apply_blocks, blocks)
        except RuntimeError:
            pass  # fereastra s-a inchis

    def _draw_fallback(self) -> None:
        """Redeseneaza cache-ul doar daca el corespunde continutului curent."""
        blocks = self.async_tr.last_blocks
        if (
            blocks
            and self._last_blocks
            and not self.overlay.visible
            and same_scene(self._last_blocks, blocks)
        ):
            self._apply_blocks(blocks)

    def _log_placement(self, blocks: list[Block]) -> None:
        if not blocks:
            return
        try:
            ov = self.overlay
            ox, oy = ov._real_origin()
            b = blocks[0]
            log.info(
                "plasare: text=%s overlay_origin=(%s,%s) overlay_size=(%s,%s) "
                "demo_rect=%s primul_rect=%s",
                self.source.kind, ox, oy, ov.width, ov.height,
                self._demo_blocks()[0].rect, b.rect,
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("log plasare: %s", exc)

    def _clear_overlay_blocks(self) -> None:
        """Sterge si din model, si din canvas, ca fallback-ul sa nu le reinvie."""
        self._last_blocks = []
        self._last_blocks_ts = 0.0
        self._last_draw_ts = 0.0
        self._drawn_rects = []
        self.overlay.clear()
        if self.overlay.visible:
            self.overlay.show(False)

    def _apply_blocks_if_current(self, expected: list[Block], blocks: list[Block]) -> None:
        """Evita ca un callback OCR intarziat sa stearga o traducere mai noua."""
        if self._last_blocks == expected:
            self._apply_blocks(blocks)

    def _reconcile_blocks_with_ocr(self, groups) -> None:
        """Elimina traducerile care nu mai corespund sursei detectate acum."""
        if not groups or not self._last_blocks:
            return
        previous = list(self._last_blocks)
        retained = matching_source_blocks(previous, groups)
        if len(retained) == len(previous):
            # Reinnoim doar daca OCR-ul a recunoscut in continuare sursa acestei
            # traduceri; textul unrelated nu o poate tine agatata pe ecran.
            self._last_blocks_ts = time.time()
            return
        try:
            self.root.after(0, self._apply_blocks_if_current, previous, retained)
        except (RuntimeError, tk.TclError):
            pass  # fereastra s-a inchis

    def _apply_blocks(self, blocks: list[Block]) -> None:
        if not blocks:
            self._clear_overlay_blocks()
            return

        now = time.time()
        if self._same_scene(blocks):
            if now - self._last_blocks_ts > 6.0:
                # nu mai e "acelasi cadru": e o linie muribunda tinuta artificial
                self._clear_overlay_blocks()
                return
            self._last_blocks_ts = now  # doar reinnoim "prospetimea"
            # reimprospatam desenul la fiecare ~6s (jocul poate sterge suprapunerea)
            if self.overlay.visible and now - self._last_draw_ts > 6.0:
                self.overlay.force_redraw(show_original=self.cfg.show_original)
                self._last_draw_ts = now
            return
        self._last_draw_ts = now
        # daca mascarea ne-a furat numele vorbitorului, il luam din cadrul anterior
        prev = {b.translation: b.speaker for b in self._last_blocks if b.speaker}
        for b in blocks:
            if not b.speaker:
                b.speaker = prev.get(b.translation, "")
        self._last_blocks = blocks
        self.overlay.update_blocks(
            blocks, show_original=self.cfg.show_original, mirror=self.mirrored
        )
        self._drawn_rects = list(self.overlay.last_boxes)
        b0 = blocks[0]
        log.info(
            "desen: text_rect=%s cutie=%s ecran=%sx%s sursa=%s scara=%.3f",
            b0.rect, self._drawn_rects[0] if self._drawn_rects else None,
            self.overlay.width, self.overlay.height, self.source.kind,
            self.cfg.process_scale,
        )
        self._last_blocks_ts = time.time()
        if not self.overlay.visible:
            self.overlay.show(True)

    def _check_translation(self) -> None:
        """La pornire verificam daca traducerea chiar merge; scriem in fereastra."""
        ok, info = self.translator.health_check()
        self._translate_ok = ok
        if ok:
            self.status_var_async(f"Traducerea merge (test: „{info}”)")
        else:
            self.status_var_async(f"Traducerea NU merge: {info[:90]}")
            self.root.after(0, self.toast_msg,
                            f"ATENȚIE: traducerea online nu functioneaza acum ({info[:70]}). "
                            "OCR-ul citește textul, dar nu-l poate traduce.", 25)

    def _same_scene(self, blocks: list[Block]) -> bool:
        """Aceeasi replica in aceeasi pozitie, cu toleranta la zgomot OCR mic."""
        return same_scene(self._last_blocks, blocks)

    def _game_in_front(self) -> bool:
        if not IS_WINDOWS:
            return True
        title = active_window_title().lower()
        if title.startswith("rosubs"):
            return False  # fereastra noastra de control are focusul
        if self.source.kind == "window" and self.source.hwnd:
            return is_foreground(self.source.hwnd)
        # monitor: afisam atata timp cat nu e un dialog de sistem/desktop
        return bool(title) and title not in ("program manager", "start", "shell_traywnd")

    def _auto_follow_game(self) -> None:
        """Daca sursa e un monitor si apare fereastra jocului, o urmarim."""
        if not (IS_WINDOWS and self.cfg.follow_game_window):
            return
        if self.source.kind == "window" and self.source.hwnd and self._window_region():
            return
        found = find_window("Genshin") if self.cfg.follow_game_window else None
        if found:
            self.source = Source(kind="window", hwnd=found[0], title=found[1])
            log.info("urmaresc fereastra jocului: %s", found[1])
            self.refresh_sources(keep_selection=True)

    def _tick(self) -> None:
        if not self.running:
            return
        self._poll_hotkeys()
        self._auto_follow_game()
        # traducerea se vede ATATA TIMP cat textul e proaspat pe ecran.
        # (fereastra noastra de control poate avea focusul - nu conteaza)
        # status "in direct": se vede unde e blocajul
        if not self.paused:
            age_g = time.time() - self._last_group_ts
            if self._last_groups_seen and age_g < 2.0:
                self.status_var.set(f"OCR: {self._last_groups_seen} texte · traduc…")
            elif self._last_groups_seen and age_g < 8.0:
                self.status_var.set("OCR vede text, dar traducerea nu a ajuns la desen")
            elif self._last_blocks:
                self.status_var.set("Traducere pe ecran · aștept rând nou")
            else:
                self.status_var.set("Nu văd text pe ecran (verifică sursa/zona)")
        # Daca fallback-ul captureaza propria masca, OCR-ul nu poate sti inca
        # daca dialogul sursa a disparut; pastram atunci un timeout mai lung.
        empty_grace = 3.0 if (
            self.overlay.visible and self._drawn_rects and not self.overlay.capture_excluded
        ) else self._empty_text.grace
        if self._last_blocks and self._empty_text.expired(grace=empty_grace):
            self._clear_overlay_blocks()
        # auto-vindecare numai pentru continutul local inca valid
        self._draw_fallback()
        fresh = bool(self._last_blocks) and (time.time() - self._last_blocks_ts) < 12.0
        visible_now = fresh and not self.paused
        if visible_now and not self.overlay.visible:
            self.overlay.show(True)
        elif not visible_now and self.overlay.visible and not self._manual_override:
            self.overlay.show(False)
        self.root.after(250, self._tick)

    # ---------------------------------------------------------------- loop
    def _ensure_capturer(self) -> ScreenCapturer | None:
        if self.capturer is None:
            try:
                self.capturer = ScreenCapturer(monitor=self.source.monitor or 1)
            except Exception as exc:  # noqa: BLE001
                log.error("captura de ecran indisponibila: %s", exc)
                self.status_var_async("Captura de ecran indisponibila! Vezi consola.")
                return None
        return self.capturer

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
                region = self._current_region()
                if region is None:
                    self.status_var_async("Fereastra aleasa e inchisa sau ascunsa.")
                    time.sleep(0.5)
                    continue
                # verificam oglindirea o singura data pe fiecare fereastra
                if self.source.kind == "window" and self._mirror_checked_for != self.source.hwnd:
                    self._mirror_checked_for = self.source.hwnd
                    self.mirrored = bool(
                        self.cfg.mirror_fix and is_window_mirrored(self.source.hwnd)
                    )
                    log.info("oglindire fereastra %s: %s", self.source.hwnd, self.mirrored)
                raw = cap.grab(region)
                self._last_frame_size = (raw.shape[1], raw.shape[0])
                if self.mirrored:
                    raw = raw[:, ::-1].copy()  # captura DXGI e oglindita
                self._apply_mask(raw)
                frame = raw
                if self.cfg.process_scale != 1.0:
                    import cv2

                    frame = cv2.resize(
                        frame, None, fx=self.cfg.process_scale, fy=self.cfg.process_scale,
                        interpolation=cv2.INTER_AREA,
                    )
                self._frame_size_for_ocr = (frame.shape[1], frame.shape[0])
                with self._frame_lock:
                    self._latest_frame = frame
                    self._latest_frame_ts = time.time()
            except Exception as exc:  # noqa: BLE001
                log.debug("captura: %s", exc)
                time.sleep(0.5)
            elapsed = time.time() - t0
            time.sleep(max(0.0, self.cfg.interval - elapsed))

    def _process_loop(self) -> None:
        """OCR-ul ruleaza separat de captura, ca sa nu pierdem cadre."""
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
                self._last_frame_size = self._frame_size_for_ocr or (frame.shape[1], frame.shape[0])
                groups_all = build_screen_groups(lines, frame.shape[0])
                # bbox e in coordonatele cadrului redimensionat -> il trecem
                # in coordonate de ecran, ca overlay-ul sa deseneze exact peste text
                self._to_screen_coords(groups_all)
                groups_all = self._drop_own_window(groups_all)
                self._empty_text.observe(bool(groups_all))
                if groups_all:
                    self._last_groups_seen = len(groups_all)
                    self._last_group_ts = time.time()
                    self._reconcile_blocks_with_ocr(groups_all)
                # jocul scrie litera cu litera: nu traducem randul pana nu e gata
                # daca totusi nu s-a afisat nimic de mult timp, traducem imediat
                asteptare = self.stabilizer.settle
                if time.time() - self._last_draw_ts > 15.0:
                    asteptare = 0.0
                    self._stabilizer_disabled = True
                self.stabilizer.settle = asteptare
                try:
                    groups, pe_ecran = self.stabilizer.filter(groups_all)
                except Exception:  # noqa: BLE001 - un bug aici nu are voie sa opreasca traducerea
                    log.exception("stabilizator: eroare, traducem tot")
                    groups, pe_ecran = groups_all, 0
                if pe_ecran and not groups:
                    # Pastram traducerea numai daca OCR-ul a recunoscut acelasi
                    # text-sursa; o replica noua e stearsa de _reconcile_blocks.
                    self.status_var_async("Se scrie textul… (astept randul complet)")
                    time.sleep(0.12)
                    continue
                self.async_tr.submit(groups, signature=(frame.shape[1], frame.shape[0], self.source.kind))
                if groups:
                    self._idle_rounds = 0
                    preview = groups[0].text[:34]
                    suffix = ""
                    if self._translate_ok is False:
                        suffix = "  ⚠ traducerea nu merge (vezi mesajul de sus)"
                    self.status_var_async(f"{len(groups)} texte · {preview}…{suffix}")
                    log.info("OCR: %d texte, primul: %r", len(groups), preview)
                else:
                    self._idle_rounds += 1
                    self.status_var_async("Fara text pe ecran")
            except Exception as exc:  # noqa: BLE001
                log.warning("OCR: %s", exc, exc_info=True)
            finally:
                self._busy = False
            spent = time.time() - t0
            idle_extra = 0.0 if self._idle_rounds < 2 else min(1.2, 0.2 * self._idle_rounds)
            time.sleep(max(0.0, self._base_interval - spent + idle_extra))

    def _debug_dump_once(self, frame) -> None:
        """Salveaza o captura pentru diagnostic (o singura data, la cerere)."""
        try:
            import cv2
            from .config import DEFAULT_CONFIG_PATH

            out = DEFAULT_CONFIG_PATH.parent / "captura_debug.png"
            cv2.imwrite(str(out), frame)
            log.info("captura de debug salvata: %s", out)
        except Exception as exc:  # noqa: BLE001
            log.debug("debug dump: %s", exc)

    def _apply_mask(self, frame) -> None:
        """Fallback: acopera cutiile noastre daca Windows le include in captura.

        Pe Windows modern, WDA_EXCLUDEFROMCAPTURE lasa OCR-ul sa vada engleza
        de sub overlay si nu e nevoie de masca. Fara excludere, masca evita ca
        OCR-ul sa citeasca propria traducere si sa intre intr-un ciclu.
        """
        if (
            not self._drawn_rects
            or not self.overlay.visible
            or self.overlay.capture_excluded
        ):
            return
        region = self._current_region()
        if region is None:
            return
        ref_w, ref_h = frame.shape[1], frame.shape[0]  # cadrul brut primit
        if ref_w <= 0 or ref_h <= 0:
            return
        sx = ref_w / region.width
        sy = ref_h / region.height
        try:
            import cv2

            for (mx1, my1, mx2, my2) in self._drawn_rects:
                x1 = int((mx1 - region.x) * sx) - 8
                y1 = int((my1 - region.y) * sy) - 8
                x2 = int((mx2 - region.x) * sx) + 8
                y2 = int((my2 - region.y) * sy) + 8
                if x2 <= 0 or y2 <= 0 or x1 >= ref_w or y1 >= ref_h:
                    continue
                x1, y1 = max(0, x1), max(0, y1)
                x2, y2 = min(ref_w, x2), min(ref_h, y2)
                if x2 > x1 and y2 > y1:
                    frame[y1:y2, x1:x2] = 0  # negru: OCR-ul nu mai vede text acolo
        except Exception as exc:  # noqa: BLE001
            log.debug("mascare: %s", exc)

    def _own_window_screen_rect(self) -> tuple[int, int, int, int] | None:
        """Dreptunghiul ferestrei noastre de control, in pixeli de ecran."""
        try:
            self.root.update_idletasks()
            x = self.root.winfo_rootx()
            y = self.root.winfo_rooty()
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            if w > 50 and h > 50:
                return x, y, x + w, y + h
        except tk.TclError:
            pass
        return None

    def _drop_own_window(self, groups) -> list:
        """Scoate textele care vin din fereastra noastra (nu are rost sa le traducem)."""
        own = self._own_window_screen_rect()
        if not own:
            return groups
        ox1, oy1, ox2, oy2 = own
        kept = []
        for grp in groups:
            gx1, gy1, gx2, gy2 = grp.bbox
            inside = gx1 >= ox1 - 8 and gy1 >= oy1 - 8 and gx2 <= ox2 + 8 and gy2 <= oy2 + 8
            if not inside:
                kept.append(grp)
        return kept

    def _to_screen_coords(self, groups) -> None:
        """Dreptunghiurile OCR -> pixeli de ecran.

        OCR ruleaza pe cadrul redimensionat (process_scale), dar referinta
        corecta e cadrul brut: scalam intai la brut, apoi la ecran.
        """
        region = self._current_region()
        if region is None or not groups:
            return
        # cadrul pe care a rulat OCR
        fw, fh = self._last_frame_size
        if fw <= 0 or fh <= 0:
            return
        # ocr_pixels -> screen pixels (bbox e in coordonatele cadrului procesat)
        sx = region.width / fw
        sy = region.height / fh
        for grp in groups:
            grp.bbox = map_rect_to_screen(grp.bbox, region.x, region.y, sx, sy)
            if grp.source_rect is not None:
                grp.source_rect = map_rect_to_screen(
                    grp.source_rect, region.x, region.y, sx, sy
                )
            if grp.speaker_rect is not None:
                grp.speaker_rect = map_rect_to_screen(
                    grp.speaker_rect, region.x, region.y, sx, sy
                )

    def status_var_async(self, text: str) -> None:
        self.root.after(0, self.status_var.set, text)

    # ----------------------------------------------------------------- quit
    def quit(self) -> None:
        self.running = False
        try:
            self.async_tr.stop()
            self.pipeline.close()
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


def _print_sources() -> None:
    print("Monitoare:")
    for m in available_monitors():
        print(f"  [{m.monitor}] {m.title}")
    if IS_WINDOWS:
        print("\nFerestre deschise:")
        for hwnd, title in list_windows()[:40]:
            mark = " (activ)" if hwnd == foreground_hwnd() else ""
            print(f"  {title}{mark}")


def _setup_logging(debug: bool) -> None:
    """Log in fisier (mereu) + consola, daca exista (exe-ul ruleaza fara consola)."""
    from .config import DEFAULT_CONFIG_PATH

    handlers: list[logging.Handler] = []
    try:
        fh = logging.FileHandler(DEFAULT_CONFIG_PATH.parent / "rosubs.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handlers.append(fh)
    except Exception:  # noqa: BLE001
        pass
    if sys.stdout is not None:  # pythonw / exe fara consola nu au stdout
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handlers.append(sh)
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        handlers=handlers or [logging.NullHandler()],
        force=True,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RoSubs - traducere live EN->RO")
    ap.add_argument("--debug", action="store_true", help="log detaliat")
    ap.add_argument("--list", action="store_true", help="arata monitoarele si aplicatiile")
    ap.add_argument("--quick", action="store_true", help="porneste direct, cu sursa automata")
    args = ap.parse_args(argv)

    _setup_logging(args.debug)

    enable_dpi_awareness()

    if args.list:
        _print_sources()
        return 0

    cfg = Config.load()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        log.error("nu pot deschide fereastra: %s", exc)
        return 1
    source = pick_default_source(cfg) if args.quick else None
    RoSubsApp(cfg, root, source=source)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
