"""FloorLab Muse core: cached, capped model calls plus a mock (SPEC_FLOORLAB_V4 1.11).

Only this module (via ``opsr.search.llm``) talks to the model. Cache and
mock modes never touch the network. Live calls share one process-wide
budget with ``opsr.lab.suggest`` (20 calls, $0.50) plus a per-session cap.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

MUSE_MODEL = "muse-spark-1.3"

ROOT = Path(__file__).resolve().parent.parent.parent
CACHE_DIR = ROOT / "data" / "muse_cache"

CALL_CAP = 20
USD_CAP = 0.50
SESSION_CALL_CAP = 16

ROLE_SETTINGS = {
    "floor_reader": {"effort": "medium", "max_output_tokens": 3000},
    "current_way": {"effort": "low", "max_output_tokens": 3000},
    "columns": {"effort": "low", "max_output_tokens": 800},
    "ideas": {"effort": "low", "max_output_tokens": 8000},
    "goal": {"effort": "low", "max_output_tokens": 1500},
}

def _mock_idea(lever: str, label: str, rules: dict,
                 explanation: str) -> dict:
    """One mock idea in the exact shape the prompt asks Muse for."""
    return {"lever": lever, "label": label,
            "patch": {"rules": rules}, "explanation": explanation}


def _mock_reply(ideas: list) -> str:
    return json.dumps({"ideas": ideas})


MOCK_REPLIES = {
    "floor_reader": [
        json.dumps({"family": "A", "n_aisles": 10,
                    "labels_seen": ["AISLES", "DOOR", "PACK"]}),
    ],
    "current_way": [
        json.dumps({"patch": {"rules": {"cart": {"method": "k",
                                                  "params": {"k": 4}}}},
                    "confidence": {"rules.cart": 0.8},
                    "ambiguous": []}),
    ],
    "columns": [
        json.dumps({"mapping": {"order_id": "Invoice", "sku": "StockCode",
                                "qty": "Quantity", "time": "InvoiceDate"}}),
    ],
    "goal": [
        json.dumps({"goal": "walking", "levers": ["storage", "walk"],
                    "why": "Items people pick most move closer and trips "
                           "follow a set path."}),
    ],
    "ideas": [
        _mock_reply([
            _mock_idea(
                "slotting", "Fast movers up front",
                {"storage": {"method": "abc",
                             "params": {"split": [30, 70]}}},
                "The crew walks less when fast movers live near packing."),
            _mock_idea(
                "batching", "Two orders per cart",
                {"cart": {"method": "k", "params": {"k": 2}}},
                "The crew carries two orders per trip instead of one."),
            _mock_idea(
                "routing", "Snake up and down the aisles",
                {"walk": {"method": "s_shape", "params": {}}},
                "The crew walks each aisle once instead of criss-crossing."),
            _mock_idea(
                "release", "Earliest truck first",
                {"release": {"method": "by_truck", "params": {}}},
                "The crew picks the earliest truck first to beat cutoff."),
        ]),
        _mock_reply([
            _mock_idea(
                "slotting", "Fast movers nearest packing",
                {"storage": {"method": "popularity", "params": {}}},
                "The crew keeps the most picked items closest to packing."),
            _mock_idea(
                "batching", "Small orders share a cart",
                {"cart": {"method": "small_only",
                          "params": {"k": 2, "max_lines": 4}}},
                "The crew shares one cart across small orders on a trip."),
            _mock_idea(
                "routing", "Skip the far ends of aisles",
                {"walk": {"method": "largest_gap", "params": {}}},
                "The crew skips empty aisle ends instead of walking them."),
            _mock_idea(
                "release", "Orders released each hour",
                {"release": {"method": "waves",
                             "params": {"wave_min": 60}}},
                "The crew starts work in steady hourly waves through the day."),
        ]),
        _mock_reply([
            _mock_idea(
                "slotting + routing", "Best-sellers near packing, snaked aisles",
                {"storage": {"method": "abc",
                             "params": {"split": [40, 60]}},
                 "walk": {"method": "s_shape", "params": {}}},
                "The crew finds best-sellers close by and snakes each aisle."),
            _mock_idea(
                "batching + routing", "Two orders per cart, skipped aisle ends",
                {"cart": {"method": "k", "params": {"k": 2}},
                 "walk": {"method": "largest_gap", "params": {}}},
                "The crew carries two orders and skips the empty aisle ends."),
            _mock_idea(
                "slotting + release", "Fast movers first onto early trucks",
                {"storage": {"method": "popularity", "params": {}},
                 "release": {"method": "by_truck", "params": {}}},
                "The crew keeps fast movers handy for the earliest truck."),
            _mock_idea(
                "routing + zones", "Combined routing across two zones",
                {"walk": {"method": "combined", "params": {}},
                 "zones": {"method": "zones",
                           "params": {"k": 2, "split": "picks"}}},
                "The crew splits the floor in two and walks each half well."),
        ]),
    ],
}

_SHARED_MOCK: "MockMuse | None" = None


def _shared_mock() -> "MockMuse":
    """One process-wide MockMuse so mock replies cycle across loop calls."""
    global _SHARED_MOCK
    if _SHARED_MOCK is None:
        _SHARED_MOCK = MockMuse()
    else:
        try:
            if _SHARED_MOCK.replies.get("ideas") is not MOCK_REPLIES.get("ideas"):
                _SHARED_MOCK.replies["ideas"] = list(
                    MOCK_REPLIES.get("ideas", ["{}"]))
        except (AttributeError, TypeError):
            pass
    return _SHARED_MOCK

_SESSION_CALLS: dict[str, int] = {}


@dataclass
class MuseReply:
    """Outcome of one :func:`call_muse` call; never an exception."""

    text: str = ""
    role: str = ""
    mode: str = "cache"
    cached: bool = False
    usd: float = 0.0
    error: str | None = None
    note: str = ""
    key: str = ""


class MockMuse:
    """Deterministic stand-in replies, one cycling list per role."""

    def __init__(self, replies: dict | None = None) -> None:
        self.replies = dict(replies) if replies is not None else dict(MOCK_REPLIES)
        self._idx: dict[str, int] = {}
        self.calls: list[str] = []

    def reply(self, role: str) -> str:
        """Next canned reply for ``role`` (cycles)."""
        options = self.replies.get(role) or MOCK_REPLIES.get(role, ["{}"])
        i = self._idx.get(role, 0)
        self._idx[role] = i + 1
        self.calls.append(role)
        return options[i % len(options)]

    def complete(self, system: str, user: str,
                 images: list | None = None):  # LLMResult-like, no network
        """Reply shaped like ``MetaChatClient.complete`` (usd 0)."""
        from types import SimpleNamespace

        void = len(system + user) // 4
        return SimpleNamespace(text=self.reply("ideas"), model="mock",
                               input_tokens=void, cached_tokens=0,
                               output_tokens=10, reasoning_tokens=0,
                               usd=0.0, latency_s=0.0, error=None)


def _image_hashes(images: list | None) -> list[str]:
    """Hex sha256 per image (decoded bytes; the b64 text when undecodable)."""
    out = []
    for img in images or []:
        b64 = img.get("b64", "") if isinstance(img, dict) else ""
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception:
            raw = b64.encode("utf-8")
        out.append(hashlib.sha256(raw).hexdigest())
    return out


def cache_key(role: str, system: str, user: str,
              images: list | None = None, config_hash: str = "") -> str:
    """Canonical sha256 key for one Muse call (prompts never stored)."""
    doc = {"v": 1, "role": role, "model": MUSE_MODEL, "system": system,
           "user": user, "images": _image_hashes(images),
           "config": config_hash or ""}
    return hashlib.sha256(
        json.dumps(doc, sort_keys=True).encode("utf-8")).hexdigest()


def _cache_path(role: str, key: str) -> Path:
    return Path(CACHE_DIR) / role / (key + ".json")


def _read_cache(role: str, key: str) -> dict | None:
    try:
        with open(_cache_path(role, key), encoding="utf-8") as f:
            obj = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(obj, dict) or obj.get("key") != key:
        return None
    if not (obj.get("text") or "").strip():
        return None
    return obj


def _write_cache(role: str, key: str, text: str, usd: float,
                 input_tokens: int, output_tokens: int) -> None:
    entry = {"key": key, "role": role, "model": MUSE_MODEL,
             "created": int(time.time()), "usd": usd,
             "input_tokens": input_tokens, "output_tokens": output_tokens,
             "text": text}
    path = _cache_path(role, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(entry, f, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        pass


def _resolve_mode(mode: str | None) -> str:
    """Explicit arg, else FLOORLAB_MUSE, else live with a key, else cache."""
    if mode:
        return mode
    env = (os.environ.get("FLOORLAB_MUSE", "") or "").strip().lower()
    if env in ("live", "cache", "mock"):
        return env
    if os.environ.get("MODEL_API_KEY"):
        return "live"
    return "cache"


def _worst_case_usd(system: str, user: str, images: list | None,
                    max_output_tokens: int) -> float:
    prompt_tokens = len(system + user) / 4.0 + 1600 * len(images or [])
    return (prompt_tokens * 1.25 + max_output_tokens * 4.25) / 1e6


def _shorten(exc: BaseException, limit: int = 120) -> str:
    text = f"{exc.__class__.__name__}: {exc}".replace("\n", " ").strip()
    return text[:limit] or exc.__class__.__name__


def _counters() -> tuple:
    """The shared suggest ledger lock plus its (calls, usd) globals."""
    from opsr.lab import suggest as _suggest

    return _suggest._LLM_LOCK, _suggest


def extract_json(text: str):
    """Best-effort JSON value from model text (fences preferred)."""
    if not text:
        return None
    fenced = None
    for marker in ("```json", "```"):
        start = text.find(marker)
        if start >= 0:
            end = text.find("```", start + len(marker))
            if end > start:
                fenced = text[start + len(marker):end]
                break
    if fenced is not None:
        try:
            return json.loads(fenced)
        except ValueError:
            pass
    opens = [i for i, ch in enumerate(text) if ch in "{["]
    closes = [i for i, ch in enumerate(text) if ch in "}]"]
    if opens and closes:
        try:
            return json.loads(text[opens[0]:closes[-1] + 1])
        except ValueError:
            pass
    try:
        return json.loads(text)
    except ValueError:
        return None


def muse_budget() -> dict:
    """Shared live-call budget snapshot (calls, spend and caps)."""
    lock, suggest = _counters()
    with lock:
        calls, spent = suggest._LLM_CALLS, suggest._LLM_USD
    return {"calls": calls, "usd": spent,
            "call_cap": CALL_CAP, "usd_cap": USD_CAP,
            "session_cap": SESSION_CALL_CAP}


def route_budget(req=None) -> tuple[int, dict]:
    """GET /api/v4/muse/budget: the shared budget plus the default mode."""
    body = muse_budget()
    body["mode"] = _resolve_mode(None)
    body["note"] = ("Muse: on" if body["mode"] == "live"
                    else "Muse: off (no MODEL_API_KEY)")
    from opsr.lab import photo_reader
    reader = photo_reader.reader_in_use()
    body["photo_reader"] = reader
    body["photo_reader_label"] = photo_reader.label_of(reader)
    body["photo_hint"] = photo_reader.hint_for(reader)
    return 200, body


def call_muse(role: str, system: str, user: str, *, images=None,
              session: str = "anon", config_hash: str = "",
              mode: str | None = None, client=None) -> MuseReply:
    """One Muse call with cache, caps and mock. Never raises."""
    try:
        settings = ROLE_SETTINGS.get(role, ROLE_SETTINGS["current_way"])
        resolved = _resolve_mode(mode)
        key = cache_key(role, system, user, images, config_hash)
        hit = _read_cache(role, key)
        if hit is not None and isinstance(hit.get("text"), str):
            return MuseReply(text=hit["text"], role=role, mode=resolved,
                             cached=True, usd=0.0, error=None,
                             note="Muse: cache hit", key=key)
        if resolved == "mock":
            if isinstance(client, MockMuse):
                text = client.reply(role)
            elif client is not None and hasattr(client, "complete"):
                try:
                    res = (client.complete(system, user, images=images)
                           if images else client.complete(system, user))
                    text = getattr(res, "text", "") or ""
                except Exception as exc:  # mock failures still never raise
                    return MuseReply(text="", role=role, mode="mock",
                                     cached=False, usd=0.0,
                                     error=_shorten(exc),
                                     note="Muse failed: " + _shorten(exc),
                                     key=key)
            else:
                text = _shared_mock().reply(role)
            return MuseReply(text=text, role=role, mode="mock",
                             cached=False, usd=0.0, error=None,
                             note="Muse: mock", key=key)
        if resolved == "cache":
            return MuseReply(text="", role=role, mode="cache",
                             cached=False, usd=0.0, error="cache miss",
                             note="Muse: cache miss", key=key)
        # Live: reserve under the shared lock, then call outside it.
        lock, suggest = _counters()
        max_out = int(settings["max_output_tokens"])
        worst = _worst_case_usd(system, user, images, max_out)
        with lock:
            calls, spent = suggest._LLM_CALLS, suggest._LLM_USD
            used = _SESSION_CALLS.get(session, 0)
            if (calls >= CALL_CAP or spent + worst > USD_CAP
                    or used >= SESSION_CALL_CAP):
                refused = True
            else:
                refused = False
                suggest._LLM_CALLS = calls + 1
                suggest._LLM_USD = spent + worst
                _SESSION_CALLS[session] = used + 1
        if refused:
            return MuseReply(text="", role=role, mode="live",
                             cached=False, usd=0.0, error="budget spent",
                             note="Muse: budget spent", key=key)
        from opsr.search.llm import MetaChatClient

        chat = client if (client is not None
                          and hasattr(client, "complete")) else MetaChatClient(
            model=MUSE_MODEL, effort=settings["effort"],
            max_output_tokens=max_out, timeout_s=90, max_wait_s=60,
            max_usd=USD_CAP, label="floorlab-" + role)
        try:
            if client is not None and hasattr(client, "complete"):
                result = (chat.complete(system, user, images=images)
                          if images else chat.complete(system, user))
            elif images:
                result = chat.complete(system, user, images=images)
            else:
                result = chat.complete(system, user)
        except Exception as exc:
            result = None
            failure = _shorten(exc)
        else:
            failure = None
        with lock:
            if failure is not None:
                pass  # reservation already counted the failed call
            elif getattr(result, "error", None):
                # True spend unknown; keep the reserved worst case.
                pass
            else:
                over = worst - float(getattr(result, "usd", 0.0) or 0.0)
                suggest._LLM_USD = suggest._LLM_USD - over
        if failure is not None:
            return MuseReply(text="", role=role, mode="live",
                             cached=False, usd=0.0, error=failure,
                             note="Muse failed: " + failure, key=key)
        if getattr(result, "error", None):
            err = str(result.error)[:120] or "request failed"
            return MuseReply(text="", role=role, mode="live",
                             cached=False, usd=0.0, error=err,
                             note="Muse failed: " + err, key=key)
        _write_cache(role, key, result.text or "",
                     float(getattr(result, "usd", 0.0) or 0.0),
                     int(getattr(result, "input_tokens", 0) or 0),
                     int(getattr(result, "output_tokens", 0) or 0))
        note = ("Muse: on" if os.environ.get("MODEL_API_KEY")
                else "Muse: off (no MODEL_API_KEY)")
        return MuseReply(text=result.text or "", role=role, mode="live",
                         cached=False,
                         usd=float(getattr(result, "usd", 0.0) or 0.0),
                         error=None, note=note, key=key)
    except Exception as exc:  # never raise, even on bookkeeping bugs
        try:
            key = key  # noqa: F821
        except NameError:
            key = ""
        failure = _shorten(exc)
        return MuseReply(text="", role=role, mode="cache",
                         cached=False, usd=0.0, error=failure,
                         note="Muse failed: " + failure, key=key)
