"""LAY1: the floor editor ("Edit your floor") and the honest photo reading.

The editor's pure functions run under node where it is installed; the
server side runs in plain Python (no model call, no key).
"""
import copy
import io
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from opsr.lab import floor_config as FC
from opsr.lab import intake
from opsr.studio import v4_routes

ROOT = Path(__file__).resolve().parent.parent
EDITOR = ROOT / "opsr" / "studio" / "static" / "owner" / "layout_editor.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c626001000000ffff0300000600055bf909350000000049454e44ae426082")

NO_KEY = ("This studio has no Meta key, so the picture was not read. We "
          "started you from a standard floor: change it below to match yours.")


def _node(body: str, payload=None):
    """Run body (JS) with LE = the editor and IN = payload; return its JSON."""
    script = ("const LE = require(%s);\nconst IN = %s;\n%s\n"
              % (json.dumps(str(EDITOR)), json.dumps(payload), body))
    run = subprocess.run([NODE, "-"], input=script, capture_output=True,
                         text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture
def no_key(monkeypatch):
    monkeypatch.delenv("FLOORLAB_MUSE", raising=False)
    monkeypatch.delenv("MODEL_API_KEY", raising=False)


# ---------------------------------------------------------------- bounds

@needs_node
def test_every_control_maps_to_a_config_path_and_its_bound():
    out = _node("console.log(JSON.stringify({controls: LE.CONTROLS, bounds: LE.BOUNDS, keys: LE.KEYS}));")
    bounds = FC.floor_bounds()["layout"]
    keys = [c["key"] for c in out["controls"]]
    assert sorted(keys) == sorted(out["keys"])
    assert set(keys) == {"n_aisles", "bays_per_side", "n_blocks", "n_pack_stations",
                         "n_docks", "staging_lanes", "depot", "narrow", "flow"}
    base = FC.preset_config("A")
    for control in out["controls"]:
        key = control["key"]
        assert control["path"] == "layout." + key
        assert key in base["layout"], key
        assert control["label"] and "_" not in control["label"]
        if control["kind"] == "bool":
            assert isinstance(base["layout"][key], bool)
            continue
        assert out["bounds"][key] == bounds[key], key
    for key, want in bounds.items():
        if key in out["bounds"]:
            assert out["bounds"][key] == want


@needs_node
def test_nothing_outside_the_bounds_can_be_set_or_sent():
    out = _node("""
const s = LE.create(LE.STANDARD);
const res = {};
for (const [k, v] of [["n_aisles", 99], ["n_aisles", -3], ["bays_per_side", 2], ["n_blocks", 9],
    ["n_pack_stations", 100], ["n_docks", 0], ["staging_lanes", 7]]) { res[k + ":" + v] = s.set(k, v); }
res.depot = s.set("depot", "top");
res.flow = s.set("flow", "Z");
res.unknown = s.set("bay_width", 9) === undefined;
res.cur = s.get();
res.validBad = LE.validate({n_aisles: 99, bays_per_side: 16, n_blocks: 1, n_pack_stations: 1,
  n_docks: 1, staging_lanes: 1, depot: "left", narrow: false, flow: "U"});
res.validOk = LE.validate(LE.STANDARD);
res.cfg = LE.applyToConfig({layout: {bin_depth: 1}}, {n_aisles: 500, depot: "nowhere"});
console.log(JSON.stringify(res));""")
    bounds = FC.floor_bounds()["layout"]
    assert out["n_aisles:99"] == bounds["n_aisles"][1]
    assert out["n_aisles:-3"] == bounds["n_aisles"][0]
    assert out["bays_per_side:2"] == bounds["bays_per_side"][0]
    assert out["n_blocks:9"] == bounds["n_blocks"][1]
    assert out["n_pack_stations:100"] == bounds["n_pack_stations"][1]
    assert out["n_docks:0"] == bounds["n_docks"][0]
    assert out["staging_lanes:7"] == bounds["staging_lanes"][1]
    assert out["depot"] == "left" and out["flow"] == "U"
    assert out["unknown"] is True
    cur = out["cur"]
    assert cur["n_aisles"] == bounds["n_aisles"][0]
    assert out["validBad"] and "Aisles" in out["validBad"][0]
    assert out["validOk"] == []
    assert out["cfg"]["layout"]["n_aisles"] == bounds["n_aisles"][1]
    assert out["cfg"]["layout"]["depot"] == "left"
    assert out["cfg"]["layout"]["bin_depth"] == 1


@needs_node
def test_standard_values_are_a_valid_floor_config():
    std = _node("console.log(JSON.stringify(LE.STANDARD));")
    base = FC.preset_config("A")
    for key, value in std.items():
        assert base["layout"][key] == value, key
    cfg = copy.deepcopy(base)
    cfg["layout"].update(std)
    FC.validate_floor_config(cfg)


# --------------------------------------------------------------- preview

@needs_node
def test_preview_redraws_on_every_change():
    out = _node("""
const count = (svg, cls) => (svg.match(new RegExp('class="' + cls + '"', 'g')) || []).length;
const s0 = LE.previewSvg(LE.STANDARD);
const parts = (v) => { const s = LE.previewSvg(Object.assign({}, LE.STANDARD, v));
  return {aisle: count(s, 'le-aisle'), rack: count(s, 'le-rack'), station: count(s, 'le-station'),
    dock: count(s, 'le-dock'), lane: count(s, 'le-lane'), cross: count(s, 'le-cross'), svg: s}; };
const std = parts({});
const res = {std: Object.assign({}, std, {svg: undefined}), same: LE.previewSvg(LE.STANDARD) === s0};
res.aisles = parts({n_aisles: 20}); res.aislesSvgDiffers = res.aisles.svg !== std.svg;
res.blocks = parts({n_blocks: 3}); res.packs = parts({n_pack_stations: 4});
res.docks = parts({n_docks: 3, staging_lanes: 4});
res.left = parts({depot: "left"}).svg; res.right = parts({depot: "right"}).svg; res.mid = parts({depot: "center"}).svg;
res.narrowDiffers = parts({narrow: true}).svg !== std.svg;
res.flowDiffers = parts({flow: "I"}).svg !== std.svg;
for (const k of ['aisles','blocks','packs','docks']) delete res[k].svg;
res.packLabel = std.svg.includes('>PACK<');
console.log(JSON.stringify(res));""")
    assert out["same"] is True
    std = out["std"]
    assert std["aisle"] == 10 and std["rack"] == 20 and std["station"] == 1
    assert std["dock"] == 1 and std["lane"] == 1 and std["cross"] == 2
    assert out["packLabel"] is True
    assert out["aisles"]["aisle"] == 20 and out["aisles"]["rack"] == 40
    assert out["aislesSvgDiffers"] is True
    assert out["blocks"]["cross"] == 4 and out["blocks"]["rack"] == 60
    assert out["packs"]["station"] == 4
    assert out["docks"]["dock"] == 3 and out["docks"]["lane"] == 12
    assert len({out["left"], out["right"], out["mid"]}) == 3, "PACK side changes the drawing"
    assert out["narrowDiffers"] and out["flowDiffers"]


@needs_node
def test_mounted_editor_redraws_and_undo_goes_back():
    out = _node("""
const listeners = {}; const els = {};
const stub = (name) => els[name] = els[name] || {innerHTML: "", textContent: "", disabled: false};
const host = {innerHTML: "", addEventListener: (ev, cb) => { listeners[ev] = cb; },
  querySelector: (sel) => stub(sel), querySelectorAll: () => []};
const ed = LE.mount(host, {state: {config: {layout: {}}}}, {});
const drew = [els["[data-le-preview]"].innerHTML];
const field = (key, value, extra) => Object.assign({getAttribute: (a) => a === "data-le-key" ? key : null,
  value: String(value), checked: !!value}, extra || {});
listeners.input({target: field("n_aisles", 14)});
drew.push(els["[data-le-preview]"].innerHTML);
listeners.input({target: field("depot", "right")});
drew.push(els["[data-le-preview]"].innerHTML);
listeners.input({target: field("narrow", true)});
drew.push(els["[data-le-preview]"].innerHTML);
const changed = ed.state.get();
const undoWasOn = !els["[data-le-undo]"].disabled;
listeners.click({target: {getAttribute: (a) => a === "data-le-undo" ? "" : null}});
drew.push(els["[data-le-preview]"].innerHTML);
console.log(JSON.stringify({html: host.innerHTML, drew, changed, undoWasOn, back: ed.state.get(),
  summary: els["[data-le-summary]"].textContent}));""")
    drew = out["drew"]
    assert all(d.startswith("<svg") for d in drew)
    assert len(set(drew[:4])) == 4, "every change redraws"
    assert drew[4] == drew[0], "undo draws the starting floor again"
    assert out["changed"]["n_aisles"] == 14 and out["changed"]["depot"] == "right"
    assert out["changed"]["narrow"] is True
    assert out["undoWasOn"] is True
    assert out["back"]["n_aisles"] == 10 and out["back"]["depot"] == "left"
    assert "10 aisles" in out["summary"]
    html = out["html"]
    for label in ("Aisles", "Bays along each side", "Blocks of aisles", "Packing benches", "Truck docks",
                  "Staging lanes at each dock", "Where PACK is", "Narrow aisles", "Flow of goods",
                  "Use this floor", "Undo: back to the standard floor"):
        assert label in html, label
    assert "title=" not in html


# --------------------------------------------------------- Use this floor

VALUES = {"n_aisles": 14, "bays_per_side": 22, "n_blocks": 2, "n_pack_stations": 3,
          "n_docks": 2, "staging_lanes": 3, "depot": "right", "narrow": True, "flow": "I"}


@needs_node
def test_use_this_floor_matches_the_questions_door():
    base = FC.preset_config("A")
    answers = _node("console.log(JSON.stringify(LE.answersFor(IN)));", VALUES)
    assert answers == {"n_aisles": 14, "bays_per_side": 22, "n_blocks": 2, "pack_position": "right"}
    questions = intake.answers_to_patch(answers, base)
    out = _node("""
const calls = [];
globalThis.fetch = async (url, init) => { calls.push({url, body: JSON.parse(init.body)});
  return {ok: true, status: 200, json: async () => IN.patch}; };
const updates = []; const notes = [];
const els = {}; const stub = (n) => els[n] = els[n] || {innerHTML: "", textContent: "", disabled: false};
let click;
const host = {innerHTML: "", addEventListener: (ev, cb) => { if (ev === "click") click = cb; },
  querySelector: (s) => stub(s), querySelectorAll: () => []};
const ctx = {state: {config: IN.base}, update: (r) => updates.push(r), note: (k, l) => notes.push([k, l])};
const ed = LE.mount(host, ctx, {});
for (const [k, v] of Object.entries(IN.values)) ed.state.set(k, v);
(async () => {
  await ed.use();
  console.log(JSON.stringify({calls, updates, notes, out: els["[data-le-out]"].textContent}));
})();""", {"patch": questions, "base": base, "values": VALUES})
    # a standard day is sized to the floor when it is simulated, so only an owner's own order file is checked here
    assert [c["url"] for c in out["calls"]] == ["/api/v4/intake/answers"]
    assert out["updates"] and out["updates"][-1].get("simulate_now") is True, "Use this floor saves and simulates"
    call = out["calls"][0]
    assert call["url"] == "/api/v4/intake/answers"
    assert call["body"]["answers"] == answers
    assert call["body"]["base"] == base
    assert len(out["updates"]) == 1
    cfg = out["updates"][0]["config"]
    # the same config as the questions door for the same values, plus the fields it has no question for
    assert {k: v for k, v in cfg.items() if k != "layout"} == {k: v for k, v in questions["config"].items() if k != "layout"}
    expected_layout = dict(questions["config"]["layout"])
    expected_layout.update({k: VALUES[k] for k in ("n_pack_stations", "n_docks", "staging_lanes", "narrow", "flow")})
    assert cfg["layout"] == expected_layout
    for key, value in VALUES.items():
        assert cfg["layout"][key] == value
    FC.validate_floor_config(cfg)
    FC.floor_geometry(cfg)
    assert out["out"].startswith("Saved.")
    assert out["notes"] and out["notes"][0][0] == "floor"


@needs_node
def test_use_this_floor_tags_the_floor_row_and_the_update_floor_editor():
    """FLOW1: a floor saved by the editor says so, so a later questions-door save cannot take it back."""
    base = FC.preset_config("A")
    patch = intake.answers_to_patch({"n_aisles": 14, "bays_per_side": 22}, base)
    assert patch["method"] == "template" and patch["checklist"][0]["by"] == "template"
    out = _node("""
globalThis.fetch = async (url, init) => url.endsWith("/geometry")
  ? {ok: true, status: 200, json: async () => ({})}
  : {ok: true, status: 200, json: async () => IN.patch};
const updates = [];
const els = {}; const stub = (n) => els[n] = els[n] || {innerHTML: "", textContent: "", disabled: false};
const host = {innerHTML: "", addEventListener: () => {}, querySelector: (s) => stub(s), querySelectorAll: () => []};
const ed = LE.mount(host, {state: {config: IN.base}, update: (r) => updates.push(r)}, {values: IN.values});
(async () => { await ed.use(); console.log(JSON.stringify({updates})); })();""",
                {"patch": patch, "base": base, "values": VALUES})
    assert len(out["updates"]) == 1
    update = out["updates"][0]
    assert update["method"] == "floor editor"
    rows = {row["item"]: row for row in update["checklist"]}
    assert rows["floor"]["status"] == "done" and rows["floor"]["by"] == "floor editor"
    assert [r["item"] for r in update["checklist"]] == [r["item"] for r in patch["checklist"]]
    for item, row in rows.items():
        if item != "floor":
            assert row == next(r for r in patch["checklist"] if r["item"] == item)


@needs_node
def test_use_this_floor_refuses_a_floor_too_small_for_the_owners_own_products():
    """With the owner's own order file the products must fit as they are; a standard day is sized to the floor."""
    small = {"n_aisles": 4, "bays_per_side": 8, "n_blocks": 1, "n_pack_stations": 1, "n_docks": 1,
             "staging_lanes": 1, "depot": "left", "narrow": False, "flow": "U"}
    base = FC.preset_config("A")
    base["orders"] = dict(base["orders"], source="csv", csv_id="owner-file")
    patch = intake.answers_to_patch(_node("console.log(JSON.stringify(LE.answersFor(IN)));", small), base)
    assert patch["config"]["orders"]["source"] == "csv"
    out = _node("""
globalThis.fetch = async (url, init) => url.endsWith("/geometry")
  ? {ok: false, status: 400, json: async () => ({error: "not enough bins: need 3826, have 1536"})}
  : {ok: true, status: 200, json: async () => IN.patch};
const updates = [];
const els = {}; const stub = (n) => els[n] = els[n] || {innerHTML: "", textContent: "", disabled: false};
const host = {innerHTML: "", addEventListener: () => {}, querySelector: (s) => stub(s), querySelectorAll: () => []};
const ed = LE.mount(host, {state: {config: IN.base}, update: (r) => updates.push(r)}, {values: IN.v});
(async () => { await ed.use(); console.log(JSON.stringify({updates, out: els["[data-le-out]"].textContent,
  html: els["[data-le-out]"].innerHTML})); })();""",
                {"patch": patch, "base": base, "v": small})
    assert out["updates"] == [], "a floor that cannot be built is not saved"
    html = out["html"]
    assert "3,826 products" in html and "room for 1,536" in html and "Pick a fix" in html
    assert html.count("data-le-fix=") == 2, "the fixes are buttons: more aisles, or longer aisles"
    assert "Use 10 aisles (room for 3,840)" in html and "Make each aisle 20 bays long (room for 3,840)" in html


@needs_node
def test_use_this_floor_refuses_values_outside_the_bounds():
    out = _node("""
const calls = [];
globalThis.fetch = async (u, i) => { calls.push(u); return {ok: true, status: 200, json: async () => ({config: {}})}; };
const els = {}; const stub = (n) => els[n] = els[n] || {innerHTML: "", textContent: "", disabled: false};
const host = {innerHTML: "", addEventListener: () => {}, querySelector: (s) => stub(s), querySelectorAll: () => []};
const ed = LE.mount(host, {state: {config: {}}, update: () => calls.push("update")}, {values: IN});
// force a bad value around the setter, as a damaged page might
const bad = ed.state.get(); bad.n_aisles = 400;
console.log(JSON.stringify({problems: LE.validate(bad), calls}));""", VALUES)
    assert out["problems"] and out["calls"] == []


# ------------------------------------------------- honest photo reading

def test_no_key_photo_answer_says_it_was_not_read_and_lists_nothing_found(no_key):
    res = intake.read_floor_image(PNG, "image/png")
    assert res["muse"]["mode"] == "cache"
    assert res["muse"]["read"] is False
    assert res["muse"]["message"] == NO_KEY
    assert res["fields"] == [], "nothing is reported as found"
    assert res["muse"]["from_picture"] == []
    assert "aisles" in res["muse"]["defaults"]
    line = res["understood"][0]["line"]["en"]
    assert line == NO_KEY
    assert "found" not in json.dumps(res["understood"]).lower()
    standard = FC.preset_config("A")["layout"]
    assert res["config"]["layout"]["n_aisles"] == standard["n_aisles"]
    assert res["config"]["layout"]["depot"] == standard["depot"]


def test_no_key_photo_answer_through_the_route(no_key):
    import base64
    body = {"data": "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")}
    raw = json.dumps(body).encode("utf-8")

    class H:
        def __init__(self):
            self.path = "/api/v4/intake/floor-image"
            self.headers = {"Content-Length": str(len(raw))}
            self.rfile = io.BytesIO(raw)
            self.sent = None

        def _send_json(self, obj, status=200):
            self.sent = (status, obj)

    h = H()
    v4_routes.dispatch(h, "POST", h.path)
    status, res = h.sent
    assert status == 200
    assert res["muse"]["read"] is False and res["muse"]["message"] == NO_KEY
    assert res["fields"] == []


def test_mock_mode_photo_answer_says_which_fields_came_from_where(monkeypatch):
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    res = intake.read_floor_image(PNG, "image/png")
    muse = res["muse"]
    assert muse["read"] is True
    assert "not really read" in muse["message"], "test mode is said plainly"
    assert muse["from_picture"], "some fields come from the stored answer"
    assert muse["defaults"], "the rest are standard values"
    assert not set(muse["from_picture"]) & set(muse["defaults"])
    for name in muse["from_picture"]:
        assert name in muse["message"]
    assert "Standard values" in muse["message"]


def _hand_floor():
    cfg = FC.preset_config("A")
    cfg["layout"].update({"n_aisles": 6, "depot": "center", "n_pack_stations": 3, "bays_per_side": 30,
                          "n_docks": 2})
    return cfg


def test_mock_sample_answer_never_replaces_the_owners_saved_floor(monkeypatch):
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    base = _hand_floor()
    res = intake.read_floor_image(PNG, "image/png", base)
    assert res["config"]["layout"] == base["layout"]
    assert res["muse"]["read"] is False and res["muse"]["base_kept"] is True
    assert res["fields"] == []
    assert "kept" in res["muse"]["message"] and "Standard values" not in res["muse"]["message"]


def test_mock_sample_rows_list_no_null_and_no_floor_preset(monkeypatch):
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    res = intake.read_floor_image(PNG, "image/png")
    assert all(f["value"] is not None for f in res["fields"])
    assert "preset" not in [f["path"] for f in res["fields"]]
    assert "door_wall" not in [f["path"] for f in res["fields"]]


def test_no_key_with_a_saved_floor_says_it_was_kept(no_key):
    base = _hand_floor()
    res = intake.read_floor_image(PNG, "image/png", base)
    assert res["config"]["layout"] == base["layout"]
    assert res["muse"]["read"] is False and res["muse"]["base_kept"] is True
    assert "kept your saved floor" in res["muse"]["message"]
    assert "standard floor" not in res["muse"]["message"]


def test_a_failed_reading_is_not_called_found(monkeypatch, no_key):
    monkeypatch.setattr(intake, "_muse_call", lambda *a, **k: (type("R", (), {
        "cached": False, "usd": 0.0, "mode": "live", "error": "boom"})(), {}))
    res = intake.read_floor_image(PNG, "image/png")
    assert res["muse"]["read"] is False
    assert res["fields"] == []
    assert "could not be read" in res["muse"]["message"]
    assert "found" not in res["muse"]["message"].lower()


# ----------------------------------------------------------- page wiring

def test_the_photo_door_and_floor_door_carry_the_editor():
    doors = (ROOT / "opsr" / "studio" / "static" / "owner" / "doors.js").read_text(encoding="utf-8")
    assert "a plan or sketch seen from above works best" in doors.lower()
    assert 'registerDoor("layout"' in doors
    assert "Static floor model" not in doors
    assert "/owner/layout_editor.js" in doors
    owner = (ROOT / "opsr" / "studio" / "static" / "owner" / "owner.js").read_text(encoding="utf-8")
    assert re.search(r'id: "layout", label: "Edit your floor"', owner)
    assert '"Model check numbers"]' in owner


# ------------------------------------------- LAY2: drag to place (node)

@needs_node
def test_drag_maths_screen_to_share_pack_snap_dock_gap_and_wall_switch():
    out = _node("""
const v = LE.normalize(LE.STANDARD);
const fr = LE.frameFor(v, LE.DEFAULT_DIMS);
const res = {};
res.back = LE.xOfShare(LE.shareOfX(fr.x0 + fr.fw * 0.3, fr), fr) - (fr.x0 + fr.fw * 0.3);
res.clampLo = LE.shareOfX(-50, fr); res.clampHi = LE.shareOfX(9999, fr);
res.snap = [0, 0.04, 0.1, 0.55, 0.999, 1].map((s) => LE.packIndex(s, 10));
res.snapShare = [0, 4, 9].map((i) => LE.packShare(i, 10));
res.roundTrip = [0, 4, 9].map((i) => LE.packIndex(LE.packShare(i, 10), 10));
res.depot = [0, 4, 9].map((i) => LE.depotOfIndex(i, 10));
res.indexOfDepot = ["left", "center", "right"].map((d) => LE.indexOfDepot(d, 10));
res.auto = LE.autoDocks(3);
res.moved = LE.moveDock([0.25, 0.5, 0.75], 1, 0.9);
res.movedLow = LE.moveDock([0.25, 0.5, 0.75], 1, 0.0);
res.edge = LE.moveDock([0.25, 0.5, 0.75], 2, 5);
res.edgeLo = LE.moveDock([0.25, 0.5, 0.75], 0, -5);
res.add = LE.addDock([0.2, 0.9]);
res.remove = LE.removeDock([0.2, 0.5, 0.8]);
res.wallTop = LE.wallOfY(fr.y0 + 3, fr); res.wallBottom = LE.wallOfY(fr.yb - 3, fr);
res.flowBack = LE.wallOfFlow("I"); res.flowFront = LE.wallOfFlow("U");
res.aisles = [LE.aislesFromX(fr.x0 + fr.k * fr.pitch * 14, fr), LE.aislesFromX(-999, fr), LE.aislesFromX(99999, fr)];
res.bays = [LE.baysFromY(fr.yb - fr.k * (24 * 1.2 + 2 * 2.4), fr, 1), LE.baysFromY(99999, fr, 1), LE.baysFromY(-99999, fr, 1)];
res.proportions = LE.frameFor(v, {pitch: 4.8, bay: 0.9, cross: 4.0}, null);
console.log(JSON.stringify(res));""")
    assert abs(out["back"]) < 1e-9
    assert out["clampLo"] == 0 and out["clampHi"] == 1
    assert out["snap"] == [0, 0, 1, 5, 9, 9]
    assert out["snapShare"] == [0.05, 0.45, 0.95]
    assert out["roundTrip"] == [0, 4, 9]
    assert out["depot"] == ["left", "center", "right"]
    assert out["indexOfDepot"] == [0, 5, 9]
    assert out["auto"] == [0.25, 0.5, 0.75]
    assert out["moved"][1] == pytest.approx(0.75 - 0.06) and out["moved"][2] == 0.75
    assert out["movedLow"][1] == pytest.approx(0.25 + 0.06)
    assert out["edge"][2] == pytest.approx(0.97) and out["edgeLo"][0] == pytest.approx(0.03)
    assert len(out["add"]) == 3 and out["add"] == sorted(out["add"])
    assert out["add"][1] == pytest.approx(0.55, abs=0.001), "the new dock goes in the widest gap"
    assert out["remove"] == [0.2, 0.5]
    assert out["wallTop"] == "back" and out["wallBottom"] == "front"
    assert out["flowBack"] == "back" and out["flowFront"] == "front"
    assert out["aisles"] == [14, 4, 40]
    assert out["bays"][0] == 24 and out["bays"][1] == 8 and out["bays"][2] == 60
    # the real proportions change the floor: a wide pallet-rack floor is not the fixed 3.2 / 1.2 / 2.4
    assert out["proportions"]["W"] == pytest.approx(10 * 4.8)
    assert out["proportions"]["D"] == pytest.approx(16 * 0.9 + 2 * 4.0)


@needs_node
def test_dragging_moves_only_the_dragged_part_and_docks_never_cross():
    out = _node("""
const s = LE.create(Object.assign({}, LE.STANDARD, {n_docks: 3}));
const fr = LE.frameFor(s.get(), LE.DEFAULT_DIMS);
const at = (share) => fr.x0 + share * fr.fw;
const before = s.get();
s.replace(LE.dragTo(s.get(), "dock:1", at(0.9), 0, fr, LE.DEFAULT_DIMS), "dock:1");
const afterDock = s.get();
s.replace(LE.dragTo(s.get(), "pack", at(0.55), 0, fr, LE.DEFAULT_DIMS), "pack");
const afterPack = s.get();
s.replace(LE.dragTo(s.get(), "in", at(0.7), fr.y0 + 2, fr, LE.DEFAULT_DIMS), "in");
const afterDoor = s.get();
s.replace(LE.dragTo(s.get(), "in", at(0.4), fr.yb - 2, fr, LE.DEFAULT_DIMS), "in");
const front = s.get();
s.replace(LE.dragTo(s.get(), "dock:0", at(0.99), 0, fr, LE.DEFAULT_DIMS), "dock:0");
console.log(JSON.stringify({before, afterDock, afterPack, afterDoor, front, last: s.get()}));""")
    b, d, p, door, front, last = (out[k] for k in ("before", "afterDock", "afterPack", "afterDoor", "front", "last"))
    assert b["pack_at"] is None and b["dock_at"] is None and b["in_at"] is None
    assert d["dock_at"][0] == 0.25 and d["dock_at"][2] == 0.75 and d["dock_at"][1] == pytest.approx(0.69)
    assert d["pack_at"] is None and d["in_at"] is None, "only the dragged part moves"
    assert p["pack_at"] == 0.55 and p["depot"] == "center" and p["dock_at"] == d["dock_at"]
    assert door["flow"] == "I" and door["in_at"] == pytest.approx(0.7, abs=0.001)
    assert front["flow"] == "U" and front["in_at"] == pytest.approx(0.4, abs=0.001)
    assert last["dock_at"][0] == pytest.approx(0.63), "a dock stops at its neighbour"
    assert last["dock_at"] == sorted(last["dock_at"])


@needs_node
def test_keyboard_moves_pack_one_aisle_and_docks_and_the_door_two_percent():
    out = _node("""
const dims = LE.DEFAULT_DIMS;
let v = LE.normalize(Object.assign({}, LE.STANDARD, {n_docks: 2}));
const log = {};
v = LE.keyMove(v, "pack", "ArrowRight", dims); log.pack1 = [v.pack_at, v.depot, LE.packIndexOf(v)];
v = LE.keyMove(v, "pack", "ArrowRight", dims); log.pack2 = [v.pack_at, LE.packIndexOf(v)];
log.packLeftEdge = LE.keyMove(LE.normalize(LE.STANDARD), "pack", "ArrowLeft", dims);
v = LE.keyMove(v, "dock:0", "ArrowRight", dims); log.dock = v.dock_at;
v = LE.keyMove(v, "dock:1", "ArrowLeft", dims); log.dockClose = v.dock_at;
v = LE.keyMove(v, "in", "ArrowRight", dims); log.door = [v.in_at, v.flow];
v = LE.keyMove(v, "in", "ArrowUp", dims); log.up = [v.in_at, v.flow];
v = LE.keyMove(v, "in", "ArrowDown", dims); log.down = [v.in_at, v.flow];
log.noop = LE.keyMove(v, "in", "a", dims);
log.right = LE.keyMove(LE.normalize(LE.STANDARD), "edge-right", "ArrowRight", dims).n_aisles;
log.back = LE.keyMove(LE.normalize(LE.STANDARD), "edge-back", "ArrowUp", dims).bays_per_side;
console.log(JSON.stringify(log));""")
    assert out["pack1"] == [0.15, "center", 1] and out["pack2"] == [0.25, 2]
    assert out["packLeftEdge"] is None
    assert out["dock"][0] == pytest.approx(0.333 + 0.02, abs=0.001)
    assert out["dockClose"][1] == pytest.approx(0.667 - 0.02, abs=0.001)
    assert out["door"][1] == "U" and out["door"][0] == pytest.approx(0.5 / 32 + 0.02, abs=0.001)
    assert out["up"][1] == "I" and out["down"][1] == "U" and out["up"][0] == out["door"][0]
    assert out["noop"] is None
    assert out["right"] == 11 and out["back"] == 17


@needs_node
def test_a_moved_part_is_the_only_position_use_this_floor_writes_and_depot_and_flow_follow():
    base = FC.preset_config("A")
    out = _node("""
const s = LE.create(LE.STANDARD);
const one = LE.applyToConfig(IN, s.get());
s.set("depot", "right");
const sel = LE.applyToConfig(IN, s.get());
s.reset();
const fr = LE.frameFor(s.get(), LE.DEFAULT_DIMS);
s.replace(LE.dragTo(s.get(), "pack", fr.x0 + fr.fw * 0.45, 0, fr, LE.DEFAULT_DIMS), "pack");
const packOnly = LE.applyToConfig(IN, s.get());
s.replace(LE.dragTo(s.get(), "in", fr.x0 + fr.fw * 0.8, fr.y0 + 1, fr, LE.DEFAULT_DIMS), "in");
const door = LE.applyToConfig(IN, s.get());
s.set("n_docks", 2);
const docks = LE.applyToConfig(IN, s.get());
s.set("flow", "U");
const flowU = LE.applyToConfig(IN, s.get());
const stale = LE.applyToConfig({layout: {pack_at: 0.1, dock_at: [0.5], in_at: 0.5}}, LE.STANDARD);
console.log(JSON.stringify({one: one.layout, sel: sel.layout, packOnly: packOnly.layout, door: door.layout,
  docks: docks.layout, flowU: flowU.layout, stale: stale.layout}));""", base)
    pos = ("pack_at", "dock_at", "in_at")
    one, sel, pack, door, docks, flow_u, stale = (out[k] for k in ("one", "sel", "packOnly", "door", "docks", "flowU", "stale"))
    assert not any(k in one for k in pos), "an untouched floor saves exactly as today"
    assert sel["depot"] == "right" and not any(k in sel for k in pos), "the PACK select writes depot, not a position"
    assert pack["pack_at"] == 0.45 and pack["depot"] == "center"
    assert "dock_at" not in pack and "in_at" not in pack
    assert door["flow"] == "I" and door["in_at"] == pytest.approx(0.8, abs=0.001) and "dock_at" not in door
    assert "dock_at" not in docks, "docks that were never dragged stay automatic when their number changes"
    assert flow_u["flow"] == "U" and flow_u["in_at"] == door["in_at"], "changing Flow moves the door to the other wall"
    assert not any(k in stale for k in pos), "a part left automatic carries no position"
    for lay in (pack, door, docks, flow_u):
        cfg = copy.deepcopy(base)
        cfg["layout"] = lay
        FC.validate_floor_config(cfg)
        FC.floor_geometry(cfg, with_items=False)


@needs_node
def test_counts_keep_pack_on_an_aisle_and_docks_add_in_the_widest_gap():
    out = _node("""
const s = LE.create(LE.STANDARD);
s.replace(LE.placePack(s.get(), 0.95), "pack");
const a = s.get();
s.set("n_aisles", 4);
const b = s.get();
s.set("n_aisles", 33);
const c = s.get();
s.set("n_docks", 2); const d0 = s.get().dock_at;
s.replace(LE.placeDock(s.get(), 0, 0.1), "dock:0");
s.set("n_docks", 3); const d3 = s.get().dock_at;
s.set("n_docks", 1); const d1 = s.get().dock_at;
console.log(JSON.stringify({a, b, c, d0, d3, d1, idx: [LE.packIndexOf(a), LE.packIndexOf(b), LE.packIndexOf(c)]}));""")
    assert out["a"]["pack_at"] == 0.95 and out["a"]["depot"] == "right"
    assert out["b"]["pack_at"] == 0.95 and out["idx"][1] == 3 and out["b"]["depot"] == "right"
    assert out["c"]["pack_at"] == 0.95 and out["idx"][2] == 31 and out["c"]["depot"] == "center", \
        "PACK keeps its share of the width and lands on a real aisle of the new floor"
    assert out["d0"] is None, "automatic docks stay automatic"
    assert len(out["d3"]) == 3 and out["d3"] == sorted(out["d3"]) and out["d3"][0] == 0.1
    assert out["d1"] == [0.1]


@needs_node
def test_undo_returns_to_the_opening_values_positions_included_and_a_saved_config_opens_as_placed():
    saved = copy.deepcopy(FC.preset_config("B"))
    saved["layout"].update({"pack_at": 0.55, "dock_at": [0.3, 0.7], "in_at": 0.2, "flow": "I"})
    out = _node("""
const opened = LE.valuesFromConfig(IN);
const s = LE.create(opened);
const fr = LE.frameFor(s.get(), LE.DEFAULT_DIMS);
s.replace(LE.dragTo(s.get(), "pack", fr.x0, 0, fr, LE.DEFAULT_DIMS), "pack");
s.replace(LE.dragTo(s.get(), "dock:1", fr.x0 + fr.fw * 0.95, 0, fr, LE.DEFAULT_DIMS), "dock:1");
const changed = s.isChanged(), moved = s.get();
s.reset();
const plain = LE.create(LE.STANDARD);
plain.replace(LE.placeDock(plain.get(), 0, 0.2), "dock:0");
const plainChanged = plain.isChanged();
plain.reset();
console.log(JSON.stringify({opened, changed, moved, back: s.get(), isChanged: s.isChanged(),
  plainChanged, plainBack: plain.get(), summary: LE.summary(opened), svg: LE.previewSvg(opened)}));""", saved)
    o = out["opened"]
    assert o["pack_at"] == 0.55 and o["dock_at"] == [0.3, 0.7] and o["in_at"] == 0.2 and o["flow"] == "I"
    assert o["depot"] == "center"
    assert out["changed"] is True and out["moved"]["pack_at"] != 0.55
    assert out["back"] == o and out["isChanged"] is False
    assert out["plainChanged"] is True and out["plainBack"]["dock_at"] is None
    assert "PACK at aisle 7 of 12" in out["summary"]
    assert "docks at 30% and 70% along the front wall" in out["summary"]
    assert "unloading on the back wall at 20%" in out["summary"]
    svg = out["svg"]
    assert 'aria-label="Dock 2: 70% along the front wall"' in svg
    assert 'aria-label="PACK: aisle 7 of 12"' in svg
    assert 'aria-label="Unloading door: 20% along the back wall"' in svg
    assert "IN · unloading" in svg and svg.count('tabindex="0"') == 6
    assert "touch-action:none" in svg and "title=" not in svg


@needs_node
def test_the_explanation_line_and_the_pointer_and_key_paths_of_the_mounted_editor():
    out = _node("""
const listeners = {}; const els = {};
const stub = (name) => els[name] = els[name] || {innerHTML: "", textContent: "", disabled: false};
const host = {innerHTML: "", addEventListener: (ev, cb) => { listeners[ev] = cb; },
  querySelector: (sel) => stub(sel), querySelectorAll: () => []};
const ed = LE.mount(host, {state: {config: {layout: {}, handling: {to_staging_s: 90}}}}, {});
const explain = els["[data-le-explain]"].textContent;
const handle = (id) => ({getAttribute: (a) => a === "data-le-handle" ? id : null, parentNode: null});
const keys = [];
const press = (id, key) => { listeners.keydown({target: handle(id), key, preventDefault: () => keys.push(key)}); };
press("pack", "ArrowRight"); press("pack", "ArrowRight");
press("dock:0", "ArrowLeft"); press("in", "ArrowUp");
const afterKeys = ed.state.get();
els["[data-le-preview] svg"] = {getBoundingClientRect: () => ({left: 0, top: 0, width: 640, height: 480})};
const fr = LE.frameFor(ed.state.get(), ed.dims);
listeners.pointerdown({target: handle("dock:0"), pointerId: 1, button: 0, preventDefault: () => {}});
ed.pointerMove({pointerId: 1, clientX: fr.x0 + fr.fw * 0.8, clientY: 10});
const midDrag = ed.state.get().dock_at;
const svgMid = els["[data-le-preview]"].innerHTML.includes("le-drag");
ed.pointerMove({pointerId: 2, clientX: fr.x0 + fr.fw * 0.1, clientY: 10});
const otherPointer = ed.state.get().dock_at;
ed.pointerUp({pointerId: 1});
ed.pointerMove({pointerId: 1, clientX: fr.x0 + fr.fw * 0.1, clientY: 10});
console.log(JSON.stringify({explain, afterKeys, keys, midDrag, svgMid, otherPointer, afterUp: ed.state.get().dock_at,
  aisle: els["[data-le-pack-aisle]"].textContent}));""")
    assert out["explain"] == (
        "PACK: every trip starts and ends here, so moving it changes the walking. Docks: a packed box reaches its dock "
        "90 s after packing wherever the dock is, so moving a dock changes the picture, not the times. "
        "Unloading door: refill trips start and end here.")
    a = out["afterKeys"]
    assert a["pack_at"] == 0.25 and a["dock_at"] == [pytest.approx(0.48)] and a["flow"] == "I"
    assert out["keys"] == ["ArrowRight", "ArrowRight", "ArrowLeft", "ArrowUp"]
    assert out["midDrag"] == [pytest.approx(0.8, abs=0.001)] and out["svgMid"] is True
    assert out["otherPointer"] == out["midDrag"], "another pointer does not move the part"
    assert out["afterUp"] == out["midDrag"], "after the drag ends nothing follows the pointer"
    assert out["aisle"] == "Aisle 3 of 10"


def test_the_editor_has_no_title_attributes_and_defaults_to_60_seconds():
    editor = EDITOR.read_text(encoding="utf-8")
    assert "title=" not in editor
    assert ": 60;" in editor


@needs_node
def test_where_pack_is_moves_pack_after_a_drag_to_any_aisle():
    out = _node("""
const v0 = LE.normalize({n_aisles: 10});
const dragged = LE.placePack(v0, 0.25);
const mid = LE.setOn(dragged, "depot", "center");
const left = LE.setOn(dragged, "depot", "left");
const right = LE.setOn(dragged, "depot", "right");
const same = LE.setOn(v0, "depot", "center");
console.log(JSON.stringify({dragged, mid, left, right, same, idx: [LE.packIndexOf(dragged), LE.packIndexOf(mid),
  LE.packIndexOf(left), LE.packIndexOf(right)]}));""")
    assert out["dragged"]["depot"] == "center" and out["dragged"]["pack_at"] == 0.25
    assert out["idx"] == [2, 5, 0, 9]
    assert out["mid"]["pack_at"] is None and out["mid"]["depot"] == "center"
    assert out["same"]["pack_at"] is None


@needs_node
def test_a_saved_configs_positions_open_exactly_as_placed():
    out = _node("""
const cases = [[0.8, 0.2], [0.5, 0.52], [0, 1]];
console.log(JSON.stringify(cases.map(function (d) {
  const cfg = {layout: {n_aisles: 10, n_docks: 2, dock_at: d}};
  return [LE.valuesFromConfig(cfg).dock_at, LE.applyToConfig(cfg, LE.valuesFromConfig(cfg)).layout.dock_at];
})));""")
    for got, d in zip(out, [[0.8, 0.2], [0.5, 0.52], [0, 1]]):
        assert got[0] == d and got[1] == d


@needs_node
def test_the_back_edge_handle_steps_aside_for_a_door_on_the_back_wall():
    out = _node("""
const v = LE.normalize({n_aisles: 10, flow: "I", in_at: 0.5});
console.log(JSON.stringify(LE.previewSvg(v)));""")
    import re as _re
    svg = out
    door = _re.search(r'data-le-handle="in".*?class="le-hit" x="([\d.]+)"', svg, _re.S)
    edge = _re.search(r'data-le-handle="edge-back".*?class="le-hit" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"', svg, _re.S)
    dx = float(door.group(1)) + 16
    ex0, ew = float(edge.group(1)), float(edge.group(2))
    assert not (ex0 - 16 < dx < ex0 + ew + 16), "the door's hit area is clear of the back-edge handle"


@needs_node
def test_pulling_the_right_edge_in_and_out_leaves_pack_on_its_aisle():
    """Aisle-count steps never re-snap PACK's share, so it cannot drift to another aisle."""
    out = _node("""
const s = LE.create(LE.STANDARD);
s.replace(LE.placePack(s.get(), 0.35), "pack");
const seen = [LE.packIndexOf(s.get())];
for (const n of [9, 8, 7, 6, 5, 4, 5, 6, 7, 8, 9, 10]) { s.set("n_aisles", n); seen.push(LE.packIndexOf(s.get())); }
let v = s.get();
for (let k = 0; k < 6; k++) v = LE.keyMove(v, "edge-right", "ArrowLeft") || v;
for (let k = 0; k < 6; k++) v = LE.keyMove(v, "edge-right", "ArrowRight") || v;
console.log(JSON.stringify({seen, end: s.get(), keys: v, idxKeys: LE.packIndexOf(v)}));""")
    assert out["seen"][0] == 3 and out["seen"][-1] == 3, out["seen"]
    assert out["end"]["pack_at"] == 0.35 and out["end"]["n_aisles"] == 10
    assert out["keys"]["n_aisles"] == 10 and out["idxKeys"] == 3, out["keys"]


@needs_node
def test_crowded_docks_never_share_a_grab_area():
    """Six docks pushed together on a narrow floor: each grab area stays inside its own dock's room."""
    out = _node(r"""
let w = LE.normalize({n_aisles: 4, n_docks: 6, staging_lanes: 6, bays_per_side: 60});
for (let k = 0; k < 6; k++) w = LE.placeDock(w, k, 0);
const svg = LE.previewSvg(w);
const re = /data-le-handle="dock:(\d+)"[\s\S]*?<rect class="le-hit" x="([\d.\-]+)" y="[\d.\-]+" width="([\d.]+)"/g;
const hits = []; let m;
while ((m = re.exec(svg))) hits.push([Number(m[1]), Number(m[2]), Number(m[3])]);
const labels = []; const rl = /<text class="le-dock-label" x="([\d.\-]+)" y="([\d.\-]+)"/g;
while ((m = rl.exec(svg))) labels.push([Number(m[1]), Number(m[2])]);
console.log(JSON.stringify({dock_at: w.dock_at, hits, labels}));""")
    hits = sorted(out["hits"])
    assert len(hits) == 6, out
    for (_, x0, w0), (_, x1, _w1) in zip(hits, hits[1:]):
        assert x0 + w0 <= x1 + 1e-6, ("grab areas overlap", hits)
    labels = out["labels"]
    assert 2 <= len(labels) <= 6, labels
    for i, (xa, ya) in enumerate(labels):
        for xb, yb in labels[i + 1:]:
            assert ya != yb or abs(xb - xa) >= 14, ("dock labels run together", labels)


def test_a_straight_through_floor_puts_the_door_word_at_the_back_without_a_drag():
    """Flow I set with the Flow control (no in_at): the stages' payload still says the door is on the back wall."""
    cfg = FC.preset_config("A")
    cfg["layout"]["flow"] = "I"
    payload = FC.simulate_floor(cfg)
    lay = payload.get("layout") or {}
    assert lay.get("door_wall") == "back", sorted(lay)
    plain = FC.simulate_floor(FC.preset_config("A")).get("layout") or {}
    assert "door_wall" not in plain, "a U-shaped floor without a placed door keeps today's payload"


@needs_node
def test_a_still_drawing_has_no_handles_to_drag_or_focus():
    """The confirm and waiting cards draw the floor without drag handles, focus stops or edge grips."""
    out = _node("""
const v = LE.normalize({n_aisles: 10, n_docks: 2});
const live = LE.previewSvg(v), still = LE.previewSvg(v, {still: true});
const c = (s, re) => (s.match(re) || []).length;
console.log(JSON.stringify({liveSliders: c(live, /role="slider"/g), stillSliders: c(still, /role="slider"/g),
  stillTab: c(still, /tabindex=/g), stillHits: c(still, /le-hit/g), stillEdges: c(still, /le-edge/g),
  stillDocks: c(still, /class="le-dock"/g), ends: still.endsWith('</svg>')}));""")
    assert out["liveSliders"] == 6
    assert out["stillSliders"] == 0 and out["stillTab"] == 0 and out["stillHits"] == 0 and out["stillEdges"] == 0
    assert out["stillDocks"] == 2 and out["ends"]


@needs_node
def test_an_edge_drag_zooms_out_so_new_aisles_and_bays_stay_in_sight():
    """Dragging the right or back edge never draws aisles or bays past the drawing's border."""
    out = _node("""
const v = LE.normalize({n_aisles: 10, bays_per_side: 16});
const fr = LE.frameFor(v);
const f2 = LE.frameFor(LE.normalize({n_aisles: 30, bays_per_side: 50}), undefined, fr);
const f3 = LE.frameFor(LE.normalize({n_aisles: 11, bays_per_side: 16}), undefined, fr);
const labels = (LE.previewSvg(v).match(/le-edge-label[^>]*>[^<]*/g) || []).map((x) => x.split('>').pop());
console.log(JSON.stringify({fr, f2, f3, labels}));""")
    fr, f2, f3 = out["fr"], out["f2"], out["f3"]
    assert f2["x0"] + f2["fw"] <= 640 - 16 + 1e-6 and f2["y0"] >= 26 - 1e-6, "the grown floor stays inside the drawing"
    assert f2["k"] < fr["k"] and f2["x0"] == fr["x0"] and f2["yb"] == fr["yb"], "it zooms out from the same corner"
    assert f3["k"] == fr["k"], "one more aisle that still fits keeps the scale, so the edge stays under the hand"
    assert out["labels"] == ["10 aisles ↔", "16 bays ↕"], "the edges say their counts"


@needs_node
def test_fit_fixes_name_the_smallest_change_that_holds_the_products():
    out = _node("""
console.log(JSON.stringify({
  both: LE.fitFixes({n_aisles: 11, bays_per_side: 10}, 3826, 2640),
  combined: LE.fitFixes({n_aisles: 4, bays_per_side: 8}, 20000, 1536),
  none: LE.fitFixes({n_aisles: 40, bays_per_side: 60}, 999999, 115200),
  fits: LE.fitFixes({n_aisles: 10, bays_per_side: 16}, 100, 3840)}));""")
    assert [f["label"] for f in out["both"]] == ["Use 16 aisles (room for 3,840)", "Make each aisle 15 bays long (room for 3,960)"]
    assert out["both"][0]["set"] == {"n_aisles": 16} and out["both"][1]["set"] == {"bays_per_side": 15}
    assert out["combined"][0]["set"] == {"n_aisles": 7, "bays_per_side": 60} and out["combined"][0]["room"] >= 20000
    assert out["none"] == [] and out["fits"] == []


@needs_node
def test_a_standard_day_never_stops_use_this_floor():
    """With no order file there is nothing to check here: the day is sized to the floor when it is simulated."""
    out = _node("""
let called = 0;
globalThis.fetch = async () => { called += 1; return {ok: false, status: 400, json: async () => ({error: "not enough bins: need 3826, have 1536"})}; };
(async () => {
  const p = await LE.checkFit({layout: {n_aisles: 4, bays_per_side: 8}, orders: {source: "uci_sam", n_sku: 3826}});
  const q = await LE.checkFits({layout: {n_aisles: 4, bays_per_side: 8}, orders: {source: "synthetic"}});
  console.log(JSON.stringify({p, q, called}));
})();""")
    assert out["p"] is None and out["q"] == "" and out["called"] == 0


def test_the_drawing_reads_the_stage_palette_when_it_draws():
    js = (ROOT / "opsr" / "studio" / "static" / "owner" / "layout_editor.js").read_text(encoding="utf-8")
    assert "var PAL = (global.OpsStory && global.OpsStory.PAL) || PAL0;" in js
    assert js.count("var PAL0 = {") == 1
