"""Traducere EN -> RO prin endpoint-ul liber Google Translate (translate.googleapis.com).

Client subtire, fara dependinte in afara de `requests`. Cache pe disc
(subs_cache.sqlite) ca sa nu traducem de doua ori aceeasi linie, plus un mic
cache in memorie pentru viteza.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

import requests

from .textutil import cache_key

log = logging.getLogger(__name__)

GOOGLE_HOSTS = (
    "translate.googleapis.com",
    "translate.google.com",
)
GOOGLE_PATH = "/translate_a/single"
DEFAULT_DELAY = 0.12  # secunde intre cereri (mic, ca traducerea sa apara repede)


class TranslateError(RuntimeError):
    pass


class Translator:
    def __init__(
        self,
        source: str = "en",
        target: str = "ro",
        cache_path: str | os.PathLike | None = None,
        proxy: str | None = None,
        delay: float = DEFAULT_DELAY,
        timeout: float = 6.0,
    ):
        self.source = source
        self.target = target
        self.delay = delay
        self.timeout = timeout
        self._proxy = proxy
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
            )
        }
        # fiecare fir de lucru are sesiunea lui (Session nu e sigur pe mai multe fire)
        self._local = threading.local()

        self._lock = threading.Lock()
        self._db_lock = threading.Lock()
        self._last_call = 0.0
        self.last_error: str | None = None
        self._mem: dict[str, str] = {}
        self._db: sqlite3.Connection | None = None
        if cache_path:
            path = Path(cache_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(str(path), check_same_thread=False)
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS translations ("
                " key TEXT PRIMARY KEY, src TEXT, dst TEXT, ts REAL)"
            )
            self._db.commit()

    def _session(self) -> requests.Session:
        """Sesiunea HTTP a firului curent (cu connection reuse)."""
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(self._headers)
            # proxy explicit: http://host:port (altfel folosim setarile sistemului)
            sess.trust_env = self._proxy is None
            if self._proxy:
                sess.proxies.update({"http": self._proxy, "https": self._proxy})
            self._local.session = sess
        return sess

    # ------------------------------------------------------------------ cache
    def _cache_get(self, key: str) -> str | None:
        with self._db_lock:
            if key in self._mem:
                return self._mem[key]
            if self._db:
                row = self._db.execute(
                    "SELECT dst FROM translations WHERE key=?", (key,)
                ).fetchone()
                if row and row[0]:
                    self._mem[key] = row[0]
                    return row[0]
        return None

    def _cache_put(self, key: str, src: str, dst: str) -> None:
        with self._db_lock:
            self._mem[key] = dst
            if self._db:
                self._db.execute(
                    "INSERT OR REPLACE INTO translations (key, src, dst, ts) VALUES (?,?,?,?)",
                    (key, src, dst, time.time()),
                )
                self._db.commit()

    # ------------------------------------------------------------------- api
    def translate(self, text: str, use_cache: bool = True) -> str:
        text = text.strip()
        if not text:
            return ""
        key = cache_key(text)
        if use_cache:
            hit = self._cache_get(key)
            if hit is not None:
                return hit

        with self._lock:
            wait = self.delay - (time.time() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.time()

        params = {
            "client": "gtx",
            "sl": self.source,
            "tl": self.target,
            "dt": "t",
            "dj": "1",
            "q": text,
        }
        last_err: Exception | None = None
        for attempt in range(4):
            host = GOOGLE_HOSTS[attempt % len(GOOGLE_HOSTS)]
            try:
                r = self._session().get(
                    f"https://{host}{GOOGLE_PATH}", params=params, timeout=self.timeout
                )
                if r.status_code in (403, 429):
                    self.last_error = (
                        f"Google Translate a refuzat cererea ({r.status_code}). "
                        "Incearca mai tarziu sau seteaza un proxy."
                    )
                    time.sleep(1.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = r.json()
                parts = [s.get("trans", "") for s in data.get("sentences", [])]
                out = "".join(parts).strip()
                if not out:
                    raise TranslateError(f"raspuns gol pentru: {text[:60]!r}")
                if use_cache:
                    self._cache_put(key, text, out)
                self.last_error = None
                return out
            except Exception as exc:  # noqa: BLE001 - reincercam orice eroare de retea
                last_err = exc
                log.debug("traducere esuata (incercarea %s): %s", attempt + 1, exc)
                time.sleep(0.6 * (attempt + 1))
        self.last_error = f"Nu am putut traduce ({last_err}). Verifica internetul."
        raise TranslateError(self.last_error)

    def health_check(self) -> tuple[bool, str]:
        """Test rapid: chiar putem traduce acum?"""
        try:
            out = self.translate("Hello, traveler.", use_cache=False)
            return True, out
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)

    def close(self) -> None:
        with self._db_lock:
            if self._db:
                self._db.close()
                self._db = None

    def __enter__(self) -> "Translator":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def translate_file(in_path: str, out_path: str, proxy: str | None = None) -> int:
    """Utilitar: traduce fiecare linie netraducand-o pe cele deja traduse."""
    tr = Translator(proxy=proxy, cache_path=None)
    lines = Path(in_path).read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        if not line.strip():
            out.append(line)
        else:
            out.append(tr.translate(line, use_cache=False))
    Path(out_path).write_text("\n".join(out) + "\n", encoding="utf-8")
    return len([l for l in lines if l.strip()])
