"""Presentation track schema ``floorlab.track/2`` (UI4).

Owns the adaptive present-mode track: validation and deterministic
resolution of beats/cards/effects onto presentation seconds (tau).
"""

import re

from opsr.studio.story_schema import FLAGS, REQUIRED_NUMBERS

SCHEMA = "floorlab.track/2"

EFFECTS = ("build_floor", "intro", "fairness", "fly_items", "two_paths")
PANELS = ("photo", "rulecard", "newrules", "funnel", "grid", "gocard", "stays")
VIEWS = ("follow", "spaghetti", "daybars", "floormap")
WAYS = ("cur", "new")
BEAT_KINDS = ("stage", "panel")
RATES = (0, 1, 8, 30, 60, 300, 1800, 3600, "follow.rate", "follow.rate_new")

_SLOT_RE = re.compile(r"\{([^}]*)\}")
_DIGIT_RE = re.compile(r"\d")

# Slots allowed without a bundle: every required numbers key plus the site name.
ALLOWED_SLOTS = set(("site.owner_name",))
for _group in REQUIRED_NUMBERS.values():
    for _key in _group:
        ALLOWED_SLOTS.add(_key)


def _words(text):
    return len(str(text).split())


def _beat_active(when, flags):
    """True when a ``when`` clause holds against a flags dict."""
    if when is None:
        return True
    if isinstance(when, str):
        when = [when]
    if not isinstance(when, list):
        return False
    for cond in when:
        if not isinstance(cond, str):
            return False
        neg = cond.startswith("!")
        flag = cond[1:] if neg else cond
        val = bool((flags or {}).get(flag, False))
        if neg and val:
            return False
        if not neg and not val:
            return False
    return True


def _slot_bases(text):
    return _SLOT_RE.findall(text or "")


def _check_text_slots(text, errors, where):
    for name in _slot_bases(text):
        base = name.split(".")[0]
        if name == "site.owner_name" or base in ALLOWED_SLOTS:
            continue
        errors.append("unknown slot {%s} in %s" % (name, where))
    stripped = _SLOT_RE.sub("", text or "")
    if _DIGIT_RE.search(stripped):
        errors.append("digit outside slots in %s" % where)


def validate_track(track) -> list:
    """Return a list of problems; empty means the track is valid."""
    errors: list = []
    if not isinstance(track, dict):
        return ["track must be an object"]
    if track.get("schema") != SCHEMA:
        errors.append("unknown schema: %r" % (track.get("schema"),))
    langs = track.get("langs")
    if not isinstance(langs, list) or "en" not in langs:
        errors.append("langs must include en")
    max_s = track.get("max_s")
    if not isinstance(max_s, (int, float)) or max_s <= 0:
        errors.append("max_s must be positive")
    beats = track.get("beats")
    if not isinstance(beats, list) or not beats:
        errors.append("beats must be a non-empty list")
        beats = []
    cards = track.get("cards")
    if not isinstance(cards, list):
        errors.append("cards must be a list")
        cards = []
    if track.get("cues") != []:
        errors.append("cues must stay empty in v4")
    seen: set = set()
    for beat in beats:
        if not isinstance(beat, dict):
            errors.append("beat must be an object")
            continue
        bid = beat.get("id")
        if bid in seen:
            errors.append("duplicate beat id: %r" % (bid,))
        seen.add(bid)
        if beat.get("kind") not in BEAT_KINDS:
            errors.append("unknown beat kind for %r" % (bid,))
        when = beat.get("when")
        if when is not None:
            conds = [when] if isinstance(when, str) else when
            if not isinstance(conds, list):
                errors.append("bad when for beat %r" % (bid,))
            else:
                for cond in conds:
                    base = cond[1:] if isinstance(cond, str) and cond.startswith("!") else cond
                    if base not in FLAGS:
                        errors.append("unknown when flag %r for beat %r" % (cond, bid))
        stage = beat.get("stage")
        if stage is not None:
            if not isinstance(stage, dict):
                errors.append("stage must be an object for %r" % (bid,))
            else:
                if stage.get("way") not in WAYS:
                    errors.append("unknown way for beat %r" % (bid,))
                if stage.get("view") is not None and stage.get("view") not in VIEWS:
                    errors.append("unknown view for beat %r" % (bid,))
                if stage.get("rate") not in RATES:
                    errors.append("unknown rate for beat %r" % (bid,))
                for eff in (stage.get("effects") or []):
                    if not isinstance(eff, dict) or eff.get("name") not in EFFECTS:
                        errors.append("unknown effect for beat %r" % (bid,))
        panel = beat.get("panel")
        if panel is not None:
            if not isinstance(panel, dict) or panel.get("name") not in PANELS:
                errors.append("unknown panel for beat %r" % (bid,))
        cap = beat.get("caption")
        if cap is not None:
            if not isinstance(cap, dict) or not isinstance(cap.get("en"), str):
                errors.append("bad caption for beat %r" % (bid,))
            else:
                if _words(cap["en"]) > 6:
                    errors.append("caption over 6 words for beat %r" % (bid,))
                _check_text_slots(cap["en"], errors, "caption of beat %r" % (bid,))
    for card in cards:
        if not isinstance(card, dict):
            errors.append("card must be an object")
            continue
        cid = card.get("id")
        if card.get("beat") not in seen:
            errors.append("card %r has unknown beat" % (cid,))
        when = card.get("when")
        if when is not None:
            conds = [when] if isinstance(when, str) else when
            if not isinstance(conds, list):
                errors.append("bad when for card %r" % (cid,))
            else:
                for cond in conds:
                    base = cond[1:] if isinstance(cond, str) and cond.startswith("!") else cond
                    if base not in FLAGS:
                        errors.append("unknown when flag %r for card %r" % (cond, cid))
        at = card.get("at")
        if at != "rest" and not isinstance(at, (int, float)):
            errors.append("card %r needs at rest or seconds" % (cid,))
        for key in ("value", "caption"):
            node = card.get(key)
            if not isinstance(node, dict) or not isinstance(node.get("en"), str):
                errors.append("card %r needs %s.en" % (cid, key))
            else:
                _check_text_slots(node["en"], errors, "%s of card %r" % (key, cid))
        rng = card.get("range")
        if rng is not None:
            if not isinstance(rng, dict) or not isinstance(rng.get("en"), str):
                errors.append("card %r needs range.en" % (cid,))
            else:
                _check_text_slots(rng["en"], errors, "range of card %r" % (cid,))
        cap = card.get("caption")
        if isinstance(cap, dict) and isinstance(cap.get("en"), str):
            if _words(_SLOT_RE.sub("x", cap["en"])) > 6:
                errors.append("caption over 6 words for card %r" % (cid,))
    if not cards:
        errors.append("track needs card beats")
    return errors


def _get_path(bundle: dict, path: str):
    node = bundle
    for part in str(path).split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(path)
        node = node[part]
    return node


def _rate_of(stage: dict, bundle: dict) -> float:
    rate = stage.get("rate", 0)
    if isinstance(rate, str):
        return float(_get_path(bundle, rate.replace(".", "."))
                     if "." not in rate else _resolve_rate_key(rate, bundle))
    return float(rate)


def _resolve_rate_key(rate: str, bundle: dict) -> float:
    if rate == "follow.rate":
        return float(bundle["follow"]["rate"])
    if rate == "follow.rate_new":
        return float(bundle["follow"]["rate_new"])
    raise KeyError(rate)


def _fill(text: str, bundle: dict) -> str:
    from opsr.studio.story_schema import fill_slots

    numbers = bundle.get("numbers") or {}
    site = bundle.get("site") or {}
    return fill_slots(text, numbers, site=site)


def _fmt_clock(mins) -> str:
    try:
        total = int(round(float(mins)))
    except (TypeError, ValueError):
        return "day start"
    total %= 24 * 60
    hour = total // 60
    minute = total % 60
    suffix = "am" if hour < 12 else "pm"
    h12 = hour % 12
    if h12 == 0:
        h12 = 12
    return "%d:%02d %s" % (h12, minute, suffix)


def _card_checked(card: dict, numbers: dict) -> bool:
    """Mirror of present.js cardChecked: False when a slot names an unchecked number."""
    for key in ("value", "range", "caption"):
        node = card.get(key)
        text = node.get("en") if isinstance(node, dict) else None
        if not text:
            continue
        for m in _SLOT_RE.finditer(str(text)):
            entry = numbers.get(m.group(1).split(".")[0])
            if isinstance(entry, dict) and entry.get("checked") is False:
                return False
    return True


def resolve_track(track: dict, bundle: dict) -> dict:
    """Lay beats, transitions, cards and effects onto tau seconds.

    Applies ``when`` flags, the section 1.13 durations and 1-s jump
    transitions. Raises ValueError on any timing or card violation.
    """
    if not isinstance(track, dict) or not isinstance(bundle, dict):
        raise ValueError("track and bundle must be objects")
    max_s = track.get("max_s", 240)
    flags = bundle.get("flags") or {}
    numbers = bundle.get("numbers") or {}

    beats = [b for b in (track.get("beats") or [])
             if _beat_active(b.get("when"), flags)]
    cards_by_beat: dict = {}
    for card in (track.get("cards") or []):
        if not _beat_active(card.get("when"), flags):
            continue
        if not _card_checked(card, numbers):
            continue
        cards_by_beat.setdefault(card.get("beat"), []).append(card)

    items: list = []
    holds: list = []  # (t0, t1) freeze-hold intervals on tau
    flips: list = []  # (t0, t1) flip intervals on tau
    starts: list = []  # (t0, label) card/effect starts for spacing checks
    tau = 0.0
    prev_stage_to = None

    for beat in beats:
        bid = beat.get("id")
        stage = beat.get("stage")
        sim_from = sim_to = None
        rate = 0.0
        if stage is not None:
            try:
                sim_from = float(_get_path(bundle, stage["from"])) if stage.get("from") else None
                sim_to = float(_get_path(bundle, stage["to"])) if stage.get("to") else None
            except KeyError:
                sim_from = sim_to = None
            rate = _rate_of(stage, bundle) if stage.get("rate") else 0.0
        # Jump transitions between two stage beats.
        if stage is not None and sim_from is not None and prev_stage_to is not None:
            if sim_from < prev_stage_to - 1e-9:
                items.append({"id": bid + "__back", "kind": "transition",
                              "beat": bid, "t0": tau, "t1": tau + 1.0,
                              "text": "back to %s" % _fmt_clock(sim_from)})
                tau += 1.0
            elif sim_from - prev_stage_to > 30:
                items.append({"id": bid + "__ff", "kind": "transition",
                              "beat": bid, "t0": tau, "t1": tau + 1.0,
                              "text": "fast-forward"})
                tau += 1.0
        cards = cards_by_beat.get(bid, [])
        n_rest = sum(1 for c in cards if c.get("at") == "rest")
        rest_effects = []
        if stage is not None:
            rest_effects = [e for e in (stage.get("effects") or []) if e.get("at") == "rest"]
        rest = 0.0
        if n_rest or rest_effects:
            rest = sum(float(e.get("dur", 3)) for e in rest_effects) + max(3.0, 3.0 * n_rest) \
                if n_rest else sum(float(e.get("dur", 3)) for e in rest_effects)
        dur = 0.0
        freeze_hold = None
        if stage is not None and rate > 0 and sim_from is not None and sim_to is not None:
            sim_dur = max(0.0, (sim_to - sim_from) * 60.0 / rate)
            freeze_extra = 0.0
            if stage.get("freeze"):
                try:
                    cutoff = float((bundle.get("day") or {}).get("cutoff_min"))
                except (TypeError, ValueError):
                    cutoff = None
                if cutoff is not None and sim_from is not None and sim_to is not None \
                        and sim_from < cutoff <= sim_to:
                    freeze_extra = 3.0
                    hold_at = tau + (cutoff - sim_from) * 60.0 / rate
                    freeze_hold = (hold_at, hold_at + 3.0)
            dur = sim_dur + freeze_extra + rest
        elif stage is not None and stage.get("flip"):
            dur = 6.0 + rest
        else:
            try:
                dur = float(beat.get("dur") or 0)
            except (TypeError, ValueError):
                raise ValueError("beat %r needs dur" % (bid,))
            if dur <= 0:
                raise ValueError("beat %r needs dur" % (bid,))
        t0, t1 = tau, tau + dur
        cap = beat.get("caption")
        text = _fill(cap["en"], bundle) if isinstance(cap, dict) and cap.get("en") else ""
        items.append({"id": bid, "kind": "beat", "beat": bid,
                      "t0": t0, "t1": t1, "text": text})
        if freeze_hold is not None:
            holds.append(freeze_hold)
            items.append({"id": bid + "__hold", "kind": "effect", "beat": bid,
                          "t0": freeze_hold[0], "t1": freeze_hold[1], "text": "freeze"})
        if stage is not None and stage.get("flip"):
            flips.append((t0, t0 + 6.0))
        # Effects.
        rest_cursor = t1 - rest
        for eff in ((stage.get("effects") or []) if stage is not None else []):
            at = eff.get("at", 0)
            edur = float(eff.get("dur", 3))
            start = rest_cursor if at == "rest" else t0 + float(at)
            if at == "rest":
                rest_cursor += edur
            items.append({"id": "%s__fx_%s" % (bid, eff.get("name")), "kind": "effect",
                          "beat": bid, "t0": start, "t1": start + edur,
                          "text": eff.get("name")})
            starts.append((start, "effect %s on %s" % (eff.get("name"), bid)))
        # Cards.
        card_cursor = rest_cursor
        for card in cards:
            at = card.get("at")
            cdur = float(card.get("dur", 3))
            start = card_cursor if at == "rest" else t0 + float(at)
            if at == "rest":
                card_cursor += max(3.0, cdur)
            end = start + cdur
            if cdur < 3.0:
                raise ValueError("card %r lasts under 3 s" % (card.get("id"),))
            value = _fill(card["value"]["en"], bundle)
            caption = _fill(card["caption"]["en"], bundle)
            rng = _fill(card["range"]["en"], bundle) if card.get("range") else ""
            if len(value) > 10:
                raise ValueError("card %r value over 10 chars" % (card.get("id"),))
            if len(caption) > 28:
                raise ValueError("card %r caption over 28 chars" % (card.get("id"),))
            if rng and len(rng) > 32:
                raise ValueError("card %r range over 32 chars" % (card.get("id"),))
            if _words(caption) > 6:
                raise ValueError("card %r caption over 6 words" % (card.get("id"),))
            _ = numbers
            items.append({"id": card.get("id"), "kind": "card", "beat": bid,
                          "t0": start, "t1": end,
                          "text": "%s | %s%s" % (value, caption,
                                                 (" | " + rng) if rng else "")})
            starts.append((start, "card %s" % (card.get("id"),)))
        tau = t1
        if stage is not None and sim_to is not None:
            prev_stage_to = sim_to

    total_s = tau
    if total_s > float(max_s) + 1e-9:
        raise ValueError("track total %.1f s over max %s s" % (total_s, max_s))
    # Spacing: two cards/effects must not start within 1 s of each other.
    ordered = sorted(starts, key=lambda s: s[0])
    for (a, _la), (b, _lb) in zip(ordered, ordered[1:]):
        if abs(b - a) < 1.0 - 1e-9:
            raise ValueError("two cards or effects start within 1 s")
    # Holds and flips: starts strictly inside are rejected; exact edges pass.
    eps = 1e-9
    for (start, label) in ordered:
        for (h0, h1) in holds:
            if h0 + eps < start < h1 - eps:
                raise ValueError("%s starts during a freeze hold" % label)
        for (f0, f1) in flips:
            if f0 + eps < start < f1 - eps:
                raise ValueError("%s starts during a flip" % label)
    items.sort(key=lambda it: (it["t0"], it["t1"]))
    return {"total_s": total_s, "items": items}
