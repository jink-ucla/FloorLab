"""Tests for the MS1 improvement loop (mock Muse, stub AN2/W1)."""

import json

import pytest

from opsr.lab import improve as imp
from opsr.lab import muse_text
from tests.improve_stubs import (StubDeps, StubMuse, base_rules, idea_node,
                                 make_calibration, make_config, reply_text)


def _twelve_rounds():
    patches = [
        {"rules": {"storage": idea_node("storage", "abc", {"split": [30, 70]})}},
        {"rules": {"storage": idea_node("storage", "abc", {"split": [40, 60]})}},
        {"rules": {"storage": idea_node("storage", "top_n", {"n": 100})}},
        {"rules": {"storage": idea_node("storage", "top_n", {"n": 200})}},
        {"rules": {"cart": idea_node("cart", "k", {"k": 4})}},
        {"rules": {"cart": idea_node("cart", "k", {"k": 6})}},
        {"rules": {"cart": idea_node("cart", "small_only",
                                     {"k": 4, "max_lines": 2})}},
        {"rules": {"cart": idea_node("cart", "small_only",
                                     {"k": 4, "max_lines": 3})}},
        {"rules": {"walk": idea_node("walk", "s_shape", {})}},
        {"rules": {"walk": idea_node("walk", "combined", {})}},
        {"rules": {"zones": idea_node("zones", "zones",
                                      {"k": 2, "split": "picks"})}},
        {"rules": {"release": idea_node("release", "by_truck", {})}},
    ]
    rounds = []
    for grp in (patches[0:4], patches[4:8], patches[8:12]):
        ideas = [{"lever": "idea-%s" % p["rules"].keys(),
                  "label": "try it",
                  "patch": p,
                  "explanation": "The crew keeps orders moving."}
                 for p in grp]
        rounds.append(reply_text(ideas))
    return rounds


def _run(**kw):
    muse = StubMuse(rounds=_twelve_rounds())
    deps = StubDeps(muse=muse, **kw)
    config = make_config()
    cal = make_calibration(deps.base_hash)
    result = imp.run_improvement(config, cal, deps=deps)
    return result, deps, muse


def _all_texts(result):
    out = []
    for key in ("header", "footer"):
        if isinstance(result.get(key), dict):
            out.append(result[key])
    diag = (result.get("diagnosis") or {})
    if isinstance(diag.get("text"), dict):
        out.append(diag["text"])
    for lever in diag.get("levers", []) or []:
        if isinstance(lever.get("text"), dict):
            out.append(lever["text"])
    for rnd in result.get("rounds", []) or []:
        for idea in rnd.get("ideas", []) or []:
            for key in ("explanation", "practice_name", "reason",
                        "result_line"):
                node = idea.get(key)
                if isinstance(node, dict) and "en" in node:
                    out.append(node)
    return out


def test_three_calls_twelve_ideas():
    result, deps, muse = _run()
    assert result["status"] == "done"
    assert result["muse"]["calls"] == 3
    assert muse.calls == 3
    assert result["counts"]["proposed"] == 12
    total = sum(len(r["ideas"]) for r in result["rounds"])
    assert total == 12


def test_rejection_codes():
    muse = StubMuse(rounds=[])
    deps = StubDeps(muse=muse)
    config = make_config()
    base = base_rules()
    tb_patch = deps.best_textbook(config)["patch"]
    tb_hash = deps.model_hash(deps.apply_patch(config, tb_patch))
    ctx_kw = dict(base_rules=base, base_hash=deps.base_hash,
                textbook_hash=tb_hash, seen_hashes=[], config=config)
    from opsr.lab import improve_deps as dm
    ctx_kw["deps"] = dm.resolve(deps)
    kw = ctx_kw
    bad = {"rules": {"walk": {"params": {}}}}
    assert imp._validate_idea(bad, **kw)[0:2] == ("invalid", "invalid_patch")
    ret = {"rules": {"walk": idea_node("walk", "return", {})}}
    assert imp._validate_idea(ret, **kw)[0:2] == ("invalid", "forbidden_path")
    many = {"rules": {
        "storage": idea_node("storage", "abc", {"split": [30, 70]}),
        "cart": idea_node("cart", "k", {"k": 4}),
        "walk": idea_node("walk", "s_shape", {}),
        "zones": idea_node("zones", "zones", {"k": 2, "split": "picks"}),
        "release": idea_node("release", "by_truck", {})}}
    assert imp._validate_idea(many, **kw)[0:2] == ("invalid", "too_many_changes")
    dup = {"rules": {}}
    assert imp._validate_idea(dup, **kw)[0:2] == ("invalid", "duplicate")
    import opsr.work.rules as rules_mod
    saved = rules_mod.VOCAB["walk"]["methods"]["s_shape"]["short"]
    rules_mod.VOCAB["walk"]["methods"]["s_shape"]["short"] = "x" * 73
    try:
        long = {"rules": {"walk": idea_node("walk", "s_shape", {})}}
        assert imp._validate_idea(long, **kw)[0:2] == ("invalid", "card_too_long")
    finally:
        rules_mod.VOCAB["walk"]["methods"]["s_shape"]["short"] = saved


def test_prompts_hide_heldout_and_verdicts():
    result, deps, muse = _run()
    assert muse.prompts, "expected recorded prompts"
    banned = ("verified", "verify", "held-out", "heldout",
              "november:", "march:", "fewer late orders", "no gain")
    for prompt in muse.prompts:
        blob = (prompt["system"] + "\n" + prompt["user"]).lower()
        for word in banned:
            assert word not in blob, word


def test_blocked_gate_makes_no_calls_or_sims():
    muse = StubMuse(rounds=_twelve_rounds())
    deps = StubDeps(muse=muse, gate="not_checked")
    result = imp.run_improvement(make_config(), make_calibration(), deps=deps)
    assert result["status"] == "blocked"
    assert result["muse"]["calls"] == 0
    assert deps.screen_calls == 0 and deps.verify_calls == 0
    # Model-hash mismatch also blocks without simulation.
    muse2 = StubMuse(rounds=_twelve_rounds())
    deps2 = StubDeps(muse=muse2)
    bad_cal = make_calibration("some-other-hash")
    result2 = imp.run_improvement(make_config(), bad_cal, deps=deps2)
    assert result2["status"] == "blocked"
    assert result2["muse"]["calls"] == 0
    assert deps2.screen_calls == 0 and deps2.verify_calls == 0


def test_ranking_follows_training_not_heldout():
    screen = {}
    for i in range(1, 5):
        screen["r1i%d" % i] = {"wins": 8, "n": 8, "d_late": -1,
                               "d_ph_pct": -0.01, "d_p90": 0.0}
    for i in range(1, 5):
        screen["r2i%d" % i] = {"wins": 8, "n": 8, "d_late": -1,
                               "d_ph_pct": -0.01, "d_p90": 0.0}
    for i in range(1, 5):
        screen["r3i%d" % i] = {"wins": 8, "n": 8, "d_late": -1,
                               "d_ph_pct": -0.01, "d_p90": 0.0}
    screen["r1i1"] = {"wins": 8, "n": 8, "d_late": -9,
                      "d_ph_pct": -0.30, "d_p90": -9.0}
    verify = {"r1i1": {"verified": True, "t3": "worse"}}
    result, deps, muse = _run(screen=screen, verify=verify)
    assert result["recommendation"] == {"kind": "idea", "id": "r1i1"}


def test_tie_recommends_textbook_and_unverified_never_option():
    screen = {("r%di%d" % (r, i)): {"wins": 8, "n": 8, "d_late": -4,
                                    "d_ph_pct": -0.2, "d_p90": -3.0}
              for r in (1, 2, 3) for i in (1, 2, 3, 4)}
    verify = {"r1i1": {"verified": True, "t3": "tie"}}
    result, deps, muse = _run(screen=screen, verify=verify,
                              textbook_pass=True)
    assert result["recommendation"]["kind"] == "textbook"
    assert any(o["kind"] == "textbook" for o in result["options"])
    result2, deps2, muse2 = _run(screen=screen, verify=verify,
                                 textbook_pass=False)
    assert all(o["kind"] == "idea" for o in result2["options"])


def test_mislabelled_idea_uses_patch_practice():
    ideas = [{"lever": "slotting magic", "label": "slotting magic",
              "patch": {"rules": {"walk": idea_node("walk", "combined", {})}},
              "explanation": "The crew keeps orders moving."}]
    rounds = [reply_text(ideas * 4), reply_text(ideas * 4),
              reply_text(ideas * 4)]
    muse = StubMuse(rounds=rounds)
    deps = StubDeps(muse=muse)
    result = imp.run_improvement(make_config(),
                                 make_calibration(deps.base_hash), deps=deps)
    first = result["rounds"][0]["ideas"][0]
    assert first["practice"] == "combined routing"
    assert first["muse_label"] == "slotting magic"


def test_muse_off_textbook_with_note():
    muse = StubMuse(rounds=[])
    deps = StubDeps(muse=muse)
    result = imp.run_improvement(make_config(),
                                 make_calibration(deps.base_hash),
                                 mode="off", deps=deps)
    assert result["muse"]["calls"] == 0
    assert result["muse"]["note"]
    assert "No Muse ideas" in result["header"]["en"]
    assert any(o["kind"] == "textbook" for o in result["options"])


def test_muse_texts_have_no_digits_and_render():
    result, deps, muse = _run()
    import re
    slot_re = re.compile(r"\{([a-z][a-z0-9_]*)\}")
    for node in _all_texts(result):
        if node.get("source") != "muse":
            continue
        raw = node.get("raw", "")
        assert muse_text.render(raw, {}) == node["en"]
        assert not re.search(r"[0-9]", slot_re.sub(" ", raw)), raw


def test_partly_checked_flags():
    muse = StubMuse(rounds=_twelve_rounds())
    deps = StubDeps(muse=muse, gate="partly_checked")
    result = imp.run_improvement(make_config(),
                                 make_calibration(deps.base_hash), deps=deps)
    assert result["status"] == "done"
    assert result["gate"]["level"] == "partly_checked"
    for rnd in result["rounds"]:
        for idea in rnd["ideas"]:
            assert idea["partly_checked"] is True


def test_plan_sections_shape():
    result, deps, muse = _run()
    assert result["verified"], "expected verified ideas from stubs"
    option = dict(result["verified"][0])
    option["patch"] = next(
        i["patch"] for r in result["rounds"] for i in r["ideas"]
        if i["id"] == option["id"])
    sections = imp.plan_sections(option, result, make_config())
    assert [s["id"] for s in sections] == ["change", "why", "start", "check"]
    for section in sections:
        assert section["title"] and section["lines"]
