"""Regresii pentru terminologie, cache, deduplicare și traseul rapid."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ro_subs.glossary import apply_glossary, postprocess, protect_terms, restore_terms
from ro_subs.pipeline import Pipeline, TextGroup
from ro_subs.translator import Translator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("The Seven Gnoses", "Cei șapte Gnozi"),
        ("the Seven Gnoses", "cei șapte Gnozi"),
        ("seven Gnoses", "șapte Gnozi"),
        ("Vision Hunt Decree", "Decretul Vânătorii de Viziuni"),
        ("VISION HUNT DECREE", "DECRETUL VÂNĂTORII DE VIZIUNI"),
        ("Elemental Resonance", "Rezonanță elementară"),
        ("the Adventurer's Guild", "breasla Aventurierilor"),
        ("The Adventurer’s Guild", "Breasla Aventurierilor"),
        ("the Statue of the Seven", "statuia celor Șapte"),
        ("Statue of the Seven", "Statuia celor Șapte"),
        ("the Teleport Waypoint", "punctul de teleportare"),
        ("Teleport Waypoint", "Punct de teleportare"),
        ("the Original Resin", "rășina originală"),
        ("Original Resin", "Rășină originală"),
    ],
)
def test_source_glossary_translates_full_game_terms(source: str, expected: str):
    protected, mapping = protect_terms(source)
    assert "⟦RO" in protected
    assert postprocess(restore_terms(protected, mapping)) == expected


@pytest.mark.parametrize(
    "source",
    [
        "xPaimonx",
        "SuperPaimon",
        "Paimonish",
        "abcGnoses",
        "nonHarbingerlike",
        "Visionary",
        "Khaenri'ahful",
    ],
)
def test_glossary_does_not_replace_name_substrings(source: str):
    protected, mapping = protect_terms(source)
    assert protected == source
    assert mapping == {}


def test_mixed_possessive_and_plain_names_get_distinct_stable_tokens():
    source = "Traveler's cloak, Traveler’s map, and Traveler belong to Khaenri'ah's heirs."
    protected, mapping = protect_terms(source)

    assert len(mapping) == 4
    assert restore_terms(protected, mapping) == source


def test_protection_tokens_are_stable_across_python_hash_seeds():
    code = (
        "from ro_subs.glossary import protect_terms; "
        "print(protect_terms(\"Paimon, Traveler's map, and Khaenri'ah's secret\")[0])"
    )
    outputs = []
    for seed in ("1", "73"):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        env["PYTHONPATH"] = str(ROOT / "src")
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(result.stdout.strip())
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Statue of the Seven", "Statuia celor Șapte"),
        ("The Seven Gnoses", "Cei șapte Gnozi"),
        ("Abyss Order and Abyss Mage", "Abyss Order and Abyss Mage"),
        ("Gnoza", "Gnosis"),
        ("Arhont", "Arhon"),
        ("The Vision Hunt Decree", "Decretul Vânătorii de Viziuni"),
        ("Elemental Resonance", "Rezonanță elementară"),
    ],
)
def test_post_translation_glossary_prefers_longest_terms(raw: str, expected: str):
    assert apply_glossary(raw) == expected


def test_cache_key_is_language_aware():
    english_to_romanian = Translator(source="en", target="ro", delay=0)
    french_to_romanian = Translator(source="fr", target="ro", delay=0)
    romanian_to_english = Translator(source="ro", target="en", delay=0)
    try:
        en_key = english_to_romanian.cache_key_for("Hello, traveler.")
        assert en_key != french_to_romanian.cache_key_for("Hello, traveler.")
        assert en_key != romanian_to_english.cache_key_for("Hello, traveler.")
        assert en_key == english_to_romanian.cache_key_for("Hello, traveler.")
    finally:
        english_to_romanian.close()
        french_to_romanian.close()
        romanian_to_english.close()


def test_token_bucket_allows_fast_burst_and_keeps_average_rate(monkeypatch):
    import ro_subs.translator as translator_module

    translator = Translator(delay=0.1)
    now = [100.0]
    waits: list[float] = []
    translator._rate_tokens = 3.0
    translator._rate_updated = now[0]

    def fake_sleep(duration: float) -> None:
        waits.append(duration)
        now[0] += duration

    monkeypatch.setattr(translator_module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(translator_module.time, "sleep", fake_sleep)
    try:
        for _ in range(6):
            translator._reserve_rate_slot()
        assert len(waits) == 3
        assert waits == pytest.approx([0.1, 0.1, 0.1])
    finally:
        translator.close()


def test_parallel_identical_requests_share_one_network_call(monkeypatch):
    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"sentences": [{"trans": "Bună, călătorule."}]}

    class Session:
        def __init__(self):
            self.calls = 0
            self.lock = threading.Lock()

        def get(self, url, *, params, timeout):
            with self.lock:
                self.calls += 1
            time.sleep(0.04)
            return Response()

    translator = Translator(delay=0)
    session = Session()
    monkeypatch.setattr(translator, "_session", lambda: session)
    barrier = threading.Barrier(8)

    def request() -> str:
        barrier.wait(timeout=2)
        return translator.translate("Hello, traveler.", use_cache=False)

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            outputs = list(pool.map(lambda _: request(), range(8)))
        assert outputs == ["Bună, călătorule."] * 8
        assert session.calls == 1
    finally:
        translator.close()


def test_sqlite_translation_cache_survives_reopening(tmp_path):
    path = tmp_path / "translations.sqlite"
    first = Translator(cache_path=path, delay=0)
    key = first.cache_key_for("Hello, traveler.")
    first._cache_put(key, "Hello, traveler.", "Bună, călătorule.")
    first.close()

    second = Translator(cache_path=path, delay=0)
    try:
        assert second._cache_get(key) == "Bună, călătorule."
        assert second._db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        second.close()


def test_pipeline_protects_terms_only_once_per_new_group(monkeypatch):
    import ro_subs.pipeline as pipeline_module

    class TranslatorStub:
        def _cache_get(self, key):
            return None

        def translate(self, text):
            return "RO: " + text

    pipeline = Pipeline.__new__(Pipeline)
    pipeline.translator = TranslatorStub()
    pipeline.max_groups = 1
    pipeline.max_new_per_frame = 1
    pipeline._executor = ThreadPoolExecutor(max_workers=1)
    group = TextGroup([], "Paimon found a complete secret.", (1, 2, 300, 40))
    original = pipeline_module.protect_terms
    calls = 0

    def counted(text):
        nonlocal calls
        calls += 1
        return original(text)

    monkeypatch.setattr(pipeline_module, "protect_terms", counted)
    try:
        blocks = pipeline.blocks_for([group])
        assert blocks and blocks[0].translation.startswith("RO: ")
        assert calls == 1
    finally:
        pipeline.close()
