"""UI1a router tests (SPEC_FLOORLAB_V4 section 4.5)."""

import io
import json
import sys
import time

import pytest

from opsr.studio import v4_routes
from opsr.studio.v4_routes import JobCtx


class _Headers(dict):
    def get(self, key, default=None):
        for stored, value in self.items():
            if stored.lower() == key.lower():
                return value
        return default


class _FakeHandler:
    def __init__(self, path, method="GET", body=b"", headers=None):
        self.path = path
        self.method = method
        self.headers = _Headers(headers or {})
        if body and "Content-Length" not in self.headers:
            self.headers["Content-Length"] = str(len(body))
        self.rfile = io.BytesIO(body)
        self.sent = None

    def _send_json(self, obj, status=200):
        self.sent = (status, obj)

    def send_response(self, status):
        self._status = status

    def send_header(self, key, value):
        pass

    def end_headers(self):
        pass

    def finish_file(self, body, mime):
        self.sent = (self._status, body)


def _call(handler):
    # Patch raw-file sending to capture bytes.
    body_holder = {}
    orig_file = v4_routes._send_file
    orig_stub = v4_routes._send_stub

    def _file(h, path_str):
        from pathlib import Path
        h.sent = (200, Path(path_str).read_bytes())

    def _stub(h, text, mime):
        h.sent = (200, text.encode())

    v4_routes._send_file = _file
    v4_routes._send_stub = _stub
    try:
        v4_routes.dispatch(handler, handler.method, handler.path.split("?")[0])
    finally:
        v4_routes._send_file = orig_file
        v4_routes._send_stub = orig_stub
        body_holder.update()
    return handler.sent


def test_owner_static_and_stubs():
    status, body = _call(_FakeHandler("/owner/fixture_story.json"))
    assert status == 200 and b"floorlab.story/2" in body
    status, body = _call(_FakeHandler("/owner/fixture_sketch.svg"))
    assert status == 200 and b"<svg" in body
    status, body = _call(_FakeHandler("/owner/x.js"))
    assert status == 200 and b"not built yet" in body
    status, body = _call(_FakeHandler("/assets/story_scenes.js"))
    assert status == 200 and b"OpsStory" in body
    status, body = _call(_FakeHandler("/assets/story_missing.js"))
    assert status == 200 and b"not built yet" in body


def test_owner_bad_names_404():
    assert _call(_FakeHandler("/owner/x.py"))[0] == 404
    assert _call(_FakeHandler("/owner/../server.py"))[0] == 404
    assert _call(_FakeHandler("/owner/x.png"))[0] == 404


def test_unimportable_module_is_503():
    handler = _FakeHandler("/api/v4/floor/presets")
    assert _call(handler)[0] in (200, 503)
    routes = [("GET", r"^/api/v4/nope$", "no.such.module:fn", "none", 0)]
    import opsr.studio.v4_routes as vr
    old = vr.ROUTES
    vr.ROUTES = routes
    try:
        assert _call(_FakeHandler("/api/v4/nope"))[0] == 503
    finally:
        vr.ROUTES = old


def _fake_module(monkeypatch, name, **attrs):
    module = type(sys)("fake_" + name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules["fake_" + name] = module
    monkeypatch.delitem(sys.modules, "fake_" + name, raising=False)
    sys.modules["fake_" + name] = module
    return "fake_" + name


def test_error_mapping(monkeypatch):
    def _boom(req):
        raise ValueError("bad input")
    mod = _fake_module(monkeypatch, "err400", fn=_boom)
    routes = [("GET", r"^/api/v4/boom$", mod + ":fn", "none", 0)]
    import opsr.studio.v4_routes as vr
    old = vr.ROUTES
    vr.ROUTES = routes
    try:
        status, obj = _call(_FakeHandler("/api/v4/boom"))
        assert status == 400 and obj["error"] == "bad input"
    finally:
        vr.ROUTES = old

    class GateClosed(Exception):
        def __init__(self):
            super().__init__("closed")
            self.level = "not_checked"
            self.message = "check first"

    def _gate(req):
        raise GateClosed()
    mod = _fake_module(monkeypatch, "err409", fn=_gate)
    vr.ROUTES = [("GET", r"^/api/v4/gate$", mod + ":fn", "none", 0)]
    try:
        status, obj = _call(_FakeHandler("/api/v4/gate"))
        assert status == 409 and obj["level"] == "not_checked"
    finally:
        vr.ROUTES = old

    big = b"x" * 20
    handler = _FakeHandler("/api/v4/intake/answers", method="POST", body=big,
                           headers={"Content-Length": str(1_000_001)})
    vr.ROUTES = old
    assert _call(handler)[0] == 413


def test_fake_job_running_to_done(monkeypatch):
    def prepare(args, ctx):
        ctx.progress(0.1, stage="start")
        return {"n": 1}

    def run(prepared, ctx):
        ctx.partial({"half": True})
        ctx.progress(0.5, stage="mid")
        time.sleep(0.05)
        return {"ok": True}

    mod = _fake_module(monkeypatch, "job1", prepare=prepare, run=run)
    monkeypatch.setitem(v4_routes.JOB_KINDS, "fake1",
                        (mod + ":prepare", mod + ":run"))
    body = json.dumps({}).encode()
    handler = _FakeHandler("/api/v4/jobs/fake1", method="POST", body=body,
                           headers={"Content-Type": "application/json",
                                    "Content-Length": str(len(body))})
    status, obj = _call(handler)
    assert status == 200 and "job" in obj
    job_id = obj["job"]
    for _ in range(200):
        status, job = _call(_FakeHandler("/api/v4/jobs/" + job_id))
        assert status == 200
        if job["status"] == "done":
            assert job["progress"] == 1.0 and job["result"] == {"ok": True}
            assert job["partial"] == {"half": True}
            break
        time.sleep(0.02)
    else:
        raise AssertionError("job never finished")
    ctx = JobCtx(job_id)
    assert ctx.result_of(job_id) == {"ok": True}


def test_unknown_job_404():
    assert _call(_FakeHandler("/api/v4/jobs/nope-999"))[0] == 404


def test_stories_index_and_story():
    status, obj = _call(_FakeHandler("/api/v4/stories/index"))
    assert status == 200 and "fixture" in obj["stories"]
    status, obj = _call(_FakeHandler("/api/v4/stories/fixture"))
    assert status == 200 and obj["story_id"] == "fixture"
    status, obj = _call(_FakeHandler("/api/v4/stories/A"))
    assert (status == 200) or (status == 404 and obj == {"error": "story not built"})


def test_owner_tracks_static():
    import json as _json

    status, body = _call(_FakeHandler("/owner/tracks/story.json"))
    assert status == 200
    _json.loads(body.decode("utf-8"))
    assert _call(_FakeHandler("/owner/tracks/../owner.js"))[0] == 404
    assert _call(_FakeHandler("/owner/tracks/%2e%2e/owner.js"))[0] == 404
    assert _call(_FakeHandler("/owner/tracks/nope.json"))[0] == 404
