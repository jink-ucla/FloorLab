"""StoryBundle schema ``floorlab.story/2``: validation and slot filling.

The producer is ``opsr.lab.story_bundle``.
Only the checks listed in SPEC_FLOORLAB_V4 section 1.12 are implemented here.
"""

import re

SCHEMA = "floorlab.story/2"

STORY_IDS = ("A", "B", "C", "D", "fixture", "fixture_live")
STAGES = ("current", "improved")
GATES = ("checked", "partly_checked", "not_checked", "failed")
VERDICTS = ("verified", "rejected", "screened_out", "invalid")
MARKS = ("pass", "near", "fail")
WAYS = ("current", "textbook", "proposal")

FLAGS = (
    "has_photo",
    "has_capacity_orders",
    "improved",
    "verified",
    "all_days_win",
    "walks_shorter",
    "fewer_late",
    "late_any",
    "late_checked",
    "distinct_spaghetti",
    "distinct_follow",
    "distinct_daybars",
    "distinct_shelves",
    "distinct_ranges",
)

REQUIRED_NUMBERS = {
    # Always present in ``numbers``.
    "always": (
        "cutoff_clock", "walking_share", "walk_mps", "s_per_pick",
        "one_order_m", "late_orders_today", "km_today", "left_behind_cur",
        "walk_h_cur", "trips_cur", "n_pickers", "n_orders_today", "wage",
    ),
    # Additionally required when stage is improved.
    "improved": ("n_ideas", "n_verified", "days_tested"),
    # Additionally required in ``numbers`` when ``recommended`` is not null.
    "recommended": (
        "one_order_m_new", "km_saved_today", "km_change_today",
        "left_behind_new", "walk_h_new", "trips_new", "hours_week",
        "money_year", "money_one_off", "one_off_h", "money_net", "payback",
        "days_won", "items_frac", "lines_share", "area_pct_cur",
        "area_pct_new",
    ),
    # Required inside each option's own ``numbers`` when recommended exists.
    "option": (
        "hours_week", "money_year", "money_one_off", "one_off_h",
        "money_net", "payback", "days_won", "days_tested", "late_week",
    ),
    # Required when flags.has_capacity_orders is true.
    "capacity": ("orders_by_cutoff", "owner_orders"),
}

TOP_KEYS = (
    "schema", "story_id", "fixture", "stage", "layout_type", "title",
    "disclosure", "built", "site", "day", "follow", "intake", "current_way",
    "calibration", "diagnosis", "funnel", "options", "recommended",
    "results", "day_types", "verdict", "flags", "plan_common", "numbers",
    "calibration_result", "improve", "config", "runs", "views",
)

# Sections a running job may leave null; partial=True skips their checks.
PARTIAL_NULLABLE = (
    "funnel", "options", "results", "day_types", "verdict",
    "calibration_result", "improve", "recommended",
)

_SLOT_RE = re.compile(r"\{([^}]*)\}")
_SLOT_NAME_RE = re.compile(r"[a-z][a-z0-9_]*(?:\.(?:lo|hi))?")
_DIGIT_RE = re.compile(r"\d")
_STORY_OWN_RE = re.compile(r"own-[0-9a-f]{8}\Z")
# Goal variants of the gallery floors: a letter, then "-" and a goal id.
_STORY_VARIANT_RE = re.compile(r"[A-Z]-[a-z]+\Z")
_GOAL_IDS = ("everything", "walking", "labour", "turnaround", "cost", "crew")
_SUMMARY_KEYS = ("metric_label", "unit", "before", "after", "change_pct",
                 "better_days", "days", "guards", "paid_hours_week", "claim")


def _lever_list_ok(val) -> bool:
    return isinstance(val, list) and all(
        isinstance(x, dict) and isinstance(x.get("id"), str)
        and isinstance(x.get("label"), str) for x in val)


def _goal_errors(doc) -> list:
    """Shape checks for the optional ``goal`` and ``goal_summary`` fields."""
    errors: list = []
    if "goal" in doc:
        goal = doc["goal"]
        if not isinstance(goal, dict):
            errors.append("goal must be an object")
        else:
            if goal.get("id") not in _GOAL_IDS:
                errors.append("unknown goal id: %r" % (goal.get("id"),))
            for key in ("label", "detail", "metric", "metric_label", "unit",
                        "why", "source"):
                if not isinstance(goal.get(key), str):
                    errors.append("goal.%s must be a string" % key)
            for key in ("levers", "locked"):
                if not _lever_list_ok(goal.get(key)):
                    errors.append("goal.%s must be a list of id and label"
                                  % key)
            if not isinstance(goal.get("money_applies"), bool):
                errors.append("goal.money_applies must be true or false")
    if "goal_summary" in doc and doc["goal_summary"] is not None:
        summ = doc["goal_summary"]
        if not isinstance(summ, dict):
            errors.append("goal_summary must be null or an object")
        else:
            for key in _SUMMARY_KEYS:
                if key not in summ:
                    errors.append("goal_summary missing key: %s" % key)
            for key in ("before", "after"):
                val = summ.get(key)
                if key in summ and not (isinstance(val, dict) and all(
                        k in val for k in ("median", "lo", "hi"))):
                    errors.append("goal_summary.%s needs median, lo, hi" % key)
            if "guards" in summ and not (
                    isinstance(summ["guards"], list) and all(
                        isinstance(g, dict) and all(
                            k in g for k in ("label", "before", "after", "ok"))
                        for g in summ["guards"])):
                errors.append("goal_summary.guards need label, before, "
                              "after, ok")
            if "claim" in summ and not isinstance(summ["claim"], str):
                errors.append("goal_summary.claim must be a string")
    return errors


def _is_text(obj) -> bool:
    return isinstance(obj, dict) and isinstance(obj.get("en"), str)


def fill_slots(text, numbers, local=None, site=None) -> str:
    """Fill ``{key}``, ``{key.lo}``, ``{key.hi}`` and ``{site.owner_name}``.

    Raises KeyError on a missing slot and ValueError when a digit appears
    outside slots (Muse must write slot names, never digits).
    """
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    numbers = numbers or {}
    local = local or {}

    def _lookup(name: str) -> str:
        if name == "site.owner_name":
            if isinstance(site, dict) and "owner_name" in site:
                return str(site["owner_name"])
            raise KeyError("site.owner_name")
        base, _, sub = name.partition(".")
        entry = None
        if base in local:
            entry = local[base]
        elif base in numbers:
            entry = numbers[base]
        else:
            raise KeyError(name)
        if not isinstance(entry, dict):
            return str(entry)
        if sub == "lo":
            return str(entry.get("lo_text", entry.get("lo")))
        if sub == "hi":
            return str(entry.get("hi_text", entry.get("hi")))
        if sub:
            raise KeyError(name)
        return str(entry.get("text", entry.get("value")))

    def _sub(match: "re.Match") -> str:
        name = match.group(1)
        if not _SLOT_NAME_RE.fullmatch(name) and name != "site.owner_name":
            raise KeyError(name)
        return _lookup(name)

    out = _SLOT_RE.sub(_sub, text)
    if _DIGIT_RE.search(_SLOT_RE.sub("", text)):
        raise ValueError("digit outside slots")
    return out


def _slot_names(text: str) -> list:
    return _SLOT_RE.findall(text)


def _resolve_slot(name: str, numbers: dict, site) -> bool:
    """True when a slot name resolves against numbers or the site."""
    if name == "site.owner_name":
        return isinstance(site, dict) and "owner_name" in site
    if not _SLOT_NAME_RE.fullmatch(name):
        return False
    base = name.split(".")[0]
    return base in numbers


def _words(text: str) -> int:
    return len(text.split())


def _iter_bundle_texts(doc: dict):
    """Yield (path, text, local_numbers) for slot checking."""
    site = doc.get("site") if isinstance(doc, dict) else None
    numbers = doc.get("numbers") if isinstance(doc, dict) else None
    if not isinstance(numbers, dict):
        numbers = {}
    simple_paths = (
        ("title", None), ("disclosure", None), ("diagnosis", None),
    )
    for key, _ in simple_paths:
        node = doc.get(key)
        if _is_text(node):
            yield (key + ".en", node["en"], None)
    for key in ("header", "footer", "held_out"):
        node = (doc.get("funnel") or {}) if isinstance(doc.get("funnel"), dict) else {}
        if _is_text(node.get(key)):
            yield ("funnel." + key + ".en", node[key]["en"], None)
    funnel = doc.get("funnel") if isinstance(doc.get("funnel"), dict) else {}
    ideas = funnel.get("ideas") or []
    if isinstance(ideas, list):
        for idea in ideas:
            if not isinstance(idea, dict):
                continue
            for key in ("title", "practice", "reason", "explanation"):
                if _is_text(idea.get(key)):
                    yield ("idea.%s.%s.en" % (idea.get("id"), key),
                           idea[key]["en"], None)
    options = doc.get("options") or []
    if isinstance(options, list):
        for opt in options:
            if not isinstance(opt, dict):
                continue
            local = opt.get("numbers") if isinstance(opt.get("numbers"), dict) else {}
            for key in ("title", "practice", "credit", "by", "caveat"):
                if _is_text(opt.get(key)):
                    yield ("option.%s.%s.en" % (opt.get("id"), key),
                           opt[key]["en"], local)
            for ch in (opt.get("changes") or []):
                if not isinstance(ch, dict):
                    continue
                for key in ("text", "from_short", "to_short", "practice", "note"):
                    if _is_text(ch.get(key)):
                        yield ("option.%s.change.%s.en" % (opt.get("id"), key),
                               ch[key]["en"], local)
    verdict = doc.get("verdict") if isinstance(doc.get("verdict"), dict) else {}
    if _is_text(verdict.get("line")):
        yield ("verdict.line.en", verdict["line"]["en"], None)
    cal = doc.get("calibration") if isinstance(doc.get("calibration"), dict) else {}
    for key in ("note", "interval", "misses_line"):
        if _is_text(cal.get(key)):
            yield ("calibration." + key + ".en", cal[key]["en"], None)
    pc = doc.get("plan_common") if isinstance(doc.get("plan_common"), dict) else {}
    if _is_text(pc.get("sensitivity")):
        yield ("plan_common.sensitivity.en", pc["sensitivity"]["en"], None)
    _ = site


CHART_STATES = ("refused", "trial", "lost", "waiting", "testing", "passed", "failed", "not_tested")


def _chart_errors(chart) -> list:
    """A light check of the live chart model: known states, at most `slots` points."""
    if not isinstance(chart, dict):
        return ["chart must be an object"]
    out = []
    pts = chart.get("points")
    slots = chart.get("slots")
    if not isinstance(pts, list):
        return ["chart points must be a list"]
    if isinstance(slots, bool) or not isinstance(slots, int) or slots < 0:
        out.append("chart slots must be a whole number")
    elif len(pts) > slots:
        out.append("chart has more points than slots")
    for pt in pts:
        if not isinstance(pt, dict) or pt.get("state") not in CHART_STATES:
            out.append("chart point with an unknown state")
            break
    return out


def validate_story(doc, partial: bool = False) -> list:
    """Return a list of problems; empty means the bundle is valid."""
    errors: list = []
    if not isinstance(doc, dict):
        return ["bundle must be an object"]
    for key in TOP_KEYS:
        if key not in doc:
            errors.append("missing key: %s" % key)
            continue
        if partial and doc[key] is None and key in PARTIAL_NULLABLE:
            continue
    if errors and not isinstance(doc.get("numbers"), dict):
        return errors

    if doc.get("schema") != SCHEMA:
        errors.append("unknown schema: %r" % (doc.get("schema"),))
    story_id = doc.get("story_id")
    if story_id not in STORY_IDS and not (
            isinstance(story_id, str) and (
                _STORY_OWN_RE.fullmatch(story_id)
                or _STORY_VARIANT_RE.fullmatch(story_id))):
        errors.append("unknown story id: %r" % (story_id,))
    stage = doc.get("stage")
    if stage not in STAGES:
        errors.append("unknown stage: %r" % (stage,))
    if doc.get("fixture") is True and story_id not in ("fixture", "fixture_live"):
        errors.append("fixture true on non-fixture id: %r" % (story_id,))
    errors.extend(_goal_errors(doc))
    if "unchecked" in doc and doc.get("unchecked") is not True:
        errors.append("unchecked, when present, must be true")
    if isinstance(story_id, str) and story_id.split("-")[0] in (
            "A", "B", "C", "D") and doc.get("disclosure") is None:
        errors.append("null disclosure on id %s" % story_id)

    cal = doc.get("calibration")
    if isinstance(cal, dict):
        if cal.get("gate") not in GATES:
            errors.append("unknown gate: %r" % (cal.get("gate"),))
        lines = cal.get("lines")
        # An owner who gave no model-check numbers has no lines to show.
        if not isinstance(lines, list) or not 0 <= len(lines) <= 5:
            errors.append("calibration lines must be 0..5")
    elif not partial:
        errors.append("missing calibration")

    funnel = doc.get("funnel")
    ideas: list = []
    if isinstance(funnel, dict):
        ideas = funnel.get("ideas") or []
        if not isinstance(ideas, list):
            errors.append("funnel ideas must be a list")
            ideas = []
        n_rounds = funnel.get("n_rounds")
        if n_rounds is not None and (isinstance(n_rounds, bool) or not isinstance(n_rounds, int)
                                     or not 0 <= n_rounds <= 20):
            errors.append("funnel n_rounds must be a whole number 0 to 20")
            n_rounds = None
        # Four ideas a round; three rounds when the bundle does not say.
        if funnel.get("chart") is not None:
            errors.extend(_chart_errors(funnel.get("chart")))
        idea_cap = 4 * max(3, n_rounds or 0)
        if stage == "improved" and len(ideas) > idea_cap:
            errors.append("stage improved needs at most %d ideas" % idea_cap)
        for idea in ideas:
            if not isinstance(idea, dict):
                errors.append("idea must be an object")
                continue
            if idea.get("verdict") not in VERDICTS:
                errors.append("unknown verdict: %r for idea %r"
                              % (idea.get("verdict"), idea.get("id")))
            if idea.get("verdict") in ("rejected", "screened_out"):
                reason = idea.get("reason")
                if not (_is_text(reason) and 1 <= _words(reason["en"]) <= 3):
                    errors.append("idea %r needs a reason of at most 3 words"
                                  % (idea.get("id"),))
            expl = idea.get("explanation")
            if _is_text(expl):
                stripped = _SLOT_RE.sub("", expl["en"])
                if _DIGIT_RE.search(stripped):
                    errors.append("digit outside slots in idea %r explanation"
                                  % (idea.get("id"),))
        best = funnel.get("best_textbook")
        if best is not None:
            if not isinstance(best, dict):
                errors.append("best_textbook must be an object")
            elif best.get("verdict") not in ("verified", "rejected"):
                errors.append("unknown verdict: %r for best_textbook"
                              % (best.get("verdict"),))
    elif not (partial and funnel is None):
        errors.append("missing funnel")

    verified_idea_ids = {i.get("id") for i in ideas
                         if isinstance(i, dict) and i.get("verdict") == "verified"}
    best_verdict = None
    if isinstance(funnel, dict) and isinstance(funnel.get("best_textbook"), dict):
        best_verdict = funnel["best_textbook"].get("verdict")

    options = doc.get("options")
    recommended_count = 0
    if isinstance(options, list):
        for opt in options:
            if not isinstance(opt, dict):
                errors.append("option must be an object")
                continue
            if opt.get("kind") == "idea" and opt.get("id") not in verified_idea_ids:
                errors.append("option %r is not verified" % (opt.get("id"),))
            if opt.get("kind") == "textbook" and best_verdict != "verified":
                errors.append("option %r is not verified" % (opt.get("id"),))
            if opt.get("kind") not in ("idea", "textbook"):
                errors.append("unknown option kind: %r" % (opt.get("kind"),))
            if opt.get("recommended") is True:
                recommended_count += 1
            changes = opt.get("changes") or []
            if not isinstance(changes, list):
                errors.append("option %r changes must be a list" % (opt.get("id"),))
            elif len(changes) > 4:
                errors.append("option %r has more than 4 changes" % (opt.get("id"),))
            else:
                for ch in changes:
                    if not isinstance(ch, dict):
                        continue
                    if ch.get("kind") == "zones" and not isinstance(ch.get("truck"), dict):
                        errors.append("zones change without truck in option %r"
                                      % (opt.get("id"),))
    elif not (partial and options is None):
        errors.append("missing options")
    if recommended_count > 1:
        errors.append("more than one recommended option")
    if doc.get("recommended") is not None and isinstance(options, list):
        ids = [o.get("id") for o in options if isinstance(o, dict)]
        if doc["recommended"] not in ids:
            errors.append("recommended id matches no option")

    results = doc.get("results")
    if isinstance(results, dict):
        rows = results.get("rows")
        if not isinstance(rows, list) or len(rows) not in (2, 3):
            errors.append("results rows must be 2 or 3")
        else:
            for row in rows:
                if isinstance(row, dict) and row.get("way") not in WAYS:
                    errors.append("unknown way: %r" % (row.get("way"),))
    elif stage == "improved" and not (partial and results is None):
        errors.append("stage improved needs results")

    day_types = doc.get("day_types")
    if isinstance(day_types, list):
        if stage == "improved" and len(day_types) != 4:
            errors.append("stage improved needs 4 day types")
        for day in day_types:
            if isinstance(day, dict) and day.get("mark") not in MARKS:
                errors.append("unknown mark: %r" % (day.get("mark"),))
    elif stage == "improved" and not (partial and day_types is None):
        errors.append("stage improved needs 4 day types")

    verdict = doc.get("verdict")
    if isinstance(verdict, dict):
        line = verdict.get("line")
        if _is_text(line) and _words(line["en"]) > 10:
            errors.append("verdict.line over 10 words")
    elif not (partial and verdict is None):
        errors.append("missing verdict")

    flags = doc.get("flags") if isinstance(doc.get("flags"), dict) else {}
    for name in FLAGS:
        if name not in flags:
            errors.append("missing flag: %s" % name)

    numbers = doc.get("numbers") if isinstance(doc.get("numbers"), dict) else {}
    for entry_key, entry in numbers.items():
        if not isinstance(entry, dict):
            continue
        value, lo, hi = entry.get("value"), entry.get("lo"), entry.get("hi")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if isinstance(lo, (int, float)) and not isinstance(lo, bool):
                if lo > value:
                    errors.append("lo > value for %s" % entry_key)
            if isinstance(hi, (int, float)) and not isinstance(hi, bool):
                if value > hi:
                    errors.append("value > hi for %s" % entry_key)

    need: list = list(REQUIRED_NUMBERS["always"])
    if stage == "improved" and not partial:
        need += list(REQUIRED_NUMBERS["improved"])
    if doc.get("recommended") is not None and not partial:
        need += list(REQUIRED_NUMBERS["recommended"])
    for key in need:
        if key not in numbers:
            errors.append("missing number: %s" % key)
    if doc.get("recommended") is not None and isinstance(options, list) and not partial:
        for opt in options:
            if not isinstance(opt, dict):
                continue
            local = opt.get("numbers") if isinstance(opt.get("numbers"), dict) else {}
            for key in REQUIRED_NUMBERS["option"]:
                if key not in local:
                    errors.append("option %r missing number: %s" % (opt.get("id"), key))
    if flags.get("has_capacity_orders") is True:
        for key in REQUIRED_NUMBERS["capacity"]:
            if key not in numbers:
                errors.append("missing number: %s" % key)

    site = doc.get("site")
    for path, text, local in _iter_bundle_texts(doc):
        for name in _slot_names(text):
            if not _resolve_slot(name, numbers, site):
                errors.append("slot found nowhere: {%s} at %s" % (name, path))
    void = (WAYS, _STORY_OWN_RE)
    assert void is not None
    return errors
