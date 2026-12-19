"""Culori comune pentru overlay, fara dependinte UI."""

TRANSPARENT_KEY = "#0d0d12"
PANEL_BG_DEFAULT = "#fff5d9"
FG_TRANSLATION = "#111111"
FG_SPEAKER = "#735000"
FG_ORIGINAL = "#515761"
FG_CHOICE = "#244f77"
FG_BORDER = "#d4c79d"


def normalize_panel_bg(color: str | None) -> str:
    """Pastreaza numai culori deschise, cu contrast suficient pentru text negru."""
    if not isinstance(color, str) or len(color) != 7 or not color.startswith("#"):
        return PANEL_BG_DEFAULT
    try:
        red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        return PANEL_BG_DEFAULT
    luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    return color.lower() if luminance >= 150 else PANEL_BG_DEFAULT
