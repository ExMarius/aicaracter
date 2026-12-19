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
from collections import OrderedDict
from concurrent.futures import Future
from pathlib import Path

import requests

from .textutil import cache_key

log = logging.getLogger(__name__)

GOOGLE_HOSTS = (
    "translate.googleapis.com",
    "translate.google.com",
)
GOOGLE_PATH = "/translate_a/single"
DEFAULT_DELAY = 0.12  # rată medie sigură; permite totuși un burst mic pentru scene noi
DEFAULT_BURST = 3       # primele cereri pornesc imediat, nu una la fiecare 120 ms
MEM_CACHE_LIMIT = 4096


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
        self._inflight_lock = threading.Lock()
        self._inflight: dict[str, Future[str]] = {}
        self._rate_burst = DEFAULT_BURST
        self._rate_tokens = float(self._rate_burst)
        self._rate_updated = time.monotonic()
        self._db_lock = threading.Lock()
        self.last_error: str | None = None
        self._mem: OrderedDict[str, str] = OrderedDict()
        self._db: sqlite3.Connection | None = None
        if cache_path:
            path = Path(cache_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(
                str(path), check_same_thread=False, timeout=5.0
            )
            # WAL reduce blocajele când worker-ele citesc/scriu cache-ul simultan.
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.execute("PRAGMA busy_timeout=5000")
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
    def cache_key_for(self, text: str) -> str:
        """Cheia cache include perechea de limbi, nu doar textul sursă."""
        source = getattr(self, "source", "en").casefold()
        target = getattr(self, "target", "ro").casefold()
        return cache_key(f"{source}\0{target}\0{text}")

    def _remember(self, key: str, value: str) -> None:
        """LRU mic și bounded; sesiuni lungi nu umflă memoria la nesfârșit."""
        self._mem[key] = value
        self._mem.move_to_end(key)
        while len(self._mem) > MEM_CACHE_LIMIT:
            self._mem.popitem(last=False)

    def _cache_get(self, key: str) -> str | None:
        with self._db_lock:
            value = self._mem.get(key)
            if value is not None:
                self._mem.move_to_end(key)
                return value
            if self._db:
                row = self._db.execute(
                    "SELECT dst FROM translations WHERE key=?", (key,)
                ).fetchone()
                if row and row[0]:
                    self._remember(key, row[0])
                    return row[0]
        return None

    def _cache_put(self, key: str, src: str, dst: str) -> None:
        with self._db_lock:
            self._remember(key, dst)
            if self._db:
                self._db.execute(
                    "INSERT OR REPLACE INTO translations (key, src, dst, ts) VALUES (?,?,?,?)",
                    (key, src, dst, time.time()),
                )
                self._db.commit()

    # ------------------------------------------------------------------- api
    def _reserve_rate_slot(self) -> None:
        """Token bucket: păstrează rata medie, dar lansează 3 cereri în burst.

        Înainte, fiecare worker aștepta separat 120 ms chiar și la pornire,
        adăugând aproape 0,6 s la un cadru cu cinci traduceri noi. Burst-ul
        scurtează timpul până la primele răspunsuri fără să mărească rata medie.
        """
        if self.delay <= 0:
            return
        with self._lock:
            while True:
                now = time.monotonic()
                elapsed = max(0.0, now - self._rate_updated)
                self._rate_tokens = min(
                    float(self._rate_burst), self._rate_tokens + elapsed / self.delay
                )
                self._rate_updated = now
                if self._rate_tokens >= 1.0 - 1e-9:
                    self._rate_tokens = max(0.0, self._rate_tokens - 1.0)
                    return
                wait = (1.0 - self._rate_tokens) * self.delay
                time.sleep(wait)

    def _request_translation(self, text: str) -> str:
        self._reserve_rate_slot()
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
                response = self._session().get(
                    f"https://{host}{GOOGLE_PATH}", params=params, timeout=self.timeout
                )
                if response.status_code in (403, 429):
                    last_err = TranslateError(
                        f"Google Translate a refuzat cererea ({response.status_code}). "
                        "Încearcă mai târziu sau setează un proxy."
                    )
                    if attempt < 3:
                        time.sleep(0.4 * (attempt + 1))
                    continue
                response.raise_for_status()
                data = response.json()
                parts = [sentence.get("trans", "") for sentence in data.get("sentences", [])]
                out = "".join(parts).strip()
                if not out:
                    raise TranslateError(f"răspuns gol pentru: {text[:60]!r}")
                return out
            except Exception as exc:  # noqa: BLE001 - alternăm hosturi la erori de rețea
                last_err = exc
                log.debug("traducere eșuată (încercarea %s): %s", attempt + 1, exc)
                if attempt < 3:
                    time.sleep(0.25 * (attempt + 1))
        self.last_error = f"Nu am putut traduce ({last_err}). Verifică internetul."
        raise TranslateError(self.last_error)

    def translate(self, text: str, use_cache: bool = True) -> str:
        text = text.strip()
        if not text:
            return ""
        key = self.cache_key_for(text)
        if use_cache:
            hit = self._cache_get(key)
            if hit is not None:
                return hit

        # O singură cerere per cheie, chiar dacă aceeași replică ajunge simultan
        # prin OCR, testul de conexiune sau mai multe grupuri.
        with self._inflight_lock:
            future = self._inflight.get(key)
            owner = future is None
            if owner:
                future = Future()
                self._inflight[key] = future

        if not owner:
            result = future.result()
            if use_cache:
                try:
                    self._cache_put(key, text, result)
                except sqlite3.Error as exc:
                    log.debug("nu am putut scrie traducerea în cache: %s", exc)
            return result

        try:
            result = self._request_translation(text)
            if use_cache:
                try:
                    self._cache_put(key, text, result)
                except sqlite3.Error as exc:
                    # Un disc plin nu trebuie să transforme o traducere reușită
                    # într-o cerere de rețea repetată.
                    log.debug("nu am putut scrie traducerea în cache: %s", exc)
            self.last_error = None
            future.set_result(result)
            return result
        except Exception as exc:
            future.set_exception(exc)
            raise
        finally:
            with self._inflight_lock:
                if self._inflight.get(key) is future:
                    del self._inflight[key]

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
