"""PARSE1-3: the Muse idea parser, repair, salvage, crew lift and re-ask (mock only)."""

import glob
import json
import os
import time
from types import SimpleNamespace

from opsr.lab import goals
from opsr.lab import improve as imp
from opsr.lab import muse
from tests.improve_stubs import (StubDeps, StubMuse, base_rules, idea_node,
                                 make_calibration, make_config, reply_text)

HERE = os.path.dirname(__file__)
FIXTURES = sorted(glob.glob(os.path.join(
    HERE, "fixtures", "muse_ideas_malformed_*.txt")))


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _cut_in_idea_three(text):
    """The reply cut off in the middle of its third idea."""
    marks = [i for i in range(len(text)) if text.startswith('{"lever"', i)]
    return text[:marks[2] + 40]


def _ideas(nodes, tag):
    return [{"lever": "lever-%s" % tag, "label": "%s %d" % (tag, i),
             "patch": {"rules": {rule: idea_node(rule, method, params)}},
             "explanation": "The crew keeps orders moving."}
            for i, (rule, method, params) in enumerate(nodes)]


ROUND_A = [("storage", "abc", {"split": [30, 70]}),
           ("storage", "abc", {"split": [40, 60]}),
           ("storage", "top_n", {"n": 100}),
           ("storage", "top_n", {"n": 200})]
ROUND_B = [("cart", "k", {"k": 4}), ("cart", "k", {"k": 6}),
           ("zones", "zones", {"k": 2, "split": "picks"}),
           ("release", "by_truck", {})]
ROUND_C = [("cart", "small_only", {"k": 4, "max_lines": 2}),
           ("cart", "small_only", {"k": 4, "max_lines": 3}),
           ("storage", "top_n", {"n": 300}), ("walk", "combined", {})]


def test_fixtures_exist():
    assert len(FIXTURES) == 3


def test_each_fixture_repairs_to_four_dict_ideas():
    for path in FIXTURES:
        ideas, status = imp._parse_ideas_info(_read(path))
        assert status == "repaired", path
        assert len(ideas) == 4
        for idea in ideas:
            assert isinstance(idea, dict)
            assert isinstance(idea.get("patch"), dict)
        last = ideas[3]
        crew = last.get("crew") or last["patch"].get("crew")
        assert isinstance(crew, dict), path
        assert imp._parse_ideas(_read(path)) == ideas


def test_ideas_of_rejects_numbers_and_strings():
    assert imp._ideas_of([30, 70]) is None
    assert imp._ideas_of({"ideas": [1, 2]}) is None
    assert imp._ideas_of(["a", "b"]) is None
    assert imp._ideas_of({"ideas": ["a"]}) is None
    assert imp._ideas_of({"ideas": [{"patch": {}}]}) == [{"patch": {}}]


def test_cut_off_reply_salvages_complete_ideas():
    cut = _cut_in_idea_three(_read(FIXTURES[0]))
    ideas, status = imp._parse_ideas_info(cut)
    assert status == "salvaged"
    assert len(ideas) == 2
    assert all("patch" in i for i in ideas)


def test_garbage_is_unreadable_and_blank_is_empty():
    assert imp._parse_ideas_info("no json here") == ([], "unreadable")
    assert imp._parse_ideas_info("") == ([], "empty")
    assert imp._parse_ideas_info("   \n") == ([], "empty")
    assert imp._parse_ideas_info(None) == ([], "empty")
    assert imp._parse_ideas('{"ideas": []}') == []


def test_mock_replies_are_clean_with_four_ideas():
    for reply in muse.MOCK_REPLIES["ideas"]:
        ideas, status = imp._parse_ideas_info(reply)
        assert status == "clean"
        assert len(ideas) == 4


def test_short_valid_reply_is_clean():
    ideas, status = imp._parse_ideas_info(reply_text(_ideas(ROUND_A[:2], "a")))
    assert status == "clean" and len(ideas) == 2


def test_lift_crew_only_when_allowed():
    own = {"patch": {"rules": {}}, "crew": {"pickers": 2, "packers": 1}}
    lifted = imp._lift_crew(own, True)
    assert lifted["patch"]["crew"] == {"pickers": 2, "packers": 1}
    assert "crew" not in lifted
    assert "crew" not in own["patch"]
    assert own["crew"] == {"pickers": 2, "packers": 1}
    # PARSE3: the flag no longer matters; the validator decides per goal
    again = imp._lift_crew(own, False)
    assert again["patch"]["crew"] == {"pickers": 2, "packers": 1}
    assert "crew" not in again
    has = {"patch": {"crew": {"pickers": 1}}, "crew": {"pickers": 2, "packers": 1}}
    assert imp._lift_crew(has, True) is has
    assert imp._lift_crew({"patch": {}}, True) == {"patch": {}}
    assert imp._lift_crew([1], True) == [1]


def _run(replies):
    muse_stub = StubMuse(rounds=replies)
    deps = StubDeps(muse=muse_stub)
    result = imp.run_improvement(make_config(), make_calibration(deps.base_hash),
                                 deps=deps)
    return result, muse_stub


def test_unreadable_first_reply_is_reasked_once():
    cut = _cut_in_idea_three(_read(FIXTURES[0]))
    result, stub = _run([cut, reply_text(_ideas(ROUND_A, "a")),
                         reply_text(_ideas(ROUND_B, "b")),
                         reply_text(_ideas(ROUND_C, "c"))])
    assert stub.calls == 4
    assert len(result["rounds"][0]["ideas"]) == 4
    first, second = stub.prompts[0]["user"], stub.prompts[1]["user"]
    assert second.startswith(first)
    assert "was not valid JSON" in second
    assert "was not valid JSON" not in stub.prompts[2]["user"]


def test_clean_replies_make_one_call_per_round():
    _, stub = _run([reply_text(_ideas(ROUND_A, "a")),
                    reply_text(_ideas(ROUND_B, "b")),
                    reply_text(_ideas(ROUND_C, "c"))])
    assert stub.calls == 3


def test_blank_reply_is_not_reasked():
    deps = StubDeps(muse=StubMuse(error=True))
    imp.run_improvement(make_config(), make_calibration(deps.base_hash), deps=deps)
    assert deps.muse.calls == 3


def test_crew_prompt_caps_rule_objects():
    args = (1, {"en": "diag text"}, base_rules(), [], make_config())
    _, crew_user = imp._prompt_for(*args, goal="crew",
                                   levers=goals.resolve_levers("crew"))
    _, every_user = imp._prompt_for(*args)
    assert "at most three rule objects" in crew_user
    assert "at most three rule objects" not in every_user


def _goal_run(idea, goal):
    from tests import test_goal_loop as gl
    stub = StubMuse(rounds=[reply_text([idea])])
    deps = gl.GoalDeps(muse=stub)
    result = imp.run_improvement(gl._config(), make_calibration(deps.base_hash),
                                 deps=deps, goal=goal)
    return result["rounds"][0]["ideas"][0]


def _idea_level_crew():
    return {"lever": "cart", "label": "bigger carts and smaller crew",
            "explanation": "The crew keeps orders moving.",
            "patch": {"rules": {"cart": idea_node("cart", "k", {"k": 4})}},
            "crew": {"pickers": 2, "packers": 1}}


def test_loop_lifts_idea_level_crew_for_crew_goal():
    got = _goal_run(_idea_level_crew(), "crew")
    assert got["status"] != "invalid", got["reason"]
    assert "crew" not in got["patch"]
    assert "people" in got["patch"]


def test_loop_refuses_idea_level_crew_for_everything_goal():
    # PARSE3 (MUST 6): this PARSE1 test expected the everything goal to ignore
    # an idea-level crew; the crew is now lifted into the patch and the
    # validator refuses it like a crew written inside the patch.
    got = _goal_run(_idea_level_crew(), "everything")
    assert got["status"] == "invalid"
    assert got["reason"]["en"] == "not allowed"
    assert "people" not in got["patch"]
    inside = _idea_level_crew()
    inside["patch"]["crew"] = inside.pop("crew")
    twin = _goal_run(inside, "everything")
    assert (twin["status"], twin["reason"]) == (got["status"], got["reason"])


PICKUP = ('{"lever": "pickup", "label": "later truck", "patch": {"carriers": '
          '[{"name": "Truck", "pickup": "16:30"}]}, "explanation": "later"}')


def test_truncated_reply_with_pickup_idea_is_not_the_carrier_list():
    text = '{"ideas": [%s, {"lever": "walk", "label": "' % PICKUP
    ideas, status = imp._parse_ideas_info(text)
    assert status == "salvaged"
    assert [i["lever"] for i in ideas] == ["pickup"]


def test_stray_brace_with_pickup_idea_is_repaired():
    text = ('{"ideas": [{"lever": "pickup", "label": "later truck", "patch": '
            '{"carriers": [{"name": "Truck", "pickup": "16:30"}]}}, '
            '"explanation": "later truck"}]}')
    ideas, status = imp._parse_ideas_info(text)
    assert status == "repaired"
    assert ideas[0]["lever"] == "pickup" and "patch" in ideas[0]


def test_deep_nesting_never_raises():
    assert imp._parse_ideas_info("[" * 3000) == ([], "unreadable")
    text = '{"ideas": [{"lever": "a", "patch": {"x": ' + "[" * 3000
    assert imp._parse_ideas_info(text)[1] in ("unreadable", "salvaged")
    for fn in (imp._try_json, imp._clean_ideas, imp._repair_ideas,
               imp._salvage_ideas):
        fn("[" * 3000)


def test_hostile_braces_parse_quickly():
    for text in ("{" * 40000, "{" * 20000 + "}" * 20000, "[x" * 20000):
        t0 = time.time()
        imp._parse_ideas_info(text)
        assert time.time() - t0 < 3


def test_valid_reply_with_backticks_in_strings_is_unchanged():
    obj = {"ideas": [{"lever": "pickup", "label": "x ```", "patch":
                      {"carriers": [{"name": "Truck", "pickup": "16:30"}]}},
                     {"lever": "cart", "label": "y ```", "patch": {"rules": {}}}]}
    assert imp._parse_ideas_info(json.dumps(obj)) == (obj["ideas"], "clean")
    obj = {"ideas": [{"lever": "cart", "label": "a", "patch": {"rules": {}},
                      "explanation": "see ```[{}]``` here"}]}
    assert imp._parse_ideas_info(json.dumps(obj)) == (obj["ideas"], "clean")


def test_failed_reask_does_not_hide_verified_muse_ideas():
    full = reply_text(_ideas(ROUND_A, "a"))
    marks = [i for i in range(len(full)) if full.startswith('"lever"', i)]
    texts = [full[:marks[2]], "", "", ""]
    calls = []

    def muse_call(role, system, user, **kw):
        text = texts[min(len(calls), len(texts) - 1)]
        calls.append(user)
        return SimpleNamespace(text=text, role=role, mode="mock", cached=False,
                               usd=0.0, error=None if text else "muse failed",
                               note="", key="")

    deps = StubDeps()
    deps.muse = muse_call
    result = imp.run_improvement(make_config(), make_calibration(deps.base_hash),
                                 deps=deps)
    assert len(calls) == 4
    assert any(i["status"] != "invalid" for r in result["rounds"]
               for i in r["ideas"])
    assert "No Muse ideas" not in str(result)


# ---- PARSE2: the parser never pairs or shifts keys wrongly, never stops early

def _idea(lever, label, rules, **extra):
    out = {"lever": lever, "label": label, "patch": {"rules": rules},
           "explanation": "The crew keeps orders moving."}
    out.update(extra)
    return out


CART4 = _idea("cart", "cart four", {"cart": idea_node(
    "cart", "small_only", {"k": 4, "max_lines": 2})})
STORE = _idea("storage", "top hundred", {"storage": idea_node(
    "storage", "top_n", {"n": 100})},
    crew={"pickers": 2, "packers": 1})
WALK = _idea("walk", "combined walk", {"walk": idea_node("walk", "combined")})
THREE = [CART4, STORE, WALK]


def _labels(ideas):
    return [i.get("label") for i in ideas]


def test_empty_ideas_list_wins_over_other_lists():
    text = json.dumps({"ideas": [], "rejected": [{"lever": "cart",
                                                  "patch": {}}]})
    assert imp._parse_ideas_info(text) == ([], "clean")
    dup = '{"ideas": [%s], "ideas": []}' % json.dumps(CART4)
    assert imp._parse_ideas_info(dup) == ([], "clean")
    assert json.loads(dup)["ideas"] == []


def test_balanced_empty_ideas_does_not_hide_a_repairable_reply():
    stray = reply_text(THREE).replace('{"n": 100}', '{"n": 100}}', 1)
    assert stray != reply_text(THREE)
    before = 'If nothing works I send {"ideas": []}. ' + stray
    ideas, status = imp._parse_ideas_info(before)
    assert status == "repaired" and _labels(ideas) == _labels(THREE)
    nested = json.loads(reply_text(THREE))
    nested["ideas"][0]["extra"] = {"ideas": []}
    text = json.dumps(nested)
    cut = text[:text.rfind('"walk"')]
    ideas, status = imp._parse_ideas_info(cut)
    assert status == "salvaged" and len(ideas) == 2
    assert imp._parse_ideas_info("not json, but {\"ideas\": []} was seen") == \
        ([], "clean")


def _stray_after_k4():
    text = reply_text(THREE)
    mark = '"k": 4'
    at = text.index(mark) + len(mark)
    return text[:at] + "}" + text[at:]


def test_repair_deletes_the_stray_not_the_nearest_closer():
    ideas, status = imp._parse_ideas_info(_stray_after_k4())
    assert status == "repaired"
    assert ideas == THREE
    params = ideas[0]["patch"]["rules"]["cart"]["params"]
    assert params == {"k": 4, "max_lines": 2}


def test_repair_never_merges_two_ideas():
    text = reply_text(THREE)
    mark = '}, {"lever": "storage"'
    at = text.index(mark)
    # idea two lost its opening brace
    broken = text[:at + 3] + text[at + 4:]
    ideas, status = imp._parse_ideas_info(broken)
    labels = _labels(ideas)
    assert len(labels) == len(set(labels))
    for idea in ideas:
        assert idea in THREE
    assert not (status == "repaired" and len(ideas) < 3 and "cart four" not
                in labels)


def test_extra_closing_bracket_after_an_idea_is_not_clean_prefix():
    text = reply_text(THREE)
    at = text.index(', {"lever": "storage"')
    ideas, status = imp._parse_ideas_info(text[:at] + "]" + text[at:])
    assert status == "repaired" and ideas == THREE


def test_stray_that_closes_the_wrong_bracket_at_the_error_position():
    text = reply_text(THREE)
    mark = '"explanation": "The crew keeps orders moving."}'
    at = text.index(mark)
    broken = text[:at - 2] + "]" + text[at - 2:]
    assert broken != text
    ideas, status = imp._parse_ideas_info(broken)
    assert status == "repaired" and ideas == THREE


def test_repair_survives_fence_and_trailing_sentence():
    stray = _stray_after_k4()
    for text in ("```json\n%s\n```" % stray,
                 "Here you go:\n```json\n%s\n```\nHope this helps." % stray,
                 stray + "\n\nLet me know if you want more."):
        ideas, status = imp._parse_ideas_info(text)
        assert status == "repaired", text[:30]
        assert ideas == THREE
        assert "explanation" in ideas[2]


def test_fence_prepass_keeps_a_brace_first_line_and_inline_backticks():
    pretty = json.dumps({"ideas": THREE}, indent=1)
    assert pretty.startswith("{\n")
    for text in ("```\n%s\n```" % pretty, "```json\n%s\n```" % pretty,
                 "```JSON\n%s\n```" % pretty, "```javascript\n%s\n```" % pretty):
        assert imp._parse_ideas_info(text) == (THREE, "clean"), text[:12]
    arr = json.dumps(THREE, indent=1)
    assert imp._parse_ideas_info("```\n%s\n```" % arr) == (THREE, "clean")
    prose = "Use ```x``` or ```y``` ticks. " + reply_text(THREE)
    assert imp._parse_ideas_info(prose) == (THREE, "clean")
    cut = "Use ```x``` ticks. " + reply_text(THREE)[:-60]
    assert imp._parse_ideas_info(cut)[1] == "salvaged"
    assert len(imp._parse_ideas_info(cut)[0]) == 2


def test_unpaired_quote_in_leading_sentence_does_not_blind_salvage():
    text = reply_text(THREE)
    cut = text[:text.rfind('"walk"')]
    ideas, status = imp._parse_ideas_info('Use 2" carts: ' + cut)
    assert status == "salvaged" and _labels(ideas) == _labels(THREE[:2])
    assert imp._salvage_ideas('Use 2" carts: ' + cut) == THREE[:2]


def test_braces_in_strings_do_not_starve_salvage():
    ideas = [_idea("cart", "idea %d" % i, {"cart": idea_node("cart", "k",
                                                              {"k": 4})})
             for i in range(8)]
    for one in ideas:
        one["explanation"] = "{[" * 400 + " keeps orders moving"
    text = reply_text(ideas)
    assert 5000 < len(text) < 12000
    cut = text[:len(text) - 400]
    t0 = time.time()
    got, status = imp._parse_ideas_info(cut)
    assert time.time() - t0 < 2
    assert status == "salvaged" and len(got) >= 5


def test_scan_and_salvage_budgets_are_separate():
    budget = [10]
    imp._clean_ideas("{" * 100, budget)
    assert budget[0] <= 0
    fresh = [imp._SCAN_BUDGET]
    assert len(imp._salvage_ideas(reply_text(THREE), fresh)) == 3


def test_lift_crew_wraps_a_flat_patch_before_adding_the_crew():
    flat = {"lever": "cart", "label": "flat",
            "patch": {"cart": idea_node("cart", "k", {"k": 4})},
            "crew": {"pickers": 2, "packers": 1}}
    lifted = imp._lift_crew(flat, True)
    assert lifted["patch"]["rules"] == {"cart": flat["patch"]["cart"]}
    assert lifted["patch"]["crew"] == {"pickers": 2, "packers": 1}
    assert "cart" not in lifted["patch"] and "crew" not in lifted
    assert imp._norm_idea_patch(lifted["patch"], crew=True) is lifted["patch"]
    assert "cart" in flat["patch"] and "crew" in flat
    got = _goal_run(flat, "crew")
    assert got["status"] != "invalid", got["reason"]
    assert "people" in got["patch"] and "cart" in got["patch"]["rules"]


def test_repair_needs_well_formed_keys():
    text = ('{"ideas": [{"lever": "cart", "label": "a", "patch": {"rules": '
            '{"cart": {"method": "k", "params": {"k": 4}}}}}, "extra": 1}]}')
    ideas, status = imp._parse_ideas_info(text)
    assert status != "repaired" or "extra" not in ideas[0]
    two = ('{"ideas": [{"lever": "cart", "label": "a", "patch": {}}], '
           '"ideas": [{"lever": "walk", "label": "b", "patch": {}}]}')
    assert imp._parse_ideas_info(two) == (
        [{"lever": "walk", "label": "b", "patch": {}}], "clean")


def _four_ideas(stray_after_k=False, crew_in_patch=False):
    ideas = []
    for n in range(4):
        node = ('{"method": "small_only", "params": {"k": 4, "max_lines": 2}}'
                if n == 0 else '{"method": "k", "params": {"k": %d}}' % (n + 3))
        if n == 0 and stray_after_k:
            node = '{"method": "small_only", "params": {"k": 4}, "max_lines": 2}}'
        ideas.append('{"lever": "cart", "label": "i%d", "patch": {"rules": '
                     '{"cart": %s}}, "explanation": "e%d"}' % (n, node, n))
    return '{"ideas": [' + ", ".join(ideas) + ']}'


def test_trailing_sentence_with_bracket_keeps_repair():
    base = _four_ideas(stray_after_k=True)
    for tail in ("\nSee [1] for details.", "\nTune {k} later."):
        ideas, status = imp._parse_ideas_info(base + tail)
        assert status == "repaired" and len(ideas) == 4
        assert ideas[0]["patch"]["rules"]["cart"]["params"]["max_lines"] == 2
        assert ideas[3]["explanation"] == "e3"
    fenced = "```json\n" + base + "\n```\n(see [1])"
    ideas, status = imp._parse_ideas_info(fenced)
    assert status == "repaired" and len(ideas) == 4


def test_salvage_refuses_shifted_blocks():
    shifted = ('{"lever": "cart", "label": "a", "patch": {"rules": {"cart": '
               '{"method": "k", "params": {"k": 4}}, "max_lines": 2}}}')
    assert imp._salvage_ideas(shifted) == []
    ok = ('{"lever": "cart", "label": "a", "patch": {"rules": {"cart": '
          '{"method": "k", "params": {"k": 4}}}}}')
    assert len(imp._salvage_ideas(ok)) == 1


def test_repair_keeps_crew_in_the_patch_like_its_siblings():
    valid = ('{"ideas": [{"lever": "cart", "label": "x", "patch": {"rules": '
             '{"cart": {"method": "k", "params": {"k": 6}}}, "crew": '
             '{"pickers": 2, "packers": 1}}, "explanation": "x"}]}')
    broken = valid.replace('{"k": 6}}}', '{"k": 6}}}}', 1)
    ideas, status = imp._parse_ideas_info(broken)
    assert status == "repaired"
    # nothing tells a stray before the crew from one after it (both parses
    # have no odd key): the nearest deletion wins and _lift_crew gives the
    # crew its place inside the patch, as the loop reads it
    want = imp._parse_ideas_info(valid)[0]
    assert _lifted(ideas) == _lifted(want)
    assert "crew" in _lifted(ideas)[0]["patch"]
    assert "crew" not in _lifted(ideas)[0]


# ---- PARSE3: several strays, relative judging, stop on valid JSON, salvage keys

import pathlib
import subprocess
import sys

import pytest

ROOT = os.path.dirname(HERE)
MULTI = sorted(glob.glob(os.path.join(HERE, "fixtures",
                                      "muse_ideas_multistray_*.txt")))
CACHE = os.path.join(ROOT, "data", "muse_cache", "ideas")


def _unstray(text):
    """The multistray fixtures with their stray closers deleted (the intended
    reply): one extra } in every idea, right before the explanation."""
    text = text.replace('}}}}, "crew"', '}}}, "crew"')
    text = text.replace('}}}}}, "explanation"', '}}}}, "explanation"')
    return text.replace('1}}}, "explanation"', '1}}, "explanation"')


def _cached_text(prefix):
    found = glob.glob(os.path.join(CACHE, prefix + "*.json"))
    if not found:
        pytest.skip("no cached reply %s" % prefix)
    with open(found[0], encoding="utf-8") as handle:
        return json.load(handle)["text"]


def _lifted(ideas):
    return [imp._lift_crew(idea) for idea in ideas]


def _n_ideas(n, strays=True):
    """n ideas of one cart rule; with ``strays`` each holds one extra } that
    closes its patch early (the fixtures' kind of stray)."""
    node = '{"method": "k", "params": {"k": 4}}'
    ideas = ['{"lever": "cart", "label": "i%d", "patch": {"rules": {"cart": %s}'
             '%s}, "explanation": "e%d"}' % (i, node, "}" if strays else "", i)
             for i in range(n)]
    return '{"ideas": [' + ", ".join(ideas) + ']}'


def test_multistray_fixtures_exist_and_are_the_cached_replies():
    assert len(MULTI) == 2
    for prefix, name in (("4d6f3dd23f5e", "4d6f3dd23f"),
                         ("050556040557", "0505560405")):
        path = os.path.join(HERE, "fixtures",
                            "muse_ideas_multistray_%s.txt" % name)
        assert path in MULTI
        with open(path, "rb") as handle:
            data = handle.read()
        if glob.glob(os.path.join(CACHE, prefix + "*.json")):
            assert data == _cached_text(prefix).encode("utf-8")


def test_several_strays_are_repaired_with_muses_explanations():
    for path in MULTI:
        text = _read(path)
        with pytest.raises(ValueError):
            json.loads(text)
        want = json.loads(_unstray(text))["ideas"]
        ideas, status = imp._parse_ideas_info(text)
        assert status == "repaired", path
        assert len(ideas) == 4
        # the crew sits inside the patch once _lift_crew has read the idea
        assert _lifted(ideas) == _lifted(want)
        for idea in _lifted(ideas):
            assert idea["explanation"] and "crew" not in idea
        assert imp._parse_ideas(text) == ideas
    crews = [[("crew" in i["patch"]) for i in _lifted(imp._parse_ideas(_read(p)))]
             for p in MULTI]
    assert crews == [[False, False, True, False], [True] * 4]


def test_single_stray_fixtures_keep_their_results():
    for path in FIXTURES:
        ideas, status = imp._parse_ideas_info(_read(path))
        assert status == "repaired" and len(ideas) == 4
        ideas = _lifted(ideas)
        assert all("crew" in i["patch"] and "crew" not in i for i in ideas)
        assert all(i["explanation"] for i in ideas)


def test_strays_in_every_idea_up_to_eight_deletions():
    for n in (2, 5, 8):
        ideas, status = imp._parse_ideas_info(_n_ideas(n))
        assert status == "repaired" and len(ideas) == n
        assert [i["explanation"] for i in ideas] == ["e%d" % k
                                                      for k in range(n)]
    ideas, status = imp._parse_ideas_info(_n_ideas(9))
    assert status != "repaired"
    assert imp._repair_ideas(_n_ideas(9)) is None
    assert imp._parse_ideas_info(_n_ideas(9, strays=False))[1] == "clean"


def test_several_strays_with_fence_sentence_and_truncated_tail():
    text = _n_ideas(4)
    fenced = "Here you go:\n```json\n%s\n```\nSee [1]." % text
    ideas, status = imp._parse_ideas_info(fenced)
    assert status == "repaired" and len(ideas) == 4
    cut = text[:text.rfind('"label"')]
    ideas, status = imp._parse_ideas_info(cut)
    assert status == "salvaged" and len(ideas) == 3


def _odd_ideas():
    """Three ideas; the middle one nests its explanation inside its patch."""
    odd = _idea("storage", "top hundred", {"storage": idea_node(
        "storage", "top_n", {"n": 100})})
    odd.pop("explanation")
    odd["patch"]["explanation"] = "The crew keeps orders moving."
    return [CART4, odd, WALK]


def test_one_odd_key_does_not_stop_the_repair_of_a_stray():
    ideas = _odd_ideas()
    good = json.dumps({"ideas": ideas})
    assert imp._parse_ideas_info(good) == (ideas, "clean")
    exact = 0
    positions = imp._closer_positions(good, len(good))
    for at in positions:
        stray = good[:at + 1] + good[at] + good[at + 1:]
        got, status = imp._parse_ideas_info(stray)
        assert len(got) == 3, (at, status)
        assert _labels(got) == _labels(ideas)
        exact += got == ideas
    assert exact >= len(positions) - 3


def test_real_acda_reply_with_one_added_stray_keeps_its_four_ideas():
    text = _cached_text("acda1e236fad")
    truth = json.loads(text)["ideas"]
    assert imp._parse_ideas_info(text) == (truth, "clean")
    positions = imp._closer_positions(text, len(text))
    exact = 0
    for at in positions:
        stray = text[:at + 1] + text[at] + text[at + 1:]
        got, status = imp._parse_ideas_info(stray)
        assert len(got) == 4, (at, status)
        assert _labels(got) == _labels(truth)
        exact += got == truth
    assert exact >= len(positions) - 6


def test_anomalies_are_counted_per_level():
    ok = {"lever": "cart", "label": "x", "patch": {"rules": {"cart": {
        "method": "k", "params": {"k": 4}}}, "crew": {"pickers": 1}}}
    assert imp._idea_anomalies(ok) == 0
    assert imp._idea_anomalies(dict(ok, zones={})) == 1
    assert imp._idea_anomalies(dict(ok, extra=1)) == 1
    assert imp._idea_anomalies(dict(ok, extra=1), strict=False) == 0
    assert imp._idea_anomalies(dict(ok, zones={}), strict=False) == 1
    assert imp._patch_anomalies({"rules": {"cart": {"method": "k"}},
                                 "explanation": "x"}) == 1
    assert imp._patch_anomalies({"rules": {"cart": {"method": "k",
                                                    "max_lines": 2}}}) == 1
    assert imp._patch_anomalies({"cart": {"method": "k"}, "crew": {}}) == 1
    assert imp._patch_anomalies({"cart": {"method": "k"}}) == 0
    assert imp._patch_anomalies({"rules": {"cart": {}, "x": {}}}) == 1
    assert imp._patch_anomalies({"crew": {"pickers": 1, "x": 2}}) == 1
    assert imp._anomalies([ok, dict(ok, extra=1)]) == 1


def test_repeated_keys_count_as_anomalies_and_do_not_merge_ideas():
    obj, repeats = imp._load_counting('{"a": 1, "a": 2, "b": {"c": 1, "c": 2}}')
    assert obj == {"a": 2, "b": {"c": 2}} and repeats == 2
    assert imp._load_counting("{") == (None, 0)
    text = reply_text(THREE)
    at = text.index('}, {"lever": "storage"')
    broken = text[:at + 3] + text[at + 4:]
    ideas, status = imp._parse_ideas_info(broken)
    assert status == "salvaged" and _labels(ideas) == ["cart four",
                                                       "combined walk"]


def test_a_valid_idea_level_crew_keeps_its_place_next_to_the_repair():
    def one(i, where):
        idea = {"lever": "cart", "label": "idea %d" % i, "patch": {"rules": {
            "cart": idea_node("cart", "k", {"k": 4 + i})}},
            "explanation": "e%d" % i}
        crew = {"pickers": 2, "packers": 1}
        if where == "patch":
            idea["patch"]["crew"] = crew
        else:
            idea.pop("explanation")
            idea["crew"] = crew
            idea["explanation"] = "e%d" % i
        return idea
    ideas = [one(0, "patch"), one(1, "patch"), one(2, "patch"), one(3, "idea")]
    good = json.dumps({"ideas": ideas})
    lo = good.index('"crew"', good.index('"idea 3"'))
    hi = good.index('"explanation"', lo)
    checked = 0
    for at in imp._closer_positions(good, len(good)):
        for ch in "}]":
            stray = good[:at] + ch + good[at:]
            got, status = imp._parse_ideas_info(stray)
            assert status in ("repaired", "salvaged"), (at, ch)
            # a crew written inside a patch may come back beside it when the
            # stray sits before it (nothing tells the two apart); once
            # _lift_crew has run the ideas are the same
            assert _lifted(got) == _lifted(ideas), (at, ch)
            if lo - 6 <= at <= hi:
                # the stray beside the idea-level crew: the nearest deletion
                # restores that idea exactly
                assert got[3] == ideas[3], (at, ch)
            checked += 1
    assert checked > 40


def test_a_stray_after_a_valid_idea_level_crew_returns_the_original():
    crew = {"pickers": 3, "packers": 2}
    idea = {"lever": "cart", "label": "x", "patch": {"rules": {"cart": {
        "method": "k", "params": {"k": 8}}}}, "crew": crew, "explanation": "x"}
    good = json.dumps({"ideas": [idea]})
    at = good.index("}", good.index('"packers"')) + 1
    broken = good[:at] + "}" + good[at:]
    assert broken != good
    ideas, status = imp._parse_ideas_info(broken)
    assert status == "repaired" and ideas == [idea]


def test_valid_json_without_usable_ideas_is_unreadable():
    idea = json.dumps(CART4)
    for text in ('{"ideas": null, "rejected": [%s]}' % idea,
                 '{"ideas": "none"}', '{"ideas": {"a": 1}}',
                 '{"draft": {"ideas": [%s]}}' % idea,
                 '{"results": [%s]}' % idea, '{"ideas": [1, 2]}',
                 '{"ideas": [%s, 3]}' % idea, "null", "42", '"words"', "{}"):
        assert imp._parse_ideas_info(text) == ([], "unreadable"), text
        assert imp._parse_ideas_info("```json\n%s\n```" % text) == (
            [], "unreadable"), text
    wrapped = 'Here: {"ideas": null, "rejected": [%s]} bye' % idea
    assert imp._parse_ideas_info(wrapped) == ([], "unreadable")


def test_valid_json_shapes_that_are_clean():
    assert imp._parse_ideas_info('{"ideas": []}') == ([], "clean")
    assert imp._parse_ideas_info("[]") == ([], "clean")
    assert imp._parse_ideas_info("```json\n[]\n```") == ([], "clean")
    assert imp._parse_ideas_info(json.dumps(THREE)) == (THREE, "clean")
    assert imp._parse_ideas_info(json.dumps({"ideas": THREE})) == (
        THREE, "clean")
    assert imp._parse_ideas_info("Ideas: " + json.dumps(THREE)) == (
        THREE, "clean")
    assert imp._parse_ideas_info('{"ideas": [], "rejected": [%s]}' %
                                 json.dumps(CART4)) == ([], "clean")


def test_salvage_refuses_ideas_whose_keys_moved_up_a_level():
    flat = ('{"lever": "storage", "label": "a", "patch": {"storage": '
            '{"method": "by_category", "params": {}}}, "zones": {"method": '
            '"zones", "params": {"k": 2}}, "explanation": "x"}')
    assert imp._salvage_ideas(flat) == []
    ok = ('{"lever": "storage", "label": "a", "patch": {"storage": '
          '{"method": "by_category", "params": {}}, "zones": {"method": '
          '"zones", "params": {"k": 2}}}, "explanation": "x"}')
    assert len(imp._salvage_ideas(ok)) == 1
    node = ('{"lever": "cart", "label": "a", "patch": {"rules": {"cart": '
            '{"method": "k"}}}, "params": {"k": 4}}')
    assert imp._salvage_ideas(node) == []
    crew = ('{"lever": "crew", "label": "a", "patch": {"rules": {}, "crew": '
            '{"pickers": 3}}, "packers": 1}')
    assert imp._salvage_ideas(crew) == []
    extra = ('{"lever": "cart", "label": "a", "patch": {"rules": {}}, '
             '"note": "kept"}')
    assert len(imp._salvage_ideas(extra)) == 1
    dup = ('{"lever": "cart", "label": "a", "label": "b", "patch": '
           '{"rules": {}}}')
    assert imp._salvage_ideas(dup) == []


def test_stray_plus_truncation_does_not_keep_a_shifted_idea():
    first = {"lever": "storage", "label": "family storage with two zones",
             "patch": {"storage": idea_node("storage", "by_category"),
                       "zones": idea_node("zones", "zones",
                                          {"k": 2, "split": "picks"})},
             "explanation": "Families together."}
    second = {"lever": "cart", "label": "carts of eight", "patch": {
        "cart": idea_node("cart", "k", {"k": 8})}, "explanation": "Bigger."}
    good = json.dumps({"ideas": [first, second]})
    at = good.index(', "zones"')
    stray = good[:at] + "}" + good[at:]
    cut = stray[:stray.index('"Bigger')]
    ideas, status = imp._parse_ideas_info(cut)
    assert all("zones" not in i for i in ideas)
    assert all(i["label"] != first["label"] for i in ideas)
    crew = {"lever": "crew", "label": "lean", "patch": {"rules": {"cart":
            idea_node("cart", "k", {"k": 8})}}, "crew": {"pickers": 3,
                                                         "packers": 1},
            "explanation": "Lean."}
    text = json.dumps({"ideas": [crew, second]})
    at = text.index(', "packers"')
    cut = text[:at] + "}" + text[at:]
    cut = cut[:cut.index('"Bigger')]
    ideas, status = imp._parse_ideas_info(cut)
    assert all(i["label"] != "lean" for i in ideas)


def test_idea_level_crew_is_tested_or_refused_by_the_goal():
    crew_goal = _goal_run(_idea_level_crew(), "crew")
    cost_goal = _goal_run(_idea_level_crew(), "cost")
    for got in (crew_goal, cost_goal):
        assert got["status"] != "invalid", got["reason"]
        assert "people" in got["patch"] and "crew" not in got["patch"]
    walking = _goal_run(_idea_level_crew(), "walking")
    assert walking["status"] == "invalid"
    assert walking["reason"]["en"] == "not part of this goal"
    every = _goal_run(_idea_level_crew(), "everything")
    assert every["reason"]["en"] == "not allowed"
    assert imp._lift_crew(_idea_level_crew(), False)["patch"]["crew"]


def test_two_documents_use_the_last_one_and_never_repeat_an_idea():
    one = json.dumps({"ideas": THREE})
    fenced = "```json\n%s\n```\n\n```json\n%s\n```" % (one, one)
    ideas, status = imp._parse_ideas_info(fenced)
    assert status == "salvaged" and ideas == THREE
    assert imp._salvage_ideas(fenced) == THREE
    revised = json.dumps({"ideas": [WALK, CART4]})
    text = "Draft:\n%s\nRevised (use this one):\n%s" % (one, revised)
    ideas, status = imp._parse_ideas_info(text)
    assert status == "salvaged" and ideas == [WALK, CART4]
    assert imp._salvage_ideas(text) == [WALK, CART4]
    assert imp._clean_ideas(text)[0] == [WALK, CART4]
    cut = "%s\nRevised:\n%s" % (one, revised[:-30])
    assert imp._parse_ideas_info(cut)[0] == THREE
    twin = "[%s, %s]" % (json.dumps(CART4), json.dumps(CART4))
    assert imp._salvage_ideas("see " + twin + " ok") == [CART4]
    loose = "%s and %s" % (json.dumps(CART4), json.dumps(CART4))
    assert imp._salvage_ideas(loose) == [CART4]


def test_bare_list_after_a_sentence_with_a_bracket_is_repaired():
    stray = json.dumps(THREE).replace('{"n": 100}', '{"n": 100}}', 1)
    assert stray != json.dumps(THREE)
    for text in ("See [1]:\n" + stray, "Ideas [see 2]:\n```json\n%s\n```" %
                 stray, "See [1]:\n" + stray + "\nSee [2]."):
        ideas, status = imp._parse_ideas_info(text)
        assert status == "repaired", text[:20]
        assert ideas == THREE
    label = '[{"label": "a", "patch": {"cart": {"method": "k"}}}}]'
    assert imp._repair_starts("note [1]: " + label)[1] == len("note [1]: ")
    assert imp._repair_starts("no list") == []
    assert imp._repair_starts("x [1] y")[0] == 2


def test_repair_search_stays_inside_its_budgets():
    text = _n_ideas(8)
    assert imp._MAX_DELETIONS == 8 and imp._CLOSERS_PER_STEP == 13
    first = text.index(", \"explanation\"")
    left = [3, imp._REPAIR_CHARS]
    assert imp._repair_search(text, first, left) is None
    assert left[0] == 0
    left = [imp._REPAIR_TRIALS, 100]
    assert imp._repair_search(text, first, left) is None
    assert left[1] <= 0


def test_multistray_parse_is_fast():
    ideas = []
    for i in range(220):
        crew = ', "crew": {"pickers": 2, "packers": 1}' if i % 2 else ""
        ideas.append('{"lever": "cart", "label": "idea %d", "patch": {"rules": '
                     '{"cart": {"method": "k", "params": {"k": 6}}}%s}%s, '
                     '"explanation": "keeps orders moving and {braces} too"}'
                     % (i, crew, "}" if i % 20 == 5 else ""))
    text = '{"ideas": [' + ", ".join(ideas) + "]}"
    assert 30000 < len(text) < 60000
    t0 = time.time()
    got, status = imp._parse_ideas_info(text)
    assert time.time() - t0 < 2
    assert len(got) == 220
    for flavour in ("```json\n%s\n```" % text, "Sure: " + text, text[:-150]):
        t0 = time.time()
        imp._parse_ideas_info(flavour)
        assert time.time() - t0 < 2
    for bad in ("{" * 20000 + "}" * 20000, "[x" * 20000,
                "{\"a\": [" * 6000, "]}" * 20000):
        t0 = time.time()
        imp._parse_ideas_info(bad)
        assert time.time() - t0 < 2


def test_reply_checker_parses_a_cache_and_compares_trees(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    for name, text in (("aa", _read(MULTI[0])), ("bb", reply_text(THREE)),
                       ("cc", "no json")):
        with open(str(cache / (name + "1234.json")), "w",
                  encoding="utf-8") as handle:
            json.dump({"text": text}, handle)
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import check_parse_replies as chk
    finally:
        sys.path.pop(0)
    got = chk.parse_tree(pathlib.Path(ROOT), str(cache))
    assert sorted(got) == ["aa1234.json", "bb1234.json", "cc1234.json"]
    assert got["aa1234.json"]["status"] == "repaired"
    assert got["bb1234.json"]["ideas"] == THREE
    assert got["cc1234.json"] == {"status": "unreadable", "ideas": []}
    # an older tree that drops every explanation
    other = tmp_path / "old"
    (other / "opsr" / "lab").mkdir(parents=True)
    for pkg in (other / "opsr", other / "opsr" / "lab"):
        (pkg / "__init__.py").write_text("")
    (other / "opsr" / "lab" / "improve.py").write_text(
        "import json\n"
        "def _parse_ideas_info(text):\n"
        "    try:\n"
        "        ideas = json.loads(text)['ideas']\n"
        "    except Exception:\n"
        "        return [], 'unreadable'\n"
        "    return [{k: v for k, v in i.items() if k != 'explanation'}\n"
        "            for i in ideas], 'clean'\n")
    env = dict(os.environ, MODEL_API_KEY="", FLOORLAB_MUSE="mock",
               PYTHONIOENCODING="utf-8")
    script = os.path.join(ROOT, "scripts", "check_parse_replies.py")
    run = subprocess.run([sys.executable, script, "--cache", str(cache),
                          "--compare", str(other)], capture_output=True,
                         text=True, encoding="utf-8", env=env, cwd=ROOT,
                         timeout=120)
    assert run.returncode == 0, run.stderr
    out = run.stdout
    assert "files 3" in out and "differences 2 of 3 shared files" in out
    assert "DIFF aa1234" in out and "DIFF bb1234" in out
    assert "DIFF cc1234" not in out
    assert "explanation only here" in out
    same = subprocess.run([sys.executable, script, "--cache", str(cache),
                           "--compare", ROOT], capture_output=True, text=True,
                          encoding="utf-8", env=env, cwd=ROOT, timeout=120)
    assert "differences 0 of 3 shared files" in same.stdout


# ---- PARSE3 fix pass ----

def _middle_stray_ideas(n=4):
    """n ideas of three rules each; every one has a stray } between its
    first and second rule node (it closes "rules" early)."""
    ideas = []
    for i in range(n):
        ideas.append({"lever": "storage", "label": "mid %d" % i, "patch": {
            "rules": {"storage": idea_node("storage", "top_n", {"n": 100 + i}),
                      "cart": idea_node("cart", "k", {"k": 4 + i}),
                      "walk": idea_node("walk", "combined")}},
            "explanation": "e%d" % i})
    good = json.dumps({"ideas": ideas})
    broken = good.replace('"confirmed": false}, "cart"',
                          '"confirmed": false}}, "cart"')
    assert broken.count("}}, \"cart\"") == n
    return ideas, broken


def test_a_stray_in_the_middle_of_the_rules_of_every_idea_is_repaired_exactly():
    ideas, broken = _middle_stray_ideas()
    got, status = imp._parse_ideas_info(broken)
    assert status == "repaired" and got == ideas
    assert imp._anomalies(got) == 0
    assert imp._REPAIR_DEEP > imp._REPAIR_TRIALS


def test_repair_prefers_an_odd_key_the_original_had_to_a_moved_key():
    ok = {"lever": "cart", "label": "a", "patch": {"rules": {"cart": {
        "method": "k", "params": {"k": 4}}}}, "explanation": "e"}
    nested = json.loads(json.dumps(ok))
    nested["patch"]["explanation"] = nested.pop("explanation")
    moved = {"lever": "cart", "label": "a", "patch": {"rules": {"cart": {
        "method": "k"}}, "walk": {"method": "combined"}}}
    assert imp._idea_anomalies(nested) == 1
    assert imp._idea_anomalies(nested, moved=True) == 0
    assert imp._idea_anomalies(moved, moved=True) >= 1
    assert imp._idea_anomalies(nested) == 1


def test_one_stray_does_not_hand_the_reply_to_ideas_of_other_keys():
    rejected = dict(CART4, label="REJECTED")
    for doc in ('{"ideas": [%s], "rejected": [%s]}',
                '{"ideas": [%s], "examples": [%s, %s]}'):
        text = doc % ((json.dumps(THREE[0]),) + (json.dumps(rejected),) *
                      (doc.count("%s") - 1))
        good = json.loads(text)["ideas"]
        at = text.index('"k": 4') + len('"k": 4')
        stray = text[:at] + "}" + text[at:]
        ideas, status = imp._parse_ideas_info(stray)
        assert _labels(ideas) == _labels(good), doc
    for doc in ('{"ideas": [], "rejected": [%s]}', '{"ideas": null, "rejected": [%s]}',
                '{"ideas": "none", "draft": [%s]}', '{"draft": {"ideas": [%s]}}'):
        text = doc % json.dumps(rejected)
        stray = text.replace('"k": 4', '"k": 4}', 1)
        ideas, status = imp._parse_ideas_info(stray)
        assert "REJECTED" not in _labels(ideas), doc
        assert status in ("clean", "unreadable"), doc


def test_two_broken_documents_use_the_last_one_only():
    def broken(ideas):
        text = json.dumps({"ideas": ideas})
        return text.replace('{"k": 4', '{"n": 1}}, "x": {"k": 4', 1) \
            if False else text.replace('"confirmed": false}}}', '"confirmed": false}}}}', 1)
    draft = [dict(i, label="D" + i["label"]) for i in THREE]
    final = [WALK, CART4]
    for first, second in ((broken(draft), broken(final)),
                          (json.dumps({"ideas": draft}), broken(final)),
                          (broken(draft), json.dumps({"ideas": final}))):
        assert first != second
        text = "Draft:\n%s\nRevised (use this one):\n%s" % (first, second)
        ideas, status = imp._parse_ideas_info(text)
        assert ideas == final, text
        assert not any(i["label"].startswith("D") for i in ideas)


def test_a_crew_inside_a_flat_patch_reads_like_an_idea_level_crew():
    cart = idea_node("cart", "k", {"k": 4})
    crew = {"pickers": 2, "packers": 1}
    outer = {"lever": "cart", "label": "flat", "explanation": "e",
             "patch": {"cart": cart}, "crew": crew}
    inner = {"lever": "cart", "label": "flat", "explanation": "e",
             "patch": {"cart": cart, "crew": crew}}
    assert imp._lift_crew(outer) == imp._lift_crew(inner)
    assert imp._lift_crew(inner)["patch"] == {"rules": {"cart": cart}, "crew": crew}
    for goal in ("everything", "walking", "crew", "cost"):
        a, b = _goal_run(outer, goal), _goal_run(inner, goal)
        assert (a["status"], a.get("reason")) == (b["status"], b.get("reason")), goal
    nested = {"patch": {"rules": {"cart": cart}, "crew": crew}}
    assert imp._lift_crew(nested) is nested
