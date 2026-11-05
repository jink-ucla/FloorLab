"""LOOP1: later rounds must not repeat earlier ideas (mock Muse only)."""

import hashlib

from opsr.lab import improve as imp
from opsr.lab import story_bundle as sb
from tests.improve_stubs import (StubDeps, StubMuse, base_rules, idea_node,
                                 make_calibration, make_config, reply_text)

# Round 1's prompt (system + user) for preset-less stub config, taken before
# the LOOP1 change; it must never drift (Muse replies are cached by prompt).
ROUND1_SHA = "2b04b2233c9a09b38c4024c644dc57a05fe0a10f6d6d912f273a959535296d51"


def _ideas(nodes, tag):
    return [{"lever": "lever-%s" % tag, "label": "%s %d" % (tag, i),
             "patch": {"rules": {rule: idea_node(rule, method, params)}},
             "explanation": "The crew keeps orders moving."}
            for i, (rule, method, params) in enumerate(nodes)]


ROUND1 = [("storage", "abc", {"split": [30, 70]}),
          ("storage", "abc", {"split": [40, 60]}),
          ("storage", "top_n", {"n": 100}),
          ("storage", "top_n", {"n": 200})]
ROUND2_NEW = [("cart", "k", {"k": 4}), ("cart", "k", {"k": 6}),
              ("zones", "zones", {"k": 2, "split": "picks"}), ("release", "by_truck", {})]
ROUND3 = [("cart", "small_only", {"k": 4, "max_lines": 2}),
          ("cart", "small_only", {"k": 4, "max_lines": 3}),
          ("storage", "top_n", {"n": 300}), ("walk", "combined", {})]


def _run_repeating():
    # Call order: r1, r2 (repeats r1 in slots 1-2), re-ask, r3.
    r2 = _ideas(ROUND1[:2], "again") + _ideas(ROUND2_NEW[:2], "fresh")
    replies = [reply_text(_ideas(ROUND1, "first")), reply_text(r2),
               reply_text(_ideas(ROUND2_NEW[2:], "replace")),
               reply_text(_ideas(ROUND3, "third"))]
    muse = StubMuse(rounds=replies)
    deps = StubDeps(muse=muse)
    result = imp.run_improvement(make_config(), make_calibration(deps.base_hash),
                                 deps=deps)
    return result, muse


def test_repeat_triggers_one_reask_and_fills_slots():
    result, muse = _run_repeating()
    assert muse.calls == 4
    r2 = result["rounds"][1]["ideas"]
    assert [i["id"] for i in r2] == ["r2i1", "r2i2", "r2i3", "r2i4"]
    assert all(i["status"] != "invalid" for i in r2)
    assert [i["muse_label"] for i in r2[:2]] == ["replace 0", "replace 1"]
    assert result["rounds"][0]["ideas"][0]["status"] != "invalid"


def test_round2_prompt_lists_already_tested_and_reask_names_repeats():
    _, muse = _run_repeating()
    user2 = muse.prompts[1]["user"]
    assert "Already tested, do not propose these again" in user2
    assert "first 0: storage=abc" in user2
    assert "Propose four new ideas" in user2
    assert "Already tested" not in muse.prompts[0]["user"]
    ask = muse.prompts[2]["user"]
    assert ask.startswith(user2)
    assert "Your last reply repeated: again 0, again 1. " \
           "Replace them with new ideas." in ask


def test_round1_prompt_is_unchanged():
    system, user = imp._prompt_for(1, {"en": "diag text"}, base_rules(), [],
                                   make_config())
    digest = hashlib.sha256((system + "\n====\n" + user).encode()).hexdigest()
    assert digest == ROUND1_SHA
    # Passing a tested list never changes round 1.
    assert imp._prompt_for(1, {"en": "diag text"}, base_rules(), [],
                           make_config(), tested=[{"muse_label": "x"}]) \
        == (system, user)


def test_no_reask_without_repeats():
    muse = StubMuse(rounds=[reply_text(_ideas(ROUND1, "a")),
                            reply_text(_ideas(ROUND2_NEW, "b")),
                            reply_text(_ideas(ROUND3, "c"))])
    deps = StubDeps(muse=muse)
    imp.run_improvement(make_config(), make_calibration(deps.base_hash), deps=deps)
    assert muse.calls == 3


def test_funnel_keeps_label_and_reason_of_invalid_ideas():
    improve = {"rounds": [{"round": 1, "ideas": [
        {"id": "r1i1", "round": 1, "status": "invalid", "practice": "",
         "muse_label": "S-shape routing", "lever": "walk",
         "reason": {"en": "already tested", "source": "code",
                    "raw": "already tested"}, "explanation": ""},
        {"id": "r1i2", "round": 1, "status": "invalid", "practice": "",
         "muse_label": "Big batches", "lever": "cart",
         "reason": {"en": "too many changes"}, "explanation": ""}]}]}
    ideas = sb._funnel_of(improve, "current", {})["ideas"]
    assert ideas[0]["title"]["en"] == "S-shape routing"
    assert ideas[0]["practice"]["en"] == "S-shape routing"
    assert ideas[0]["reason"]["en"] == "already tested"
    assert ideas[1]["title"]["en"] == "Big batches"
    assert ideas[1]["reason"]["en"] == "too many changes"
