"""Fereastra de subtitrari (overlay) + selectarea zonei de captura.

Overlay-ul e o fereastra tkinter fara rama, mereu deasupra jocului.
Pe Windows e „click-through": mouse-ul trece prin ea, deci nu incurca jocul.
"""

from __future__ import annotations

import ctypes
import logging
import platform
import tkinter as tk
from tkinter import font as tkfont

from .types import Block

log = logging.getLogger(__name__)

IS_WINDOWS = platform.system() == "Windows"

BG = "#0d0d12"
FG_TRANSLATION = "#ffffff"
FG_SPEAKER = "#ffd257"
FG_ORIGINAL = "#9aa0aa"
FG_CHOICE = "#8fd3ff"


def enable_dpi_awareness() -> None:
    """Coordonatele mss si ale ferestrelor sa fie in pixeli fizici."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def _make_click_through(window: tk.Misc) -> None:
    """WS_EX_TRANSPARENT: click-urile trec prin fereastra, in joc."""
    if not IS_WINDOWS:
        return
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_NOACTIVATE = 0x08000000
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ctypes.windll.user32.SetWindowLongW(
            hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
        )
    except Exception as exc:  # noqa: BLE001
        log.debug("click-through indisponibil: %s", exc)


class Overlay:
    """Panou semi-transparent, ancorat jos, cu traducerea dialogului."""

    def __init__(
        self,
        root: tk.Tk,
        screen_width: int,
        screen_height: int,
        width_ratio: float = 0.74,
        bottom_margin: int = 96,
        font_family: str | None = None,
        click_through: bool = True,
        transparent: bool = True,
        background: str = BG,
    ):
        self.root = root
        self.screen_w = screen_width
        self.screen_h = screen_height
        self.width = int(screen_width * width_ratio)
        self.bottom_margin = bottom_margin
        self.visible = True
        self._click_through = click_through

        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.bg = background
        self.top.configure(bg=self.bg)
        if transparent:
            try:
                self.top.attributes("-alpha", 0.88)  # vezi prin panou
            except tk.TclError:
                pass
        else:
            try:
                self.top.attributes("-alpha", 1.0)  # panou opac, text mult mai lizibil
            except tk.TclError:
                pass

        family = font_family or self._pick_font()
        base = 21
        self.f_ro = tkfont.Font(family=family, size=base, weight="bold")
        self.f_speaker = tkfont.Font(family=family, size=max(12, base - 5), weight="bold")
        self.f_orig = tkfont.Font(family=family, size=max(10, base - 8))

        self.text = tk.Text(
            self.top,
            bg=self.bg,
            fg=FG_TRANSLATION,
            bd=0,
            highlightthickness=0,
            wrap="word",
            font=self.f_ro,
            padx=22,
            pady=14,
            spacing1=1,
            spacing2=2,
            spacing3=6,
            cursor="arrow",
        )
        self.text.pack(fill="both", expand=True)
        self.text.tag_configure("speaker", foreground=FG_SPEAKER, font=self.f_speaker)
        self.text.tag_configure("ro", foreground=FG_TRANSLATION, font=self.f_ro)
        self.text.tag_configure("orig", foreground=FG_ORIGINAL, font=self.f_orig)
        self.text.tag_configure("choice", foreground=FG_CHOICE, font=self.f_ro)
        self.text.configure(state="disabled")
        self.text.bind("<Button-1>", lambda e: "break")

        self.top.update_idletasks()
        if click_through:
            _make_click_through(self.top)
            self._watch_foreground()

        self._last_key: tuple = ()

    # ------------------------------------------------- prioritatea ferestrei
    def _watch_foreground(self) -> None:
        """Topmost doar peste fereastra activa; altfel panoul ar sari si peste
        browser sau Explorer. Verificam la fiecare 700 ms ce e in fata."""
        if not IS_WINDOWS:
            return
        try:
            user32 = ctypes.windll.user32
            fg = user32.GetForegroundWindow()
            own = user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
            active = int(fg) == int(own) or fg == 0
            if active:
                fg_title = ""
            else:
                length = user32.GetWindowTextLengthW(fg)
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(fg, buf, length + 1)
                fg_title = buf.value.lower()
            is_desktop = fg_title in ("", "program manager", "start")
            try:
                self.top.attributes("-topmost", not is_desktop)
            except tk.TclError:
                pass
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.after(700, self._watch_foreground)
        except tk.TclError:
            pass

    @staticmethod
    def _pick_font() -> str:
        if IS_WINDOWS:
            for cand in ("Segoe UI", "Tahoma", "Arial"):
                try:
                    tkfont.nametofont(cand)
                    return cand
                except tk.TclError:
                    continue
            return "Segoe UI"
        return "DejaVu Sans"

    # ------------------------------------------------------------------ draw
    def update_blocks(self, blocks: list[Block], show_original: bool = True) -> None:
        key = tuple(
            (b.speaker, b.translation, b.original if show_original else "", b.choice)
            for b in blocks
        )
        if key == self._last_key and self.visible:
            return
        self._last_key = key

        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for i, b in enumerate(blocks):
            if i:
                self.text.insert("end", "\n")
            if b.speaker:
                self.text.insert("end", b.speaker + "\n", "speaker")
            if b.translation:
                self.text.insert("end", b.translation + "\n", "choice" if b.choice else "ro")
            if show_original and b.original:
                self.text.insert("end", b.original + "\n", "orig")
        # scoatem ultimul newline
        self.text.delete("end-2c", "end-1c")
        self.text.configure(state="disabled")

        self._fit_and_place()

    def _fit_and_place(self) -> None:
        self.root.update_idletasks()
        # inaltimea ceruta de continut, plafonata la 42% din ecran
        wanted = self.text.count("1.0", "end", "update") or 1
        line_h = self.f_ro.metrics("linespace")
        height = min(int(self.screen_h * 0.42), int((wanted or 1) * line_h * 1.18))
        self.top.geometry(
            f"{self.width}x{height}+{(self.screen_w - self.width) // 2}+"
            f"{max(0, self.screen_h - height - self.bottom_margin)}"
        )
        if not self.visible:
            self.top.withdraw()
        else:
            self.top.deiconify()
            self.top.lift()

    def show(self, visible: bool) -> None:
        self.visible = visible
        if visible:
            self.top.deiconify()
            self.top.lift()
        else:
            self.top.withdraw()

    def toggle(self) -> bool:
        self.show(not self.visible)
        return self.visible


class RegionSelector:
    """Peste tot ecranul: tragi un dreptunghi. Rezultatul e in coordonate fizice."""

    def __init__(self, root: tk.Tk, screen_width: int, screen_height: int):
        self.root = root
        self.sw, self.sh = screen_width, screen_height
        self.result: tuple[int, int, int, int] | None = None

    def run(self) -> tuple[int, int, int, int] | None:
        sel = tk.Toplevel(self.root)
        sel.overrideredirect(True)
        sel.geometry(f"{self.sw}x{self.sh}+0+0")
        sel.attributes("-topmost", True)
        sel.configure(bg="#101418", cursor="crosshair")
        try:
            sel.attributes("-alpha", 0.45)
        except tk.TclError:
            pass

        canvas = tk.Canvas(sel, bg="#101418", highlightthickness=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)
        canvas.create_text(
            self.sw // 2,
            40,
            text="Trage un dreptunghi peste zona de text (dialog).\n"
            "Enter = confirma zona intregii ferestre, Esc = anuleaza.",
            fill="#ffffff",
            font=("Segoe UI", 16, "bold"),
            justify="center",
        )

        state = {"x0": 0, "y0": 0, "rect": None}

        def on_press(e):
            state["x0"], state["y0"] = e.x, e.y
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(
                e.x, e.y, e.x, e.y, outline="#ffd257", width=3
            )

        def on_drag(e):
            if state["rect"]:
                canvas.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

        def on_release(e):
            x1, y1 = state["x0"], state["y0"]
            x2, y2 = e.x, e.y
            if abs(x2 - x1) < 40 or abs(y2 - y1) < 20:
                self.result = (0, 0, self.sw, self.sh)  # prea mic -> tot ecranul
            else:
                self.result = (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
            sel.destroy()

        def confirm(_=None):
            self.result = (0, 0, self.sw, self.sh)
            sel.destroy()

        def cancel(_=None):
            self.result = None
            sel.destroy()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        sel.bind("<Return>", confirm)
        sel.bind("<Escape>", cancel)
        sel.focus_force()
        self.root.wait_window(sel)
        return self.result
