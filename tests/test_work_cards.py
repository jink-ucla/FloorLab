"""Tests for cards, textbook sets and hooks (SPEC §4.6)."""

import copy
import re

import pytest

from opsr.work import rules as work_rules
from opsr.work.cards import (change_lines, info_lines, rule_lines,
                             vocabulary)
from opsr.work.rules import default_rules, validate_rules
from opsr.work.textbook import textbook_rulesets

DIGITS = re.compile(r"\d+")


def _floor(slots=8):
    return {"carts": {"order_slots": slots},
            "people": [{"name": "Priya", "role": "picker"},
                       {"name": "Tom", "role": "picker"},
                       {"name": "Ken", "role": "packer"}]}


def test_default_card_badges_and_info():
    lines = rule_lines(default_rules(), _floor())
    assert [ln["rule"] for ln in lines] == ["storage", "cart", "walk",
                                            "zones", "release"]
    assert len(lines) == 5
    for ln in lines:
        assert ln["badge"] == "default - confirm"
        assert ln["from"] == "default"
        assert ln["confirmed"] is False
    assert [ln["show_with_truck"] for ln in lines] == [False, False, False,
                                                      True, False]
    infos = info_lines(_floor())
    assert [i["id"] for i in infos] == ["restock", "crew"]
    assert infos[0]["text"] == "Shelves are topped up before the shift."
    assert "pickers and" in infos[1]["text"]
    assert "trucks still to come" in infos[1]["text"]


def test_every_method_text_short_digits():
    vocab = vocabulary("en")
    assert len(vocab) == 5
    for entry in vocab:
        for opt in entry["options"]:
            text = opt["text"]
            short = opt["short"]
            assert len(text) <= 120, (entry["rule"], opt["method"], text)
            assert len(short.split()) <= 8, (opt["method"], short)
            assert "{" not in text and "}" not in text
            assert "{" not in short and "}" not in short
            # No method ids leak into plain text.
            for mid in ("by_arrival", "by_category", "small_only",
                        "as_printed", "on_arrival", "by_truck",
                        "largest_gap", "s_shape", "top_n"):
                assert mid not in text
            # Every digit traces to a setting in params.
            blob = " ".join(str(v) for v in opt["params"].values())
            for num in DIGITS.findall(text):
                assert num in blob, (opt["method"], text, blob)
            for num in DIGITS.findall(short):
                assert num in blob, (opt["method"], short, blob)


def test_short_texts_match_spec_table():
    vocab = vocabulary("en")
    by_rule = {e["rule"]: {o["method"]: o for o in e["options"]}
               for e in vocab}
    assert (by_rule["storage"]["by_arrival"]["short"]
            == "Items go wherever there's room")
    assert (by_rule["cart"]["one"]["short"] == "One order per trip")
    assert (by_rule["zones"]["free"]["short"] == "Anyone picks anywhere")
    assert (by_rule["release"]["on_arrival"]["short"]
            == "Orders start as they arrive")


def test_change_lines_correct():
    base = default_rules()
    new = copy.deepcopy(base)
    new["cart"] = {"method": "k", "params": {"k": 4},
                   "from": "muse", "confirmed": False}
    lines = change_lines(base, new)
    assert len(lines) == 1
    assert lines[0]["rule"] == "cart"
    assert lines[0]["from_text"] != lines[0]["to_text"]
    assert "4" in lines[0]["to_text"]
    assert lines[0]["practice"] == "batch picking"
    assert change_lines(base, copy.deepcopy(base)) == []


def test_vocabulary_shape_and_return_not_proposable():
    vocab = vocabulary("en")
    assert [e["rule"] for e in vocab] == ["storage", "cart", "walk",
                                          "zones", "release"]
    for entry in vocab:
        assert set(entry.keys()) == {"rule", "options"}
        for opt in entry["options"]:
            assert set(opt.keys()) == {"method", "params", "text",
                                       "short", "proposable"}
    walk = next(e for e in vocab if e["rule"] == "walk")
    by_method = {o["method"]: o for o in walk["options"]}
    assert by_method["return"]["proposable"] is False
    assert all(o["proposable"] is True for m, o in by_method.items()
               if m != "return")


def test_ko_falls_back_to_english():
    en_lines = rule_lines(default_rules(), _floor(), lang="en")
    ko_lines = rule_lines(default_rules(), _floor(), lang="ko")
    assert ko_lines == en_lines
    assert vocabulary("ko") == vocabulary("en")
    assert info_lines(_floor(), lang="ko") == info_lines(_floor(), lang="en")


def test_badges_confirm_and_sources():
    base = default_rules()
    base["cart"] = {"method": "k", "params": {"k": 4},
                    "from": "owner", "confirmed": False}
    assert rule_lines(base)[1]["badge"] == "you said"
    base["cart"]["confirmed"] = True
    assert rule_lines(base)[1]["badge"] == "you said \u00b7 confirmed"
    base["cart"] = {"method": "k", "params": {"k": 4},
                    "from": "textbook", "confirmed": True}
    assert rule_lines(base)[1]["badge"] == "textbook rule \u00b7 confirmed"


def test_textbook_ids_unique_and_valid_proposals():
    sets = textbook_rulesets(default_rules(), floor=_floor(8))
    assert len(sets) == 8
    ids = [s["id"] for s in sets]
    assert len(set(ids)) == 8
    assert any(i == "tb-abc-small-largest_gap-arrival" for i in ids)
    for entry in sets:
        assert set(entry.keys()) == {"id", "name", "rules"}
        validate_rules(entry["rules"], proposal=True)
    # order_slots 1 collapses cart duplicates.
    small = textbook_rulesets(default_rules(), floor=_floor(1))
    assert len(small) < 8
    assert len({s["id"] for s in small}) == len(small)


def test_one_off_counts_moves_for_abc():
    pytest.importorskip("opsr.dc.floor")
    pytest.importorskip("opsr.dc.placement")
    floor_config = pytest.importorskip("opsr.lab.floor_config")
    from opsr.work.hooks import one_off, textbook_candidates

    cfg = floor_config.preset_config("A")
    patch = {"rules": copy.deepcopy(cfg["rules"])}
    patch["rules"]["storage"] = {"method": "abc",
                                 "params": {"split": [30, 70]},
                                 "from": "textbook", "confirmed": False}
    cost = one_off(cfg, patch)
    assert cost["items_moved"] > 0
    assert cost["training_only"] is False
    assert cost["changed_rules"] >= 1
    cands = textbook_candidates(cfg)
    assert len(cands) == 8
    assert {c["id"] for c in cands} == {s["id"] for s in
                                        textbook_rulesets(cfg["rules"],
                                                          floor=cfg)}
    for cand in cands:
        assert cand["origin"] == "textbook"
        assert set(cand.keys()) == {"id", "title", "patch", "origin",
                                    "practice", "one_off"}
