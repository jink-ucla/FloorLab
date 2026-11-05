"""FloorLab suggestions: verified floor improvements (SPEC_FLOORLAB 5).

:func:`suggest` builds fixed candidate edits plus up to ``n_llm`` Meta-model
edits, simulates each on the same day/seed/policy as the base config, and
ranks them by cost per order, then on-time rate.
"""

from __future__ import annotations

import copy
import json
import os
import threading

_LLM_CALLS = 0
_LLM_USD = 0.0
_LLM_LOCK = threading.Lock()
LLM_CALL_CAP = 20
LLM_USD_CAP = 0.50

_EDIT_SCHEMA = (
    "a FloorConfig patch: an object with any of these keys: "
    '{"layout": {"n_blocks"|"n_pack_stations"|"n_aisles"|"bays_per_side"|'
    '"narrow"|"flow"|"depot"|"n_docks"}, '
    '"best_seller_frac": 0..1 or null, '
    '"zones": null or a sorted list of aisle indices where a new zone '
    "starts (e.g. [11, 22] for three picker zones), "
    '"crew": {"pickers"|"packers"|"flex"}, '
    '"policy_params": {"express_bonus"|"batch_max_orders"|"batch_window"|'
    '"route_method_idx"|"flex_pack_threshold"|"replen_slack"|'
    '"overtime_slack"|"prefer_fast_station"}}. '
    "Respond with a JSON array of at most {n} objects "
    '{"patch": {...}, "reason": "one sentence"}.'
)
# NOTE: never .format() this template: it carries literal JSON braces.
# The caller substitutes "{n}" with str.replace (which ignores braces).


class SuggestionList(list):
    """Ranked suggestion rows with the AI-path note attached.

    A plain list for every consumer (JSON serialises as an array); the
    ``llm_note`` attribute tells the UI what the Meta-model path did:
    off (no key / mock), failed (short reason), or "N proposed, M simulated".
    """

    def __init__(self, items=(), llm_note: str = "") -> None:
        super().__init__(items)
        self.llm_note = llm_note


def _short_reason(exc: BaseException, limit: int = 120) -> str:
    """One-line ``ClassName: message`` summary, truncated (never a secret)."""
    text = f"{exc.__class__.__name__}: {exc}".replace("\n", " ").strip()
    return (text[:limit] or exc.__class__.__name__)


def _simulate(source: str, spec: dict, label: str) -> dict:
    """Run one DC day in a subprocess (reuses the Studio runner)."""
    try:
        from opsr.studio.server import _run_dc_payload_in_subprocess

        return _run_dc_payload_in_subprocess(source, spec, label)
    except ImportError:
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent.parent
        worker = (
            "import json, sys\n"
            "def main():\n"
            "    req = json.loads(sys.stdin.read() or '{}')\n"
            "    from opsr.dc.anim import simulate_dc_payload as _sp\n"
            "    payload = _sp(req.get('source', ''), req.get('spec', {}),"
            " req.get('label', ''))\n"
            "    sys.stdout.write(json.dumps({'payload': payload}))\n"
            "main()\n"
        )
        env = {k: v for k, v in os.environ.items()
               if k != "MODEL_API_KEY" and not k.startswith("META_")}
        proc = subprocess.run(
            [sys.executable, "-c", worker],
            input=json.dumps({"source": source, "spec": spec,
                              "label": label}),
            capture_output=True, text=True, timeout=120.0,
            cwd=str(root), env=env)
        if proc.returncode != 0:
            raise RuntimeError(f"DC simulation failed: "
                               f"{(proc.stderr or proc.stdout)[-300:]}")
        return json.loads(proc.stdout)["payload"]


def _run_floor(config: dict) -> tuple[dict, dict, str]:
    """Validate, simulate and analyse one FloorConfig."""
    from opsr.lab import analysis as lab_analysis
    from opsr.lab import config as lab_config

    norm = lab_config.validate_config(config)
    params = dict(norm.get("policy_params", {}) or {})
    norm_noparams = copy.deepcopy(norm)
    norm_noparams["policy_params"] = {}
    spec = lab_config.to_spec({k: v for k, v in norm_noparams.items()
                               if not k.startswith("_")})
    source, label = lab_config.resolve_policy(norm["policy"], params or None)
    payload = _simulate(source, spec, label)
    return payload, lab_analysis.analyse(payload), label


def fixed_candidates(config: dict) -> list[dict]:
    """Deterministic candidate edits for a base config (simulated later)."""
    from opsr.lab import config as lab_config

    norm = lab_config.validate_config(config)
    cands: list[dict] = []

    def _add(patch: dict, reason: str, kind: str, title: str) -> None:
        try:
            lab_config.apply_patch({k: v for k, v in norm.items()
                                    if not k.startswith("_")}, patch)
        except ValueError:
            return
        cands.append({"edit": patch, "reason": reason, "origin": "fixed",
                      "kind": kind, "title": title})

    for frac in (0.1, 0.25, 0.5):
        if norm["best_seller_frac"] != frac:
            _add({"best_seller_frac": frac},
                 f"Keep the {frac * 100:.0f} % most-wanted items closest "
                 f"to the depot so short trips cover most items.",
                 "best-seller area",
                 f"Best-seller area: {frac * 100:.0f} % of slots")
    layout = norm["layout"]
    if layout["n_blocks"] < 3:
        _add({"layout": {"n_blocks": layout["n_blocks"] + 1}},
             "One more cross-aisle shortens walking between far aisles.",
             "layout", "Add a cross-aisle")
    if layout["n_pack_stations"] < 8:
        _add({"layout": {"n_pack_stations": layout["n_pack_stations"] + 1}},
             "One more packing station so picked orders wait less for packing.",
             "layout", "Add a packing station")
    crew = norm["crew"]
    if crew["pickers"] >= 1 and crew["packers"] < 12:
        _add({"crew": {"pickers": crew["pickers"] - 1,
                       "packers": crew["packers"] + 1}},
             "Move one picker to packing to clear the pack queue faster.",
             "crew", "Move 1 picker to packing")
    if crew["pickers"] >= 2 and crew["packers"] < 11:
        _add({"crew": {"pickers": crew["pickers"] - 2,
                       "packers": crew["packers"] + 2}},
             "Move two pickers to packing when packing is the bottleneck.",
             "crew", "Move 2 pickers to packing")
    if crew["flex"] < 8:
        _add({"crew": {"flex": crew["flex"] + 1}},
             "One more flex worker to cover picking, packing and restocking.",
             "crew", "Add 1 flex worker")
    _add_zone_candidates(norm, _add)
    policy = norm["policy"].strip().lower()
    if policy in ("template", "ai") or policy.startswith("ai_gen:"):
        try:
            source, _ = lab_config.resolve_policy(norm["policy"])
        except ValueError:
            source = ""
        if "route_method_idx" in source:
            from opsr.lab import rules as lab_rules

            cur = lab_rules._params_of(source).get("route_method_idx", 3)
            try:
                cur = int(cur)
            except (TypeError, ValueError):
                cur = 3
            nxt = (cur + 1) % 5
            names = ("s_shape", "return", "largest_gap", "combined", "nn2opt")
            _add({"policy_params": {"route_method_idx": nxt}},
                 f"Try the {names[nxt]} walking route instead of "
                 f"{names[cur]}.",
                 "rule setting",
                 f"Rule setting: {names[nxt]} walking route")
        if "batch_max_orders" in source:
            from opsr.lab import rules as lab_rules

            cur = lab_rules._params_of(source).get("batch_max_orders", 6)
            try:
                cur = int(cur)
            except (TypeError, ValueError):
                cur = 6
            alt = min(8, cur + 2) if cur < 8 else max(1, cur - 2)
            if alt != cur:
                _add({"policy_params": {"batch_max_orders": alt}},
                     f"Try carts of up to {alt} orders instead of {cur} to "
                     f"trade fewer trips against faster tours.",
                     "rule setting",
                     f"Rule setting: carts of up to {alt} orders")
    return cands


def _add_zone_candidates(norm: dict, _add) -> None:
    """Picker-zone candidates: 2 and 3 equal zones, or boundary nudges."""
    from opsr.dc.scenarios import equal_zones

    n_aisles = int(norm["layout"]["n_aisles"])
    zones = norm.get("zones")
    if zones is None:
        for k in (2, 3):
            bounds = equal_zones(n_aisles, k)
            if bounds:
                _add({"zones": bounds},
                     f"Split the aisles into {k} picker zones {bounds} so "
                     f"tours stay short and pickers stop crossing the floor.",
                     "zones", f"Split the floor into {k} picker zones")
        return
    for i, bound in enumerate(zones):
        for delta in (-2, 2):
            moved = int(bound) + delta
            if not 1 <= moved < n_aisles:
                continue
            new = list(zones)
            new[i] = moved
            new = sorted(new)
            if len(set(new)) != len(new) or new == list(zones):
                continue
            _add({"zones": new},
                 f"Move zone boundary {bound} to aisle {moved} to balance "
                 f"the workload across zones.",
                 "zones", f"Move zone boundary {bound} to aisle {moved}")


def _infer_kind_title(patch: dict, base: dict | None = None
                    ) -> tuple[str, str]:
    """Kind + plain title for a patch (LLM proposals set no title)."""
    base = base or {}
    if "zones" in patch:
        zones = patch["zones"]
        if zones is None:
            return "zones", "Remove picker zones"
        try:
            return "zones", f"Split the floor into {len(zones) + 1} picker zones"
        except TypeError:
            return "zones", "Change the picker zones"
    if "crew" in patch and isinstance(patch["crew"], dict):
        want = patch["crew"]
        have = base.get("crew", {}) if isinstance(base, dict) else {}
        try:
            dpick = int(want.get("pickers", have.get("pickers"))) - int(
                have.get("pickers"))
            dpack = int(want.get("packers", have.get("packers"))) - int(
                have.get("packers"))
            dflex = int(want.get("flex", have.get("flex"))) - int(
                have.get("flex"))
        except (TypeError, ValueError, AttributeError):
            return "crew", "Change the crew mix"
        if dpick == -1 and dpack == 1 and dflex == 0:
            return "crew", "Move 1 picker to packing"
        if dpick == -2 and dpack == 2 and dflex == 0:
            return "crew", "Move 2 pickers to packing"
        if dpick == 0 and dpack == 0 and dflex == 1:
            return "crew", "Add 1 flex worker"
        if dpick == 0 and dpack == 0 and dflex > 1:
            return "crew", f"Add {dflex} flex workers"
        return "crew", "Change the crew mix"
    if "best_seller_frac" in patch:
        frac = patch["best_seller_frac"]
        if frac is None:
            return "best-seller area", "Best-seller area: off"
        try:
            return ("best-seller area",
                    f"Best-seller area: {float(frac) * 100:.0f} % of slots")
        except (TypeError, ValueError):
            return "best-seller area", "Change the best-seller area"
    if "layout" in patch and isinstance(patch["layout"], dict):
        lay = patch["layout"]
        if set(lay) == {"n_blocks"}:
            return "layout", "Add a cross-aisle"
        if set(lay) == {"n_pack_stations"}:
            return "layout", "Add a packing station"
        return "layout", "Change the layout"
    if "policy_params" in patch and isinstance(patch["policy_params"],
                                               dict):
        params = patch["policy_params"]
        if set(params) == {"batch_max_orders"}:
            return ("rule setting", "Rule setting: carts of up to "
                    f"{params['batch_max_orders']} orders")
        if set(params) == {"route_method_idx"}:
            names = ("s_shape", "return", "largest_gap", "combined",
                     "nn2opt")
            try:
                name = names[int(params["route_method_idx"])]
            except (TypeError, ValueError, IndexError):
                name = "another"
            return "rule setting", f"Rule setting: {name} walking route"
        return "rule setting", "Rule setting: change a rule setting"
    return "rule setting", "Change a rule setting"


def _llm_candidates(config: dict, base_totals: dict, n_llm: int,
                    llm) -> tuple[list[dict], str, int | None]:
    """Ask the Meta model for edits; never raises.

    Returns ``(candidates, note, n_proposed)`` where ``n_proposed`` is the
    number of raw proposals parsed from the model reply (None when the model
    was never asked) and ``note`` is the ``llm_note`` string for the job
    result — except on success, where the note is finalised by :func:`suggest`
    once the proposals have been simulated ("" here).
    """
    from opsr.lab import config as lab_config

    if n_llm <= 0:
        return [], "AI ideas: off (not requested)", None
    if llm == "mock":
        return [], "AI ideas: off (mock)", None
    if llm is None and not os.environ.get("MODEL_API_KEY"):
        return [], "AI ideas: off (no MODEL_API_KEY)", None
    try:
        with _LLM_LOCK:
            calls, spent = _LLM_CALLS, _LLM_USD
        if calls >= LLM_CALL_CAP or spent >= LLM_USD_CAP:
            return [], "AI ideas failed: LLM budget spent", None
        if llm is None or llm == "meta":
            from opsr.search.llm import MetaChatClient

            client = MetaChatClient(model="muse-spark-1.3",
                                    max_usd=LLM_USD_CAP)
        else:
            client = llm
        system = ("You tune a warehouse floor. Propose small FloorConfig "
                  "patches that lower cost per order without hurting "
                  "on-time rate.")
        user = ("Base day KPIs: " + json.dumps(base_totals, sort_keys=True)
                + "\nAllowed edit schema: "
                + _EDIT_SCHEMA.replace("{n}", str(max(1, min(n_llm, 5)))))
        result = client.complete(system, user)
        with _LLM_LOCK:
            globals()["_LLM_CALLS"] += 1
            try:
                globals()["_LLM_USD"] += float(
                    getattr(result, "usd", 0.0) or 0.0)
            except (TypeError, ValueError):
                pass
        if getattr(result, "error", None):
            reason = str(getattr(result, "error") or "")[:120]
            return [], f"AI ideas failed: {reason}", None
        proposals = _parse_proposals(getattr(result, "text", "") or "")
        out: list[dict] = []
        for item in proposals[:max(0, n_llm)]:
            patch = item.get("patch")
            reason = str(item.get("reason", "")).strip()
            if not isinstance(patch, dict) or not reason:
                continue
            try:
                lab_config.apply_patch({k: v for k, v in config.items()
                                        if not k.startswith("_")}, patch)
            except ValueError:
                continue
            kind, title = _infer_kind_title(patch, config)
            out.append({"edit": patch, "reason": reason[:300],
                        "origin": "llm", "kind": kind, "title": title})
        return out, "", len(proposals)
    except Exception as exc:  # the AI path must never break a suggest job
        return [], f"AI ideas failed: {_short_reason(exc)}", None


def _parse_proposals(text: str) -> list[dict]:
    """Extract a JSON array of {patch, reason} from model text."""
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(text[start:end + 1])
    except ValueError:
        return []
    return [item for item in items if isinstance(item, dict)]


def _score_candidate(base: dict, edit: dict, reason: str, origin: str,
                     kind: str | None = None, title: str | None = None
                     ) -> dict | None:
    """Simulate one candidate; None when it fails to simulate."""
    from opsr.lab import config as lab_config

    if kind is None or title is None:
        inferred_kind, inferred_title = _infer_kind_title(
            edit, {k: v for k, v in base.items() if not k.startswith("_")})
        kind = kind or inferred_kind
        title = title or inferred_title

    try:
        merged = lab_config.apply_patch(base, edit)
        payload, analysis, _label = _run_floor(merged)
    except Exception:
        return None
    totals = analysis["totals"]
    deltas = {
        "cost_per_order": totals["cost_per_order"] - base["__totals"]
        ["cost_per_order"],
        "on_time_rate": totals["on_time_rate"] - base["__totals"]
        ["on_time_rate"],
        "walking_km": totals["walking_km"] - base["__totals"]["walking_km"],
        "late_orders": ((totals["n_late"] + totals["n_unshipped"])
                        - (base["__totals"]["n_late"]
                           + base["__totals"]["n_unshipped"])),
    }
    verified = bool(deltas["cost_per_order"] < 0
                    and deltas["on_time_rate"] >= -1e-9)
    return {"edit": edit, "reason": reason, "origin": origin,
            "kind": kind, "title": title,
            "kpis": {"cost_per_order": totals["cost_per_order"],
                     "on_time_rate": totals["on_time_rate"],
                     "walking_km": totals["walking_km"],
                     "n_late": totals["n_late"],
                     "n_unshipped": totals["n_unshipped"],
                     "lines_per_picker_hour":
                         totals["lines_per_picker_hour"]},
            "deltas": deltas, "verified": verified}


def suggest(config: dict, n_llm: int = 3, llm=None,
            progress_cb=None) -> SuggestionList:
    """Simulate candidate floor edits and rank them (best first).

    Ranked by cost per order, then on-time rate. ``llm="mock"`` (or no
    ``MODEL_API_KEY``) runs only the fixed candidates; otherwise up to
    ``n_llm`` Meta-model edits are proposed and simulated like the rest.
    At most 20 LLM calls and $0.50 per server process. The AI path can never
    break the job: any exception in it is caught, the fixed candidates still
    run, and the returned list carries ``llm_note`` ("AI ideas: off ...",
    "AI ideas failed: <reason>" or "AI ideas: N proposed, M simulated").
    """
    import concurrent.futures

    from opsr.lab import analysis as lab_analysis
    from opsr.lab import config as lab_config

    norm = lab_config.validate_config(config)
    base_clean = {k: v for k, v in norm.items() if not k.startswith("_")}
    _payload, base_analysis, _label = _run_floor(base_clean)
    base_totals = base_analysis["totals"]
    base = dict(base_clean)
    base["__totals"] = base_totals
    jobs = fixed_candidates(base_clean)
    try:
        llm_jobs, llm_note, n_proposed = _llm_candidates(
            base_clean, {k: base_totals[k] for k in
                         ("cost_per_order", "on_time_rate", "walking_km",
                          "n_late", "n_unshipped")}, n_llm, llm)
    except Exception as exc:  # defence in depth: AI never breaks suggest
        llm_jobs, llm_note, n_proposed = (
            [], f"AI ideas failed: {_short_reason(exc)}", None)
    jobs += llm_jobs
    results: list[dict] = []
    total = max(1, len(jobs))

    def _one(job: dict) -> dict | None:
        return _score_candidate(base, job["edit"], job["reason"],
                                job["origin"], job.get("kind"),
                                job.get("title"))

    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(4, max(1, len(jobs)))) as pool:
        futs = [pool.submit(_one, job) for job in jobs]
        for i, fut in enumerate(futs):
            try:
                scored = fut.result()
            except Exception:
                scored = None
            if scored is not None:
                results.append(scored)
            if progress_cb is not None:
                try:
                    progress_cb((i + 1) / total)
                except Exception:
                    pass
    results.sort(key=lambda r: (r["kpis"]["cost_per_order"],
                                -r["kpis"]["on_time_rate"]))
    if n_proposed is not None and not llm_note:
        n_simulated = sum(1 for r in results if r.get("origin") == "llm")
        llm_note = (f"AI ideas: {n_proposed} proposed, "
                    f"{n_simulated} simulated")
    void = lab_analysis  # keep the analysis import referenced
    assert void is not None
    return SuggestionList(results,
                          llm_note or "AI ideas: off (no MODEL_API_KEY)")


def llm_budget() -> dict:
    """Process-wide LLM spend for suggestions (calls and USD)."""
    with _LLM_LOCK:
        return {"calls": _LLM_CALLS, "usd": _LLM_USD,
                "call_cap": LLM_CALL_CAP, "usd_cap": LLM_USD_CAP}
