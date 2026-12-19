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

from .placement import place_box, place_in_place_box
from .theme import (
    FG_BORDER,
    FG_CHOICE,
    FG_ORIGINAL,
    FG_SPEAKER,
    FG_TRANSLATION,
    PANEL_BG_DEFAULT,
    TRANSPARENT_KEY,
    normalize_panel_bg,
)
from .types import Block

log = logging.getLogger(__name__)

IS_WINDOWS = platform.system() == "Windows"

BG = TRANSPARENT_KEY  # alias istoric pentru cheia de transparenta


def enable_dpi_awareness() -> None:
    """Coordonatele capturii si ale ferestrelor sa fie in pixeli fizici.

    Fara asta, pe ecrane cu scalare (125%/150%), captura e in pixeli fizici
    dar ferestrele Tk raporteaza pixeli „virtuali” -> cutiile apar deplasate.
    """
    if not IS_WINDOWS:
        return
    try:
        # per-monitor aware v2 (Windows 10 1703+)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:  # noqa: BLE001
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
        return
    except Exception:  # noqa: BLE001
        pass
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


def _make_colorkey_transparent(window: tk.Misc, color: str) -> bool:
    """Transparenta pe pixeli: tot ce are culoarea `color` devine invizibil.

    Asa fereastra poate fi mare cat ecranul, iar jocul se vede perfect printre
    cutiile de traducere. (LWA_COLORKEY; mult mai stabil decat -alpha pe GPU-uri.)
    """
    if not IS_WINDOWS:
        return False
    try:
        r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
        colorkey = r | (g << 8) | (b << 16)  # COLORREF e 0x00BBGGRR
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
        # LWA_COLORKEY=1 (transparent doar peste `bg`), alpha=255 pentru rest
        ok = bool(user32.SetLayeredWindowAttributes(hwnd, colorkey, 255, 0x00000001))
        if ok:
            # reimprospatam stilul ca Windows sa aplice transparenta
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)  # NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|FRAMECHANGED
        return ok
    except Exception as exc:  # noqa: BLE001
        log.debug("transparenta pe pixeli indisponibila: %s", exc)
        return False


def _exclude_from_capture(window: tk.Misc) -> bool:
    """Ascunde overlay-ul din capturi, dar il lasa vizibil jucatorului.

    WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+) lasa captura RoSubs sa vada
    originalul jocului de sub caseta opaca. Astfel putem verifica linia-sursa
    si oprim auto-traducerea fara sa mascăm engleza sau sa facem overlay-ul sa
    clipeasca. Daca API-ul nu exista, aplicatia foloseste masca clasica.
    """
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        fn = user32.SetWindowDisplayAffinity
        fn.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        # WDA_EXCLUDEFROMCAPTURE = 0x11 (Windows 10 version 2004+)
        return bool(fn(hwnd, 0x00000011))
    except Exception as exc:  # noqa: BLE001
        log.debug("nu pot exclude overlay-ul din captura: %s", exc)
        return False


class Overlay:
    """Acopera textul englez cu o caseta opaca si traducere neagra.

    Fereastra e mare cat tot desktopul, dar TRANSPARENTA in afara panourilor:
    se vad casetele desenate peste sursa, fara sa fure click-urile jocului.
    """

    def __init__(
        self,
        root: tk.Tk,
        x: int,
        y: int,
        width: int,
        height: int,
        mode: str = "in-place",
        bg: str = PANEL_BG_DEFAULT,
        alpha: float = 0.85,
        click_through: bool = True,
        font_family: str | None = None,
    ):
        self.root = root
        self.x = x
        self.y = y
        self.width = max(200, width)
        self.height = max(200, height)
        self.mode = mode if mode in ("overlay", "in-place") else "in-place"
        self.panel_bg = normalize_panel_bg(bg)
        # Cheia e separata de suprafata panoului: cutiile opace trebuie sa
        # aiba o culoare diferita, altfel Windows le-ar face si pe ele invizibile.
        if self.panel_bg.lower() == BG.lower():
            self.panel_bg = PANEL_BG_DEFAULT
        self.bg = self.panel_bg  # compatibilitate pentru setarile/logurile existente
        self.alpha = alpha
        self.visible = False
        self._manual = False
        self._drawn: list[int] = []

        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.configure(bg=BG)
        self._place_window()

        try:
            self.canvas = tk.Canvas(
                self.top, bg=BG, highlightthickness=0, bd=0,
                width=self.width, height=self.height,
            )
            self.canvas.pack(fill="both", expand=True)
        except tk.TclError as exc:  # fara display / eroare Tk
            log.error("nu pot crea panoul de traducere: %s", exc)
            self.canvas = None

        # Fundalul ferestrei devine invizibil; panourile folosesc panel_bg, care
        # este opac si diferit de aceasta cheie.
        self.colorkey_ok = False
        self.capture_excluded = False
        if IS_WINDOWS:
            self.top.update_idletasks()
            self.colorkey_ok = _make_colorkey_transparent(self.top, BG)
            self.capture_excluded = _exclude_from_capture(self.top)
            log.info("overlay exclus din captura Windows: %s", self.capture_excluded)
        if not self.colorkey_ok:
            try:
                self.top.attributes("-alpha", 0.96)
            except tk.TclError:
                pass

        family = font_family or self._pick_font()
        self.base_font_size = 17
        self._cur_size = None
        self.f_ro = tkfont.Font(family=family, size=self.base_font_size, weight="bold")
        self.f_speaker = tkfont.Font(family=family, size=13, weight="bold")
        self.f_small = tkfont.Font(family=family, size=11)

        if click_through:
            _make_click_through(self.top)
        if self.canvas is None:
            return

        self._last_key: tuple = ()
        self.last_boxes: list[tuple[int, int, int, int]] = []
        self._keep_on_top()

    # ---------------------------------------------------------------- window
    def _place_window(self) -> None:
        if IS_WINDOWS and (self.x != 0 or self.y != 0):
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
                user32.SetWindowPos(hwnd, 0, self.x, self.y, self.width, self.height, 0x0040)
                return
            except Exception:  # noqa: BLE001
                pass
        self.top.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")

    def _keep_on_top(self) -> None:
        if self.visible:
            try:
                self.top.attributes("-topmost", True)
                self.top.lift()
                if IS_WINDOWS:
                    user32 = ctypes.windll.user32
                    hwnd = user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
                    HWND_TOPMOST = -1
                    SWP = 0x0001 | 0x0002 | 0x0010  # NOSIZE|NOMOVE|NOACTIVATE
                    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP)
            except Exception:  # noqa: BLE001
                pass
        try:
            self.root.after(1200, self._keep_on_top)
        except tk.TclError:
            pass

    def set_font_size(self, size: int) -> None:
        size = max(10, int(size))
        self.base_font_size = size
        try:
            self.f_ro.configure(size=size)
            self.f_speaker.configure(size=max(9, size - 3))
            self.f_small.configure(size=max(8, size - 5))
        except tk.TclError:
            pass

    @staticmethod
    def _pick_font() -> str:
        return "Segoe UI" if IS_WINDOWS else "DejaVu Sans"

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
        """`mirror`: aplicatia vede captura oglindita (DXGI) si a corectat deja
        coordonatele; aici doar desenam normal (parametru pastrat pentru API)."""
        key = (
            tuple(
                (
                    b.speaker,
                    b.translation,
                    b.choice,
                    b.rect,
                    b.source_rect,
                    b.original if show_original else "",
                )
                for b in blocks
            ),
            show_original, self.mode,
        )
        if self.canvas is None or key == self._last_key:
            return
        self._last_key = key

        self.canvas.delete("all")
        self._sync_size()
        self._last_blocks_snapshot = list(blocks)
        drawn = sorted((b for b in blocks if b.rect and b.translation), key=lambda b: b.rect[1])
        # dreptunghiurile reale desenate (mascate din captura urmatoare pentru OCR)
        self.last_boxes = []
        for b in drawn:
            rect = self._draw_block(b, show_original=show_original)
            if rect:
                self.last_boxes.append(rect)

    def _avoid_speaker(self, b: Block, x: int, y: int, box_w: int, box_h: int) -> int:
        """Muta cutia daca ar acoperi numele vorbitorului („Chagin", „Paimon")."""
        sr = getattr(b, "speaker_rect", None)
        if not sr:
            return y
        ox, oy = self._real_origin()
        nx1, ny1, nx2, ny2 = sr[0] - ox, sr[1] - oy, sr[2] - ox, sr[3] - oy
        # fara suprapunere pe orizontala? atunci nu e problema
        if x + box_w <= nx1 - 2 or x >= nx2 + 2:
            return y
        if y + box_h <= ny1 - 2 or y >= ny2 + 2:
            return y
        # 1) urcam cutia deasupra numelui
        up = ny1 - box_h - 3
        if up >= 2:
            return up
        # 2) coboram cutia sub nume
        down = ny2 + 3
        if down + box_h <= self.height - 2:
            return down
        # 3) nu incape nici sus nici jos: o mutam lateral de nume
        return y

    def _box_color(self) -> str:
        return self.bg

    def _sync_size(self) -> None:
        """Daca Windows a scalat fereastra (DPI), marim canvasul cat fereastra reala."""
        try:
            cw = self.canvas.winfo_width()
            ch = self.canvas.winfo_height()
            if cw > 100 and ch > 100 and (abs(cw - self.width) > 4 or abs(ch - self.height) > 4):
                self.width, self.height = cw, ch
                log.debug("overlay redimensionat la %sx%s", cw, ch)
        except Exception:  # noqa: BLE001
            pass

    def _real_origin(self) -> tuple[int, int]:
        """Coltul stanga-sus AL FERESTREI, in pixeli fizici de ecran.

        Il intrebam pe Windows: Tk poate raporta coordonate "virtualizate" pe
        ecrane cu scalare, iar atunci cutiile apareau deplasate spre dreapta.
        """
        if IS_WINDOWS:
            try:
                from .win_util import physical_window_rect

                hwnd = ctypes.windll.user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
                rect = physical_window_rect(hwnd)
                if rect:
                    return rect[0], rect[1]
            except Exception:  # noqa: BLE001
                pass
        return self.x, self.y

    def _draw_block(self, b: Block, show_original: bool) -> tuple[int, int, int, int] | None:
        """Deseneaza un singur bloc si intoarce caseta reala in pixeli de ecran."""
        if not b.rect:
            return None
        in_place = self.mode == "in-place"
        source_rect = (b.source_rect or b.rect) if in_place else b.rect
        x1, y1, x2, y2 = source_rect
        # coordonate relative la fereastra overlay (origine reala, nu presupusa)
        ox, oy = self._real_origin()
        x1 -= ox
        y1 -= oy
        x2 -= ox
        y2 -= oy

        orig_w = max(90, x2 - x1)
        orig_h = max(18, y2 - y1)
        # Fontul urmeaza dimensiunea textului jocului; literele negre sunt
        # redesenate pe un fundal opac, deci nu se amesteca cu sursa engleza.
        est_size = max(9, int(orig_h * 0.62))
        size = min(self.base_font_size, est_size)
        if size != getattr(self, "_cur_size", None):
            self._cur_size = size
            try:
                self.f_ro.configure(size=size)
                self.f_speaker.configure(size=max(8, size - 3))
                self.f_small.configure(size=max(7, size - 4))
            except tk.TclError:
                pass

        # In-place inlocuieste originalul, deci nu adauga badge-uri, numele
        # vorbitorului sau engleza inca o data in aceeasi caseta.
        prefix = "" if in_place else ("▸ " if b.choice else ("• " if b.badge else ""))
        text = prefix + b.translation
        pad_x, pad_y = 7, 3
        short_label = orig_h <= 24 and len(text) <= 30
        line_h = self.f_ro.metrics("linespace") + 1
        show_original_here = show_original and not in_place
        show_speaker_here = bool(b.speaker) and not in_place

        if in_place:
            # Pastram caseta aproape de latimea sursei; pana la 25% in plus
            # este permis pentru romana, care uneori e mai lunga decat engleza.
            max_box_w = min(self.width - 4, max(orig_w, int(orig_w * 1.25)))
            content_w = max(1, max_box_w - 2 * pad_x)
            lines = [text] if short_label else self._wrap(text, content_w, self.f_ro)
        elif short_label:
            lines = [text]
        else:
            lines = self._wrap(text, int(orig_w * 1.6), self.f_ro)

        need_w = max(self.f_ro.measure(line) for line in lines) + 2 * pad_x
        if in_place:
            box_w = min(max(orig_w, need_w), self.width - 4)
        else:
            box_w = min(max(orig_w, need_w), int(self.width * 0.9))
        box_h = len(lines) * line_h + 2 * pad_y
        if show_speaker_here:
            box_h += self.f_speaker.metrics("linespace")
        if show_original_here:
            box_h += self.f_small.metrics("linespace")
        if in_place:
            # Acopera si textul sursa daca jocul il deseneaza pe mai multe randuri.
            box_h = max(box_h, orig_h + 4)

        cx = (x1 + x2) // 2
        if in_place:
            speaker_rect = getattr(b, "speaker_rect", None)
            if speaker_rect:
                speaker_rect = (
                    speaker_rect[0] - ox,
                    speaker_rect[1] - oy,
                    speaker_rect[2] - ox,
                    speaker_rect[3] - oy,
                )
            x, y = place_in_place_box(
                (x1, y1, x2, y2),
                box_w,
                box_h,
                self.width,
                self.height,
                speaker_rect=speaker_rect,
            )
        elif self.mode == "overlay":
            # Aceeasi geometrie ca in teste; rezerva si loc pentru un nume pe
            # care OCR-ul il rateaza (galben, mic, pe fundal incarcat).
            sr = getattr(b, "speaker_rect", None)
            name_space = 0 if (b.badge or b.choice) else int(line_h * 2.2)
            x, y = place_box(
                (x1 + ox, y1 + oy, x2 + ox, y2 + oy),
                box_w,
                box_h,
                self.width,
                self.height,
                speaker_rect=sr,
                name_space=name_space,
            )
            x -= ox
            y -= oy
        else:
            x = max(2, min(cx - box_w // 2, self.width - box_w - 2))
            y = max(2, min(y1, self.height - box_h - 2))

        # Fondul panoului este intentionat DIFERIT de cheia transparenta BG.
        # Astfel acopera literele englezesti, iar masca din captura evita
        # recitirea traducerii de catre OCR la cadrul urmator.
        self.canvas.create_rectangle(
            x, y, x + box_w, y + box_h, fill=self.panel_bg, outline=FG_BORDER
        )
        content_h = len(lines) * line_h
        ty = y + (max(pad_y, (box_h - content_h) // 2) if in_place else pad_y)
        if show_speaker_here:
            self.canvas.create_text(
                x + pad_x,
                ty,
                text=b.speaker,
                anchor="nw",
                fill=FG_SPEAKER,
                font=self.f_speaker,
            )
            ty += self.f_speaker.metrics("linespace")
        for line in lines:
            self.canvas.create_text(
                x + pad_x, ty, text=line, anchor="nw", fill=FG_TRANSLATION, font=self.f_ro
            )
            ty += line_h
        if show_original_here and b.original:
            self.canvas.create_text(
                x + pad_x,
                ty,
                text=b.original[:160],
                anchor="nw",
                fill=FG_ORIGINAL,
                font=self.f_small,
            )

        return (int(x + ox), int(y + oy), int(x + ox + box_w), int(y + oy + box_h))


    def show(self, visible: bool) -> None:
        self.visible = visible
        if self.canvas is None:
            return
        if visible:
            self.top.deiconify()
            self.top.attributes("-topmost", True)
            self.top.lift()
            if IS_WINDOWS and not self.capture_excluded:
                self.top.update_idletasks()
                self.capture_excluded = _exclude_from_capture(self.top)
                log.info("overlay exclus din captura Windows: %s", self.capture_excluded)
            self._last_key = ()
        else:
            self.canvas.delete("all")
            self.last_boxes = []
            self.top.withdraw()

    def toggle(self) -> bool:
        self.show(not self.visible)
        return self.visible

    def force_redraw(self, show_original: bool = False) -> None:
        """Redeseneaza exact ultimul continut (fara sa astepte blocuri noi)."""
        if self.canvas is None:
            return
        self.canvas.delete("all")
        self.last_boxes = []
        for b in getattr(self, "_last_blocks_snapshot", []):
            rect = self._draw_block(b, show_original=show_original)
            if rect:
                self.last_boxes.append(rect)

    def clear(self) -> None:
        if self.canvas is None:
            return
        self.canvas.delete("all")
        self.last_boxes = []
        self._last_key = ()


class RegionSelector:
    """Trage un dreptunghi peste ecran. Rezultatul e in pixeli fizici.

    rect = (x, y, width, height) = monitorul ales (sau tot desktopul virtual).
    Fereastra e normala (nu overrideredirect), ca sa functioneze pe orice Windows.
    """

    def __init__(self, root: tk.Tk, x: int = 0, y: int = 0, width: int | None = None,
                 height: int | None = None):
        self.root = root
        self.x = x
        self.y = y
        self.sw = int(width or root.winfo_screenwidth())
        self.sh = int(height or root.winfo_screenheight())
        self.result: tuple[int, int, int, int] | None = None

    def run(self) -> tuple[int, int, int, int] | None:
        sel = tk.Toplevel(self.root)
        sel.title("Alege zona de tradus")
        sel.attributes("-topmost", True)
        sel.configure(bg="#101418")
        sel.overrideredirect(False)
        sel.resizable(False, False)
        try:
            sel.attributes("-fullscreen", False)
        except tk.TclError:
            pass
        sel.geometry(f"{self.sw}x{self.sh}+{self.x}+{self.y}")
        if IS_WINDOWS:
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(sel.winfo_id()) or sel.winfo_id()
                # punem fereastra exact pe monitorul ales (inclusiv coordonate negative)
                user32.SetWindowPos(hwnd, -1, self.x, self.y, self.sw, self.sh, 0x0040)
            except Exception:  # noqa: BLE001
                pass
        else:
            sel.geometry(f"{self.sw}x{self.sh}+{max(0, self.x)}+{max(0, self.y)}")

        try:
            sel.attributes("-alpha", 0.35)
        except tk.TclError:
            pass

        # pe ecrane scalate, Tk primeste marimea in pixeli „virtuali”; o corectam
        # ca sa acopere exact monitorul (altfel apare ca un patratel intr-un colt)
        try:
            sel.update_idletasks()
            rw = sel.winfo_width()
            rh = sel.winfo_height()
            if rw > 100 and rh > 100:
                fx = self.sw / rw
                fy = self.sh / rh
                if abs(fx - 1) > 0.02 or abs(fy - 1) > 0.02:
                    user32 = ctypes.windll.user32 if IS_WINDOWS else None
                    if user32:
                        hwnd = user32.GetParent(sel.winfo_id()) or sel.winfo_id()
                        user32.SetWindowPos(hwnd, -1, self.x, self.y, self.sw, self.sh, 0x0040)
                        log.info("selector scalat corectat: %.2f/%.2f", fx, fy)
        except Exception as exc:  # noqa: BLE001
            log.debug("corectie scala selector: %s", exc)

        frame = tk.Frame(sel, bg="#101418", highlightthickness=0, bd=0)
        frame.pack(fill="both", expand=True)
        canvas = tk.Canvas(frame, bg="#101418", highlightthickness=0, bd=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)

        cw, ch = self.sw, self.sh
        canvas.create_text(
            cw // 2, 60,
            text="Trage cu mouse-ul un dreptunghi peste zona de tradus.\n"
                 "ENTER = tot ecranul, ESC = anuleaza, click dreapta = anuleaza",
            fill="#ffffff", font=("Segoe UI", 20, "bold"), justify="center",
        )
        hint = canvas.create_text(
            cw // 2, ch - 60, text="", fill="#ffd257", font=("Segoe UI", 18, "bold"),
        )

        st = {"x0": 0, "y0": 0, "rect": None, "drawing": False}

        def on_press(e):
            st["x0"], st["y0"] = e.x, e.y
            st["drawing"] = True
            if st["rect"]:
                canvas.delete(st["rect"])
            st["rect"] = canvas.create_rectangle(
                e.x, e.y, e.x + 1, e.y + 1, outline="#ffd257", width=4,
            )

        def on_drag(e):
            if not st["drawing"] or not st["rect"]:
                return
            canvas.coords(st["rect"], st["x0"], st["y0"], e.x, e.y)
            canvas.itemconfigure(
                hint, text=f"{abs(e.x - st['x0'])} × {abs(e.y - st['y0'])} px"
            )

        def finish(e=None):
            if not st["drawing"]:
                return
            st["drawing"] = False
            ex, ey = (e.x, e.y) if e is not None else (st["x0"], st["y0"])
            w, h = abs(ex - st["x0"]), abs(ey - st["y0"])
            if w < 60 or h < 24:
                self.result = (self.x, self.y, self.sw, self.sh)  # prea mic -> tot
            else:
                self.result = (
                    self.x + min(st["x0"], ex),
                    self.y + min(st["y0"], ey),
                    w, h,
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
        canvas.bind("<ButtonRelease-1>", finish)
        sel.bind("<Button-3>", cancel)
        sel.bind("<Return>", confirm)
        sel.bind("<KP_Enter>", confirm)
        sel.bind("<Escape>", cancel)
        sel.bind("<F7>", cancel)
        sel.after(50, lambda: (sel.lift(), sel.focus_force()))
        sel.grab_set()
        self.root.wait_window(sel)
        return self.result
