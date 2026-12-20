"""Regresii pentru terminologie, cache, deduplicare și traseul rapid."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from ro_subs.glossary import apply_glossary, postprocess, protect_terms, restore_terms
from ro_subs.pipeline import AsyncTranslator, Pipeline, TextGroup
from ro_subs.translator import Translator
from ro_subs.types import Block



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


def test_protection_tokens_have_deterministic_order_and_identity():
    from ro_subs.glossary import KEEP, _KEEP_ITEMS

    expected_order = tuple(
        sorted(KEEP, key=lambda term: (-len(term), term.casefold(), term))
    )
    assert _KEEP_ITEMS == expected_order

    source = "Paimon, Traveler's map, and Khaenri'ah's secret"
    first = protect_terms(source)
    second = protect_terms(source)
    assert first == second
    assert restore_terms(*first) == source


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


def test_first_ready_translation_is_emitted_before_a_slow_peer():
    fast = TextGroup(
        [],
        "This fast dialogue sentence has enough words for a network request.",
        (10, 20, 500, 60),
    )
    slow = TextGroup(
        [],
        "This slow dialogue sentence has enough words for a network request.",
        (10, 100, 500, 140),
    )
    slow_started = threading.Event()
    release_slow = threading.Event()
    fast_emitted = threading.Event()
    partials: list[list[Block]] = []

    class DelayedTranslator:
        def _cache_get(self, key):
            return None

        def translate(self, text):
            if "slow" in text:
                slow_started.set()
                assert release_slow.wait(timeout=2)
            return "RO: " + text

    pipeline = Pipeline.__new__(Pipeline)
    pipeline.translator = DelayedTranslator()
    pipeline.max_groups = 2
    pipeline.max_new_per_frame = 2
    pipeline._executor = ThreadPoolExecutor(max_workers=2)

    def on_partial(blocks):
        partials.append(blocks)
        if any(block.original == fast.text for block in blocks):
            fast_emitted.set()

    with ThreadPoolExecutor(max_workers=1) as caller:
        pending = caller.submit(pipeline.blocks_for, [slow, fast], on_partial)
        try:
            assert slow_started.wait(timeout=1)
            assert fast_emitted.wait(timeout=1), "fast result waited behind the slow request"
            assert len(partials[0]) == 1
        finally:
            release_slow.set()
            pipeline.close()
        assert len(pending.result(timeout=2)) == 2


def test_new_scene_can_translate_while_previous_scene_is_slow():
    old_started = threading.Event()
    release_old = threading.Event()
    old_finished = threading.Event()
    new_started = threading.Event()
    new_published = threading.Event()
    shown: list[str] = []

    class ScenePipeline:
        def blocks_for(self, groups, on_partial=None):
            if groups[0].text == "old scene":
                old_started.set()
                assert release_old.wait(timeout=3)
                old_finished.set()
                return [Block(translation="old", rect=(0, 0, 100, 20))]
            new_started.set()
            blocks = [Block(translation="new", rect=(0, 50, 100, 70))]
            if on_partial:
                on_partial(blocks)
            return blocks

    def on_blocks(blocks):
        shown.extend(block.translation for block in blocks)
        if "new" in shown:
            new_published.set()

    translator = AsyncTranslator(ScenePipeline(), on_blocks)
    old = TextGroup([], "old scene", (0, 0, 100, 20))
    new = TextGroup([], "new scene", (0, 50, 100, 70))
    try:
        translator.submit([old])
        assert old_started.wait(timeout=1)
        translator.submit([new])
        assert new_started.wait(timeout=1), "latest scene queued behind a slow obsolete scene"
        assert new_published.wait(timeout=1)
        assert translator.last_blocks[0].translation == "new"
    finally:
        release_old.set()
        assert old_finished.wait(timeout=1)
        translator.stop()
        translator._thread.join(timeout=1)
        translator._scene_executor.shutdown(wait=True, cancel_futures=True)
