"""Captura de ecran, cross-platform.

Pe Windows folosim mss (DXGI, ~10-30 ms pentru 1080p).
Pe macOS/Linux merge tot cu mss (modul de test / preview).
"""

from __future__ import annotations

import platform
from dataclasses import dataclass

import numpy as np


@dataclass
class Region:
    """Zona de captura in coordonate absolute de ecran (pixeli fizici)."""

    x: int
    y: int
    width: int
    height: int

    def scaled(self, factor: float) -> "Region":
        return Region(
            int(self.x * factor),
            int(self.y * factor),
            max(1, int(self.width * factor)),
            max(1, int(self.height * factor)),
        )


class ScreenCapturer:
    def __init__(self, monitor: int = 1, region: Region | None = None):
        import mss  # import lazy: nu vrem sa incarcam GUI-ul la import

        self._sct = mss.mss()
        self.monitor = monitor
        self.region = region or self.monitor_region()

    def monitor_region(self) -> Region:
        mon = self._sct.monitors[self.monitor]
        return Region(mon["left"], mon["top"], mon["width"], mon["height"])

    def grab(self, region: Region | None = None) -> np.ndarray:
        """Returneaza imaginea ca array BGR (compatibil OpenCV/RapidOCR)."""
        reg = region or self.region
        shot = self._sct.grab(
            {"left": reg.x, "top": reg.y, "width": reg.width, "height": reg.height}
        )
        frame = np.asarray(shot)  # BGRA
        return frame[:, :, :3].copy()

    def close(self) -> None:
        try:
            self._sct.close()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def platform_name() -> str:
        return platform.system()
