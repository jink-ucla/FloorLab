"""Owner v4 HTTP routes (SPEC_FLOORLAB_V4 section 2).

Wired into :mod:`opsr.studio.server` with one branch in ``do_GET`` and one
in ``do_POST``. Every other run's module is imported lazily so a missing
module becomes a 503 instead of breaking the router.
"""

import importlib
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parent.parent.parent
OWNER_DIR = Path(__file__).resolve().parent / "static" / "owner"
ASSETS_DIR = ROOT / "opsr" / "replay" / "assets"
STORIES_DIR = ROOT / "results" / "v4" / "stories"
MEDIA_DIR = ROOT / "results" / "v4" / "media"

STUB_JS = "/* not built yet */\n"
SESSION_RE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
OWNER_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.(js|css|json|svg|png)\Z")
MEDIA_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.(png|jpg|svg)\Z")
STORY_ID_RE = re.compile(r"[A-Za-z0-9_-]+\Z")

JOB_KINDS = {
    "story": ("opsr.lab.story_bundle:prepare_story",
              "opsr.lab.story_bundle:job_story"),
}

# (method, regex, "module:function", body, limit) per section 2.3.
ROUTES = [
    ("GET", r"^/owner/(?:tracks/)?(?P<file>[^/]+)$", "builtin:owner_static",
     "none", 0),
    ("GET", r"^/assets/story_(?P<name>[^/]+)\.(?P<ext>js|css)$",
     "builtin:story_asset", "none", 0),
    ("GET", r"^/api/v4/stories/index$", "builtin:stories_index", "none", 0),
    ("GET", r"^/api/v4/stories/(?P<id>[^/]+)$", "builtin:story_by_id",
     "none", 0),
    ("GET", r"^/api/v4/media/(?P<name>[^/]+)$", "builtin:media", "none", 0),
    ("GET", r"^/api/v4/jobs/(?P<id>[^/]+)$", "builtin:job_status", "none", 0),
    ("POST", r"^/api/v4/jobs/story$", "opsr.lab.story_bundle:prepare_story",
     "json", 20_000_000),
    ("GET", r"^/api/v4/floor/presets$", "opsr.lab.floor_config:route_presets",
     "none", 0),
    ("POST", r"^/api/v4/floor/geometry$",
     "opsr.lab.floor_config:route_geometry", "json", 1_000_000),
    ("POST", r"^/api/v4/orders/upload$", "opsr.dc.orders_csv:route_upload",
     "raw", 26214400),
    ("POST", r"^/api/v4/orders/load$", "opsr.dc.orders_csv:route_load",
     "json", 1_000_000),
    ("GET", r"^/api/v4/intake/questions$", "opsr.lab.intake:route_questions",
     "none", 0),
    ("POST", r"^/api/v4/intake/answers$", "opsr.lab.intake:route_answers",
     "json", 1_000_000),
    ("POST", r"^/api/v4/intake/floor-image$",
     "opsr.lab.intake:route_floor_image", "json", 15_000_000),
    ("POST", r"^/api/v4/intake/words$", "opsr.lab.intake:route_words",
     "json", 15_000_000),
    ("POST", r"^/api/v4/intake/columns$", "opsr.lab.intake:route_columns",
     "json", 1_000_000),
    ("GET", r"^/api/v4/muse/budget$", "opsr.lab.muse:route_budget",
     "none", 0),
    ("POST", r"^/api/v4/goal/plan$", "builtin:goal_plan", "json", 1_000_000),
]

_MIME = {".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8",
         ".json": "application/json",
         ".svg": "image/svg+xml",
         ".png": "image/png",
         ".jpg": "image/jpeg"}


@dataclass
class Req:
    """One routed request (section 2.1)."""
    method: str
    path: str
    groups: dict = field(default_factory=dict)
    query: dict = field(default_factory=dict)
    json: object = None
    raw: bytes | None = None
    headers: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

_JOBS: dict = {}
_JOB_SEQ = 0
_JOB_LOCK = threading.Lock()
_MAX_JOBS = 64


class JobCtx:
    """Progress and partial-result handle passed to job functions."""

    def __init__(self, job_id: str):
        self.job_id = job_id

    def progress(self, p: float, stage: str = "") -> None:
        with _JOB_LOCK:
            job = _JOBS.get(self.job_id)
            if job is not None:
                job["progress"] = max(0.0, min(1.0, float(p)))
                job["stage"] = stage

    def partial(self, obj) -> None:
        with _JOB_LOCK:
            job = _JOBS.get(self.job_id)
            if job is not None:
                job["partial"] = obj

    def result_of(self, job_id: str):
        with _JOB_LOCK:
            job = _JOBS.get(job_id)
            if job is None:
                raise LookupError("unknown job: %s" % job_id)
            if job["status"] != "done":
                raise LookupError("job not done: %s" % job_id)
            return job["result"]


def _drop_old_jobs() -> None:
    while len(_JOBS) > _MAX_JOBS:
        finished = [jid for jid, job in _JOBS.items()
                    if job["status"] in ("done", "error")]
        if not finished:
            break
        del _JOBS[finished[0]]


def start_job(kind: str, args: dict):
    """Run prepare synchronously, then run in a daemon thread."""
    global _JOB_SEQ
    prepare_ref, run_ref = JOB_KINDS[kind]
    prepare = _import_ref(prepare_ref)
    with _JOB_LOCK:
        _JOB_SEQ += 1
        job_id = "%s-%d" % (kind, _JOB_SEQ)
        _JOBS[job_id] = {"job": job_id, "kind": kind, "status": "running",
                         "progress": 0.0, "stage": "", "partial": None,
                         "result": None, "error": None}
        _drop_old_jobs()
    ctx = JobCtx(job_id)
    prepared = prepare(args, ctx)

    def _run() -> None:
        try:
            run = _import_ref(run_ref)
            result = run(prepared if prepared is not None else args, ctx)
            with _JOB_LOCK:
                job = _JOBS.get(job_id)
                if job is not None:
                    job["status"] = "done"
                    job["progress"] = 1.0
                    job["result"] = result
        except Exception as exc:  # job errors are data, not tracebacks
            with _JOB_LOCK:
                job = _JOBS.get(job_id)
                if job is not None:
                    job["status"] = "error"
                    job["error"] = str(exc)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return job_id


def _import_ref(ref: str):
    module_name, _, func_name = ref.partition(":")
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        raise
    return getattr(module, func_name)


# ---------------------------------------------------------------------------
# Built-in handlers: each takes Req and returns (status, obj).
# ---------------------------------------------------------------------------

def _safe_child(base: Path, name: str) -> Path | None:
    if name.startswith((".", "/", "\\")) or "/" in name or "\\" in name:
        return None
    try:
        path = (base / name).resolve()
        path.relative_to(base.resolve())
    except (OSError, ValueError):
        return None
    return path


def handle_owner_static(req: Req):
    name = req.groups.get("file", "")
    is_track = req.path.startswith("/owner/tracks/")
    if not OWNER_NAME_RE.fullmatch(name):
        raise LookupError("not found")
    if is_track:
        path = _safe_child(OWNER_DIR / "tracks", name)
    else:
        path = _safe_child(OWNER_DIR, name)
    if path is not None and path.is_file():
        return (200, {"__file": str(path)})
    if name.endswith((".js", ".css")):
        return (200, {"__stub": STUB_JS,
                      "__mime": _MIME[".js" if name.endswith(".js") else ".css"]})
    raise LookupError("not found")


def handle_story_asset(req: Req):
    name = "story_%s.%s" % (req.groups.get("name", ""), req.groups.get("ext", ""))
    if not re.fullmatch(r"story_[A-Za-z0-9_][A-Za-z0-9_.-]*\.(js|css)", name):
        raise LookupError("not found")
    path = _safe_child(ASSETS_DIR, name)
    if path is not None and path.is_file():
        return (200, {"__file": str(path)})
    return (200, {"__stub": STUB_JS, "__mime": _MIME[".js"]})


def handle_stories_index(req: Req):
    del req
    stories = ["fixture"]
    if (OWNER_DIR / "fixture_live.json").is_file():
        stories.append("fixture_live")
    if STORIES_DIR.is_dir():
        for path in sorted(STORIES_DIR.glob("*.json")):
            if STORY_ID_RE.fullmatch(path.stem) and path.stem not in stories:
                stories.append(path.stem)
    media = []
    if MEDIA_DIR.is_dir():
        media = sorted(p.name for p in MEDIA_DIR.iterdir() if p.is_file())
    return (200, {"stories": stories, "media": media})


def handle_story_by_id(req: Req):
    story_id = req.groups.get("id", "")
    if story_id == "fixture":
        path = OWNER_DIR / "fixture_story.json"
    elif story_id == "fixture_live":
        path = OWNER_DIR / "fixture_live.json"
    elif STORY_ID_RE.fullmatch(story_id):
        path = _safe_child(STORIES_DIR, story_id + ".json")
        if path is None or not path.is_file():
            return (404, {"error": "story not built"})
    else:
        return (404, {"error": "story not built"})
    if not path.is_file():
        return (404, {"error": "story not built"})
    try:
        return (200, json.loads(path.read_text(encoding="utf-8")))
    except ValueError:
        raise LookupError("story not built")


def handle_media(req: Req):
    name = req.groups.get("name", "")
    if not MEDIA_NAME_RE.fullmatch(name):
        raise LookupError("not found")
    path = _safe_child(MEDIA_DIR, name)
    if path is None or not path.is_file():
        raise LookupError("not found")
    return (200, {"__file": str(path)})


def handle_job_status(req: Req):
    with _JOB_LOCK:
        job = _JOBS.get(req.groups.get("id", ""))
        snapshot = dict(job) if job is not None else None
    if snapshot is None:
        raise LookupError("unknown job")
    return (200, snapshot)


GOAL_TEXT_MAX = 600


def handle_goal_plan(req: Req):
    """POST /api/v4/goal/plan: the owner's words -> a scoped goal plan."""
    from opsr.lab import goals as _goals
    body = req.json if isinstance(req.json, dict) else {}
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text: required")
    if len(text) > GOAL_TEXT_MAX:
        raise ValueError("text: must be at most %d characters" % GOAL_TEXT_MAX)
    config = body.get("config")
    if config is not None and not isinstance(config, dict):
        raise ValueError("config: must be an object")
    story = body.get("story")
    if config is None and isinstance(story, str) and story:
        try:
            _status, bundle = handle_story_by_id(
                Req(method="GET", path="", groups={"id": story}))
            cfg = bundle.get("config") if isinstance(bundle, dict) else None
            config = cfg if isinstance(cfg, dict) else None
        except LookupError:
            config = None
    mode = body.get("mode")
    session = body.get("session", "anon") or "anon"
    plan = _goals.plan_goal(text.strip(), config,
                            mode=mode if isinstance(mode, str) else None,
                            session=session)
    row = _goals.GOALS[plan["goal"]]
    levers = list(plan["levers"])
    return (200, {
        "goal": plan["goal"], "label": row["label"], "detail": row["detail"],
        "metric_label": row["metric_label"],
        "levers": [{"id": k, "label": _goals.LEVER_LABELS[k]} for k in levers],
        "locked": [{"id": k, "label": _goals.LEVER_LABELS[k]}
                   for k in _goals.locked_levers(levers)],
        "why": plan["why"], "source": plan["source"]})


_BUILTINS = {
    "builtin:goal_plan": handle_goal_plan,
    "builtin:owner_static": handle_owner_static,
    "builtin:story_asset": handle_story_asset,
    "builtin:stories_index": handle_stories_index,
    "builtin:story_by_id": handle_story_by_id,
    "builtin:media": handle_media,
    "builtin:job_status": handle_job_status,
}


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def _send_file(handler, path_str: str) -> None:
    path = Path(path_str)
    suffix = path.suffix.lower()
    mime = _MIME.get(suffix, "application/octet-stream")
    try:
        body = path.read_bytes()
    except OSError:
        handler._send_json({"error": "not found"}, 404)
        return
    handler.send_response(200)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-cache")
    handler.end_headers()
    handler.wfile.write(body)


def _send_stub(handler, text: str, mime: str) -> None:
    body = text.encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-cache")
    handler.end_headers()
    handler.wfile.write(body)


def _check_session(query: dict, body_json) -> None:
    session = "anon"
    if "session" in query:
        values = query["session"]
        session = values[0] if isinstance(values, list) else values
    elif isinstance(body_json, dict) and "session" in body_json:
        session = body_json["session"]
    if not isinstance(session, str) or not SESSION_RE.fullmatch(session):
        raise ValueError("bad session")


def dispatch(handler, method: str, path: str) -> None:
    """Route one request; always sends exactly one response."""
    raw_path = getattr(handler, "path", path or "")
    query: dict = {}
    if "?" in raw_path:
        query = parse_qs(raw_path.split("?", 1)[1], keep_blank_values=True)
    clean = (path or "").split("?", 1)[0]
    headers = {}
    try:
        for key in ("X-Filename", "x-filename", "Content-Length", "content-length"):
            value = handler.headers.get(key)
            if value is not None:
                headers[key] = value
    except Exception:
        headers = {}

    match = None
    route = None
    for cand in ROUTES:
        cand_method, pattern, _, _, _ = cand
        if cand_method != method:
            continue
        found = re.match(pattern, clean)
        if found:
            match, route = found, cand
            break
    if route is None:
        if method == "POST":
            found = re.match(r"^/api/v4/jobs/(?P<kind>[^/]+)$", clean)
            if found and found.group("kind") in JOB_KINDS:
                route = (method, r"^/api/v4/jobs/(?P<kind>[^/]+)$",
                         JOB_KINDS[found.group("kind")][0], "json", 20_000_000)
                match = found
    if route is None or match is None:
        handler._send_json({"error": "not found"}, 404)
        return
    _, _, target, body_kind, limit = route

    body_json = None
    body_raw = None
    if body_kind != "none":
        try:
            length = int(headers.get("Content-Length",
                                     headers.get("content-length") or 0) or 0)
        except ValueError:
            length = 0
        if length > limit:
            handler._send_json({"error": "body too large"}, 413)
            return
        try:
            data = handler.rfile.read(length) if length > 0 else b""
        except Exception:
            data = b""
        if body_kind == "raw":
            body_raw = data
        else:
            try:
                body_json = json.loads((data or b"{}").decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                handler._send_json({"error": "body must be JSON"}, 400)
                return
    try:
        _check_session(query, body_json)
    except ValueError as exc:
        handler._send_json({"error": str(exc)}, 400)
        return

    req = Req(method=method, path=clean, groups=match.groupdict(),
              query=query, json=body_json, raw=body_raw, headers=headers)
    if target.startswith("builtin:"):
        try:
            status, obj = _BUILTINS[target](req)
        except LookupError:
            handler._send_json({"error": "not found"}, 404)
            return
        except ValueError as exc:
            handler._send_json({"error": str(exc)}, 400)
            return
        except Exception as exc:
            if type(exc).__name__ == "GateClosed":
                handler._send_json({"error": "gate closed",
                                    "level": getattr(exc, "level", None),
                                    "message": getattr(exc, "message", str(exc))}, 409)
            else:
                handler._send_json({"error": type(exc).__name__}, 500)
            return
        if isinstance(obj, dict) and "__file" in obj:
            _send_file(handler, obj["__file"])
            return
        if isinstance(obj, dict) and "__stub" in obj:
            _send_stub(handler, obj["__stub"], obj.get("__mime", _MIME[".js"]))
            return
        handler._send_json(obj, status)
        return

    if target.endswith(":prepare_story") or re.match(
            r"^/api/v4/jobs/[^/]+$", clean) and method == "POST":
        kind = match.groupdict().get("kind", "story")
        if clean.startswith("/api/v4/jobs/") and kind in JOB_KINDS:
            try:
                job_id = start_job(kind, body_json if isinstance(body_json, dict)
                                   else {})
            except ValueError as exc:
                handler._send_json({"error": str(exc)}, 400)
                return
            except ImportError:
                handler._send_json(
                    {"error": "not built yet: %s" % JOB_KINDS[kind][0].split(":")[0]},
                    503)
                return
            except Exception as exc:
                if type(exc).__name__ == "GateClosed":
                    handler._send_json({"error": "gate closed",
                                        "level": getattr(exc, "level", None),
                                        "message": getattr(exc, "message", str(exc))},
                                       409)
                else:
                    handler._send_json({"error": type(exc).__name__}, 500)
                return
            handler._send_json({"job": job_id})
            return
    try:
        func = _import_ref(target)
    except ImportError:
        handler._send_json(
            {"error": "not built yet: %s" % target.split(":")[0]}, 503)
        return
    try:
        status, obj = func(req)
    except ValueError as exc:
        handler._send_json({"error": str(exc)}, 400)
        return
    except LookupError:
        handler._send_json({"error": "not found"}, 404)
        return
    except ImportError:
        handler._send_json(
            {"error": "not built yet: %s" % target.split(":")[0]}, 503)
        return
    except Exception as exc:
        if type(exc).__name__ == "GateClosed":
            handler._send_json({"error": "gate closed",
                                "level": getattr(exc, "level", None),
                                "message": getattr(exc, "message", str(exc))}, 409)
        else:
            handler._send_json({"error": type(exc).__name__}, 500)
        return
    handler._send_json(obj, status)
