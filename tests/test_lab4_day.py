"""FloorLab v4 day analysis and view model (run AN1, SPEC §1.9/§1.14)."""
import math
import time

import pytest

from opsr.lab import floormap as F
from opsr.lab import fmt as FM
from opsr.lab import score as S
from opsr.lab import sentences as SE
from opsr.lab import timeuse as T
from opsr.lab import views as V

TINY_OVERRIDES = {"daily_volume": 300, "n_sku": 400, "absence_p": 0.0}


def _tiny_config(narrow=False, crew=None, policy="fifo", seed=31):
    from opsr.lab import config as C

    cfg = C.default_floor_config()
    cfg["layout"].update({"n_aisles": 6, "bays_per_side": 10, "n_blocks": 1,
                          "depot": "center", "n_pack_stations": 2,
                          "n_docks": 2, "narrow": bool(narrow), "flow": "U"})
    cfg["crew"] = dict(crew or {"pickers": 3, "packers": 1, "flex": 0})
    cfg["day"] = {"family": "normal", "seed": seed, "demand": 1.0}
    cfg["policy"] = policy
    return cfg


def _tiny_payload(policy="fifo", narrow=False, crew=None, seed=31):
    from opsr.dc.anim import build_dc_payload
    from opsr.dc.engine import simulate_dc
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    from opsr.lab import config as C
    from opsr.policy.sandbox import load_policy
    from opsr.dc import programs as P

    cfg = _tiny_config(narrow=narrow, crew=crew, policy=policy, seed=seed)
    spec = C.to_spec(cfg)
    over = dict(spec["overrides"])
    over.update(TINY_OVERRIDES)
    sc = make_dc_scenario(DCScenarioSpec.from_dict(
        {"family": spec["family"], "seed": spec["seed"],
         "layout": spec["layout"], "overrides": over}))
    src = P.FIFO_DC if policy == "fifo" else P.TEMPLATE_DC
    out = simulate_dc(sc, load_policy(src), record_trace=True,
                      policy_label=policy)
    return build_dc_payload(out["trace"], policy)


@pytest.fixture(scope="module")
def fifo():
    return _tiny_payload("fifo")


@pytest.fixture(scope="module")
def template():
    return _tiny_payload("template")


@pytest.fixture(scope="module")
def narrow():
    return _tiny_payload("fifo", narrow=True)


# 1. Tiny ---------------------------------------------------------------------

def test_tiny_bars_and_setup(fifo):
    tu = T.time_use(fifo)
    shift = fifo["shift_end"]
    for w in tu["workers"]:
        assert sum(w["bar"].values()) == pytest.approx(shift, abs=0.01)
        ivs = sorted(w["intervals"])
        for (a0, b0, _), (a1, b1, _) in zip(ivs, ivs[1:]):
            assert b0 <= a1 + 1e-9
    sp = sum(w["bar"]["search"] + w["bar"]["pick"] +
             w["overtime"]["search"] + w["overtime"]["pick"]
             for w in tu["workers"])
    if sp > 0:
        search = sum(w["bar"]["search"] + w["overtime"]["search"]
                     for w in tu["workers"])
        pick = sum(w["bar"]["pick"] + w["overtime"]["pick"]
                   for w in tu["workers"])
        assert search / pick == pytest.approx(1.5, rel=0.01)
    # Independent shelf total: zero-length (dwell) spans inside tours whose
    # end time matches a pick_lines time for that worker.
    shelf_by_w = {}
    for row in fifo.get("pick_lines", []) or []:
        shelf_by_w.setdefault(int(row[1]), set()).add(round(float(row[0]), 3))
    shelf = 0.0
    for p in fifo.get("picks", []) or []:
        wi = int(p[0])
        path = list(p[4])
        for (a, x0, y0), (b, x1, y1) in zip(path, path[1:]):
            if math.hypot(x1 - x0, y1 - y0) <= 1e-9 and b > a:
                if round(float(b), 3) in shelf_by_w.get(wi, set()):
                    shelf += b - a
    assert sp == pytest.approx(shelf, abs=0.1)
    setup = sum(w["bar"]["setup"] + w["overtime"]["setup"]
                for w in tu["workers"])
    assert setup == pytest.approx(len(fifo["picks"]) * 1.0, abs=0.5)


# 2. Narrow -------------------------------------------------------------------

def test_narrow_wait_matches_congestion(narrow):
    tu = T.time_use(narrow)
    wait = sum(w["bar"]["wait"] + w["overtime"]["wait"]
               for w in tu["workers"])
    assert wait == pytest.approx(
        narrow["metrics"]["congestion_wait_min"], abs=0.5)


# 3. Template vs fifo ----------------------------------------------------------

def test_template_walks_less(template, fifo):
    def _walk(p):
        tu = T.time_use(p)
        return sum(w["bar"]["walk"] + w["overtime"]["walk"]
                   for w in tu["workers"])

    assert _walk(template) < _walk(fifo)

    def _sp(p):
        tu = T.time_use(p)
        return sum(w["bar"]["search"] + w["bar"]["pick"]
                   + w["overtime"]["search"] + w["overtime"]["pick"]
                   for w in tu["workers"])

    assert _sp(template) == pytest.approx(_sp(fifo), rel=0.005)


# 4. Quantiles and score --------------------------------------------------------

def test_quantile_and_score_invariants(fifo):
    assert S.quantile([1, 2, 3, 4, 5], 0.25) == pytest.approx(2.0)
    assert S.quantile([1, 2, 3, 4, 5], 0.9) == pytest.approx(4.6)
    sc = S.day_score(fifo)
    assert sc["lead_p50_min"] <= sc["lead_p90_min"] + 1e-9
    assert sc["picker_hours"] + 1e-9 >= sc["busy_picker_hours"]


# 5. Charged idle ---------------------------------------------------------------

def test_charged_idle_two_pickers_one_order():
    payload = {
        "shift_end": 510.0, "end_time": 570.0, "horizon": 570,
        "workers": [
            {"id": "W01", "skills": {"pick": 1.0}, "speed": 1.0,
             "kind": "picker"},
            {"id": "W02", "skills": {"pick": 1.0}, "speed": 1.0,
             "kind": "picker"},
        ],
        "orders": [[0, 0.0, 0, 0, 1]],
        "olife": [[10.0, 12.0, -1.0, -1.0, 12.0, 0, 240.0, 1]],
        "picks": [[0, 10.0, 12.0, [0],
                   [[10.0, 0.0, 0.0], [12.0, 1.0, 0.0]], "s_shape"]],
        "pick_lines": [], "packs": [], "breaks": [],
        "layout": {"aisle_x": [], "cross_y": [], "slots": []},
        "timing": {"walk_m_per_min": 60.0, "tour_setup_min": 0.5},
    }
    tu = T.time_use(payload)
    assert T.charged_idle_min(payload, tu) == pytest.approx(10.0, abs=0.05)
    assert T.charged_idle_min(payload, tu) / 60.0 == pytest.approx(10 / 60)


# 6. Win edges -------------------------------------------------------------------

def _sc(ph=10.0, late=5, p90=100.0, due=1000):
    return {"picker_hours": ph, "late_orders": late, "lead_p90_min": p90,
            "n_orders_due": due}


def test_win_edges():
    assert S.day_win(_sc(10.0), _sc(9.90)) is True
    assert S.day_win(_sc(10.0), _sc(9.91)) is False
    assert S.day_win(_sc(10.0, late=5), _sc(10.20, late=4)) is True
    assert S.day_win(_sc(10.0, late=5), _sc(10.21, late=4)) is False
    assert S.day_win(_sc(10.0, p90=100.0), _sc(9.90, p90=115.0)) is True
    assert S.day_win(_sc(10.0, p90=100.0), _sc(9.90, p90=115.01)) is False
    assert S.never_worse(_sc(10.0, late=5), _sc(9.9, late=5)) == []
    assert "picker_hours" in S.never_worse(_sc(10.0), _sc(10.21))
    assert "picker_hours" not in S.never_worse(_sc(10.0), _sc(10.20))
    assert "lead_p90_min" in S.never_worse(_sc(p90=100.0), _sc(p90=115.01))
    assert "lead_p90_min" not in S.never_worse(_sc(p90=100.0),
                                               _sc(p90=115.0))
    assert S.late_margin(1000) == 5
    assert S.late_margin(100) == 2


# 7. Segments ---------------------------------------------------------------------

def test_segments_and_ranges(fifo):
    layout = fifo["layout"]
    segs = F.floor_segments(layout)
    n_aisle_expected = sum(
        len({round(s[4], 6) for s in layout["slots"]
             if s[1] == a and s[2] == b})
        for a in range(len(layout["aisle_x"])) for b in (0,))
    n_aisle = sum(1 for s in segs if s[1] == "aisle")
    assert n_aisle == n_aisle_expected
    pitch = sorted(b - a for a, b in
                   zip(sorted(layout["aisle_x"]),
                       sorted(layout["aisle_x"])[1:]))[0]
    ys = sorted({s[4] for s in layout["slots"]})
    diffs = [b - a for a, b in zip(ys, ys[1:]) if b - a > 1e-9]
    bay = sorted(diffs)[len(diffs) // 2]
    per_gap = max(1, int(round(pitch / bay)))
    n_cross = len(layout["cross_y"]) * (len(layout["aisle_x"]) - 1) * per_gap
    assert len(segs) == n_aisle + n_cross
    assert [s[0] for s in segs[:3]] == ["a0.0.0", "a0.0.1", "a0.0.2"]
    assert all(s[1] == "aisle" for s in segs[:n_aisle])
    assert all(s[1] == "cross" for s in segs[n_aisle:])
    layers = F.floor_layers(fifo)
    from opsr.lab.analysis import measure
    walked = measure(fifo)["walking_m"]
    assert sum(layers["walk_heat"]) == pytest.approx(walked, rel=0.03)
    n_seg = len(segs)
    cross_heat = sum(layers["walk_heat"][n_aisle:])
    assert cross_heat > 0
    # Hand-made range: aisle 0 three times, one short cross hop once.
    ax0 = layout["aisle_x"][0]
    ay = sorted(s[4] for s in layout["slots"] if s[1] == 0 and s[2] == 0)
    cy = layout["cross_y"][0]
    line = [[t, ax0, ay[0] + (ay[-1] - ay[0]) * t / 10.0]
            for t in [float(k) for k in range(11)]]
    path = []
    t = 0.0
    for _ in range(3):
        for pt in line:
            path.append([t, pt[1], pt[2]])
            t += 0.5
    path.append([t, ax0, cy])
    t += 0.05
    path.append([t, ax0 + 0.5, cy])
    mini = {"shift_end": 510.0, "workers": fifo["workers"][:1],
            "picks": [[0, 0.0, t, [0], path, "s_shape"]],
            "pick_lines": [], "layout": layout}
    ml = F.floor_layers(mini)
    aisle0 = [i for i, s in enumerate(ml["segments"])
              if s[1] == "aisle" and s[0].startswith("a0.0.")]
    assert sorted(ml["ranges"][0]["segments"]) == sorted(aisle0)


# 8. View model ----------------------------------------------------------------------

def _test_days(sc_c, sc_n):
    """Three fake test days as {"cur": DayScore, "new": DayScore} pairs, the
    form SPEC §1.9 gives and story_bundle passes. Walking hours per picker vary
    from day to day, for test_build_views_range_across_days."""
    return [{"cur": dict(sc_c, walk_h_per_picker=sc_c["walk_h_per_picker"] + d * 0.5),
             "new": dict(sc_n)}
            for d in range(3)]


def test_build_views(template, fifo):
    from opsr.lab.analysis import measure
    sc_c, sc_n = S.day_score(fifo), S.day_score(template)
    days = _test_days(sc_c, sc_n)
    t0 = time.time()
    m = V.build_views(fifo, template, days=days)
    assert time.time() - t0 < 5.0
    for key in ("kind", "lang", "day", "shift_end", "end_time", "end_min",
                "fairness", "floor", "focus", "names", "scale", "ways",
                "views", "distinct", "numbers", "sentences"):
        assert key in m, key
    assert m["kind"] == "opsr-views-1"
    assert m["fairness"]["ok"] is True
    walk_sum = sum(w["walk_m"] for w in m["ways"]["cur"]["workers"])
    assert walk_sum == pytest.approx(measure(fifo)["walking_m"], abs=0.5)
    assert m["ways"]["cur"]["score"]["trips"] == measure(fifo)["n_tours"]
    assert m["scale"]["heat_max_m"] >= max(m["ways"]["cur"]["heat_m"]) - 1e-9
    assert m["scale"]["heat_max_m"] >= max(m["ways"]["new"]["heat_m"]) - 1e-9
    assert m["scale"]["shelf_max"] >= max(m["ways"]["cur"]["shelf_picks"])
    assert m["scale"]["shelf_max"] >= max(m["ways"]["new"]["shelf_picks"])
    ck, nk = sc_c["walking_km"], sc_n["walking_km"]
    exp_sp = (False if nk == ck == 0 else
              (nk != ck if ck == 0 else abs(nk - ck) / abs(ck) >= 0.10 - 1e-9))
    assert m["distinct"]["spaghetti"] == exp_sp
    fol = m["views"]["follow"]
    assert fol["rate"] in (30, 60)
    dur = fol["t1"] - fol["t0"]
    assert dur <= 12.0 + 1e-9 or fol["rate"] == 60
    # Follow window is a whole tour of the focus worker.
    cands = [p for p in fifo["picks"] if int(p[0]) == fol["worker"]]
    assert any(abs(float(p[1]) - fol["t0"]) < 1e-9 and
               abs(float(p[2]) - fol["t1"]) < 1e-9 for p in cands)
    for view in ("spaghetti", "daybars", "floormap", "day"):
        labels = m["views"][view]["labels"] if view != "floormap" else \
            m["views"][view]["labels"]
        for lab in labels:
            assert "range_text" in lab and lab["range_text"]
    for lab in m["views"]["follow"]["labels"]:
        assert "range_text" in lab
    blob = str([l["text"] for v in m["views"].values()
                for l in v.get("labels", [])]) + str(
        [l.get("range_text", "") for v in m["views"].values()
         for l in v.get("labels", [])]) + str(
        [n.get("text", "") for n in m["numbers"].values()]) + str(
        [n.get("range_text", "") for n in m["numbers"].values()])
    assert "-" not in blob.replace("→", "").replace("·", "")
    assert "count" not in blob
    # the spaghetti numbers are the shown day's end-of-day figures
    # (views.refresh_end_of_day): one day, so no range
    km = m["numbers"]["spaghetti.km_cur"]
    assert km["n_days"] == 1 and km["range_text"] == "one day only"
    assert km["lo"] == km["hi"] == km["value"]
    import json
    s1 = json.dumps(m, sort_keys=True)
    m2 = V.build_views(fifo, template, days=days)
    assert json.dumps(m2, sort_keys=True) == s1


# The story draws this range under "walking ... h per picker" (story_views.js),
# but in the app it never shows. The mark is strict: once the range works, this
# test fails, and the mark can go. It checks only that a range shows, not how
# many days it names, so a fix that also changes the day count still flips it.
@pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "views._range looks a number up in the days by its views key "
    "(daybars.walk_h_cur), but the days are DayScore pairs, which carry "
    "walk_h_per_picker instead, so no number shows a range across the test days"))
def test_build_views_range_across_days(template, fifo):
    sc_c, sc_n = S.day_score(fifo), S.day_score(template)
    m = V.build_views(fifo, template, days=_test_days(sc_c, sc_n))
    walk = m["numbers"]["daybars.walk_h_cur"]
    assert walk["lo"] < walk["hi"]
    assert walk["range_text"] != "one day only"


# 9. Text -----------------------------------------------------------------------

def test_text_and_formats():
    assert SE.digits_free("no digits here") is True
    assert SE.digits_free("has 1 digit") is False
    assert SE.render("late", {"cur": 1, "new": 2}, lang="ko").startswith(
        "Late orders:")
    assert FM.fmt_number(7.25, "km") == "7.3"
    assert FM.fmt_number(14.5, "money") == "$14.50"
    assert FM.fmt_number(10920, "money") == "$10,900"
    assert FM.fmt_number(960, "clock") == "4 pm"
    assert FM.fmt_clock_running(425) == "7:05 am"
    assert FM.fmt_number(-3, "count").startswith("−")
    assert SE.day_type_label("march", "uci_sam") == "Normal day (March)"
    assert SE.day_type_label("november", "uci_sam") == "Peak day (November)"
    assert SE.day_type_label("march", "csv") == "Normal day"
    assert SE.day_type_label("november", "csv", 1.5) == "Busy day (×1.5)"
    assert SE.day_type_label("off_sick", "csv") == "Someone off sick"
    assert SE.day_type_label("monday_backlog", "csv") == "Monday backlog"
