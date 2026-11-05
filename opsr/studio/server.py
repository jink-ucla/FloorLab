"""HTTP server for the FloorLab studio.

Single-page app backed by a small JSON API. Standard library only; results
under ``results/`` are served read-only. Simulations run in subprocesses via
``opsr.search.worker`` so policy code never executes in the server process.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
ASSETS_DIR = ROOT / "opsr" / "replay" / "assets"
RESULTS_DIR = ROOT / "results"

SIM_TIMEOUT_S = 60.0

# DC (v2) directories. Module-level globals (not default args) so tests may
# point them at a temporary dir with monkeypatch.
DC_SIM_TIMEOUT_S = 120.0
DC_PLAYBOOKS_DIR = RESULTS_DIR / "playbooks"
DC_REHEARSAL_DIR = RESULTS_DIR / "rehearsal"
DC_DC_MAIN_DIR = RESULTS_DIR / "dc_main"
DC_SITE_PROFILE_PATH = ROOT / "data" / "processed" / "site_profile_online_retail.json"
DC_VALIDATION_PATH = ROOT / "data" / "processed" / "site_profile_online_retail_validation.json"

_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
_SEED_RE = re.compile(r"^seed\d+$")
_PNG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*\.png$")

# Identical POST /api/simulate bodies share one cached result.
_SIM_CACHE: dict[str, dict] = {}
_SIM_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Animation payload (UI_SPEC section 2)
# ---------------------------------------------------------------------------
# Single payload builder: the Studio reuses :mod:`opsr.replay.anim` so the
# app and the replay pages share one implementation. Imports are lazy so a
# half-written anim module can never break a server import, and the payload
# itself is built inside the isolated simulation subprocess
# (``_run_payload_in_subprocess`` below), never in the server process.


def build_payload(trace: dict, label: str, source: str | None = None) -> dict:
    """Build an animation payload via :mod:`opsr.replay.anim`."""
    from opsr.replay.anim import build_payload as _anim_build_payload

    return _anim_build_payload(trace, label, source)


def simulate_payload(program_source: str, spec: dict, label: str = "") -> dict:
    """Simulate one program via :mod:`opsr.replay.anim` (in-process helper)."""
    from opsr.replay.anim import simulate_payload as _anim_simulate_payload

    return _anim_simulate_payload(program_source, spec, label or "")


# ---------------------------------------------------------------------------
# Policy catalogue
# ---------------------------------------------------------------------------

def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _best_dev_reward(method_dir: Path, seed: str) -> float | None:
    search = _read_json(method_dir / seed / "search.json")
    if isinstance(search, dict) and isinstance(search.get("best_dev_reward"), (int, float)):
        return float(search["best_dev_reward"])
    return None


def list_policies() -> list[dict]:
    """Baselines, best evolved programs of run ``main``, and the demo revision."""
    from opsr.policy.programs import PROGRAMS

    policies: list[dict] = []
    main_dir = RESULTS_DIR / "main"
    base_labels = {"fifo": "FIFO (baseline)", "edf": "EDF (heuristic baseline)",
                   "template": "Template (LLM start point)"}
    for pid in ("fifo", "edf", "template"):
        policies.append({
            "id": pid,
            "label": base_labels[pid],
            "kind": "baseline",
            "dev_reward": _best_dev_reward(main_dir / pid, "seed0"),
            "method": pid,
            "seed": "seed0",
        })
    evolved: list[dict] = []
    if main_dir.is_dir():
        for method_dir in sorted(main_dir.iterdir(), key=lambda p: p.name):
            if not method_dir.is_dir() or method_dir.name in ("plots",):
                continue
            for seed_dir in sorted(method_dir.iterdir(), key=lambda p: p.name):
                if not seed_dir.is_dir() or not _SEED_RE.match(seed_dir.name):
                    continue
                if not (seed_dir / "best_program.py").is_file():
                    continue
                evolved.append({
                    "id": f"main/{method_dir.name}/{seed_dir.name}",
                    "label": f"{method_dir.name} {seed_dir.name} (best)",
                    "kind": "evolved",
                    "dev_reward": _best_dev_reward(method_dir, seed_dir.name),
                    "method": method_dir.name,
                    "seed": seed_dir.name,
                })
    evolved.sort(key=lambda p: -(p["dev_reward"] or -1.0))
    policies.extend(evolved)
    demo_prog = RESULTS_DIR / "demo" / "revised_program.py"
    if demo_prog.is_file():
        reward = None
        summary = _read_json(RESULTS_DIR / "demo" / "summary.json")
        if isinstance(summary, dict):
            rev = summary.get("revised_removal") or {}
            if isinstance(rev.get("reward"), (int, float)):
                reward = float(rev["reward"])
        policies.append({
            "id": "demo/revised",
            "label": "Demo revised (S1 removed)",
            "kind": "demo",
            "dev_reward": reward,
            "method": "llm_iterative",
            "seed": None,
        })
    void = PROGRAMS  # keep the baseline import used even if unused below
    assert void is not None
    return policies


def resolve_policy_source(pid: str) -> tuple[str, str]:
    """Return (source, label) for a policy id; raise ValueError when unknown."""
    from opsr.policy.programs import PROGRAMS

    if pid in PROGRAMS:
        labels = {"fifo": "FIFO", "edf": "EDF", "template": "Template"}
        return PROGRAMS[pid], labels[pid]
    parts = pid.split("/")
    if len(parts) == 3 and parts[0] == "main":
        _, method, seed = parts
        if not _NAME_RE.match(method) or not _SEED_RE.match(seed):
            raise ValueError(f"unknown policy: {pid!r}")
        path = _safe_results_path("main", method, seed, "best_program.py")
        if path is None:
            raise ValueError(f"unknown policy: {pid!r}")
        try:
            src = path.read_text(encoding="utf-8")
        except OSError:
            raise ValueError(f"unknown policy: {pid!r}")
        return src, f"{method} {seed}"
    if pid == "demo/revised":
        path = _safe_results_path("demo", "revised_program.py")
        if path is None:
            raise ValueError(f"unknown policy: {pid!r}")
        return path.read_text(encoding="utf-8"), "Demo revised"
    if pid.startswith("cand:"):
        # Any search candidate, e.g. cand:main/llm_iterative/seed0/7, so the
        # Evolution tab can race a candidate against its parent.
        rest = pid[len("cand:"):].split("/")
        if len(rest) != 4:
            raise ValueError(f"unknown policy: {pid!r}")
        run, method, seed, idx = rest
        if (not _NAME_RE.match(run) or not _NAME_RE.match(method)
                or not _SEED_RE.match(seed) or not idx.isdigit()):
            raise ValueError(f"unknown policy: {pid!r}")
        path = _safe_results_path(run, method, seed, "candidates.jsonl")
        if path is None:
            raise ValueError(f"unknown policy: {pid!r}")
        want = int(idx)
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("idx") == want:
                    src = rec.get("source")
                    if isinstance(src, str) and src:
                        return src, f"{method} {seed} #{want}"
                    raise ValueError(f"candidate #{want} has no source")
        except OSError:
            raise ValueError(f"unknown policy: {pid!r}")
        raise ValueError(f"unknown policy: {pid!r}")
    raise ValueError(f"unknown policy: {pid!r}")
def _safe_results_path(*parts: str) -> Path | None:
    """Resolve under results/; None when missing or escaping (traversal)."""
    base = RESULTS_DIR.resolve()
    try:
        path = (base.joinpath(*parts)).resolve()
    except (OSError, ValueError):
        return None
    try:
        path.relative_to(base)
    except ValueError:
        return None
    if not path.is_file():
        return None
    return path


def _valid_name(value) -> bool:
    return isinstance(value, str) and bool(_NAME_RE.match(value))


def _is_within(path: Path, base: Path) -> bool:
    """True when path resolves inside base (traversal guard)."""
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Scenario validation and subprocess simulation
# ---------------------------------------------------------------------------

def build_spec_dict(scenario: dict) -> dict:
    """Validate the UI_SPEC-5 scenario object; return a ScenarioSpec dict."""
    from opsr.sim.scenarios import BASE, FAMILIES

    if not isinstance(scenario, dict):
        raise ValueError("scenario must be an object")
    family = scenario.get("family", "base")
    if family not in FAMILIES:
        raise ValueError(f"unknown family: {family!r}")
    seed = scenario.get("seed", 103)
    if isinstance(seed, bool) or not isinstance(seed, int) or not (0 <= seed <= 99999):
        raise ValueError("seed must be an integer 0..99999")
    demand = scenario.get("demand", 1.0)
    if isinstance(demand, bool) or not isinstance(demand, (int, float)):
        raise ValueError("demand must be a number")
    demand = float(demand)
    if not 0.6 <= demand <= 1.4:
        raise ValueError("demand must be within 0.6..1.4")
    remove = scenario.get("remove_stations", [])
    absent = scenario.get("absent_workers", [])
    if not isinstance(remove, list) or not isinstance(absent, list):
        raise ValueError("remove_stations and absent_workers must be lists")
    stations = [s[0] for s in BASE["stations"]]
    workers = [w[0] for w in BASE["workers"]]
    for s in remove:
        if s not in stations:
            raise ValueError(f"unknown station: {s!r}")
    for w in absent:
        if w not in workers:
            raise ValueError(f"unknown worker: {w!r}")
    if len(set(remove)) != len(remove) or len(set(absent)) != len(absent):
        raise ValueError("duplicate stations or workers")
    overrides: dict = {}
    if demand != 1.0:
        overrides["base_rate"] = round(float(BASE["base_rate"]) * demand, 6)
    if remove:
        overrides["remove_stations"] = sorted(remove)
    if absent:
        overrides["absent_workers"] = sorted(absent)
    return {"family": family, "seed": seed, "overrides": overrides}


_PAYLOAD_WORKER_CODE = (
    "import json, sys\n"
    "def main():\n"
    "    try:\n"
    "        req = json.loads(sys.stdin.read() or '{}')\n"
    "    except Exception as exc:\n"
    "        sys.stdout.write(json.dumps({'error': 'payload worker bad input: %s' % exc}))\n"
    "        return\n"
    "    try:\n"
    "        from opsr.replay.anim import simulate_payload as _sp\n"
    "        payload = _sp(req.get('source', ''), req.get('spec', {}), req.get('label', ''))\n"
    "        sys.stdout.write(json.dumps({'payload': payload}))\n"
    "    except Exception as exc:\n"
    "        sys.stdout.write(json.dumps({'error': 'payload worker failed: %s' % exc}))\n"
    "main()\n"
)


def _run_payload_in_subprocess(source: str, spec: dict, label: str) -> dict:
    """Simulate one policy in a child process; return the animation payload.

    The child runs :func:`opsr.replay.anim.simulate_payload`, so policy code
    never executes in the server process and there is exactly one payload
    implementation.
    """
    env = {k: v for k, v in __import__("os").environ.items()
           if k != "MODEL_API_KEY" and not k.startswith("META_")}
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _PAYLOAD_WORKER_CODE],
            input=json.dumps({"source": source, "spec": spec, "label": label}),
            capture_output=True, text=True, timeout=SIM_TIMEOUT_S,
            cwd=str(ROOT), env=env,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"simulation timed out after {SIM_TIMEOUT_S}s")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-300:]
        raise RuntimeError(f"simulation failed: {tail or 'exit ' + str(proc.returncode)}")
    try:
        obj = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError("simulation failed: bad worker output")
    if isinstance(obj, dict) and "error" in obj and "payload" not in obj:
        raise RuntimeError(f"simulation failed: {obj.get('error')}")
    payload = obj.get("payload") if isinstance(obj, dict) else None
    if not isinstance(payload, dict):
        raise RuntimeError("simulation failed: no payload returned")
    return payload


def simulate_request(scenario: dict, policy_ids: list[str]) -> tuple[list[dict], bool]:
    """Validate, run (with caching) and return (payloads, cached)."""
    if not isinstance(policy_ids, list) or not 1 <= len(policy_ids) <= 3:
        raise ValueError("policies must be a list of 1..3 policy ids")
    if len(set(policy_ids)) != len(policy_ids):
        raise ValueError("duplicate policies")
    spec = build_spec_dict(scenario)
    key = hashlib.sha256(
        json.dumps({"scenario": spec, "policies": policy_ids},
                   sort_keys=True).encode("utf-8")).hexdigest()
    with _SIM_LOCK:
        hit = _SIM_CACHE.get(key)
    if hit is not None:
        return [dict(p) for p in hit["payloads"]], True
    sources_labels = [resolve_policy_source(pid) for pid in policy_ids]
    name = f"{spec['family']}:{spec['seed']}" + ("+" if spec["overrides"] else "")
    payloads: list[dict | None] = [None] * len(sources_labels)
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(3, len(sources_labels))) as pool:
        futs = {pool.submit(_run_payload_in_subprocess, src, spec, label): i
                for i, (src, label) in enumerate(sources_labels)}
        for fut in concurrent.futures.as_completed(futs):
            payloads[futs[fut]] = fut.result()
    assert all(p is not None for p in payloads)
    for p in payloads:
        assert isinstance(p, dict)
        p["scenario"] = name
    with _SIM_LOCK:
        _SIM_CACHE[key] = {"payloads": [dict(p) for p in payloads]}
    return payloads, False


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------

_MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json",
         ".png": "image/png"}


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "OpsStudio/1"

    def log_message(self, fmt, *args):  # keep test output clean
        pass

    def _send_json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, indent=1).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, mime: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json({"error": "not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        # the browser asks again on every load, so an updated page or script shows without a hard refresh
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self, limit: int = 1_000_000):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > limit:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    # -- GET ---------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: C901 - routing table
        path = urlsplit(self.path).path
        if path == "/" or path == "/index.html":
            self._send_file(STATIC_DIR / "index.html", _MIME[".html"])
        elif path == "/app.js":
            self._send_file(STATIC_DIR / "app.js", _MIME[".js"])
        elif path == "/app.css":
            self._send_file(STATIC_DIR / "app.css", _MIME[".css"])
        elif path == "/lab.js":
            self._send_file(STATIC_DIR / "lab.js", _MIME[".js"])
        elif path == "/lab.css":
            self._send_file(STATIC_DIR / "lab.css", _MIME[".css"])
        elif path == "/assets/floor.js":
            self._send_file(ASSETS_DIR / "floor.js", _MIME[".js"])
        elif path == "/assets/floor.css":
            self._send_file(ASSETS_DIR / "floor.css", _MIME[".css"])
        elif path == "/assets/dc_floor.js":
            self._send_file(ASSETS_DIR / "dc_floor.js", _MIME[".js"])
        elif path == "/assets/dc_floor.css":
            self._send_file(ASSETS_DIR / "dc_floor.css", _MIME[".css"])
        elif path == "/api/meta":
            self._handle_meta()
        elif path == "/api/policies":
            self._handle_policies()
        elif path == "/api/dc/meta":
            self._handle_dc_meta()
        elif path == "/api/dc/policies":
            self._handle_dc_policies()
        elif path == "/api/dc/rehearsals/latest":
            self._handle_dc_rehearsal_latest()
        elif path.startswith("/api/dc/rehearse/"):
            self._handle_dc_rehearse_job(path)
        elif path == "/api/dc/playbooks":
            self._handle_dc_playbooks()
        elif path.startswith("/api/dc/playbooks/diff"):
            self._handle_dc_playbook_diff(path)
        elif path == "/api/dc/data":
            self._handle_dc_data()
        elif path == "/api/lab/presets":
            self._handle_lab_presets()
        elif path.startswith("/api/lab/run/"):
            self._handle_lab_run_job(path)
        elif path.startswith("/api/lab/suggest/"):
            self._handle_lab_suggest_job(path)
        elif path == "/api/runs":
            self._handle_runs()
        elif path.startswith("/api/run/"):
            self._handle_run(path)
        elif path.startswith("/api/source/"):
            self._handle_source(path)
        elif path.startswith("/api/results/"):
            self._handle_results_api(path)
        elif path.startswith("/results/"):
            self._handle_results_file(path)
        elif path.startswith(("/api/v4/", "/owner/", "/assets/story_")):
            from opsr.studio import v4_routes
            v4_routes.dispatch(self, "GET", path)
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/dc/simulate":
            body = self._read_json_body()
            if not isinstance(body, dict):
                self._send_json({"error": "body must be a JSON object"}, 400)
                return
            try:
                payloads, cached = dc_simulate_request(
                    body.get("scenario", {}), body.get("policies", []))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
                return
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, 500)
                return
            except Exception as exc:  # defensive: never leak a traceback
                self._send_json(
                    {"error": f"simulation failed: {exc.__class__.__name__}"}, 500)
                return
            self._send_json({"payloads": payloads, "cached": cached})
        elif path == "/api/dc/rehearse":
            body = self._read_json_body()
            if not isinstance(body, dict):
                self._send_json({"error": "body must be a JSON object"}, 400)
                return
            try:
                job_id = dc_start_rehearsal(body)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
                return
            except Exception as exc:
                self._send_json(
                    {"error": f"cannot start rehearsal: {exc.__class__.__name__}"}, 500)
                return
            self._send_json({"job_id": job_id, "status": "running"})
        elif path == "/api/dc/playbooks/decision":
            body = self._read_json_body()
            if not isinstance(body, dict):
                self._send_json({"error": "body must be a JSON object"}, 400)
                return
            try:
                approval = dc_decide_playbook(
                    body.get("family", ""), body.get("action", ""),
                    body.get("by", ""), body.get("note", ""))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
                return
            except FileNotFoundError as exc:
                self._send_json({"error": str(exc)}, 404)
                return
            except Exception as exc:
                self._send_json(
                    {"error": f"decision failed: {exc.__class__.__name__}"}, 500)
                return
            self._send_json({"approval": approval})
        elif path == "/api/simulate":
            body = self._read_json_body()
            if not isinstance(body, dict):
                self._send_json({"error": "body must be a JSON object"}, 400)
                return
            try:
                payloads, cached = simulate_request(
                    body.get("scenario", {}), body.get("policies", []))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
                return
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, 500)
                return
            except Exception as exc:  # defensive: never leak a traceback
                self._send_json(
                    {"error": f"simulation failed: {exc.__class__.__name__}"}, 500)
                return
            self._send_json({"payloads": payloads, "cached": cached})
        elif path == "/api/lab/run":
            body = self._read_json_body()
            if not isinstance(body, dict):
                self._send_json({"error": "body must be a JSON object"}, 400)
                return
            try:
                job_id = lab_start_run(body.get("a", {}), body.get("b", {}))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
                return
            except Exception as exc:
                self._send_json(
                    {"error": f"cannot start lab run: {exc.__class__.__name__}"},
                    500)
                return
            self._send_json({"job": job_id})
        elif path == "/api/lab/suggest":
            body = self._read_json_body()
            if not isinstance(body, dict):
                self._send_json({"error": "body must be a JSON object"}, 400)
                return
            try:
                job_id = lab_start_suggest(body.get("config", {}),
                                           body.get("n_llm", 3),
                                           body.get("llm", None))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
                return
            except Exception as exc:
                self._send_json(
                    {"error": f"cannot start suggest: {exc.__class__.__name__}"},
                    500)
                return
            self._send_json({"job": job_id})
        elif path == "/api/lab/geometry":
            body = self._read_json_body()
            if not isinstance(body, dict):
                self._send_json({"error": "body must be a JSON object"}, 400)
                return
            try:
                self._send_json(lab_geometry(
                    body.get("layout", {}),
                    body.get("best_seller_frac", None),
                    body.get("zones", None),
                    body.get("crew", None)))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, 400)
                return
            except Exception as exc:
                self._send_json(
                    {"error": f"geometry failed: {exc.__class__.__name__}"},
                    500)
                return
        elif path.startswith(("/api/v4/", "/owner/", "/assets/story_")):
            from opsr.studio import v4_routes
            v4_routes.dispatch(self, "POST", path)
        else:
            self._send_json({"error": "not found"}, 404)

    # -- API handlers -------------------------------------------------------
    def _handle_meta(self) -> None:
        from opsr.sim.scenarios import BASE, FAMILIES, SETS
        self._send_json({
            "families": sorted(FAMILIES),
            "sets": {name: [f"{s.family}:{s.seed}" for s in specs]
                     for name, specs in SETS.items()},
            "workers": [{"id": w, "pick_speed": p, "pack_speed": q}
                        for (w, p, q) in BASE["workers"]],
            "stations": [{"id": s, "speed": v} for (s, v) in BASE["stations"]],
            "base_rate": BASE["base_rate"],
            "defaults": {
                "shift_len": BASE["shift_len"], "arrival_end": BASE["arrival_end"],
                "horizon": BASE["horizon"], "demand": 1.0,
                "scenario": {"family": "surge", "seed": 103},
                "policies": ["template", "main/llm_iterative/seed0"],
            },
        })

    def _handle_policies(self) -> None:
        try:
            policies = list_policies()
        except Exception as exc:  # defensive
            self._send_json({"error": f"cannot list policies: {exc}"}, 500)
            return
        self._send_json({"policies": policies})

    # -- DC (v2) handlers --------------------------------------------------
    def _handle_dc_meta(self) -> None:
        try:
            self._send_json(dc_meta())
        except Exception as exc:
            self._send_json({"error": f"cannot build DC meta: {exc}"}, 500)

    def _handle_dc_policies(self) -> None:
        try:
            self._send_json({"policies": list_dc_policies()})
        except Exception as exc:
            self._send_json({"error": f"cannot list DC policies: {exc}"}, 500)

    def _handle_dc_rehearse_job(self, path: str) -> None:
        job_id = path[len("/api/dc/rehearse/"):]
        if "/" in job_id or not job_id:
            self._send_json({"error": "bad job id"}, 404)
            return
        job = dc_job_status(job_id)
        if job is None:
            self._send_json({"error": "job not found"}, 404)
            return
        self._send_json(job)

    def _handle_dc_rehearsal_latest(self) -> None:
        try:
            report = dc_latest_rehearsal()
        except Exception as exc:
            self._send_json({"error": f"cannot read rehearsals: {exc}"}, 500)
            return
        if report is None:
            self._send_json({"report": None})
            return
        self._send_json({"report": report})

    def _handle_dc_playbooks(self) -> None:
        try:
            self._send_json(dc_read_playbooks())
        except Exception as exc:
            self._send_json({"error": f"cannot read playbooks: {exc}"}, 500)

    def _handle_dc_playbook_diff(self, raw_path: str) -> None:
        from urllib.parse import parse_qs, urlsplit

        query = parse_qs(urlsplit(self.path).query)
        family = (query.get("family") or [""])[0]
        try:
            self._send_json(dc_playbook_diff(family))
        except ValueError as exc:
            self._send_json({"error": str(exc)}, 400)
            return
        except FileNotFoundError as exc:
            self._send_json({"error": str(exc)}, 404)
            return
        except Exception as exc:
            self._send_json(
                {"error": f"diff failed: {exc.__class__.__name__}"}, 500)

    def _handle_dc_data(self) -> None:
        try:
            self._send_json(dc_data_summary())
        except FileNotFoundError as exc:
            self._send_json({"error": str(exc)}, 404)
            return
        except Exception as exc:
            self._send_json(
                {"error": f"cannot read site data: {exc.__class__.__name__}"}, 500)

    def _handle_lab_presets(self) -> None:
        try:
            self._send_json(lab_presets())
        except Exception as exc:
            self._send_json(
                {"error": f"cannot build lab presets: {exc}"}, 500)

    def _handle_lab_run_job(self, path: str) -> None:
        job_id = path[len("/api/lab/run/"):]
        if "/" in job_id or not job_id:
            self._send_json({"error": "bad job id"}, 404)
            return
        job = lab_run_status(job_id)
        if job is None:
            self._send_json({"error": "job not found"}, 404)
            return
        self._send_json(job)

    def _handle_lab_suggest_job(self, path: str) -> None:
        job_id = path[len("/api/lab/suggest/"):]
        if "/" in job_id or not job_id:
            self._send_json({"error": "bad job id"}, 404)
            return
        job = lab_suggest_status(job_id)
        if job is None:
            self._send_json({"error": "job not found"}, 404)
            return
        self._send_json(job)

    def _handle_runs(self) -> None:
        runs = []
        if RESULTS_DIR.is_dir():
            for run_dir in sorted(RESULTS_DIR.iterdir(), key=lambda p: p.name):
                manifest = run_dir / "manifest.json"
                if not run_dir.is_dir() or not manifest.is_file():
                    continue
                methods: dict[str, list[str]] = {}
                for method_dir in sorted(run_dir.iterdir(), key=lambda p: p.name):
                    if not method_dir.is_dir():
                        continue
                    seeds = sorted(d.name for d in method_dir.iterdir()
                                   if d.is_dir() and _SEED_RE.match(d.name)
                                   and (d / "candidates.jsonl").is_file())
                    if seeds:
                        methods[method_dir.name] = seeds
                runs.append({
                    "run": run_dir.name,
                    "methods": methods,
                    "has_summary": (run_dir / "summary.json").is_file(),
                    "has_plots": (run_dir / "plots").is_dir(),
                })
        runs.sort(key=lambda r: r["run"])
        self._send_json({"runs": runs})

    def _handle_run(self, path: str) -> None:
        parts = path[len("/api/run/"):].split("/")
        if len(parts) != 3 or not all(
                _valid_name(p) for p in parts[:2]) or not _SEED_RE.match(parts[2]):
            self._send_json({"error": "bad run path"}, 404)
            return
        run, method, seed = parts
        file_path = _safe_results_path(run, method, seed, "candidates.jsonl")
        if file_path is None:
            self._send_json({"error": "run not found"}, 404)
            return
        candidates = []
        try:
            for line in file_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                rec.pop("source", None)
                candidates.append(rec)
        except OSError:
            self._send_json({"error": "cannot read run"}, 500)
            return
        candidates.sort(key=lambda r: r.get("idx", 0))
        self._send_json({"run": run, "method": method, "seed": seed,
                         "candidates": candidates})

    def _handle_source(self, path: str) -> None:
        parts = path[len("/api/source/"):].split("/")
        if len(parts) != 4 or not all(
                _valid_name(p) for p in parts[:2]) or not _SEED_RE.match(parts[2]):
            self._send_json({"error": "bad source path"}, 404)
            return
        run, method, seed, idx = parts
        if not idx.isdigit():
            self._send_json({"error": "bad candidate idx"}, 404)
            return
        file_path = _safe_results_path(run, method, seed, "candidates.jsonl")
        if file_path is None:
            self._send_json({"error": "source not found"}, 404)
            return
        try:
            text = file_path.read_text(encoding="utf-8")
        except OSError:
            self._send_json({"error": "cannot read run"}, 500)
            return
        for line in text.splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("idx") == int(idx):
                if isinstance(rec.get("source"), str):
                    self._send_json({"source": rec["source"]})
                else:
                    self._send_json({"error": "no source for candidate"}, 404)
                return
        self._send_json({"error": "candidate not found"}, 404)

    def _handle_results_api(self, path: str) -> None:
        run = path[len("/api/results/"):]
        if "/" in run or not _valid_name(run):
            self._send_json({"error": "bad run name"}, 404)
            return
        file_path = _safe_results_path(run, "summary.json")
        if file_path is None:
            self._send_json({"error": "results not found"}, 404)
            return
        self._send_file(file_path, _MIME[".json"])

    def _handle_results_file(self, path: str) -> None:
        # Only plots are exposed: /results/<run>/plots/<file>.png
        parts = path[len("/results/"):].split("/")
        if len(parts) != 3 or parts[1] != "plots":
            self._send_json({"error": "not found"}, 404)
            return
        run, _, filename = parts
        if not _valid_name(run) or not _PNG_RE.match(filename):
            self._send_json({"error": "not found"}, 404)
            return
        file_path = _safe_results_path(run, "plots", filename)
        if file_path is None:
            self._send_json({"error": "not found"}, 404)
            return
        self._send_file(file_path, _MIME[".png"])


# ---------------------------------------------------------------------------
# DC (v2) studio layer: floor race, rehearsal jobs, playbooks, data profile.
# ---------------------------------------------------------------------------

_DC_SIM_CACHE: dict[str, dict] = {}
_DC_SIM_LOCK = threading.Lock()

_DC_JOBS: dict[str, dict] = {}
_DC_JOBS_LOCK = threading.Lock()
_DC_JOB_SEQ = 0

_DC_POLICY_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_\-]*$")
_DC_FAMILY_RE = re.compile(r"^[A-Za-z0-9_]+$")
_DC_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# KPI rows shown in the DC Floor comparison table (SPEC_DC section 5).
DC_KPI_KEYS = (
    "on_time_rate", "n_on_time", "n_late", "n_unshipped", "overtime_hours",
    "penalty_cost", "controllable_cost_per_order", "lines_per_picker_hour",
    "travel_share",
)

_DC_EQUIPMENT = ("P1", "P2", "P3", "P4", "C1")


def list_dc_policies() -> list[dict]:
    """DC policy catalogue: built-ins plus evolved DC programs on disk."""
    try:
        from opsr.dc.programs import PROGRAMS_DC
    except ImportError:
        PROGRAMS_DC = {}
    labels = {"fifo_dc": "FIFO_DC (baseline)", "wave_dc": "WAVE_DC (heuristic)",
              "template_dc": "TEMPLATE_DC (LLM start point)"}
    policies: list[dict] = []
    for pid in ("fifo_dc", "wave_dc", "template_dc"):
        if pid in labels:
            policies.append({"id": pid, "label": labels[pid],
                             "kind": "baseline" if pid != "template_dc"
                             else "template"})
    for method_dir in sorted(DC_DC_MAIN_DIR.iterdir()) if DC_DC_MAIN_DIR.is_dir() else []:
        if not method_dir.is_dir():
            continue
        if not _DC_POLICY_RE.match(method_dir.name):
            continue
        for seed_dir in sorted(method_dir.iterdir()):
            if not seed_dir.is_dir() or not _SEED_RE.match(seed_dir.name):
                continue
            if not (seed_dir / "best_program.py").is_file():
                continue
            policies.append({
                "id": f"dc:evolved/{method_dir.name}/{seed_dir.name}",
                "label": f"DC {method_dir.name} {seed_dir.name} (best)",
                "kind": "evolved",
            })
    if DC_PLAYBOOKS_DIR.is_dir():
        for path in sorted(DC_PLAYBOOKS_DIR.glob("*_revised.py")):
            family = path.name[: -len("_revised.py")]
            if _DC_FAMILY_RE.match(family):
                policies.append({
                    "id": f"dc:playbook/{family}",
                    "label": f"Playbook {family} (revised)",
                    "kind": "playbook",
                })
    void = PROGRAMS_DC  # keep the import referenced
    assert void is not None or True
    return policies


def resolve_dc_policy_source(pid: str) -> tuple[str, str]:
    """Return (source, label) for a DC policy id; raise ValueError if unknown."""
    if not isinstance(pid, str):
        raise ValueError(f"unknown DC policy: {pid!r}")
    key = pid.strip().lower()
    aliases = {"fifo_dc": "FIFO_DC", "fifo": "FIFO_DC",
               "wave_dc": "WAVE_DC", "wave": "WAVE_DC",
               "template_dc": "TEMPLATE_DC", "template": "TEMPLATE_DC"}
    if key in aliases:
        try:
            from opsr.dc.programs import PROGRAMS_DC
        except ImportError:
            PROGRAMS_DC = {}
        for want in (aliases[key], aliases[key].lower(), key):
            src = PROGRAMS_DC.get(want)
            if isinstance(src, str) and src.strip():
                return src, aliases[key]
        raise ValueError(f"unknown DC policy: {pid!r}")
    parts = pid.split("/")
    if len(parts) == 3 and parts[0] == "dc:evolved":
        _, method, seed = parts
        if not _DC_POLICY_RE.match(method) or not _SEED_RE.match(seed):
            raise ValueError(f"unknown DC policy: {pid!r}")
        path = RESULTS_DIR.resolve().joinpath(
            "dc_main", method, seed, "best_program.py")
        base = RESULTS_DIR.resolve()
        try:
            resolved = path.resolve()
            resolved.relative_to(base)
        except (OSError, ValueError):
            raise ValueError(f"unknown DC policy: {pid!r}")
        if not resolved.is_file():
            raise ValueError(f"unknown DC policy: {pid!r}")
        try:
            return resolved.read_text(encoding="utf-8"), f"DC {method} {seed}"
        except OSError:
            raise ValueError(f"unknown DC policy: {pid!r}")
    if len(parts) == 2 and parts[0] == "dc:playbook":
        _, family = parts
        if not _DC_FAMILY_RE.match(family):
            raise ValueError(f"unknown DC policy: {pid!r}")
        path = _safe_results_path("playbooks", f"{family}_revised.py")
        if path is None:
            raise ValueError(f"unknown DC policy: {pid!r}")
        try:
            return path.read_text(encoding="utf-8"), f"Playbook {family}"
        except OSError:
            raise ValueError(f"unknown DC policy: {pid!r}")
    raise ValueError(f"unknown DC policy: {pid!r}")


def _dc_site_profile() -> dict | None:
    return _read_json(DC_SITE_PROFILE_PATH)


def build_dc_spec_dict(scenario: dict) -> dict:
    """Validate the DC Floor scenario object; return a DCScenarioSpec dict."""
    from opsr.dc.layout import LAYOUTS
    from opsr.dc.scenarios import DC_FAMILIES

    if not isinstance(scenario, dict):
        raise ValueError("scenario must be an object")
    layout = scenario.get("layout", "classic_1block_U")
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout: {layout!r}")
    family = scenario.get("family", "normal")
    if family not in DC_FAMILIES:
        raise ValueError(f"unknown family: {family!r}")
    seed = scenario.get("seed", 101)
    if isinstance(seed, bool) or not isinstance(seed, int) or not (0 <= seed <= 99999):
        raise ValueError("seed must be an integer 0..99999")
    demand = scenario.get("demand_multiplier", 1.0)
    if isinstance(demand, bool) or not isinstance(demand, (int, float)):
        raise ValueError("demand_multiplier must be a number")
    demand = float(demand)
    if not 0.3 <= demand <= 3.0:
        raise ValueError("demand_multiplier must be within 0.3..3.0")
    absence = scenario.get("absence_p", None)
    if absence is not None:
        if isinstance(absence, bool) or not isinstance(absence, (int, float)):
            raise ValueError("absence_p must be a number")
        absence = float(absence)
        if not 0.0 <= absence <= 0.5:
            raise ValueError("absence_p must be within 0.0..0.5")
    down = scenario.get("down", [])
    if not isinstance(down, list):
        raise ValueError("down must be a list of [equipment, start, end]")
    clean_down: list[list] = []
    for item in down:
        if (not isinstance(item, (list, tuple)) or len(item) != 3):
            raise ValueError("down entries must be [equipment, start, end]")
        equip, start, end = item
        if equip not in _DC_EQUIPMENT:
            raise ValueError(f"unknown equipment: {equip!r}")
        for bound in (start, end):
            if isinstance(bound, bool) or not isinstance(bound, (int, float)):
                raise ValueError("down times must be numbers")
        start, end = float(start), float(end)
        if not (0.0 <= start < end <= 570.0):
            raise ValueError("down windows must satisfy 0 <= start < end <= 570")
        clean_down.append([equip, start, end])
    temps = scenario.get("extra_temps", 0)
    if isinstance(temps, bool) or not isinstance(temps, int) or not (0 <= temps <= 6):
        raise ValueError("extra_temps must be an integer 0..6")
    overrides: dict = {}
    profile = None
    day = scenario.get("date", None)
    if day is not None:
        if not isinstance(day, str) or not _DC_DATE_RE.match(day):
            raise ValueError("date must be YYYY-MM-DD")
        profile = _dc_site_profile()
        if profile is None:
            raise ValueError("site profile unavailable; omit date")
        from opsr.dc.data import dc_volume_for_date, scenario_overrides_from_profile

        try:
            target = float(dc_volume_for_date(profile, day))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"bad date: {exc}")
        overrides.update(scenario_overrides_from_profile(profile, target))
        overrides["demand_multiplier"] = (
            float(overrides.get("demand_multiplier", 1.0)) * demand)
    elif demand != 1.0:
        overrides["demand_multiplier"] = demand
    if absence is not None:
        overrides["absence_p"] = absence
    if clean_down:
        overrides["down"] = clean_down
    if temps:
        overrides["extra_workers"] = [
            {"skills": {"pick": 1.0, "pack": 0.0, "replenish": 0.0},
             "speed": 0.85}
            for _ in range(temps)
        ]
    return {"family": family, "seed": seed, "layout": layout,
            "overrides": overrides}


_DC_PAYLOAD_WORKER_CODE = (
    "import json, sys\n"
    "def main():\n"
    "    try:\n"
    "        req = json.loads(sys.stdin.read() or '{}')\n"
    "    except Exception as exc:\n"
    "        sys.stdout.write(json.dumps({'error': 'dc worker bad input: %s' % exc}))\n"
    "        return\n"
    "    try:\n"
    "        from opsr.dc.anim import simulate_dc_payload as _sp\n"
    "        payload = _sp(req.get('source', ''), req.get('spec', {}), req.get('label', ''))\n"
    "        sys.stdout.write(json.dumps({'payload': payload}))\n"
    "    except Exception as exc:\n"
    "        sys.stdout.write(json.dumps({'error': 'dc worker failed: %s' % type(exc).__name__ + ': %s' % exc}[:2000]))\n"
    "main()\n"
)


def _run_dc_payload_in_subprocess(source: str, spec: dict, label: str) -> dict:
    """Simulate one DC policy in a child process; return the DC payload."""
    import os

    env = {k: v for k, v in os.environ.items()
           if k != "MODEL_API_KEY" and not k.startswith("META_")}
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _DC_PAYLOAD_WORKER_CODE],
            input=json.dumps({"source": source, "spec": spec, "label": label}),
            capture_output=True, text=True, timeout=DC_SIM_TIMEOUT_S,
            cwd=str(ROOT), env=env,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"DC simulation timed out after {DC_SIM_TIMEOUT_S}s")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-300:]
        raise RuntimeError(f"DC simulation failed: {tail or 'exit ' + str(proc.returncode)}")
    try:
        obj = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError("DC simulation failed: bad worker output")
    if isinstance(obj, dict) and "error" in obj and "payload" not in obj:
        raise RuntimeError(f"DC simulation failed: {obj.get('error')}")
    payload = obj.get("payload") if isinstance(obj, dict) else None
    if not isinstance(payload, dict):
        raise RuntimeError("DC simulation failed: no payload returned")
    return payload


def dc_simulate_request(scenario: dict, policy_ids: list[str]) -> tuple[list[dict], bool]:
    """Validate, run (with caching) and return (payloads, cached)."""
    if not isinstance(policy_ids, list) or not 1 <= len(policy_ids) <= 2:
        raise ValueError("policies must be a list of 1..2 DC policy ids")
    if len(set(policy_ids)) != len(policy_ids):
        raise ValueError("duplicate policies")
    spec = build_dc_spec_dict(scenario)
    key = hashlib.sha256(
        json.dumps({"scenario": spec, "policies": policy_ids},
                   sort_keys=True).encode("utf-8")).hexdigest()
    with _DC_SIM_LOCK:
        hit = _DC_SIM_CACHE.get(key)
    if hit is not None:
        return [dict(p) for p in hit["payloads"]], True
    sources_labels = [resolve_dc_policy_source(pid) for pid in policy_ids]
    name = f"{spec['family']}:{spec['seed']}@{spec['layout']}" + (
        "+" if spec["overrides"] else "")
    payloads: list[dict | None] = [None] * len(sources_labels)
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(2, len(sources_labels))) as pool:
        futs = {pool.submit(_run_dc_payload_in_subprocess, src, spec, label): i
                for i, (src, label) in enumerate(sources_labels)}
        for fut in concurrent.futures.as_completed(futs):
            payloads[futs[fut]] = fut.result()
    assert all(p is not None for p in payloads)
    for p in payloads:
        assert isinstance(p, dict)
        p["scenario"] = name
    with _DC_SIM_LOCK:
        _DC_SIM_CACHE[key] = {"payloads": [dict(p) for p in payloads]}
    return payloads, False


# ---------------------------------------------------------------------------
# DC rehearsal background jobs
# ---------------------------------------------------------------------------

def _validate_staffing_grid(staffing) -> dict | None:
    if staffing is None:
        return None
    if not isinstance(staffing, dict):
        raise ValueError("staffing must be an object with pickers/packers ranges")
    out: dict[str, tuple[int, int]] = {}
    for role, lo0, hi0 in (("pickers", 4, 14), ("packers", 1, 8)):
        if role not in staffing or staffing[role] is None:
            continue
        span = staffing[role]
        if (not isinstance(span, (list, tuple)) or len(span) != 2):
            raise ValueError(f"staffing.{role} must be [lo, hi]")
        lo, hi = span
        if (isinstance(lo, bool) or isinstance(hi, bool)
                or not isinstance(lo, int) or not isinstance(hi, int)):
            raise ValueError(f"staffing.{role} bounds must be integers")
        if not (lo0 <= lo <= hi <= hi0):
            raise ValueError(
                f"staffing.{role} must satisfy {lo0} <= lo <= hi <= {hi0}")
        if (hi - lo + 1) * 1 > 25:
            raise ValueError("staffing range too large")
        out[role] = (lo, hi)
    if not out:
        return None
    cells = (out.get("pickers", (10, 10))[1] - out.get("pickers", (10, 10))[0] + 1) * (
        out.get("packers", (4, 4))[1] - out.get("packers", (4, 4))[0] + 1)
    if cells > 25:
        raise ValueError("staffing grid too large (max 25 cells)")
    return out


def _rehearsal_base_spec(params: dict) -> dict:
    """Build the base DCScenarioSpec dict for a rehearsal request."""
    from opsr.dc.layout import LAYOUTS
    from opsr.dc.scenarios import DC_FAMILIES

    layout = params.get("layout", "classic_1block_U")
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout: {layout!r}")
    family = params.get("family", "normal")
    if family not in DC_FAMILIES:
        raise ValueError(f"unknown family: {family!r}")
    seed = params.get("seed", 101)
    if isinstance(seed, bool) or not isinstance(seed, int) or not (0 <= seed <= 99999):
        raise ValueError("seed must be an integer 0..99999")
    day = params.get("date", None)
    overrides: dict = {}
    if day is not None:
        if not isinstance(day, str) or not _DC_DATE_RE.match(day):
            raise ValueError("date must be YYYY-MM-DD")
        profile = _dc_site_profile()
        if profile is None:
            raise ValueError("site profile unavailable; use a scenario family")
        from opsr.dc.data import make_site_spec

        try:
            site_spec = make_site_spec(profile, day, seed=seed, layout=layout,
                                       family=family)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"bad date: {exc}")
        return site_spec.to_dict()
    extra = params.get("overrides", {})
    if isinstance(extra, dict) and extra:
        allowed = {"demand_multiplier", "absence_p"}
        for key in extra:
            if key not in allowed:
                raise ValueError(f"unsupported override: {key!r}")
        if "demand_multiplier" in extra:
            mult = extra["demand_multiplier"]
            if isinstance(mult, bool) or not isinstance(mult, (int, float)):
                raise ValueError("demand_multiplier must be a number")
            if not 0.3 <= float(mult) <= 3.0:
                raise ValueError("demand_multiplier must be within 0.3..3.0")
            overrides["demand_multiplier"] = float(mult)
        if "absence_p" in extra:
            absence = extra["absence_p"]
            if isinstance(absence, bool) or not isinstance(absence, (int, float)):
                raise ValueError("absence_p must be a number")
            if not 0.0 <= float(absence) <= 0.5:
                raise ValueError("absence_p must be within 0.0..0.5")
            overrides["absence_p"] = float(absence)
    return {"family": family, "seed": seed, "layout": layout,
            "overrides": overrides}


def dc_start_rehearsal(params: dict) -> str:
    """Validate a rehearsal request and start it as a background job."""
    if not isinstance(params, dict):
        raise ValueError("rehearsal params must be an object")
    policy = params.get("policy", "template_dc")
    if not isinstance(policy, str) or not policy.strip():
        raise ValueError("policy must be a DC policy id")
    resolve_dc_policy_source(policy)  # fail fast on unknown ids
    reps = params.get("reps", 4)
    if isinstance(reps, bool) or not isinstance(reps, int) or not (1 <= reps <= 20):
        raise ValueError("reps must be an integer 1..20")
    staffing = _validate_staffing_grid(params.get("staffing"))
    spec_dict = _rehearsal_base_spec(params)
    global _DC_JOB_SEQ
    with _DC_JOBS_LOCK:
        _DC_JOB_SEQ += 1
        job_id = f"dc-r{int(_DC_JOB_SEQ)}"
        _DC_JOBS[job_id] = {"job_id": job_id, "status": "running",
                            "progress": 0.05,
                            "params": {"spec": spec_dict, "policy": policy,
                                       "reps": reps, "staffing": staffing,
                                       "date": params.get("date"),
                                       "family": spec_dict["family"],
                                       "seed": spec_dict["seed"],
                                       "layout": spec_dict["layout"]},
                            "error": None, "report": None}
    thread = threading.Thread(target=_dc_rehearsal_worker, args=(job_id,),
                              daemon=True)
    thread.start()
    return job_id


def _dc_rehearsal_worker(job_id: str) -> None:
    from opsr.dc.rehearsal import rehearse, report_name, save_report

    with _DC_JOBS_LOCK:
        job = _DC_JOBS.get(job_id)
        if job is None:
            return
        params = dict(job["params"])
    try:
        source, label = resolve_dc_policy_source(params["policy"])
        staffing = params.get("staffing")
        report = rehearse(params["spec"], source, n_reps=int(params["reps"]),
                          staffing=staffing, procs=1, label=label)
        try:
            DC_REHEARSAL_DIR.mkdir(parents=True, exist_ok=True)
            save_report(report, str(DC_REHEARSAL_DIR))
        except (OSError, ValueError, TypeError):
            pass  # the report is still returned to the client
        with _DC_JOBS_LOCK:
            job = _DC_JOBS.get(job_id)
            if job is not None:
                job["status"] = "done"
                job["progress"] = 1.0
                job["report"] = report
    except Exception as exc:  # keep the error JSON-safe, never crash the server
        with _DC_JOBS_LOCK:
            job = _DC_JOBS.get(job_id)
            if job is not None:
                job["status"] = "error"
                job["progress"] = 1.0
                job["error"] = f"{exc.__class__.__name__}: {exc}"[:2000]


def dc_job_status(job_id: str) -> dict | None:
    """Return the job dict (without mutating); None when unknown."""
    with _DC_JOBS_LOCK:
        job = _DC_JOBS.get(job_id)
        return dict(job) if job is not None else None


def dc_latest_rehearsal() -> dict | None:
    """Return the most recent saved rehearsal report, or None."""
    try:
        files = sorted(DC_REHEARSAL_DIR.glob("*.json"),
                       key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    if not files:
        return None
    data = _read_json(files[-1])
    if not isinstance(data, dict):
        return None
    data = dict(data)
    data["_file"] = files[-1].name
    return data


# ---------------------------------------------------------------------------
# DC playbooks
# ---------------------------------------------------------------------------

def dc_read_playbooks() -> dict:
    """Read playbooks.json plus the approvals log; empty state when missing."""
    path = DC_PLAYBOOKS_DIR / "playbooks.json"
    data = _read_json(path)
    entries: list[dict] = []
    if isinstance(data, dict) and isinstance(data.get("playbooks"), list):
        for entry in data["playbooks"]:
            if not isinstance(entry, dict):
                continue
            approval = entry.get("approval") if isinstance(
                entry.get("approval"), dict) else {}
            kpi = entry.get("kpi") if isinstance(entry.get("kpi"), dict) else {}
            entries.append({
                "family": entry.get("family", "?"),
                "base_policy_sha": entry.get("base_policy_sha"),
                "revised_policy_path": entry.get("revised_policy_path"),
                "revised_policy_sha": entry.get("revised_policy_sha"),
                "dev_reward": entry.get("dev_reward"),
                "kpi": {"base": kpi.get("base", {}),
                        "revised": kpi.get("revised", {}),
                        "delta": kpi.get("delta", {})},
                "approval": {"status": approval.get("status", "pending"),
                             "by": approval.get("by"),
                             "at": approval.get("at"),
                             "note": approval.get("note", "")},
            })
    approvals: list[dict] = []
    log_path = DC_PLAYBOOKS_DIR / "approvals.jsonl"
    try:
        text = log_path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            approvals.append(rec)
    return {"playbooks": entries, "approvals": approvals[-50:]}


def _dc_playbook_entry(family: str) -> dict:
    path = DC_PLAYBOOKS_DIR / "playbooks.json"
    data = _read_json(path)
    if not isinstance(data, dict):
        raise FileNotFoundError(f"no playbooks found in {DC_PLAYBOOKS_DIR}")
    for entry in data.get("playbooks", []):
        if isinstance(entry, dict) and entry.get("family") == family:
            return entry
    raise ValueError(f"no playbook for family {family!r}")


def dc_playbook_diff(family: str, context: int = 3, max_lines: int = 400) -> dict:
    """Readable unified diff of the revised policy against the base policy."""
    import difflib

    if not isinstance(family, str) or not _DC_FAMILY_RE.match(family):
        raise ValueError(f"bad family: {family!r}")
    entry = _dc_playbook_entry(family)
    base_ref = entry.get("base_policy", "")
    if isinstance(base_ref, str) and "def decide" in base_ref:
        base_source = base_ref
        base_label = "base policy"
    else:
        from opsr.dc.rehearsal import default_policy_source

        try:
            base_source = default_policy_source(
                str(base_ref) if base_ref else "template")
        except (ValueError, TypeError):
            base_source = ""
        base_label = str(base_ref) if base_ref else "TEMPLATE_DC"
    revised_path = str(entry.get("revised_policy_path", ""))
    revised_source = ""
    if revised_path:
        candidate = (Path(revised_path).resolve()
                     if Path(revised_path).is_absolute()
                     else (ROOT / revised_path).resolve())
        allowed = [ROOT.resolve()]
        try:
            allowed.append(DC_PLAYBOOKS_DIR.resolve())
        except OSError:
            pass
        if not any(_is_within(candidate, base) for base in allowed):
            raise ValueError("revised policy path escapes the project")
        if candidate.is_file():
            try:
                revised_source = candidate.read_text(encoding="utf-8")
            except OSError:
                revised_source = ""
    if not base_source and not revised_source:
        raise FileNotFoundError(f"no sources available for family {family!r}")
    if base_source == revised_source:
        diff_lines: list[str] = ["No differences."]
    else:
        diff_lines = list(difflib.unified_diff(
            base_source.splitlines(), revised_source.splitlines(),
            fromfile=f"base ({base_label})", tofile="revised",
            n=max(0, min(int(context), 10))))
        if len(diff_lines) > max_lines:
            diff_lines = diff_lines[:max_lines] + ["... (truncated)"]
    return {"family": family, "base_label": base_label,
            "diff": "\n".join(diff_lines),
            "base_lines": len(base_source.splitlines()),
            "revised_lines": len(revised_source.splitlines())}


def dc_decide_playbook(family: str, action: str, by: str, note: str) -> dict:
    """Approve/reject a playbook via opsr.dc.playbook (append-only log)."""
    if not isinstance(family, str) or not _DC_FAMILY_RE.match(family or ""):
        raise ValueError("family must be a playbook family name")
    if action not in ("approve", "reject"):
        raise ValueError("action must be 'approve' or 'reject'")
    if not isinstance(by, str) or not by.strip() or len(by.strip()) > 64:
        raise ValueError("by (approver name) is required, max 64 chars")
    if not isinstance(note, str):
        raise ValueError("note must be a string")
    if len(note) > 2000:
        raise ValueError("note must be at most 2000 chars")
    if not (DC_PLAYBOOKS_DIR / "playbooks.json").is_file():
        raise FileNotFoundError(
            f"no playbooks found in {DC_PLAYBOOKS_DIR}")
    from opsr.dc import playbook as _playbook

    out = str(DC_PLAYBOOKS_DIR)
    by = by.strip()
    if action == "approve":
        return _playbook.approve(family, by, note, out=out)
    return _playbook.reject(family, by, note, out=out)


# ---------------------------------------------------------------------------
# DC data profile
# ---------------------------------------------------------------------------

def dc_data_summary() -> dict:
    """Dataset import summary, fitted site profile shapes, validation table."""
    profile = _read_json(DC_SITE_PROFILE_PATH)
    if profile is None:
        raise FileNotFoundError("site profile not found")
    validation = _read_json(DC_VALIDATION_PATH)
    counts = (profile.get("sku_popularity") or {}).get("counts", {}) or {}
    top_skus = sorted(counts.items(), key=lambda kv: -kv[1])[:15]
    volume_detail = profile.get("volume_detail", {}) or {}
    csv_path = ROOT / "data" / "processed" / "online_retail_order_lines.csv"
    try:
        stat = csv_path.stat()
        import_summary = {"file": "data/processed/online_retail_order_lines.csv",
                          "bytes": stat.st_size,
                          "mtime": stat.st_mtime,
                          "source": profile.get("source", ""),
                          "train_from": profile.get("train_from", ""),
                          "train_until": profile.get("train_until", ""),
                          "cap_note": "Cancellations, non-positive quantities and "
                                      "non-product codes dropped; qty capped at 12 "
                                      "(piece-pick units)."}
    except OSError:
        import_summary = {"file": "data/processed/online_retail_order_lines.csv",
                          "bytes": None, "mtime": None,
                          "source": profile.get("source", ""),
                          "train_from": profile.get("train_from", ""),
                          "train_until": profile.get("train_until", ""),
                          "cap_note": "Cancellations, non-positive quantities and "
                                      "non-product codes dropped; qty capped at 12 "
                                      "(piece-pick units)."}
    lines = profile.get("lines_per_order", {}) or {}
    units = profile.get("units_per_line", {}) or {}
    sku = profile.get("sku_popularity", {}) or {}
    hourly_detail = profile.get("hourly_detail", {}) or {}
    return {
        "import_summary": import_summary,
        "profile": {
            "version": profile.get("version"),
            "daily_volume": profile.get("daily_volume"),
            "volume_detail": {
                "sd_orders_per_day": volume_detail.get("sd_orders_per_day"),
                "n_days": volume_detail.get("n_days"),
                "weekday_factor": volume_detail.get("weekday_factor", {}),
                "seasonal_factor": volume_detail.get("seasonal_factor",
                                                     profile.get("seasonal_factor", {})),
                "date_min": volume_detail.get("date_min"),
                "date_max": volume_detail.get("date_max"),
            },
            "hourly_profile": profile.get("hourly_profile", []),
            "hourly_labels": hourly_detail.get("labels", []),
            "lines_per_order": {
                "mean": lines.get("mean"), "median": lines.get("median"),
                "p90": lines.get("p90"), "pmf": lines.get("pmf", {}),
                "frac_orders_gt_cap": lines.get("frac_orders_gt_cap"),
            },
            "units_per_line": {"mean": units.get("mean"),
                               "pmf": units.get("pmf", {})},
            "sku": {"n_skus": sku.get("n_skus"),
                    "top20_share": sku.get("top20_share"),
                    "zipf_exponent": profile.get("zipf_exponent"),
                    "top_skus": [[str(k), int(v)] for k, v in top_skus]},
            "service": {"express_share": profile.get("express_share")},
            "absence_p": profile.get("absence_p"),
            "equipment": {"station_mtbf": profile.get("station_mtbf"),
                         "station_mttr": profile.get("station_mttr"),
                         "conveyor_mtbf": profile.get("conveyor_mtbf"),
                         "conveyor_mttr": profile.get("conveyor_mttr")},
            "handling": {"pick_line_min": profile.get("pick_line_min"),
                        "pick_unit_min": profile.get("pick_unit_min"),
                        "pack_base_min": profile.get("pack_base_min"),
                        "pack_line_min": profile.get("pack_line_min"),
                        "pack_unit_min": profile.get("pack_unit_min")},
            "scaling_note": profile.get("scaling_note", ""),
        },
        "validation": validation if isinstance(validation, dict) else None,
    }


def dc_meta() -> dict:
    """Catalogue data for the DC tabs: layouts, families, policies, defaults."""
    from opsr.dc.layout import LAYOUTS
    from opsr.dc.scenarios import DC_FAMILIES

    profile = _dc_site_profile()
    volume_detail = (profile or {}).get("volume_detail", {}) or {}
    return {
        "layouts": sorted(LAYOUTS),
        "families": sorted(DC_FAMILIES),
        "policies": list_dc_policies(),
        "equipment": list(_DC_EQUIPMENT),
        "stations": ["P1", "P2", "P3", "P4"],
        "trucks": ["T1", "T2", "T3", "T4"],
        "kpi_keys": list(DC_KPI_KEYS),
        "defaults": {"layout": "classic_1block_U", "family": "normal",
                     "seed": 101, "demand_multiplier": 1.0,
                     "policies": ["wave_dc", "template_dc"]},
        "profile_dates": {"date_min": volume_detail.get("date_min"),
                          "date_max": volume_detail.get("date_max"),
                          "train_from": (profile or {}).get("train_from"),
                          "train_until": (profile or {}).get("train_until")},
        "has_rehearsals": bool(dc_latest_rehearsal()),
    }


# ---------------------------------------------------------------------------
# FloorLab (v3) API: presets, parallel A/B runs, suggestions, geometry.
# ---------------------------------------------------------------------------

_LAB_CACHE: dict[str, dict] = {}
_LAB_LOCK = threading.Lock()

_LAB_JOBS: dict[str, dict] = {}
_LAB_JOBS_LOCK = threading.Lock()
_LAB_JOB_SEQ = 0


def lab_presets() -> dict:
    """Default FloorConfig, bounds and the labelled policy list."""
    from opsr.lab import config as lab_config

    return {"defaults": lab_config.default_floor_config(),
            "bounds": lab_config.bounds(),
            "policies": lab_config.policy_labels()}


def _lab_cache_key(config: dict) -> str:
    from opsr.lab import config as lab_config

    norm = lab_config.validate_config(config)
    params = dict(norm.get("policy_params", {}) or {})
    _source, label = lab_config.resolve_policy(norm["policy"],
                                               params or None)
    return hashlib.sha256(
        json.dumps({"config": lab_config.config_hash(
            {k: v for k, v in norm.items() if not k.startswith("_")}),
            "label": label}, sort_keys=True).encode("utf-8")).hexdigest()


def lab_simulate(config: dict) -> dict:
    """Simulate one FloorConfig; return payload/analysis/rule (cached)."""
    import copy as _copy

    from opsr.lab import analysis as lab_analysis
    from opsr.lab import config as lab_config
    from opsr.lab import rules as lab_rules

    norm = lab_config.validate_config(config)
    key = _lab_cache_key(config)
    with _LAB_LOCK:
        hit = _LAB_CACHE.get(key)
    if hit is not None:
        return _copy.deepcopy(hit)
    params = dict(norm.get("policy_params", {}) or {})
    clean = {k: v for k, v in norm.items() if not k.startswith("_")}
    clean_noparams = dict(clean)
    clean_noparams["policy_params"] = {}
    spec = lab_config.to_spec(clean_noparams)
    source, label = lab_config.resolve_policy(norm["policy"], params or None)
    payload = _run_dc_payload_in_subprocess(source, spec, label)
    result = {"payload": payload,
              "analysis": lab_analysis.analyse(payload),
              "rule": lab_rules.rule_card(norm["policy"], payload),
              "spec": spec, "label": label}
    with _LAB_LOCK:
        _LAB_CACHE[key] = _copy.deepcopy(result)
    return result


def lab_start_run(a: dict, b: dict) -> str:
    """Validate two FloorConfigs and run both sides as a background job."""
    from opsr.lab import config as lab_config

    if not isinstance(a, dict) or not isinstance(b, dict):
        raise ValueError("run needs {'a': FloorConfig, 'b': FloorConfig}")
    lab_config.validate_config(a)
    lab_config.validate_config(b)
    global _LAB_JOB_SEQ
    with _LAB_JOBS_LOCK:
        _LAB_JOB_SEQ += 1
        job_id = f"lab-r{int(_LAB_JOB_SEQ)}"
        _LAB_JOBS[job_id] = {"job_id": job_id, "status": "running",
                             "progress": 0.05, "a": None, "b": None,
                             "compare": None, "error": None}
    thread = threading.Thread(target=_lab_run_worker, args=(job_id, a, b),
                              daemon=True)
    thread.start()
    return job_id


def _lab_run_worker(job_id: str, a: dict, b: dict) -> None:
    from opsr.lab import analysis as lab_analysis

    try:
        with _LAB_JOBS_LOCK:
            job = _LAB_JOBS.get(job_id)
            if job is not None:
                job["progress"] = 0.15
        sides: dict[str, dict | None] = {"a": None, "b": None}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futs = {pool.submit(lab_simulate, cfg): side
                    for side, cfg in (("a", a), ("b", b))}
            done = 0
            for fut in concurrent.futures.as_completed(futs):
                sides[futs[fut]] = fut.result()
                done += 1
                with _LAB_JOBS_LOCK:
                    job = _LAB_JOBS.get(job_id)
                    if job is not None:
                        job["progress"] = 0.15 + 0.7 * done / 2.0
        compare = lab_analysis.compare(sides["a"]["analysis"],
                                       sides["b"]["analysis"])
        with _LAB_JOBS_LOCK:
            job = _LAB_JOBS.get(job_id)
            if job is not None:
                job.update({"status": "done", "progress": 1.0,
                            "a": sides["a"], "b": sides["b"],
                            "compare": compare})
    except Exception as exc:  # keep the error JSON-safe
        with _LAB_JOBS_LOCK:
            job = _LAB_JOBS.get(job_id)
            if job is not None:
                job.update({"status": "error", "progress": 1.0,
                            "error": f"{exc.__class__.__name__}: {exc}"[:2000]})


def lab_run_status(job_id: str) -> dict | None:
    """Return a lab run job dict; None when unknown."""
    with _LAB_JOBS_LOCK:
        job = _LAB_JOBS.get(job_id)
        return dict(job) if job is not None else None


def lab_start_suggest(config: dict, n_llm: int = 3, llm=None) -> str:
    """Validate a FloorConfig and rank suggested edits as a job.

    ``llm`` selects the Meta-model path: None (model edits only when
    MODEL_API_KEY is set, else fixed candidates), "mock" (fixed only) or
    "meta" (force the model path). The finished job carries ``llm_note``.
    """
    from opsr.lab import config as lab_config

    if not isinstance(config, dict):
        raise ValueError("suggest needs {'config': FloorConfig}")
    lab_config.validate_config(config)
    if isinstance(n_llm, bool) or not isinstance(n_llm, int):
        raise ValueError("n_llm must be an integer")
    if not 0 <= n_llm <= 5:
        raise ValueError("n_llm must be within 0..5")
    if llm not in (None, "mock", "meta"):
        raise ValueError("llm must be null, 'mock' or 'meta'")
    global _LAB_JOB_SEQ
    with _LAB_JOBS_LOCK:
        _LAB_JOB_SEQ += 1
        job_id = f"lab-s{int(_LAB_JOB_SEQ)}"
        _LAB_JOBS[job_id] = {"job_id": job_id, "status": "running",
                             "progress": 0.05, "suggestions": None,
                             "llm_note": None, "error": None}
    thread = threading.Thread(target=_lab_suggest_worker,
                              args=(job_id, config, n_llm, llm), daemon=True)
    thread.start()
    return job_id


def _lab_suggest_worker(job_id: str, config: dict, n_llm: int,
                        llm=None) -> None:
    from opsr.lab import suggest as lab_suggest

    def _progress(frac: float) -> None:
        with _LAB_JOBS_LOCK:
            job = _LAB_JOBS.get(job_id)
            if job is not None:
                job["progress"] = 0.05 + 0.9 * max(0.0, min(1.0, frac))

    try:
        # llm=None: Meta model edits when MODEL_API_KEY is set, else fixed.
        ranked = lab_suggest.suggest(config, n_llm=n_llm, llm=llm,
                                     progress_cb=_progress)
        llm_note = getattr(ranked, "llm_note",
                           "AI ideas: off (no MODEL_API_KEY)")
        with _LAB_JOBS_LOCK:
            job = _LAB_JOBS.get(job_id)
            if job is not None:
                job.update({"status": "done", "progress": 1.0,
                            "suggestions": ranked, "llm_note": llm_note})
    except Exception as exc:
        with _LAB_JOBS_LOCK:
            job = _LAB_JOBS.get(job_id)
            if job is not None:
                job.update({"status": "error", "progress": 1.0,
                            "error": f"{exc.__class__.__name__}: {exc}"[:2000]})


def lab_suggest_status(job_id: str) -> dict | None:
    """Return a lab suggest job dict; None when unknown."""
    with _LAB_JOBS_LOCK:
        job = _LAB_JOBS.get(job_id)
        return dict(job) if job is not None else None


def lab_geometry(layout: dict, best_seller_frac=None, zones=None,
               crew=None) -> dict:
    """Floor geometry + best-seller outline without simulating.

    ``zones`` (optional) is a FloorConfig zone list; the reply then also
    carries per-zone aisle outlines (``zones``) echoing the boundaries
    (``zone_bounds``) with the dedicated pickers per zone in roster order
    (flex workers float and are listed under ``flex``).
    """
    from opsr.dc.layout import build_layout
    from opsr.dc.scenarios import (assign_zone_pickers, normalize_zones,
                                   zone_ranges)
    from opsr.lab import config as lab_config

    if not isinstance(layout, dict):
        raise ValueError("layout must be an object")
    fields = lab_config.validate_layout(layout)
    if best_seller_frac is not None:
        if (isinstance(best_seller_frac, bool)
                or not isinstance(best_seller_frac, (int, float))):
            raise ValueError("best_seller_frac must be a number or null")
        if not 0.0 <= float(best_seller_frac) <= 1.0:
            raise ValueError("best_seller_frac must be within 0..1")
    from opsr.dc.layout import LayoutSpec

    spec = LayoutSpec(name="lab-preview", **fields)
    lay = build_layout(spec)
    depot = tuple(lay.depot)
    order = sorted(lay.slots,
                   key=lambda s: lay.distance(depot, (s.x, s.y)))
    best: list[str] = []
    if best_seller_frac is not None and order:
        n_best = max(0, min(len(order),
                            int(round(float(best_seller_frac)
                                      * len(order)))))
        best = [s.id for s in order[:n_best]]
    bounds = None
    if zones is not None:
        bounds = normalize_zones(list(zones), lay.n_aisles)
    n_pick = 10
    if isinstance(crew, dict) and "pickers" in crew:
        try:
            n_pick = max(0, int(crew["pickers"]))
        except (TypeError, ValueError):
            raise ValueError("crew.pickers must be an integer")
    picker_ids = [f"W{i:02d}" for i in range(1, min(n_pick, 10) + 1)]
    picker_ids += [f"W{i:02d}" for i in range(19, 19 + max(0, n_pick - 10))]
    flex_ids = [f"W{i:02d}" for i in range(15, 19)]
    outlines: list[dict] = []
    if bounds is not None:
        assignment = assign_zone_pickers(picker_ids, len(bounds) + 1)
        pitch = ((lay.aisle_x[1] - lay.aisle_x[0]) if lay.n_aisles > 1
                 else 3.6)
        for z, (lo, hi) in enumerate(zone_ranges(bounds, lay.n_aisles)):
            x0 = max(0.0, lay.aisle_x[lo] - pitch / 2.0)
            x1 = min(lay.width, lay.aisle_x[hi] + pitch / 2.0)
            outlines.append({"zone": z, "aisle_lo": lo, "aisle_hi": hi,
                             "x0": round(x0, 2), "x1": round(x1, 2),
                             "pickers": assignment.get(z, [])})
    return {
        "slots": [[s.id, int(s.aisle), int(s.block), round(s.x, 2),
                   round(s.y, 2)] for s in lay.slots],
        "aisle_x": [round(x, 2) for x in lay.aisle_x],
        "cross_y": [round(y, 2) for y in lay.cross_y],
        "width": round(lay.width, 2),
        "depth": round(lay.depth, 2),
        "depot": [round(v, 2) for v in lay.depot],
        "pack_drop": [round(v, 2) for v in lay.pack_drop],
        "reserve": [round(v, 2) for v in lay.reserve],
        "stations": [[sid, round(x, 2), round(y, 2)]
                     for sid, x, y in lay.stations],
        "docks": [[did, round(x, 2), round(y, 2)] for did, x, y in lay.docks],
        "best_seller": best,
        "n_slots": len(lay.slots),
        "zones": outlines,
        "zone_bounds": list(bounds) if bounds is not None else [],
        "flex": list(flex_ids) if bounds is not None else [],
    }


class StudioServer(ThreadingHTTPServer):
    """One thread per request, and a backlog that survives a page load.

    A browser opens a dozen connections at once (scripts, styles, API calls).
    The stdlib default backlog is 5 and a story job keeps the interpreter
    busy, so while a job ran the extra connections were refused and the page
    loaded without its scripts. A long backlog keeps them queued until the
    accept loop gets its turn.
    """
    request_queue_size = 128
    daemon_threads = True


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    """Run the Studio server forever (blocking)."""
    # Simulated days run in a worker pool so the studio keeps answering.
    from opsr.lab import batch as _batch
    try:
        n_workers = int(os.environ.get("FLOORLAB_WORKERS", ""))
    except ValueError:
        n_workers = max(1, min(4, (os.cpu_count() or 1) - 2))
    _batch.set_default_workers(n_workers)
    server = StudioServer((host, port), StudioHandler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _batch.shutdown_pool()

