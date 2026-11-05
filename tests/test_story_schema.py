"""UI1a story-schema tests (SPEC_FLOORLAB_V4 section 4.5)."""

import copy
import json
from pathlib import Path

import pytest

from opsr.studio import story_schema
from opsr.studio.story_schema import fill_slots, validate_story

FIXTURE = Path(__file__).resolve().parent.parent / "opsr" / "studio" \
    / "static" / "owner" / "fixture_story.json"


def _load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_valid():
    assert validate_story(_load()) == []


def _mutants(doc):
    """Yield (name, mutated-copy) covering every listed failure."""
    def _each(name, fn):
        other = copy.deepcopy(doc)
        fn(other)
        yield (name, other)

    yield from _each("schema", lambda d: d.update(schema="nope"))
    yield from _each("story id", lambda d: d.update(story_id="Z"))
    yield from _each("stage", lambda d: d.update(stage="later"))
    yield from _each("gate", lambda d: d["calibration"].update(gate="maybe"))
    yield from _each("verdict", lambda d: d["funnel"]["ideas"][0].update(
        verdict="maybe"))
    yield from _each("mark", lambda d: d["day_types"][0].update(mark="meh"))
    yield from _each("fixture flag", lambda d: d.update(
        story_id="own-12345678", fixture=True))
    yield from _each("disclosure", lambda d: d.update(
        story_id="A", disclosure=None))
    yield from _each("cal lines", lambda d: d["calibration"].update(lines=[{}] * 6))  # 0..5 allowed
    yield from _each("day types", lambda d: d["day_types"].pop())
    yield from _each("results rows",
                     lambda d: d["results"].update(rows=d["results"]["rows"][:1]))
    yield from _each("ideas count",
                     lambda d: d["funnel"]["ideas"].append(
                         copy.deepcopy(d["funnel"]["ideas"][0])))
    yield from _each("option unverified",
                     lambda d: d["options"][0].update(id="r1i3"))
    yield from _each("two recommended",
                     lambda d: d["options"][1].update(recommended=True))
    yield from _each("too many changes", lambda d: d["options"][0][
        "changes"].append(copy.deepcopy(d["options"][0]["changes"][0])))
    yield from _each("zones no truck", lambda d: next(
        c for c in d["options"][0]["changes"]
        if c["kind"] == "zones").update(truck=None))
    yield from _each("reason missing",
                     lambda d: d["funnel"]["ideas"][2].update(reason=None))
    yield from _each("reason long", lambda d: d["funnel"]["ideas"][2].update(
        reason={"en": "one two three four"}))
    yield from _each("verdict line", lambda d: d["verdict"]["line"].update(
        en="one two three four five six seven eight nine ten eleven"))
    yield from _each("lo gt value",
                     lambda d: d["numbers"]["km_today"].update(lo=99.0))
    yield from _each("slot nowhere", lambda d: d["diagnosis"].update(
        en="See {no_such_key} now"))
    yield from _each("muse digit", lambda d: d["funnel"]["ideas"][0][
        "explanation"].update(en="Saves 5 hours"))
    yield from _each("number missing",
                     lambda d: d["numbers"].pop("km_today"))


def test_every_listed_failure_reported():
    doc = _load()
    seen = 0
    for name, mutant in _mutants(doc):
        errors = validate_story(mutant)
        assert errors, "not reported: %s" % name
        seen += 1
    assert seen >= 20


def test_fill_slots_errors_and_site():
    numbers = {"hours_week": {"value": 12, "lo": 9, "hi": 14,
                              "text": "9 to 14", "lo_text": "9", "hi_text": "14"}}
    site = {"owner_name": "Sam"}
    assert fill_slots("{hours_week} for {site.owner_name}", numbers,
                       site=site) == "9 to 14 for Sam"
    assert fill_slots("{hours_week.lo} to {hours_week.hi}", numbers) == "9 to 14"
    with pytest.raises(KeyError):
        fill_slots("{missing} here", numbers, site=site)
    with pytest.raises(ValueError):
        fill_slots("saves 5 hours", numbers, site=site)


def test_partial_allows_nulls():
    doc = _load()
    doc["results"] = None
    doc["day_types"] = None
    doc["verdict"] = None
    assert validate_story(doc) != []
    assert validate_story(doc, partial=True) == []
