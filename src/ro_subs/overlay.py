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


def _make_click_through(window: tk.Misc, enabled: bool = True) -> None:
    """WS_EX_TRANSPARENT: click-urile trec prin fereastra, in joc.

    Fara asta, o fereastra mare peste tot ecranul ar „fura” click-urile din joc.
    """
    if not IS_WINDOWS:
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOOLWINDOW = 0x00000080
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        add = WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        if enabled:
            add |= WS_EX_TRANSPARENT
        style = (style | add) if enabled else (style | WS_EX_LAYERED) & ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    except Exception as exc:  # noqa: BLE001
        log.debug("click-through indisponibil: %s", exc)


class Overlay:
    """Deseneaza traducerea EXACT peste textul original din joc.

    Doua moduri:
      - "overlay"  : un dreptunghi mic peste fiecare text (lizibil, nu acopera jocul)
      - "in-place" : scriem traducerea peste randul englez, in acelasi loc

    Fereastra e mereu deasupra, fara rama, fara focus si (pe Windows)
    click-through, deci poti juca in continuare.
    """

    def __init__(
        self,
        root: tk.Tk,
        x: int,
        y: int,
        width: int,
        height: int,
        mode: str = "overlay",
        bg: str = "#0b0b10",
        alpha: float = 0.78,
        click_through: bool = True,
        font_family: str | None = None,
    ):
        self.root = root
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.mode = mode
        self.bg = bg
        self.alpha = alpha
        self.visible = False
        self._manual = False

        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.configure(bg=self.bg)
        # fereastra acopera TOT desktopul; continutul e desenat doar peste text
        self._place_window()

        try:
            self.canvas = tk.Canvas(
                self.top,
                bg=self.bg,
                highlightthickness=0,
                bd=0,
                width=width,
                height=height,
            )
        except tk.TclError:  # nu exista display (test headless)
            self.canvas = None
            return

        # fereastra opaca functioneaza pe orice Windows/GPU (layered+alpha si
        # click-through nu se combina bine pe unele placi video).
        # Transparenta vine din faptul ca desenam DOAR peste textul tradus.
        try:
            self.top.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self.canvas.pack(fill="both", expand=True)

        family = font_family or self._pick_font()
        base = 18
        self.f_ro = tkfont.Font(family=family, size=base, weight="bold")
        self.f_speaker = tkfont.Font(family=family, size=max(10, base - 3), weight="bold")

        self.top.update_idletasks()
        if click_through:
            _make_click_through(self.top)

        self._last_key: tuple = ()
        self._drawn: list[int] = []
        self._move_to_bottom()
        self._keep_on_top()

    def _place_window(self) -> None:
        if self.x < 0 or self.y < 0:
            if IS_WINDOWS:
                try:
                    user32 = ctypes.windll.user32
                    hwnd = user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
                    user32.SetWindowPos(hwnd, 0, self.x, self.y, self.width, self.height, 0x0040)
                    return
                except Exception:  # noqa: BLE001
                    pass
        self.top.geometry(f"{self.width}x{self.height}+{max(0, self.x)}+{max(0, self.y)}")

    def _move_to_bottom(self) -> None:
        """Lasam fereastra in spatele celorlalte: cand nu e nimic de tradus,
        nu acopera nimic si nu blocheaza click-urile (desi e click-through)."""
        if not IS_WINDOWS:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
            HWND_BOTTOM = 1
            SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
            user32.SetWindowPos(
                hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
            )
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ fonts
    def set_font_size(self, size: int) -> None:
        self.f_ro.configure(size=max(10, int(size)))
        self.f_speaker.configure(size=max(9, int(size) - 3))

    @staticmethod
    def _pick_font() -> str:
        if IS_WINDOWS:
            return "Segoe UI"
        return "DejaVu Sans"

    # ------------------------------------------------------------------ draw
    def _wrap(self, text: str, max_width: int, font: tkfont.Font) -> list[str]:
        words = text.split()
        lines: list[str] = []
        cur = ""
        for w in words:
            trial = (cur + " " + w).strip()
            if font.measure(trial) <= max_width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines

    def update_blocks(
        self,
        blocks: list[Block],
        show_original: bool = False,
        mirror: bool = False,
    ) -> None:
        """Redeseneaza toate traducerile. blocks au `rect` in coordonate de ecran."""
        key = (
            tuple(
                (b.speaker, b.translation, b.choice, b.rect, b.original if show_original else "")
                for b in blocks
            ),
            show_original,
            mirror,
            self.mode,
        )
        if key == self._last_key:
            return
        self._last_key = key

        if self.canvas is None:
            return
        self.canvas.delete("all")
        for b in blocks:
            if not b.rect or not b.translation:
                continue
            self._draw_block(b, show_original=show_original, mirror=mirror)
        self.top.update_idletasks()

    def _draw_block(self, b: Block, show_original: bool, mirror: bool) -> None:
        assert b.rect is not None
        x1, y1, x2, y2 = b.rect
        w = max(60, x2 - x1)
        pad = 6

        text = b.translation
        if b.choice:
            text = "▸ " + text

        # cand e mult text, il lasam sa curga in jos (peste zona de dialog)
        lines = self._wrap(text, w - 2 * pad, self.f_ro)
        line_h = self.f_ro.metrics("linespace") + 2
        box_h = len(lines) * line_h + pad + 2
        if self.mode == "in-place":
            box_h = max(box_h, y2 - y1)  # acoperim textul englez

        x = x1 - 2
        y = y1 - 2
        if mirror:  # text oglindit -> il punem in acelasi dreptunghi, aliniat dreapta
            x = max(0, x - 30)

        # cutia acopera doar textul tradus, nu tot ecranul
        self.canvas.create_rectangle(x, y, x + w, y + box_h, fill=self.bg, outline="#2a2f3a")
        ty = y + pad // 2
        if b.speaker:
            self.canvas.create_text(
                x + pad, ty, text=b.speaker, anchor="nw", fill=FG_SPEAKER, font=self.f_speaker
            )
            ty += self.f_speaker.metrics("linespace")
        for line in lines:
            self.canvas.create_text(
                x + pad, ty, text=line, anchor="nw", fill=FG_TRANSLATION, font=self.f_ro
            )
            ty += line_h
        if show_original and b.original:
            self.canvas.create_text(
                x + pad, ty, text=b.original[:150], anchor="nw", fill=FG_ORIGINAL, font=self.f_speaker
            )

    def show(self, visible: bool) -> None:
        self.visible = visible
        if self.canvas is None:
            return
        if visible:
            self.top.deiconify()
            self.top.attributes("-topmost", True)
            self.top.lift()
            self._last_key = ()  # redeseneaza la urmatoarea actualizare
        else:
            self.canvas.delete("all")
            self.top.withdraw()
            self._move_to_bottom()

    def toggle(self) -> bool:
        self.show(not self.visible)
        return self.visible

    def set_click_through(self, enabled: bool) -> None:
        if self.canvas is not None:
            _make_click_through(self.top, enabled=enabled)

    def _keep_on_top(self) -> None:
        """Reasezam fereastra in fata la fiecare 1.5s: unele jocuri o trimit in spate."""
        if self.visible and self.canvas is not None:
            try:
                self.top.attributes("-topmost", True)
                if self._last_key:
                    self.top.lift()
            except tk.TclError:
                pass
        try:
            self.root.after(1500, self._keep_on_top)
        except tk.TclError:
            pass

    def clear(self) -> None:
        if self.canvas is not None:
            self.canvas.delete("all")
        self._last_key = ()


class RegionSelector:
    """Trage un dreptunghi peste ecran. Rezultatul e in pixeli fizici.

    rect = (x, y, width, height): monitorul ales (sau tot desktopul virtual).
    """

    def __init__(self, root: tk.Tk, x: int = 0, y: int = 0, width: int | None = None,
                 height: int | None = None):
        self.root = root
        self.x = x
        self.y = y
        self.sw = width or root.winfo_screenwidth()
        self.sh = height or root.winfo_screenheight()
        self.result: tuple[int, int, int, int] | None = None

    def _place(self, sel: tk.Toplevel) -> None:
        if IS_WINDOWS and (self.x < 0 or self.y < 0):
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(sel.winfo_id()) or sel.winfo_id()
                # SetWindowPos: x, y pot fi negative (monitor la stanga/sus)
                user32.SetWindowPos(hwnd, 0, self.x, self.y, self.sw, self.sh, 0x0040)
                return
            except Exception:  # noqa: BLE001
                pass
        sel.geometry(f"{self.sw}x{self.sh}+{self.x}+{self.y}")

    def run(self) -> tuple[int, int, int, int] | None:
        sel = tk.Toplevel(self.root)
        sel.overrideredirect(True)
        sel.attributes("-topmost", True)
        sel.configure(bg="#101418")
        try:
            sel.attributes("-alpha", 0.55)
        except tk.TclError:
            pass
        self._place(sel)

        canvas = tk.Canvas(sel, bg="#101418", highlightthickness=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)
        canvas.create_text(
            self.sw // 2,
            44,
            text="Trage un dreptunghi peste zona dorita.\n"
            "Enter = tot ecranul afisat aici, Esc = anuleaza.",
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
            x1, y1, x2, y2 = state["x0"], state["y0"], e.x, e.y
            if abs(x2 - x1) < 40 or abs(y2 - y1) < 20:
                self.result = (self.x, self.y, self.sw, self.sh)
            else:
                self.result = (
                    self.x + min(x1, x2),
                    self.y + min(y1, y2),
                    abs(x2 - x1),
                    abs(y2 - y1),
                )
            sel.destroy()

        def confirm(_=None):
            self.result = (self.x, self.y, self.sw, self.sh)
            sel.destroy()

        def cancel(_=None):
            self.result = None
            sel.destroy()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        sel.bind("<Return>", confirm)
        sel.bind("<Escape>", cancel)
        sel.bind("<Button-3>", cancel)
        sel.grab_set()
        sel.focus_force()
        self.root.wait_window(sel)
        return self.result
