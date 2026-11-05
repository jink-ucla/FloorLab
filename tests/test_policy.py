"""Tests for opsr.policy (sandbox + programs)."""
import ast

import pytest

from opsr.policy import sandbox
from opsr.policy.sandbox import PolicyError, load_policy, validate_source
from opsr.policy import programs
from opsr.policy.programs import (
    FIFO_SOURCE,
    EDF_SOURCE,
    TEMPLATE_SOURCE,
    PROGRAMS,
    PARAM_BOUNDS,
    clip_params,
    get_params,
    params_in_bounds,
    set_params,
    structure_signature,
)


# ---------- observation helpers ----------

def base_config():
    return {
        "travel": {"A": 3.0, "B": 5.0, "C": 7.0},
        "pick_per_item": 0.5,
        "pack_base": 1.5,
        "pack_per_item": 0.4,
        "switch_time": 2.0,
        "max_batch_orders": 4,
        "max_batch_items": 16,
        "sla": {"express": 60.0, "standard": 180.0},
        "wage_per_hour": 30.0,
        "overtime_mult": 1.5,
    }


def base_obs(**kw):
    obs = {
        "time": 100.0,
        "shift_end": 480.0,
        "horizon": 540.0,
        "config": base_config(),
        "workers": [
            {"id": "W01", "pick_speed": 1.0, "pack_speed": 0.0, "idle": True,
             "role": None, "last_role": None, "busy_until": None},
            {"id": "W05", "pick_speed": 0.0, "pack_speed": 1.0, "idle": True,
             "role": None, "last_role": None, "busy_until": None},
            {"id": "W08", "pick_speed": 0.8, "pack_speed": 0.8, "idle": True,
             "role": None, "last_role": "pick", "busy_until": None},
        ],
        "waiting_pick": [],
        "waiting_pack": [],
        "stations": [
            {"id": "S1", "speed": 1.3, "up": True, "busy": False, "busy_until": None},
            {"id": "S2", "speed": 1.0, "up": True, "busy": False, "busy_until": None},
        ],
        "counts": {"arrived": 0, "done": 0, "on_time": 0, "late": 0,
                   "picking": 0, "packing": 0},
    }
    obs.update(kw)
    return obs


def pick_order(oid, zone="A", due=200.0, arrival=90.0, n_items=2, priority="standard"):
    return {"id": oid, "arrival": arrival, "due": due, "zone": zone,
            "n_items": n_items, "priority": priority,
            "weight": 2.0 if priority == "express" else 1.0}


def pack_order(oid, zone="A", due=200.0, arrival=90.0, n_items=2,
               priority="standard", picked_at=95.0):
    d = pick_order(oid, zone, due, arrival, n_items, priority)
    d["picked_at"] = picked_at
    return d


def check_feasible(obs, actions):
    """Small feasibility checker mirroring SPEC 3.7; returns reason list."""
    reasons = []
    if actions is None:
        return reasons
    if not isinstance(actions, list):
        return ["not a list"]
    present = {w["id"]: w for w in obs["workers"]}
    busy = {w["id"] for w in obs["workers"] if not w["idle"]}
    pick_wait = {o["id"]: o for o in obs["waiting_pick"]}
    pack_wait = {o["id"]: o for o in obs["waiting_pack"]}
    stations = {s["id"]: s for s in obs["stations"]}
    max_orders = obs["config"]["max_batch_orders"]
    max_items = obs["config"]["max_batch_items"]
    used_workers = set(busy)
    used_pick = set()
    used_pack = set()
    used_stations = set()
    for a in actions:
        if not isinstance(a, dict):
            reasons.append("not a dict")
            continue
        task = a.get("task")
        wid = a.get("worker")
        if task not in ("pick", "pack"):
            reasons.append("unknown task %r" % (task,))
            continue
        if wid not in present:
            reasons.append("unknown/absent worker %r" % (wid,))
            continue
        if wid in used_workers:
            reasons.append("busy worker %r" % (wid,))
            continue
        w = present[wid]
        if task == "pick":
            if w["pick_speed"] == 0:
                reasons.append("pick with pick_speed 0")
                continue
            orders = a.get("orders")
            if not isinstance(orders, list) or len(orders) == 0 or len(orders) > max_orders:
                reasons.append("bad batch size")
                continue
            zones = set()
            total = 0
            ok = True
            for oid in orders:
                if oid not in pick_wait or oid in used_pick:
                    reasons.append("pick order not waiting %r" % (oid,))
                    ok = False
                    break
                zones.add(pick_wait[oid]["zone"])
                total += pick_wait[oid]["n_items"]
            if not ok:
                continue
            if len(zones) > 1:
                reasons.append("mixed zones")
                continue
            if total > max_items:
                reasons.append("too many items")
                continue
            used_workers.add(wid)
            for oid in orders:
                used_pick.add(oid)
        else:
            if w["pack_speed"] == 0:
                reasons.append("pack with pack_speed 0")
                continue
            oid = a.get("order")
            sid = a.get("station")
            if oid not in pack_wait or oid in used_pack:
                reasons.append("pack order not waiting %r" % (oid,))
                continue
            if sid not in stations:
                reasons.append("unknown station %r" % (sid,))
                continue
            st = stations[sid]
            if not st["up"]:
                reasons.append("station down %r" % (sid,))
                continue
            if st["busy"] or sid in used_stations:
                reasons.append("station busy %r" % (sid,))
                continue
            used_workers.add(wid)
            used_pack.add(oid)
            used_stations.add(sid)
    return reasons


def decide_source(src, obs):
    return load_policy(src)(obs)


# ---------- program validity ----------

def test_sources_are_valid():
    for src in (FIFO_SOURCE, EDF_SOURCE, TEMPLATE_SOURCE):
        assert validate_source(src) == []


def test_programs_dict():
    assert set(PROGRAMS) == {"fifo", "edf", "template"}


def test_template_line_count_and_docstring():
    assert len(TEMPLATE_SOURCE.splitlines()) <= 150
    tree = ast.parse(TEMPLATE_SOURCE)
    assert isinstance(tree.body[0], ast.Expr)
    assert isinstance(tree.body[0].value, ast.Constant)


def test_template_default_params():
    assert get_params(TEMPLATE_SOURCE) == {
        "express_bonus": 30.0, "batch_max_orders": 3, "batch_due_window": 60.0,
        "flex_pack_threshold": 1.0, "prefer_fast_station": True,
        "overtime_slack": -600.0,
    }
    assert params_in_bounds(get_params(TEMPLATE_SOURCE))


# ---------- hand-built behaviour ----------

def test_empty_queues_return_empty():
    for src in (FIFO_SOURCE, EDF_SOURCE, TEMPLATE_SOURCE):
        actions = decide_source(src, base_obs())
        assert actions == []
        assert check_feasible(base_obs(), actions) == []


def test_busy_workers_are_ignored():
    obs = base_obs()
    for w in obs["workers"]:
        w["idle"] = False
        w["role"] = "pick"
        w["busy_until"] = 150.0
    obs["waiting_pick"] = [pick_order(1)]
    obs["waiting_pack"] = [pack_order(2)]
    for src in (FIFO_SOURCE, EDF_SOURCE, TEMPLATE_SOURCE):
        actions = decide_source(src, obs)
        assert actions == []


def test_fifo_picks_first_order_alone():
    obs = base_obs()
    obs["waiting_pick"] = [pick_order(5, zone="B"), pick_order(6, zone="B")]
    actions = decide_source(FIFO_SOURCE, obs)
    assert check_feasible(obs, actions) == []
    picks = [a for a in actions if a["task"] == "pick"]
    assert picks and picks[0]["orders"] == [5]


def test_fifo_avoids_down_and_busy_stations():
    obs = base_obs()
    obs["waiting_pack"] = [pack_order(1), pack_order(2)]
    obs["stations"] = [
        {"id": "S1", "speed": 1.3, "up": False, "busy": False, "busy_until": None},
        {"id": "S2", "speed": 1.0, "up": True, "busy": True, "busy_until": 200.0},
    ]
    actions = decide_source(FIFO_SOURCE, obs)
    assert actions == []
    obs["stations"][1]["busy"] = False
    actions = decide_source(FIFO_SOURCE, obs)
    assert check_feasible(obs, actions) == []
    assert actions[0]["station"] == "S2"


def test_batch_limits_respected():
    obs = base_obs()
    obs["waiting_pick"] = [
        pick_order(i, zone="A", due=150.0 + i, n_items=6) for i in range(5)
    ]
    for src in (EDF_SOURCE, TEMPLATE_SOURCE):
        actions = decide_source(src, obs)
        assert check_feasible(obs, actions) == []
        for a in actions:
            if a["task"] == "pick":
                assert 1 <= len(a["orders"]) <= 4
                total = sum(o["n_items"] for o in obs["waiting_pick"] if o["id"] in a["orders"])
                assert total <= 16
                zones = {o["zone"] for o in obs["waiting_pick"] if o["id"] in a["orders"]}
                assert len(zones) == 1


def test_mixed_zones_never_batched():
    obs = base_obs()
    obs["waiting_pick"] = [pick_order(1, zone="A", due=150.0),
                           pick_order(2, zone="B", due=151.0),
                           pick_order(3, zone="A", due=152.0)]
    for src in (FIFO_SOURCE, EDF_SOURCE, TEMPLATE_SOURCE):
        actions = decide_source(src, obs)
        assert check_feasible(obs, actions) == []


def test_edf_packs_earliest_due_at_fastest_station():
    obs = base_obs()
    obs["waiting_pack"] = [pack_order(1, due=300.0), pack_order(2, due=150.0)]
    actions = decide_source(EDF_SOURCE, obs)
    assert check_feasible(obs, actions) == []
    packs = [a for a in actions if a["task"] == "pack"]
    assert packs and packs[0]["order"] == 2 and packs[0]["station"] == "S1"


def test_edf_flex_threshold_behavior():
    # Flex W08 packs when waiting-pack crowds free stations, else picks.
    obs = base_obs()
    obs["workers"] = [
        {"id": "W08", "pick_speed": 0.8, "pack_speed": 0.8, "idle": True,
         "role": None, "last_role": None, "busy_until": None},
    ]
    obs["waiting_pick"] = [pick_order(1, zone="A", due=400.0)]
    obs["waiting_pack"] = [pack_order(2, due=400.0)]
    actions = decide_source(EDF_SOURCE, obs)
    assert actions and actions[0]["task"] == "pick"
    obs["waiting_pack"] = [pack_order(2, due=400.0), pack_order(3, due=401.0)]
    actions = decide_source(EDF_SOURCE, obs)
    assert actions and actions[0]["task"] == "pack"


def test_template_express_bonus():
    obs = base_obs()
    obs["workers"] = [
        {"id": "W05", "pick_speed": 0.0, "pack_speed": 1.0, "idle": True,
         "role": None, "last_role": None, "busy_until": None},
    ]
    # Standard due earlier, but express with bonus 30 ranks first.
    obs["waiting_pack"] = [pack_order(1, due=150.0, priority="standard"),
                           pack_order(2, due=160.0, priority="express")]
    actions = decide_source(TEMPLATE_SOURCE, obs)
    assert check_feasible(obs, actions) == []
    assert actions and actions[0]["order"] == 2


def test_template_batch_window():
    src = set_params(TEMPLATE_SOURCE, {**get_params(TEMPLATE_SOURCE),
                                      "batch_due_window": 5.0, "batch_max_orders": 4})
    decide = load_policy(src)
    obs = base_obs()
    obs["workers"] = [
        {"id": "W01", "pick_speed": 1.0, "pack_speed": 0.0, "idle": True,
         "role": None, "last_role": None, "busy_until": None},
    ]
    obs["waiting_pick"] = [pick_order(1, zone="A", due=150.0),
                           pick_order(2, zone="A", due=152.0),
                           pick_order(3, zone="A", due=300.0)]
    actions = decide(obs)
    assert check_feasible(obs, actions) == []
    assert actions and sorted(actions[0]["orders"]) == [1, 2]


def test_template_overtime_slack():
    base = get_params(TEMPLATE_SOURCE)
    obs = base_obs()
    obs["time"] = 500.0  # after shift_end
    obs["workers"] = [
        {"id": "W05", "pick_speed": 0.0, "pack_speed": 1.0, "idle": True,
         "role": None, "last_role": None, "busy_until": None},
    ]
    # Far-overdue order: cannot finish on time even with a fast station.
    obs["waiting_pack"] = [pack_order(9, due=400.0, n_items=8)]
    strict = set_params(TEMPLATE_SOURCE, {**base, "overtime_slack": 60.0})
    assert load_policy(strict)(obs) == []
    lax = set_params(TEMPLATE_SOURCE, {**base, "overtime_slack": -600.0})
    actions = load_policy(lax)(obs)
    assert actions != []
    assert check_feasible(obs, actions) == []


# ---------- sandbox rejection ----------

def test_forbidden_imports_rejected():
    for mod in ("os", "sys", "subprocess", "importlib"):
        src = "import %s\ndef decide(obs):\n    return []\n" % mod
        assert validate_source(src) != []
        with pytest.raises(PolicyError):
            load_policy(src)
    src = "from os import path\ndef decide(obs):\n    return []\n"
    assert validate_source(src) != []
    with pytest.raises(PolicyError):
        load_policy(src)


def test_forbidden_names_rejected():
    for name in ("open", "eval", "exec", "__import__", "getattr"):
        src = "def decide(obs):\n    %s = 1\n    return []\n" % name
        assert validate_source(src) != [], name
        with pytest.raises(PolicyError):
            load_policy(src)


def test_dunder_attribute_rejected():
    for snippet in ("o.__class__", "().__class__.__bases__", "x._hidden"):
        src = "def decide(obs):\n    y = %s\n    return []\n" % snippet
        assert validate_source(src) != [], snippet
        with pytest.raises(PolicyError):
            load_policy(src)
    assert validate_source("def decide(obs):\n    __x = 1\n    return []\n") != []


def test_policy_class_loads_and_runs():
    src = ("class Helper:\n"
           "    def score(self, x):\n"
           "        return x + 1\n"
           "def decide(obs):\n"
           "    h = Helper()\n"
           "    if h.score(1) == 2:\n"
           "        return []\n"
           "    return []\n")
    assert validate_source(src) == []
    decide = load_policy(src)
    assert decide(base_obs()) == []


def test_string_dunder_constant_rejected():
    for snippet in ('"__class__"', "'hello__world'", '"{0.__class__}"'):
        src = "def decide(obs):\n    x = %s\n    return []\n" % snippet
        assert validate_source(src) != [], snippet
        with pytest.raises(PolicyError):
            load_policy(src)


def test_attrgetter_methodcaller_rejected():
    bad = [
        "def decide(obs):\n    x = attrgetter('a')\n    return []\n",
        "def decide(obs):\n    x = methodcaller('run')\n    return []\n",
        "import operator\ndef decide(obs):\n    f = operator.attrgetter('a')\n    return []\n",
        "import operator\ndef decide(obs):\n    f = operator.methodcaller('b')\n    return []\n",
        "from operator import attrgetter\ndef decide(obs):\n    return []\n",
        "from operator import methodcaller\ndef decide(obs):\n    return []\n",
        "def decide(obs):\n    y = obs.attrgetter\n    return []\n",
        "def decide(obs):\n    def attrgetter(x):\n        return x\n    return []\n",
    ]
    for src in bad:
        assert validate_source(src) != [], src
        with pytest.raises(PolicyError):
            load_policy(src)
    assert validate_source("import operator\ndef decide(obs):\n    return []\n") == []


def test_frame_code_attrs_rejected():
    for attr in ("gi_frame", "gi_code", "gi_yieldfrom", "cr_frame", "cr_code",
                 "ag_frame", "ag_code", "f_back", "f_globals", "f_locals",
                 "f_builtins", "f_code", "tb_frame", "tb_next"):
        src = "def decide(obs):\n    y = o.%s\n    return []\n" % attr
        assert validate_source(src) != [], attr
        with pytest.raises(PolicyError):
            load_policy(src)


def test_decide_signature_rejected():
    for src in ("def decide():\n    return []\n",
                "def decide(a, b):\n    return []\n",
                "def decide(*args):\n    return []\n",
                "x = 1\n"):
        assert validate_source(src) != []
        with pytest.raises(PolicyError):
            load_policy(src)
    assert validate_source("def decide(obs):\n    return []\n") == []


def test_allowed_imports_work_at_runtime():
    src = ("import math\nimport collections\n"
           "def decide(obs):\n"
           "    q = collections.deque([1, 2])\n"
           "    return [] if math.floor(1.5) == 1 and len(q) == 2 else []\n")
    assert validate_source(src) == []
    assert load_policy(src)(base_obs()) == []


def test_print_is_noop():
    src = "def decide(obs):\n    print('hello')\n    return []\n"
    assert validate_source(src) == []
    assert load_policy(src)(base_obs()) == []


def test_module_state_does_not_leak():
    src = ("COUNT = 0\ndef decide(obs):\n"
           "    global COUNT\n    COUNT = COUNT + 1\n    return []\n")
    d1 = load_policy(src)
    d1(base_obs())
    d1(base_obs())
    assert d1.__globals__["COUNT"] == 2
    d2 = load_policy(src)
    assert d2.__globals__["COUNT"] == 0


def test_set_params_byte_identical_outside_literal():
    base = get_params(TEMPLATE_SOURCE)
    other = dict(base)
    other["express_bonus"] = 5.0
    other["batch_max_orders"] = 1
    new = set_params(TEMPLATE_SOURCE, other)
    assert get_params(new) == other
    tree_old = ast.parse(TEMPLATE_SOURCE)
    tree_new = ast.parse(new)
    val_old = val_new = None
    for node in tree_old.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "PARAMS":
                    val_old = node.value
    for node in tree_new.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "PARAMS":
                    val_new = node.value
    assert val_old is not None and val_new is not None
    lo = TEMPLATE_SOURCE.splitlines(keepends=True)
    ln = new.splitlines(keepends=True)

    def off(lines, lineno, col):
        pos = 0
        for i in range(lineno - 1):
            pos += len(lines[i])
        return pos + col

    s0 = off(lo, val_old.lineno, val_old.col_offset)
    e0 = off(lo, val_old.end_lineno, val_old.end_col_offset)
    s1 = off(ln, val_new.lineno, val_new.col_offset)
    e1 = off(ln, val_new.end_lineno, val_new.end_col_offset)
    assert TEMPLATE_SOURCE[:s0] == new[:s1]
    assert TEMPLATE_SOURCE[e0:] == new[e1:]


def test_structure_signature():
    base = get_params(TEMPLATE_SOURCE)
    other = dict(base)
    other["express_bonus"] = 7.0
    variant = set_params(TEMPLATE_SOURCE, other)
    assert structure_signature(TEMPLATE_SOURCE) == structure_signature(variant)
    changed = TEMPLATE_SOURCE + "\nEXTRA = 1\n"
    assert structure_signature(changed) != structure_signature(TEMPLATE_SOURCE)


def test_clip_and_bounds():
    assert params_in_bounds(get_params(TEMPLATE_SOURCE))
    bad = dict(get_params(TEMPLATE_SOURCE))
    bad["express_bonus"] = 999.0
    assert not params_in_bounds(bad)
    clipped = clip_params(bad)
    assert clipped["express_bonus"] == 120
    assert params_in_bounds(clipped)
    bad2 = dict(get_params(TEMPLATE_SOURCE))
    bad2["batch_max_orders"] = 99
    assert clip_params(bad2)["batch_max_orders"] == 4
    bad3 = dict(get_params(TEMPLATE_SOURCE))
    bad3["prefer_fast_station"] = 0
    assert params_in_bounds({**get_params(TEMPLATE_SOURCE), "prefer_fast_station": False})
    missing = dict(get_params(TEMPLATE_SOURCE))
    del missing["express_bonus"]
    assert not params_in_bounds(missing)


# ---------- integration (skips while opsr.sim is unavailable) ----------

DEV_SPECS = [("base", 1), ("base", 2), ("surge", 3), ("surge", 4),
             ("station_fail", 5), ("station_fail", 6),
             ("understaffed", 7), ("understaffed", 8)]


def _load_dev_scenarios():
    sim_scen = pytest.importorskip("opsr.sim.scenarios")
    engine = pytest.importorskip("opsr.sim.engine")
    maker = getattr(sim_scen, "make_scenario")
    if hasattr(sim_scen, "SETS") and "DEV" in sim_scen.SETS:
        out = []
        for spec in sim_scen.SETS["DEV"]:
            out.append((spec.name, maker(spec)))
        return out, engine
    spec_cls = getattr(sim_scen, "ScenarioSpec")
    out = []
    for family, seed in DEV_SPECS:
        spec = spec_cls(family=family, seed=seed)
        out.append((spec.name, maker(spec)))
    return out, engine


def test_dev_scenarios_zero_violations():
    scenarios, engine = _load_dev_scenarios()
    for label, src in (("fifo", FIFO_SOURCE), ("edf", EDF_SOURCE),
                       ("template", TEMPLATE_SOURCE)):
        decide = load_policy(src)
        for name, scen in scenarios:
            result = engine.simulate(scen, decide)
            assert result["metrics"]["violations"] == 0, (label, name)
            assert result["metrics"]["policy_errors"] == 0, (label, name)


def test_params_in_bounds_rejects_extra_keys():
    base = get_params(TEMPLATE_SOURCE)
    assert params_in_bounds(base)
    extra = dict(base)
    extra["new_param"] = 1.0
    assert not params_in_bounds(extra)
    missing = dict(base)
    del missing["overtime_slack"]
    assert not params_in_bounds(missing)
    swapped = dict(base)
    del swapped["express_bonus"]
    swapped["another"] = 5.0
    assert not params_in_bounds(swapped)


def test_paramonly_rejects_extra_param_key():
    pytest.importorskip("opsr.sim.engine")
    from opsr.search.llm import MockClient
    from opsr.search.methods import SearchConfig, run_search
    from opsr.sim.scenarios import DEV
    base = get_params(TEMPLATE_SOURCE)
    extra = dict(base)
    extra["sneaky"] = 1.0
    src = set_params(TEMPLATE_SOURCE, extra)
    reply = "- tuned\n```python\n" + src + "\n```"
    res = run_search(SearchConfig(method="llm_paramonly", budget=1, seed=0,
                                  procs=2), DEV[:2],
                     llm=MockClient(seed=0, responses=[reply]))
    assert len(res["candidates"]) == 2
    assert not res["candidates"][1]["ok"]
    assert "params out of bounds" in res["candidates"][1]["error"]
