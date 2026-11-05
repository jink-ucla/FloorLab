"""Tests for the work-method program (SPEC 4.13, run W2)."""

from __future__ import annotations

import copy
import subprocess
import sys
import time

import pytest

from opsr.dc.engine import simulate_dc
from opsr.dc.layout import ROUTE_METHODS
from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
from opsr.work.prepare import prepare_run
from opsr.work.program import make_decide
from opsr.work.rules import default_rules, validate_rules


def _mut(rules, rule, method, params=None):
    out = copy.deepcopy(rules)
    out[rule] = {"method": method, "params": dict(params or {}),
                 "from": "muse", "confirmed": False}
    return validate_rules(out)


def _legacy(layout="classic_1block_U", seed=1):
    spec = DCScenarioSpec(layout=layout, family="normal", seed=seed,
                          overrides={"demand_multiplier": 0.1})
    return make_dc_scenario(spec)


def _floor(pid, ref="march:1"):
    from opsr.lab.floor_config import (floor_to_spec, preset_config,
                                       validate_floor_config)
    cfg = preset_config(pid)
    if ref != "march:1":
        cfg = validate_floor_config({**cfg, "day": {"ref": ref,
                                                    "absent": []}})
    return make_dc_scenario(
        DCScenarioSpec.from_dict(floor_to_spec(cfg)))


def _check_accounting(out):
    m = out["metrics"]
    assert m["violations"] == 0, out.get("violation_reasons")
    assert m["policy_errors"] == 0, m.get("first_error")
    assert (m["n_on_time"] + m["n_late"] + m["n_unshipped"]
            == m["n_orders_due"])


COMBOS = [
    ("one", {}, "s_shape", {}, "on_arrival", {}, "free", {}),
    ("k", {"k": 3}, "s_shape", {}, "on_arrival", {}, "free", {}),
    ("k", {"k": 6}, "largest_gap", {}, "waves", {"wave_min": 60},
     "free", {}),
    ("small_only", {"k": 3, "max_lines": 4}, "combined", {},
     "on_arrival", {}, "free", {}),
    ("small_only", {"k": 4, "max_lines": 2}, "s_shape", {},
     "by_truck", {}, "free", {}),
    ("k", {"k": 2}, "return", {}, "by_truck", {}, "free", {}),
    ("one", {}, "largest_gap", {}, "waves", {"wave_min": 30},
     "free", {}),
    ("k", {"k": 8}, "combined", {}, "on_arrival", {}, "free", {}),
    ("k", {"k": 3}, "s_shape", {}, "by_truck", {}, "zones",
     {"k": 2, "split": "aisles"}),
    ("small_only", {"k": 3, "max_lines": 4}, "largest_gap", {},
     "waves", {"wave_min": 60}, "zones", {"k": 2, "split": "picks"}),
    ("one", {}, "combined", {}, "on_arrival", {}, "zones",
     {"k": 3, "split": "aisles"}),
    ("k", {"k": 4}, "s_shape", {}, "waves", {"wave_min": 45},
     "free", {}),
]


def _combo_rules(spec):
    cart_m, cart_p, walk_m, walk_p, rel_m, rel_p, zone_m, zone_p = spec
    rules = default_rules()
    rules = _mut(rules, "cart", cart_m, cart_p)
    rules = _mut(rules, "walk", walk_m, walk_p)
    rules = _mut(rules, "release", rel_m, rel_p)
    rules = _mut(rules, "zones", zone_m, zone_p)
    return rules


# 1. prepare_run purity ----------------------------------------------------

def test_prepare_pure_deterministic():
    scenario = _floor("B")
    before = (len(scenario.orders), len(scenario.workers),
              len(scenario.trucks))
    assert "zones" not in scenario.config.get("eff", {})
    first = prepare_run(scenario, default_rules())
    second = prepare_run(scenario, default_rules())
    assert set(first) == {"scenario", "decide", "rules", "run_info"}
    assert "zones" not in scenario.config.get("eff", {})
    assert "print_rank" not in scenario.config
    for prep in (first, second):
        sc = prep["scenario"]
        assert [o.id for o in sc.orders] == [o.id for o in scenario.orders]
        assert [o.arrival for o in sc.orders] == [o.arrival
                                                 for o in scenario.orders]
        assert [w.id for w in sc.workers] == [w.id for w in scenario.workers]
        assert sc.trucks == scenario.trucks
        assert (len(sc.orders), len(sc.workers),
                len(sc.trucks)) == before
    assert (first["run_info"] == second["run_info"]
            == {"rules_hash": first["run_info"]["rules_hash"],
                "storage": "by_arrival", "walk": "as_printed",
                "print_order": "item_code", "zones": None})
    assert first["scenario"] is not second["scenario"]
    assert (first["scenario"].config["v2"]["day"]
            == second["scenario"].config["v2"]["day"])


# 2. many combos, clean runs ------------------------------------------------

@pytest.mark.parametrize("layout", ["classic_1block_U", "twoblock_U"])
@pytest.mark.parametrize("idx", range(len(COMBOS)))
def test_many_combos_clean_legacy(layout, idx):
    rules = _combo_rules(COMBOS[idx])
    prep = prepare_run(_legacy(layout), rules)
    out = simulate_dc(prep["scenario"], prep["decide"])
    _check_accounting(out)


@pytest.mark.parametrize("pid", ["B", "D"])
@pytest.mark.parametrize("idx", [1, 4, 8])
def test_many_combos_clean_floor(pid, idx):
    rules = _combo_rules(COMBOS[idx])
    prep = prepare_run(_floor(pid), rules)
    out = simulate_dc(prep["scenario"], prep["decide"])
    _check_accounting(out)


# 3. batch traces ------------------------------------------------------------

def _pick_sizes(out):
    events = out["trace"]["events"]
    return [len(e["orders"]) for e in events if e["type"] == "pick_start"]


def test_batch_traces():
    scenario = _legacy()
    one = prepare_run(scenario, _combo_rules(COMBOS[0]))
    out = simulate_dc(one["scenario"], one["decide"], record_trace=True)
    _check_accounting(out)
    sizes = _pick_sizes(out)
    assert sizes and max(sizes) == 1
    batched = prepare_run(scenario, _combo_rules(COMBOS[1]))
    out = simulate_dc(batched["scenario"], batched["decide"],
                      record_trace=True)
    _check_accounting(out)
    sizes = _pick_sizes(out)
    assert sizes and max(sizes) <= 3 and any(s > 1 for s in sizes)
    small = prepare_run(scenario, _combo_rules(COMBOS[3]))
    out = simulate_dc(small["scenario"], small["decide"], record_trace=True)
    _check_accounting(out)
    sizes = _pick_sizes(out)
    assert sizes and max(sizes) <= 3 and any(s > 1 for s in sizes)


# 4. hand-built release gates --------------------------------------------------

def _hand_obs(*, t, orders, workers, queue=None):
    return {
        "time": float(t), "shift_end": 510.0,
        "config": {"cart_max_orders": 8, "cart_max_units": 40,
                   "load_cutoff_min": 15.0,
                   "route_methods": list(ROUTE_METHODS)},
        "workers": workers, "orders": orders,
        "pack_queue": list(queue or []),
        "stations": [{"id": "P1", "up": True, "busy": False}],
        "trucks": [{"id": "T1", "departs": 300.0, "load_cutoff": 290.0,
                    "departed": False},
                   {"id": "T2", "departs": 570.0, "load_cutoff": 560.0,
                    "departed": False}],
    }


def _pickers(*wids):
    return [{"id": w, "skills": {"pick": 1.0}, "state": "idle"}
            for w in wids]


def _order(oid, arrival, promised="T1", departs=300.0):
    return {"id": oid, "arrival": float(arrival), "service": "standard",
            "promised": promised, "promised_departs": departs,
            "pickable": True, "units": 1,
            "lines": [{"slot": "s", "aisle": 0, "x": 0.0, "y": 0.0,
                       "qty": 1, "sku": 0}]}


def test_waves_gate():
    rules = _mut(default_rules(), "release", "waves", {"wave_min": 60})
    ctx = {"zones_on": False, "zone_of_worker": {},
           "base_role": {"W01": "pick"}, "tenure_days": {}}
    decide = make_decide(rules, ctx)
    orders = [_order(1, 10), _order(2, 70), _order(3, 90)]
    out = decide(_hand_obs(t=90, orders=orders, workers=_pickers("W01")))
    assert out == [{"worker": "W01", "task": "pick", "orders": [1],
                    "route": "printed"}]
    rules_k = _mut(rules, "cart", "k", {"k": 10})
    orders2 = [_order(1, 10), _order(2, 70), _order(3, 130)]
    out = decide(_hand_obs(t=150, orders=orders2, workers=_pickers("W01")))
    assert out[0]["orders"] == [1]
    decide_k = make_decide(rules_k, ctx)
    out = decide_k(_hand_obs(t=150, orders=orders2, workers=_pickers("W01")))
    assert out[0]["orders"] == [1, 2]


def test_by_truck_order():
    rules = _mut(default_rules(), "release", "by_truck", {})
    ctx = {"zones_on": False, "zone_of_worker": {},
           "base_role": {"W01": "pick"}, "tenure_days": {}}
    decide = make_decide(rules, ctx)
    orders = [_order(1, 0, "T1", 300.0), _order(2, 0, "T1", 100.0),
              _order(3, 0, "T1", 200.0)]
    out = decide(_hand_obs(t=0, orders=orders, workers=_pickers("W01")))
    assert [a["orders"] for a in out if a["task"] == "pick"] == [[2]]


def test_after_shift_release():
    rules = default_rules()
    ctx = {"zones_on": False, "zone_of_worker": {},
           "base_role": {"W01": "pick", "W02": "pack"},
           "tenure_days": {}}
    decide = make_decide(rules, ctx)
    orders = [_order(1, 0, "T1", 300.0), _order(2, 0, "T2", 570.0)]
    workers = _pickers("W01") + [{"id": "W02", "skills": {"pack": 1.0},
                                  "state": "idle"}]
    queue = [{"id": 11, "service": "standard", "promised": "T1",
              "promised_departs": 300.0, "lines": 1, "units": 1,
              "picked_at": 500.0},
             {"id": 12, "service": "standard", "promised": "T2",
              "promised_departs": 570.0, "lines": 1, "units": 1,
              "picked_at": 501.0}]
    out = decide(_hand_obs(t=520, orders=orders, workers=workers,
                           queue=queue))
    picks = [a["orders"] for a in out if a["task"] == "pick"]
    packs = [a["order"] for a in out if a["task"] == "pack"]
    assert picks == [[2]]
    assert packs == [12]


# 5. zones ---------------------------------------------------------------------

def test_zones_k2_and_off_sick():
    rules = _mut(_mut(default_rules(), "walk", "s_shape", {}),
                 "zones", "zones", {"k": 2, "split": "aisles"})
    prep = prepare_run(_floor("D"), rules)
    assert prep["run_info"]["zones"]["bounds"] is not None
    out = simulate_dc(prep["scenario"], prep["decide"], record_trace=True)
    _check_accounting(out)
    # No worker leaves its zone: every pick tour carries one zone's parts.
    ctx_zone = prep["scenario"].config["eff"]["zones"]
    assert len(ctx_zone) == 1

    ctx = {"zones_on": True, "zone_of_worker": {"W01": 0, "W02": 1},
           "base_role": {"W01": "pick", "W02": "pick"},
           "tenure_days": {}}
    zone_rules = _mut(default_rules(), "walk", "s_shape", {})
    decide = make_decide(zone_rules, ctx)

    def _part(pid, zone):
        o = _order(pid, 0)
        o["id"] = f"{pid}#z{zone}"
        return o

    obs = _hand_obs(t=0, orders=[_part(5, 0), _part(6, 1)],
                    workers=_pickers("W01"))
    out = decide(obs)
    assert len(out) == 1 and out[0]["orders"] == ["5#z0"]
    # Int-id call in zone mode assigns only pack work.
    obs = _hand_obs(t=0, orders=[_order(5, 0), _order(6, 0)],
                    workers=_pickers("W01"))
    assert decide(obs) == []

    from opsr.lab.floor_config import preset_config
    sick = prepare_run(_floor("D", ref="off_sick:5"),
                       preset_config("D")["rules"])
    assert sick["run_info"]["zones"]["bounds"] is not None
    assert len(sick["run_info"]["zones"]["bounds"]) == 2  # k' = 3


# 6. k = 4 batches on preset A ---------------------------------------------------

@pytest.fixture(scope="module")
def preset_a():
    return _floor("A")


def test_k4_batches_preset_A(preset_a):
    rules = _mut(_mut(default_rules(), "walk", "s_shape", {}),
                 "cart", "k", {"k": 4})
    prep = prepare_run(preset_a, rules)
    out = simulate_dc(prep["scenario"], prep["decide"], record_trace=True)
    _check_accounting(out)
    sizes = _pick_sizes(out)
    assert sizes and max(sizes) <= 4 and any(s > 1 for s in sizes)


# 7. printed rank ------------------------------------------------------------------

def test_printed_rank():
    scenario = _floor("B")
    rules = default_rules()  # as_printed / item_code
    prep = prepare_run(scenario, rules)
    rank = prep["scenario"].config.get("print_rank")
    assert isinstance(rank, dict) and rank
    items = scenario.config["v2"]["items"]
    code_of = {int(it["sku"]): str(it["code"]) for it in items}
    ordered = sorted(rank, key=lambda s: rank[s])
    assert [code_of[s] for s in ordered] == sorted(code_of.values())
    skus = sorted(rank, key=lambda s: (code_of[s], s))
    assert [rank[s] for s in skus] == list(range(len(skus)))
    addr_rules = _mut(default_rules(), "walk", "as_printed",
                      {"print_order": "address"})
    prep_addr = prepare_run(scenario, addr_rules)
    rank_addr = prep_addr["scenario"].config.get("print_rank")
    assert isinstance(rank_addr, dict) and rank_addr
    assert set(rank_addr) == set(rank)
    if "printed" not in list(ROUTE_METHODS):
        pytest.skip("printed route lands with E1b")
    out = simulate_dc(prep["scenario"], prep["decide"], record_trace=True)
    _check_accounting(out)


# 8. runtime --------------------------------------------------------------------------

def test_runtime_within_3x_template():
    from opsr.dc.programs import TEMPLATE_DC
    from opsr.policy.sandbox import load_policy

    scenario = _floor("B")
    rules = _mut(default_rules(), "walk", "s_shape", {})
    prep = prepare_run(scenario, rules)
    template = load_policy(TEMPLATE_DC)
    t0 = time.perf_counter()
    tout = simulate_dc(prep["scenario"], template)
    t_template = time.perf_counter() - t0
    t0 = time.perf_counter()
    out = simulate_dc(prep["scenario"], prep["decide"])
    t_ours = time.perf_counter() - t0
    _check_accounting(out)
    assert t_ours <= 3 * t_template + 1.0


# 9. demo -------------------------------------------------------------------------------

def test_demo_exits_0():
    proc = subprocess.run([sys.executable, "-m", "opsr.work"],
                          capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "default card" in proc.stdout
    assert "textbook" in proc.stdout
