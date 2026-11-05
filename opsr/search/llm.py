"""Meta Model API chat client and deterministic mock client (SPEC 6.1).

Only this module may read ``MODEL_API_KEY``, and only at request time inside
:meth:`MetaChatClient.complete`. The real API is stdlib ``urllib`` only.
"""

from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows has no fcntl
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX has no msvcrt
    msvcrt = None  # type: ignore[assignment]


API_URL = "https://api.meta.ai/v1/chat/completions"
API_PATH = "/chat/completions"

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
RETRY_DELAYS = (1.0, 2.0, 4.0, 8.0, 16.0)
MAX_RETRIES = 5

# USD per 1M tokens: (input, cached input, output).
PRICES = {
    "muse-spark-1.3": (1.25, 0.15, 4.25),
    "muse-wonder-1.0": (4.00, 0.20, 20.00),
}
# Unknown models are billed at the dearest rate.
_DEAREST_MODEL = "muse-wonder-1.0"

# Exact keys of one META_LEDGER JSON line.
LEDGER_KEYS = ("ts", "label", "model", "path", "input", "cached",
               "output", "reasoning", "usd")


class BudgetExceeded(Exception):
    """Raised when the ledger budget or the client spend cap is exhausted."""


@dataclass
class LLMResult:
    """One chat-completion outcome; ``error`` is None when ok."""

    text: str = ""
    model: str = ""
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    usd: float = 0.0
    latency_s: float = 0.0
    error: str | None = None
    retryable: bool = False


def compute_usd(model: str, input_tokens: int, cached_tokens: int,
                output_tokens: int) -> float:
    """Price a call; reasoning tokens are already part of the output tokens."""
    p_in, p_cached, p_out = PRICES.get(model, PRICES[_DEAREST_MODEL])
    billable = max(0, input_tokens - cached_tokens)
    return (billable * p_in + cached_tokens * p_cached + output_tokens * p_out) / 1e6


def ledger_total(path: str) -> float:
    """Sum of ``"usd"`` over the JSON lines of a ledger file (0.0 if unreadable)."""
    total = 0.0
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                try:
                    total += float(obj.get("usd", 0.0))
                except (TypeError, ValueError):
                    continue
    except OSError:
        return 0.0
    return total


def append_ledger_line(path: str, text: str) -> None:
    """Append ``text`` plus a newline to ``path`` under an exclusive lock.

    The lock is held on the sidecar file ``path + ".lock"`` so that appends
    from several processes (or threads with separate file handles) do not
    overwrite each other, which plain ``"a"`` appends can do on Windows.
    """
    lock_path = path + ".lock"
    with open(lock_path, "a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            assert msvcrt is not None  # imported conditionally above
            fd = lock.fileno()
            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.01)
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(text + "\n")
            finally:
                lock.seek(0)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            assert fcntl is not None  # imported conditionally above
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(text + "\n")
            finally:
                lock.seek(0)
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _as_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _extract_text(payload: dict) -> str:
    try:
        choices = payload.get("choices", [])
        if not choices:
            return ""
        first = choices[0] or {}
        message = first.get("message", {}) or {}
        text = message.get("content", "")
        if not text:
            text = first.get("text", "")
        return text if isinstance(text, str) else str(text)
    except (AttributeError, TypeError):
        return ""


def _error_snippet(exc: BaseException) -> str:
    """Short response-body excerpt; never includes the key or headers."""
    try:
        raw = exc.read()  # type: ignore[attr-defined]
    except Exception:
        return ""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8", "replace")
        except Exception:
            return ""
    else:
        text = str(raw)
    return text[:300]


class MetaChatClient:
    """Thin client for the Meta Model API chat-completions endpoint."""

    def __init__(self, model: str = "muse-spark-1.3", effort: str = "medium",
                 max_output_tokens: int = 16000, timeout_s: float = 600,
                 max_usd: float | None = None, label: str = "",
                 max_wait_s: float = 1800) -> None:
        self.model = model
        self.effort = effort
        self.max_output_tokens = max_output_tokens
        self.timeout_s = timeout_s
        self.max_usd = max_usd
        self.label = label
        self.max_wait_s = float(max_wait_s)
        self.totals = {"calls": 0, "input": 0, "cached": 0, "output": 0,
                       "reasoning": 0, "usd": 0.0, "latency_s": 0.0}

    def _check_budget(self) -> None:
        ledger = os.environ.get("META_LEDGER", "")
        budget_s = os.environ.get("META_BUDGET_USD", "")
        if ledger and budget_s:
            try:
                budget = float(budget_s)
            except ValueError:
                budget = None
            if budget is not None and ledger_total(ledger) >= budget:
                raise BudgetExceeded(
                    f"ledger spend >= budget ${budget}")
        if self.max_usd is not None and self.totals["usd"] >= self.max_usd:
            raise BudgetExceeded(
                f"client spend ${self.totals['usd']:.6f} >= max_usd ${self.max_usd}")

    def complete(self, system: str, user: str,
                 images: list | None = None) -> LLMResult:
        """POST one chat completion; HTTP/network failures retry, then report.

        ``images`` is None or a list of ``{"mime", "b64"}`` dicts; with
        images the user content becomes text-plus-image parts, otherwise
        the request body is unchanged.

        Retryable failures (network errors and HTTP 429/500/502/503/504)
        use exponential backoff (1, 2, 4, ..., capped at 60 s per wait, plus
        jitter) until the total wait reaches ``max_wait_s``; each retry is
        logged to stderr. Exhaustion returns an error result with
        ``retryable=True``; non-retryable HTTP errors return ``retryable=False``.
        """
        t0 = time.time()
        t_start = time.monotonic()
        self._check_budget()
        user_content: object = user
        if images:
            parts: list = [{"type": "text", "text": user}]
            for img in images:
                mime = img.get("mime", "image/jpeg")
                parts.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{mime};base64,{img.get('b64', '')}"}})
            user_content = parts
        body = {
            "model": self.model,
            "messages": [
                {"role": "developer", "content": system},
                {"role": "user", "content": user_content},
            ],
            "max_completion_tokens": self.max_output_tokens,
            "reasoning_effort": self.effort,
        }
        payload_bytes = json.dumps(body).encode("utf-8")
        api_key = os.environ.get("MODEL_API_KEY", "")
        headers = {"Content-Type": "application/json",
                   "Authorization": f"Bearer {api_key}"}
        retry = 0
        while True:
            req = urllib.request.Request(API_URL, data=payload_bytes,
                                         headers=headers, method="POST")
            try:
                resp = urllib.request.urlopen(req, timeout=self.timeout_s)
                raw = resp.read()
            except urllib.error.HTTPError as e:
                snippet = _error_snippet(e)
                if e.code in RETRY_STATUS:
                    elapsed = time.monotonic() - t_start
                    if elapsed >= self.max_wait_s:
                        return LLMResult(
                            text="", model=self.model,
                            latency_s=time.time() - t0,
                            error=(f"request failed after {retry} retries: "
                                   f"http error {e.code}: {snippet}"),
                            retryable=True)
                    wait = min(2.0 ** retry, 60.0) + random.uniform(0, 0.5)
                    time.sleep(wait)
                    retry += 1
                    waited = time.monotonic() - t_start
                    print(f"[llm] retry {retry} after http error {e.code}: "
                          f"{snippet}; waited {waited:.0f}s",
                          file=sys.stderr, flush=True)
                    continue
                return LLMResult(text="", model=self.model,
                                 latency_s=time.time() - t0,
                                 error=f"http error {e.code}: {snippet}",
                                 retryable=False)
            except (urllib.error.URLError, TimeoutError,
                    ConnectionError, OSError) as e:
                if isinstance(e, urllib.error.URLError):
                    raw_reason = getattr(e, "reason", None)
                    reason = str(raw_reason) if raw_reason is not None else str(e)
                else:
                    reason = str(e) or e.__class__.__name__
                if not reason:
                    reason = e.__class__.__name__
                elapsed = time.monotonic() - t_start
                if elapsed >= self.max_wait_s:
                    return LLMResult(
                        text="", model=self.model,
                        latency_s=time.time() - t0,
                        error=f"network error after {retry} retries: {reason}",
                        retryable=True)
                wait = min(2.0 ** retry, 60.0) + random.uniform(0, 0.5)
                time.sleep(wait)
                retry += 1
                waited = time.monotonic() - t_start
                print(f"[llm] retry {retry} after network error: "
                      f"{reason}; waited {waited:.0f}s",
                      file=sys.stderr, flush=True)
                continue
            except Exception as e:  # defensive: report, never raise or leak
                return LLMResult(text="", model=self.model,
                                 latency_s=time.time() - t0,
                                 error=f"request failed: {e.__class__.__name__}",
                                 retryable=False)
            else:
                return self._handle_reply(raw, t0)

    def _handle_reply(self, raw: bytes, t0: float) -> LLMResult:
        latency = time.time() - t0
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            return LLMResult(text="", model=self.model, latency_s=latency,
                             error=f"invalid JSON response: {e.__class__.__name__}")
        text = _extract_text(payload)
        usage = payload.get("usage", {}) or {}
        n_in = _as_int(usage.get("prompt_tokens", 0))
        n_out = _as_int(usage.get("completion_tokens", 0))
        prompt_details = usage.get("prompt_tokens_details", {}) or {}
        completion_details = usage.get("completion_tokens_details", {}) or {}
        n_cached = _as_int(prompt_details.get("cached_tokens", 0))
        n_reason = _as_int(completion_details.get("reasoning_tokens", 0))
        usd = compute_usd(self.model, n_in, n_cached, n_out)
        self._record(n_in, n_cached, n_out, n_reason, usd, latency)
        return LLMResult(text=text, model=self.model, input_tokens=n_in,
                         cached_tokens=n_cached, output_tokens=n_out,
                         reasoning_tokens=n_reason, usd=usd,
                         latency_s=latency, error=None)

    def _record(self, n_in: int, n_cached: int, n_out: int,
                n_reason: int, usd: float, latency: float) -> None:
        self.totals["calls"] += 1
        self.totals["input"] += n_in
        self.totals["cached"] += n_cached
        self.totals["output"] += n_out
        self.totals["reasoning"] += n_reason
        self.totals["usd"] += usd
        self.totals["latency_s"] += latency
        ledger = os.environ.get("META_LEDGER", "")
        if not ledger:
            return
        label = self.label or os.environ.get("META_LABEL", "")
        values = (time.time(), label, self.model, API_PATH, n_in, n_cached,
                  n_out, n_reason, usd)
        line = dict(zip(LEDGER_KEYS, values))
        try:
            append_ledger_line(ledger, json.dumps(line))
        except OSError:
            pass


def _sample_params(bounds: dict, rng: random.Random) -> dict:
    """Draw one PARAMS dict uniformly within bounds using the client's RNG."""
    params = {}
    for name, spec in bounds.items():
        low, high, kind = spec
        if kind == "int":
            params[name] = rng.randint(int(low), int(high))
        elif kind == "bool":
            params[name] = bool(rng.getrandbits(1))
        else:
            params[name] = float(rng.uniform(float(low), float(high)))
    return params


def _with_params(source: str, params: dict) -> str:
    """Return ``source`` with its top-level PARAMS literal replaced."""
    literal = ("PARAMS = {"
               + ", ".join(f"{k!r}: {v!r}" for k, v in params.items()) + "}")
    new_source, n = re.subn(r"PARAMS\s*=\s*\{[^}]*\}", literal, source,
                            count=1, flags=re.DOTALL)
    if n:
        return new_source
    return literal + "\n" + source


class MockClient:
    """Deterministic stand-in for :class:`MetaChatClient`: no network, no key.

    With ``responses`` the reply texts are returned in order (cycling);
    otherwise the template's PARAMS are perturbed within bounds using
    ``Random(seed)``. ``template_source``/``param_bounds`` default to the
    policy module's TEMPLATE_SOURCE/PARAM_BOUNDS, imported lazily so this
    module never imports ``opsr.policy`` at import time.
    """

    def __init__(self, seed: int = 0, responses: list | None = None,
                 template_source: str | None = None,
                 param_bounds: dict | None = None) -> None:
        self.seed = seed
        self.responses = list(responses) if responses is not None else None
        self._template_source = template_source
        self._param_bounds = param_bounds
        self._rng = random.Random(seed)
        self._idx = 0
        self.model = "mock"
        self.last_n_images = 0
        self.totals = {"calls": 0, "input": 0, "cached": 0, "output": 0,
                       "reasoning": 0, "usd": 0.0, "latency_s": 0.0}

    def _defaults(self) -> tuple[str, dict]:
        source = self._template_source
        bounds = self._param_bounds
        if source is None or bounds is None:
            from opsr.policy.programs import PARAM_BOUNDS, TEMPLATE_SOURCE
            if source is None:
                source = TEMPLATE_SOURCE
            if bounds is None:
                bounds = PARAM_BOUNDS
        return source, bounds

    def _bump(self, result: LLMResult) -> None:
        self.totals["calls"] += 1
        self.totals["input"] += result.input_tokens
        self.totals["cached"] += result.cached_tokens
        self.totals["output"] += result.output_tokens
        self.totals["reasoning"] += result.reasoning_tokens
        self.totals["usd"] += result.usd
        self.totals["latency_s"] += result.latency_s

    def complete(self, system: str, user: str,
                 images: list | None = None) -> LLMResult:
        self.last_n_images = len(images) if images else 0
        n_in = len(system + user) // 4
        if self.responses is not None:
            item = self.responses[self._idx % len(self.responses)]
            self._idx += 1
            if isinstance(item, LLMResult):
                self._bump(item)
                return item
            result = LLMResult(text=str(item), model=self.model,
                               input_tokens=n_in, cached_tokens=0,
                               output_tokens=500, reasoning_tokens=0,
                               usd=0.0, latency_s=0.0, error=None)
            self._bump(result)
            return result
        source, bounds = self._defaults()
        params = _sample_params(bounds, self._rng)
        text = ("- adjusted parameters\n```python\n"
                + _with_params(source, params) + "\n```")
        result = LLMResult(text=text, model=self.model, input_tokens=n_in,
                           cached_tokens=0, output_tokens=500,
                           reasoning_tokens=0, usd=0.0, latency_s=0.0,
                           error=None)
        self._bump(result)
        return result
