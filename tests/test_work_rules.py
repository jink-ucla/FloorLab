"""Tests for opsr.work.rules (SPEC §4.6)."""

import copy

import pytest

from opsr.work.rules import (COMMON_WAY, RULE_ORDER, VOCAB, RuleError,
                             apply_change, canonical_json, changed_rules,
                             default_rules, rules_hash, validate_rules)


def _defaults_for(rule, method):
    out = {}
    for key, spec in VOCAB[rule]["methods"][method]["params"].items():
        out[key] = copy.deepcopy(spec["default"])
    return out


def test_vocab_defaults_validate_and_hash_stable():
    rules = {"schema": "floorlab-rules-1"}
    for rule in RULE_ORDER:
        first_method = next(iter(VOCAB[rule]["methods"]))
        rules[rule] = {"method": first_method,
                       "params": _defaults_for(rule, first_method),
                       "from": "default", "confirmed": False}
    # Every VOCAB default validates: try each method with its defaults.
    for rule in RULE_ORDER:
        for method in VOCAB[rule]["methods"]:
            trial = copy.deepcopy(rules)
            trial[rule] = {"method": method,
                           "params": _defaults_for(rule, method),
                           "from": "default", "confirmed": False}
            validate_rules(trial)
    validated = validate_rules(rules)
    assert rules_hash(validated) == rules_hash(validated)
    assert len(rules_hash(validated)) == 16
    assert canonical_json(validated) == canonical_json(copy.deepcopy(validated))


def test_bad_inputs_raise_with_exact_field():
    good = default_rules()
    bads = [
        ({"schema": "floorlab-rules-1", "bogus": 1, **{k: v for k, v in good.items() if k != "schema"}}, "bogus"),
        (_mut(good, ("schema",), "wrong"), "schema"),
        (_mut(good, ("storage", "method"), "nope"), "storage.method"),
        (_mut(good, ("cart", "params"), {"k": 99, "zzz": 1}, ), "cart.params.k"),
        (_mut(good, ("cart",), {"method": "k", "params": {"k": 99}, "from": "default", "confirmed": False}), "cart.params.k"),
        (_mut(good, ("release",), {"method": "waves", "params": {"wave_min": 25}, "from": "default", "confirmed": False}), "release.params.wave_min"),
        (_mut(good, ("zones",), {"method": "zones", "params": {"k": 9, "split": "picks"}, "from": "default", "confirmed": False}), "zones.params.k"),
        (_mut(good, ("walk",), {"method": "as_printed", "params": {"print_order": "nope"}, "from": "default", "confirmed": False}), "walk.params.print_order"),
        (_mut(good, ("storage",), {"method": "abc", "params": {"split": [10, 90]}, "from": "default", "confirmed": False}), "storage.params.split"),
        (_mut(good, ("storage",), {"method": "top_n", "params": {"n": 5}, "from": "default", "confirmed": False}), "storage.params.n"),
        (_mut(good, ("cart",), {"method": "one", "params": {}, "from": "boss", "confirmed": False}), "cart.from"),
        (_mut(good, ("cart",), {"method": "one", "params": {}, "from": "default", "confirmed": 1}), "cart.confirmed"),
    ]
    assert len(bads) >= 10
    for trial, field in bads:
        with pytest.raises(RuleError) as exc:
            validate_rules(trial)
        assert exc.value.field == field, (trial, field)


def _mut(rules, path, value):
    out = copy.deepcopy(rules)
    node = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


def test_proposal_rejects_return():
    trial = default_rules()
    trial["walk"] = {"method": "return", "params": {},
                     "from": "muse", "confirmed": False}
    validate_rules(trial)
    with pytest.raises(RuleError) as exc:
        validate_rules(trial, proposal=True)
    assert exc.value.field == "walk.method"


def test_floor_checks():
    floor = {"carts": {"order_slots": 4},
             "people": [{"name": "A", "role": "picker"},
                        {"name": "B", "role": "picker"},
                        {"name": "C", "role": "packer"}],
             "catalog": {"families": ["X", "Y"]}}
    trial = default_rules()
    trial["cart"] = {"method": "k", "params": {"k": 6},
                     "from": "muse", "confirmed": False}
    with pytest.raises(RuleError) as exc:
        validate_rules(trial, floor=floor)
    assert exc.value.field == "cart.params.k"
    trial2 = default_rules()
    trial2["zones"] = {"method": "zones",
                       "params": {"k": 3, "split": "picks"},
                       "from": "muse", "confirmed": False}
    with pytest.raises(RuleError) as exc2:
        validate_rules(trial2, floor=floor)
    assert exc2.value.field == "zones.params.k"
    trial3 = default_rules()
    trial3["storage"] = {"method": "by_category", "params": {},
                         "from": "muse", "confirmed": False}
    with pytest.raises(RuleError) as exc3:
        validate_rules(trial3, floor=floor)
    assert exc3.value.field == "storage.method"
    # Unknown floor catalog (absent) skips the family check.
    floor2 = {"carts": {"order_slots": 8},
              "people": [{"name": "A", "role": "picker"},
                         {"name": "B", "role": "packer"}]}
    validate_rules(trial3, floor=floor2)


def test_apply_change_pure_and_whole_object():
    base = default_rules()
    before = copy.deepcopy(base)
    out = apply_change(base, {"rule": "cart",
                              "set": {"method": "k",
                                      "params": {"k": 4}}})
    assert base == before
    assert out["cart"] == {"method": "k", "params": {"k": 4},
                           "from": "muse", "confirmed": False}
    # Whole object: stale params cannot survive.
    out2 = apply_change(out, {"rule": "cart",
                              "set": {"method": "one", "params": {}}})
    assert out2["cart"]["params"] == {}
    # Source recorded.
    out3 = apply_change(base, {"rule": "walk",
                               "set": {"method": "s_shape",
                                       "params": {}}},
                        source="textbook")
    assert out3["walk"]["from"] == "textbook"
    assert out3["walk"]["confirmed"] is False


def test_changed_rules_exact():
    base = default_rules()
    assert changed_rules(base, copy.deepcopy(base)) == []
    other = copy.deepcopy(base)
    other["cart"] = {"method": "k", "params": {"k": 4},
                     "from": "muse", "confirmed": False}
    other["release"] = {"method": "by_truck", "params": {},
                        "from": "muse", "confirmed": False}
    assert changed_rules(base, other) == ["cart", "release"]
    # from/confirmed alone do not count.
    same = copy.deepcopy(base)
    same["cart"]["from"] = "owner"
    same["cart"]["confirmed"] = True
    assert changed_rules(base, same) == []


def test_default_matches_floor_config():
    floor_config = pytest.importorskip("opsr.lab.floor_config")
    assert default_rules() == floor_config.COMMON_WAY
    assert COMMON_WAY == floor_config.COMMON_WAY


def test_floor_refusals_are_sentences_an_owner_can_read():
    floor = {"carts": {"order_slots": 4},
             "people": [{"name": "A", "role": "picker"}, {"name": "B", "role": "packer"}]}
    trial = default_rules()
    trial["cart"] = {"method": "small_only", "params": {"k": 6, "max_lines": 4}, "from": "owner", "confirmed": False}
    with pytest.raises(RuleError) as err:
        validate_rules(trial, floor=floor)
    assert err.value.message == "Carts hold 4 orders, so a cart cannot take 6."
    trial = default_rules()
    trial["zones"] = {"method": "zones", "params": {"k": 2, "split": "picks"}, "from": "owner", "confirmed": False}
    with pytest.raises(RuleError) as err:
        validate_rules(trial, floor=floor)
    assert err.value.message == "Each picker keeps to one zone, so 1 picker can cover at most 1 zone."
