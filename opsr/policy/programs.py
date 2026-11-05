"""Policy programs and PARAMS helpers."""
import ast


PARAM_BOUNDS = {
    "express_bonus": (0, 120, "float"),
    "batch_max_orders": (1, 4, "int"),
    "batch_due_window": (0, 240, "float"),
    "flex_pack_threshold": (0.0, 4.0, "float"),
    "prefer_fast_station": (0, 1, "bool"),
    "overtime_slack": (-600, 60, "float"),
}


FIFO_SOURCE = '''"""FIFO policy: serve queues in arrival order.

Observation (obs dict): time, shift_end, horizon, config, workers (present
only, sorted by id), waiting_pick (sorted by arrival), waiting_pack (sorted
by picked_at), stations, counts.
Action: list of {"worker": wid, "task": "pick", "orders": [ids]} or
{"worker": wid, "task": "pack", "order": oid, "station": sid}.
"""

def decide(obs):
    workers = obs["workers"]
    waiting_pick = obs["waiting_pick"]
    waiting_pack = obs["waiting_pack"]
    stations = obs["stations"]
    free_stations = []
    for s in stations:
        if s["up"] and not s["busy"]:
            free_stations.append(s)
    free_stations = sorted(free_stations, key=lambda d: d["id"])
    idle_workers = []
    for w in workers:
        if w["idle"]:
            idle_workers.append(w)
    idle_workers = sorted(idle_workers, key=lambda d: d["id"])
    used_pick = set()
    used_pack = set()
    used_station = set()
    actions = []
    for w in idle_workers:
        wid = w["id"]
        if w["pack_speed"] > 0:
            chosen = None
            for o in waiting_pack:
                if o["id"] not in used_pack:
                    chosen = o
                    break
            station = None
            for s in free_stations:
                if s["id"] not in used_station:
                    station = s
                    break
            if chosen is not None and station is not None:
                actions.append({"worker": wid, "task": "pack", "order": chosen["id"], "station": station["id"]})
                used_pack.add(chosen["id"])
                used_station.add(station["id"])
                continue
        if w["pick_speed"] > 0:
            chosen = None
            for o in waiting_pick:
                if o["id"] not in used_pick:
                    chosen = o
                    break
            if chosen is not None:
                actions.append({"worker": wid, "task": "pick", "orders": [chosen["id"]]})
                used_pick.add(chosen["id"])
    return actions
'''

EDF_SOURCE = '''"""EDF policy: earliest-due orders first with batching.

Observation (obs dict): time, shift_end, horizon, config, workers (present
only, sorted by id), waiting_pick, waiting_pack, stations, counts.
Action: list of {"worker": wid, "task": "pick", "orders": [ids]} (one zone,
batch limits) or {"worker": wid, "task": "pack", "order": oid, "station": sid}.
Flex workers pack when waiting-pack crowds the free stations, else pick.
Keeps working through the overtime window.
"""

def decide(obs):
    config = obs["config"]
    cap_orders = config["max_batch_orders"]
    max_items = config["max_batch_items"]
    ranked_pick = sorted(obs["waiting_pick"], key=lambda d: (d["due"], d["arrival"], d["id"]))
    ranked_pack = sorted(obs["waiting_pack"], key=lambda d: (d["due"], d["picked_at"], d["id"]))
    free_stations = []
    for s in obs["stations"]:
        if s["up"] and not s["busy"]:
            free_stations.append(s)
    free_stations = sorted(free_stations, key=lambda d: d["id"])
    free_stations = sorted(free_stations, key=lambda d: d["speed"], reverse=True)
    idle_workers = []
    for w in obs["workers"]:
        if w["idle"]:
            idle_workers.append(w)
    idle_workers = sorted(idle_workers, key=lambda d: d["id"])
    used_pick = set()
    used_pack = set()
    used_station = set()
    actions = []
    for w in idle_workers:
        n_pack_left = 0
        for o in ranked_pack:
            if o["id"] not in used_pack:
                n_pack_left = n_pack_left + 1
        n_station_left = 0
        for s in free_stations:
            if s["id"] not in used_station:
                n_station_left = n_station_left + 1
        can_pick = w["pick_speed"] > 0
        can_pack = w["pack_speed"] > 0
        if not can_pick and not can_pack:
            continue
        want_pack = False
        if can_pack and not can_pick:
            want_pack = True
        elif can_pick and not can_pack:
            want_pack = False
        else:
            if n_pack_left >= n_station_left:
                want_pack = True
            else:
                want_pack = False
        tries = []
        if want_pack:
            tries = ["pack", "pick"]
        else:
            tries = ["pick", "pack"]
        for kind in tries:
            if kind == "pack" and can_pack:
                lead = None
                for o in ranked_pack:
                    if o["id"] not in used_pack:
                        lead = o
                        break
                if lead is None:
                    continue
                station = None
                for s in free_stations:
                    if s["id"] not in used_station:
                        station = s
                        break
                if station is None:
                    continue
                actions.append({"worker": w["id"], "task": "pack", "order": lead["id"], "station": station["id"]})
                used_pack.add(lead["id"])
                used_station.add(station["id"])
                break
            if kind == "pick" and can_pick:
                lead = None
                for o in ranked_pick:
                    if o["id"] not in used_pick:
                        lead = o
                        break
                if lead is None:
                    continue
                batch = [lead]
                total = lead["n_items"]
                zone = lead["zone"]
                for o in ranked_pick:
                    if o["id"] == lead["id"]:
                        continue
                    if o["id"] in used_pick:
                        continue
                    if o["zone"] != zone:
                        continue
                    if len(batch) >= cap_orders:
                        break
                    if total + o["n_items"] > max_items:
                        continue
                    batch.append(o)
                    total = total + o["n_items"]
                actions.append({"worker": w["id"], "task": "pick", "orders": [b["id"] for b in batch]})
                for b in batch:
                    used_pick.add(b["id"])
                break
    return actions
'''

TEMPLATE_SOURCE = '''"""Template policy: earliest-effective-due first with batching.

Observation: time, shift_end, horizon, config, workers (present, by id),
waiting_pick, waiting_pack, stations, counts. See SPEC 3.6.
Action: {"worker": wid, "task": "pick", "orders": [ids]} (one zone,
batch caps) or {"worker": wid, "task": "pack", "order": oid, "station": sid}.
Tune PARAMS within bounds; keep decide deterministic.
"""

PARAMS = {"express_bonus": 30.0, "batch_max_orders": 3, "batch_due_window": 60.0, "flex_pack_threshold": 1.0, "prefer_fast_station": True, "overtime_slack": -600.0}

def rank_orders(orders, express_bonus):
    # Effective due: express orders look earlier by the bonus.
    def key_of(o):
        base = o["due"]
        if o["priority"] == "express":
            base = base - express_bonus
        return (base, o["due"], o["arrival"], o["id"])
    return sorted(orders, key=key_of)

def build_batch(lead, ranked, batch_max_orders, batch_due_window, max_items, cap_orders):
    # Same-zone batch from lead in rank order, within due window and caps.
    limit = batch_max_orders
    if cap_orders < limit:
        limit = cap_orders
    batch = [lead]
    total = lead["n_items"]
    for o in ranked:
        if o["id"] == lead["id"] or o["zone"] != lead["zone"]:
            continue
        if o["due"] - lead["due"] > batch_due_window:
            continue
        if len(batch) >= limit:
            break
        if total + o["n_items"] > max_items:
            continue
        batch.append(o)
        total = total + o["n_items"]
    return batch

def choose_station(free_stations, prefer_fast):
    # Fastest free station, or lowest id when not preferred.
    if not free_stations:
        return None
    best = free_stations[0]
    for s in free_stations:
        if prefer_fast:
            if s["speed"] > best["speed"]:
                best = s
            elif s["speed"] == best["speed"] and s["id"] < best["id"]:
                best = s
        elif s["id"] < best["id"]:
            best = s
    return best

def assign_workers(obs):
    # Idle workers in id order use the ranked queues.
    cfg = obs["config"]
    time_now = obs["time"]
    shift_end = obs["shift_end"]
    express_bonus = PARAMS["express_bonus"]
    batch_max_orders = PARAMS["batch_max_orders"]
    batch_due_window = PARAMS["batch_due_window"]
    flex_thr = PARAMS["flex_pack_threshold"]
    prefer_fast = PARAMS["prefer_fast_station"]
    slack = PARAMS["overtime_slack"]
    ranked_pick = rank_orders(obs["waiting_pick"], express_bonus)
    ranked_pack = rank_orders(obs["waiting_pack"], express_bonus)
    free_all = [s for s in obs["stations"] if s["up"] and not s["busy"]]
    idle = sorted([w for w in obs["workers"] if w["idle"]], key=lambda d: d["id"])
    used_pick = set()
    used_pack = set()
    used_station = set()
    actions = []
    for w in idle:
        n_pack = sum(1 for o in ranked_pack if o["id"] not in used_pack)
        n_free = sum(1 for s in free_all if s["id"] not in used_station)
        can_pick = w["pick_speed"] > 0
        can_pack = w["pack_speed"] > 0
        if not can_pick and not can_pack:
            continue
        want_pack = can_pack and (not can_pick or n_pack >= flex_thr * n_free)
        tries = ["pack", "pick"] if want_pack else ["pick", "pack"]
        for kind in tries:
            if kind == "pack" and can_pack:
                lead = next((o for o in ranked_pack if o["id"] not in used_pack), None)
                free_now = [s for s in free_all if s["id"] not in used_station]
                if lead is None or not free_now:
                    continue
                station = choose_station(free_now, prefer_fast)
                est = (cfg["pack_base"] + cfg["pack_per_item"] * lead["n_items"]) / (station["speed"] * w["pack_speed"])
                if w["last_role"] == "pick":
                    est = est + cfg["switch_time"]
                if time_now >= shift_end and lead["due"] - (time_now + est) < slack:
                    continue
                actions.append({"worker": w["id"], "task": "pack", "order": lead["id"], "station": station["id"]})
                used_pack.add(lead["id"])
                used_station.add(station["id"])
                break
            if kind == "pick" and can_pick:
                lead = next((o for o in ranked_pick if o["id"] not in used_pick), None)
                if lead is None:
                    continue
                cand = [o for o in ranked_pick if o["id"] not in used_pick]
                batch = build_batch(lead, cand, batch_max_orders, batch_due_window, cfg["max_batch_items"], cfg["max_batch_orders"])
                total = sum(b["n_items"] for b in batch)
                est = (cfg["travel"][lead["zone"]] + cfg["pick_per_item"] * total) / w["pick_speed"]
                if w["last_role"] == "pack":
                    est = est + cfg["switch_time"]
                if time_now >= shift_end:
                    ok = False
                    for b in batch:
                        if b["due"] - (time_now + est) >= slack:
                            ok = True
                            break
                    if not ok:
                        continue
                actions.append({"worker": w["id"], "task": "pick", "orders": [b["id"] for b in batch]})
                for b in batch:
                    used_pick.add(b["id"])
                break
    return actions

def decide(obs):
    # Entry point used by the simulator.
    return assign_workers(obs)
'''


def _params_node(tree: ast.Module):
    """Find the top-level PARAMS assignment node, or None."""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "PARAMS":
                    return node
        if isinstance(node, ast.AnnAssign):
            target = node.target
            if isinstance(target, ast.Name) and target.id == "PARAMS":
                return node
    return None


def get_params(src: str) -> dict:
    """Return the top-level PARAMS dict, or {} when absent."""
    tree = ast.parse(src)
    node = _params_node(tree)
    if node is None:
        return {}
    return ast.literal_eval(node.value)


def _offset(lines: list, lineno: int, col: int) -> int:
    pos = 0
    for i in range(lineno - 1):
        pos += len(lines[i])
    return pos + col


def set_params(src: str, params: dict) -> str:
    """Replace only the PARAMS literal; everything else byte-identical."""
    tree = ast.parse(src)
    node = _params_node(tree)
    if node is None:
        raise ValueError("no top-level PARAMS to replace")
    value = node.value
    lines = src.splitlines(keepends=True)
    start = _offset(lines, value.lineno, value.col_offset)
    end = _offset(lines, value.end_lineno, value.end_col_offset)
    return src[:start] + repr(dict(params)) + src[end:]


def structure_signature(src: str) -> str:
    """AST dump with the PARAMS value replaced by a constant."""
    tree = ast.parse(src)
    node = _params_node(tree)
    if node is not None:
        node.value = ast.Constant(value=0)
        ast.fix_missing_locations(node)
    return ast.dump(tree)


def clip_params(params: dict) -> dict:
    """Clip each known param to its bounds, coercing to the declared kind."""
    out = dict(params)
    for key, (low, high, kind) in PARAM_BOUNDS.items():
        if key not in out:
            continue
        value = out[key]
        if kind == "bool":
            if isinstance(value, bool):
                out[key] = value
            elif isinstance(value, (int, float)):
                out[key] = bool(value)
            else:
                out[key] = True
        elif kind == "int":
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = float(low)
            number = int(round(number))
            if number < low:
                number = low
            if number > high:
                number = high
            out[key] = number
        else:
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = float(low)
            if number < low:
                number = float(low)
            if number > high:
                number = float(high)
            out[key] = float(number)
    return out


def params_in_bounds(params: dict) -> bool:
    """Check that every bounded param is present and within bounds."""
    if set(params.keys()) != set(PARAM_BOUNDS.keys()):
        return False
    for key, (low, high, kind) in PARAM_BOUNDS.items():
        if key not in params:
            return False
        value = params[key]
        if kind == "bool":
            if isinstance(value, bool):
                continue
            if isinstance(value, int) and value in (0, 1):
                continue
            return False
        if kind == "int":
            if isinstance(value, bool):
                return False
            if not isinstance(value, int):
                return False
            if value < low or value > high:
                return False
        else:
            if isinstance(value, bool):
                return False
            if not isinstance(value, (int, float)):
                return False
            if value < low or value > high:
                return False
    return True


PROGRAMS = {"fifo": FIFO_SOURCE, "edf": EDF_SOURCE, "template": TEMPLATE_SOURCE}
