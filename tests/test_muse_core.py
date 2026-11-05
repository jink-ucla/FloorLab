"""Tests for the FloorLab Muse core: images, caps, cache, guard (M1a).

Offline: ``urlopen`` always fails here, and META_LEDGER/MODEL_API_KEY are
patched per test. The shared suggest ledger is saved and restored.
"""

import json
import urllib.request

import pytest

from opsr.lab import muse as muse_mod
from opsr.lab import muse_text
from opsr.lab.muse import MockMuse, call_muse
from opsr.search import llm
from opsr.search.llm import MetaChatClient, MockClient


FAKE_KEY = "fake-key-xyz-123"


class _FakeResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data


def _usage_payload(text="ok"):
    return {"choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50,
                      "prompt_tokens_details": {"cached_tokens": 0},
                      "completion_tokens_details": {"reasoning_tokens": 0}}}


class _CountingClient:
    """Test double with .complete() recording calls; never any network."""

    def __init__(self, text="hi", usd=0.0, error=None):
        self.text = text
        self.usd = usd
        self.error = error
        self.calls = []
        self.last_images = None

    def complete(self, system, user, images=None):
        from types import SimpleNamespace

        self.calls.append((system, user))
        self.last_images = images
        return SimpleNamespace(text=self.text, model="muse-spark-1.3",
                               input_tokens=10, cached_tokens=0,
                               output_tokens=5, reasoning_tokens=0,
                               usd=self.usd, latency_s=0.0, error=self.error)


@pytest.fixture
def offline(monkeypatch, tmp_path):
    """No network, an isolated cache dir, and restored shared counters."""
    def _boom(req, timeout=None):
        raise AssertionError("must not touch the network")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)
    monkeypatch.setenv("MODEL_API_KEY", FAKE_KEY)
    monkeypatch.delenv("FLOORLAB_MUSE", raising=False)
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("META_LEDGER", str(ledger))
    monkeypatch.setattr(muse_mod, "CACHE_DIR", tmp_path / "muse_cache")
    from opsr.lab import suggest as _suggest

    saved = (_suggest._LLM_CALLS, _suggest._LLM_USD)
    saved_sessions = dict(muse_mod._SESSION_CALLS)
    muse_mod._SESSION_CALLS.clear()
    try:
        yield tmp_path
    finally:
        _suggest._LLM_CALLS, _suggest._LLM_USD = saved
        muse_mod._SESSION_CALLS.clear()
        muse_mod._SESSION_CALLS.update(saved_sessions)


# ---------------------------------------------------------------------------
# llm.py images
# ---------------------------------------------------------------------------

def test_body_unchanged_without_images(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResponse(_usage_payload())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    MetaChatClient().complete("sys", "usr")
    assert seen["body"]["messages"] == [
        {"role": "developer", "content": "sys"},
        {"role": "user", "content": "usr"}]


def test_body_parts_with_images(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResponse(_usage_payload())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    imgs = [{"mime": "image/jpeg", "b64": "QUJD"},
            {"mime": "image/png", "b64": "REVG"}]
    MetaChatClient().complete("sys", "usr", images=imgs)
    user = seen["body"]["messages"][1]["content"]
    assert user[0] == {"type": "text", "text": "usr"}
    assert user[1] == {"type": "image_url", "image_url": {
        "url": "data:image/jpeg;base64,QUJD"}}
    assert user[2]["image_url"]["url"] == "data:image/png;base64,REVG"


def test_mock_records_images():
    mock = MockClient(seed=0, responses=["r1"])
    mock.complete("s", "u")
    assert mock.last_n_images == 0
    mock.complete("s", "u", images=[{"mime": "image/png", "b64": "e"}] * 2)
    assert mock.last_n_images == 2


# ---------------------------------------------------------------------------
# caps and cache
# ---------------------------------------------------------------------------

def test_same_input_makes_one_client_call(offline):
    client = _CountingClient(text="first")
    first = call_muse("columns", "s", "u", session="s1", mode="live",
                      client=client)
    second = call_muse("columns", "s", "u", session="s1", mode="live",
                       client=client)
    assert first.text == "first" and second.text == "first"
    assert second.cached is True
    assert len(client.calls) == 1


def test_cache_hits_are_free(offline):
    from opsr.lab import suggest as _suggest

    client = _CountingClient()
    call_muse("columns", "s", "u", session="s1", mode="live", client=client)
    _suggest._LLM_CALLS, _suggest._LLM_USD = 0, 0.0
    muse_mod._SESSION_CALLS.clear()
    hit = call_muse("columns", "s", "u", session="s1", mode="live",
                    client=client)
    assert hit.cached is True and hit.usd == 0.0
    assert len(client.calls) == 1
    assert (_suggest._LLM_CALLS, _suggest._LLM_USD) == (0, 0.0)


def test_21st_call_refused(offline):
    from opsr.lab import suggest as _suggest

    _suggest._LLM_CALLS = 20
    reply = call_muse("ideas", "s", "u", session="s1", mode="live",
                      client=_CountingClient())
    assert reply.text == "" and reply.error == "budget spent"
    assert reply.note == "Muse: budget spent"


def test_usd_cap_holds(offline):
    from opsr.lab import suggest as _suggest

    _suggest._LLM_USD = 0.49
    reply = call_muse("ideas", "s", "u", session="s1", mode="live",
                      client=_CountingClient())
    assert reply.error == "budget spent"


def test_session_cap_holds(offline):
    client = _CountingClient()
    for i in range(16):
        reply = call_muse("columns", f"s{i}", f"u{i}", session="sess",
                          mode="live", client=client)
        assert reply.error is None
    refused = call_muse("columns", "sX", "uX", session="sess",
                        mode="live", client=client)
    assert refused.error == "budget spent"
    other = call_muse("columns", "sX", "uX", session="other",
                      mode="live", client=client)
    assert other.error is None


def test_suggest_calls_share_the_20(offline):
    from opsr.lab import suggest as _suggest

    _suggest._LLM_CALLS = 19
    with _suggest._LLM_LOCK:
        _suggest._LLM_CALLS += 1
        spent = _suggest._LLM_USD
        _suggest._LLM_USD = spent
    reply = call_muse("ideas", "s", "u", session="s1", mode="live",
                      client=_CountingClient())
    assert reply.error == "budget spent"


def test_no_written_file_leaks_key(offline, tmp_path):
    call_muse("columns", "s", "u", session="s1", mode="live",
              client=_CountingClient(text="cached words"))
    for path in tmp_path.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            assert "Bearer" not in text
            assert FAKE_KEY not in text


def test_modes_and_notes(offline):
    mock_reply = call_muse("ideas", "s", "u", mode="mock")
    assert mock_reply.mode == "mock" and mock_reply.error is None
    assert mock_reply.text == MockMuse().reply("ideas")
    miss = call_muse("floor_reader", "s", "u-modemiss", mode="cache")
    assert miss.error == "cache miss"
    assert miss.note == "Muse: cache miss"


def test_live_failure_never_raises(offline):
    class _Boom:
        def complete(self, system, user, images=None):
            raise RuntimeError("network down")

    reply = call_muse("ideas", "s", "u", session="s1", mode="live",
                      client=_Boom())
    assert reply.text == "" and reply.error is not None
    assert reply.note.startswith("Muse failed: RuntimeError")


def test_extract_json_and_budget(offline, monkeypatch):
    from opsr.lab import suggest as _suggest

    monkeypatch.setattr(_suggest, "_LLM_CALLS", 0)
    monkeypatch.setattr(_suggest, "_LLM_USD", 0.0)
    assert muse_mod.extract_json('[{"a": 1}]') == [{"a": 1}]
    assert muse_mod.extract_json("```json\n{\"a\": 2}\n```") == {"a": 2}
    assert muse_mod.extract_json("no json here") is None
    status, body = muse_mod.route_budget(None)
    assert status == 200 and body["call_cap"] == 20
    assert muse_mod.muse_budget()["calls"] == 0


# ---------------------------------------------------------------------------
# number guard
# ---------------------------------------------------------------------------

def test_guard_rejects_digits():
    assert muse_text.check("Add 2 packers", "caption", set()) is not None


def test_guard_rejects_number_words():
    for words in ("Add two packers", "Half the crew walks",
                  "Twice as many trips", "Up twelve percent"):
        assert muse_text.check(words, "explanation", set()) is not None, words
    assert muse_text.check("One worker walks", "caption", set()) is None


def test_guard_rejects_unknown_slots():
    assert muse_text.check("Save {hours} a week", "caption",
                           {"hours"}) is None
    assert muse_text.check("Save {wage} a week", "caption",
                           {"hours"}) is not None


def test_guard_rejects_word_limit_and_two_sentences():
    long_caption = "word " * 10 + "tail"
    assert muse_text.check(long_caption.strip(), "caption", set()) is not None
    assert muse_text.check("First pass. Second pass.", "explanation",
                           set()) is not None
    assert muse_text.check("First pass. Second pass.", "plan_line",
                           set()) is None


def test_slot_formats_and_template_fallback():
    rendered = muse_text.render("Save {hours} and {span}.",
                                {"hours": {"v": 3, "unit": "h"},
                                 "span": {"v": [9, 14], "unit": "h_week"}})
    assert "{hours}" not in rendered and "{span}" not in rendered
    assert "h a week" in rendered
    delta = muse_text.render("{d}", {"d": {"v": -2, "unit": "late_delta"}})
    assert delta == "2 fewer"
    assert muse_text.render("{d}", {"d": {"v": 0, "unit": "late_delta"}}) == \
        "no change"
    bad = muse_text.guard("Add 2 packers", "caption", set(), {})
    assert bad["source"] == "template" and "2" not in bad["en"]
    good = muse_text.guard("Keep the floor moving {hours}.", "explanation",
                           {"hours"}, {"hours": {"v": "x", "unit": "text"}})
    assert good["source"] == "muse"
