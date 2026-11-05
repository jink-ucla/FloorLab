"""Number guard for Muse-written words (SPEC_FLOORLAB_V4 1.11, 4.7).

Muse may write ``{slot}`` placeholders but never digits or number words;
every number on screen comes from code via ``opsr.lab.fmt.fmt_slot``.
A failing text is replaced by its kind's code template.
"""

from __future__ import annotations

import re

SLOT_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")

WORD_LIMITS = {"caption": 10, "explanation": 25, "plan_line": 30}

TEMPLATES = {
    "caption": "The day on the floor.",
    "explanation": "The crew keeps orders moving across the floor.",
    "plan_line": "Walk the floor and keep the current routine.",
}

_NUMBER_WORDS = (
    "zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    "twenty|thirty|hundred|thousand|million|half|halves|halve|halved|"
    "double|doubled|twice|triple|tripled|dozen|quarter|percent"
)
_NUMBER_WORD_RE = re.compile(r"\b(%s)\b" % _NUMBER_WORDS, re.IGNORECASE)
_SYMBOL_RES = ("%", "$", "\u00a3", "\u20ac", "\u00d7")


def _slot_names(raw: str) -> list[str]:
    return SLOT_RE.findall(raw or "")


def check(raw: str, kind: str, allowed) -> str | None:
    """Reason the text fails, or None when it passes.

    ``allowed`` is the set of slot names the caller permits. A slot
    counts as one word; plan lines may run to several sentences.
    """
    allowed = set(allowed or ())
    text = raw or ""
    for name in _slot_names(text):
        if name not in allowed:
            return "unknown slot {%s}" % name
    scrubbed = SLOT_RE.sub(" word ", text)
    if re.search(r"[0-9]", scrubbed):
        return "digits are written by code, not by Muse"
    hit = _NUMBER_WORD_RE.search(scrubbed)
    if hit:
        return "number word %r is written by code" % hit.group(0).lower()
    for symbol in _SYMBOL_RES:
        if symbol in scrubbed:
            return "symbol %r is written by code" % symbol
    words = scrubbed.split()
    limit = WORD_LIMITS.get(kind, WORD_LIMITS["explanation"])
    if len(words) > limit:
        return "too many words for %s (%d over %d)" % (kind, len(words), limit)
    if kind != "plan_line":
        stripped = scrubbed.strip()
        stripped = re.sub(r"[.!?]+$", "", stripped)
        if re.search(r"[.!?]", stripped):
            return "more than one sentence"
    return None


def _fallback_format(slot: dict) -> str:
    """Minimal slot renderer when ``opsr.lab.fmt`` is unavailable."""
    unit = slot.get("unit", "text")
    value = slot.get("v")
    if unit == "text":
        return str(value)
    if unit == "late_delta":
        try:
            n = int(value)
        except (TypeError, ValueError):
            return "no change"
        if n == 0:
            return "no change"
        return "%d fewer" % (-n) if n < 0 else "%d more" % n
    if unit == "h_week" and isinstance(value, (list, tuple)):
        return "%s-%s h a week" % (value[0], value[1])
    suffix = {"h": " h", "km": " km", "m": " m", "min": " min",
              "h_week": " h a week", "pct": "%", "money": "",
              "clock": "", "count": "", "s": " s"}.get(unit, "")
    if unit == "pct":
        try:
            return "%d%%" % round(float(value) * 100)
        except (TypeError, ValueError):
            return str(value)
    return "%s%s" % (value, suffix)


def render(raw: str, slots: dict) -> str:
    """Fill ``{slot}`` placeholders using ``opsr.lab.fmt.fmt_slot``."""
    slots = slots or {}

    def _fill(match: re.Match) -> str:
        name = match.group(1)
        if name not in slots:
            return match.group(0)
        try:
            from opsr.lab.fmt import fmt_slot
        except ImportError:
            return _fallback_format(slots[name])
        return fmt_slot(slots[name])

    return SLOT_RE.sub(_fill, raw or "")


def guard(raw: str, kind: str, allowed, slots: dict) -> dict:
    """Checked Text object: Muse words, or the code template on failure."""
    reason = check(raw, kind, allowed)
    if reason is not None:
        return {"en": TEMPLATES.get(kind, TEMPLATES["explanation"]),
                "source": "template", "raw": raw}
    return {"en": render(raw, slots), "source": "muse", "raw": raw}
