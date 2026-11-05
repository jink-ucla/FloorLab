"""JOB1: pool runs return what one-after-another runs return, share the cache,
and a pool worker has no MODEL_API_KEY."""
import copy
import os

import pytest

from opsr.lab import batch as B
from opsr.lab.floor_config import preset_config


def _jobs():
    cfg = preset_config("A")
    return [
        {"config": cfg, "day": "march:1"},
        {"config": cfg, "day": "march:2", "knob": {"shelf_s_per_line": 9.0}},
        {"config": cfg, "day": "november:1",
         "patch": {"layout": {"n_pack_stations": 2}}, "knob": {"walk_m_per_s": 1.2}},
        {"config": cfg, "day": "march:1"},  # repeat: second one is a cache hit
    ]


def _same(a, b):
    """Records equal except the wall-clock field."""
    a, b = copy.deepcopy(a), copy.deepcopy(b)
    for r in a + b:
        r.pop("ms", None)
    return a == b


@pytest.fixture(autouse=True)
def _clean():
    B.clear_cache()
    saved = B.default_workers()
    yield
    B.set_default_workers(saved)
    B.shutdown_pool()
    B.clear_cache()


@pytest.mark.parametrize("keep", [False, True])
def test_pool_equals_sequential(keep):
    seq = B.run_many(_jobs(), workers=0, keep_payload=keep)
    B.clear_cache()
    par = B.run_many(_jobs(), workers=2, keep_payload=keep)
    assert len(seq) == len(par) == 4
    assert all(r["error"] is None for r in seq)
    assert _same(seq, par)
    assert [r["day"] for r in par] == ["march:1", "march:2", "november:1", "march:1"]


def test_pool_fills_and_uses_run_day_cache():
    jobs = _jobs()[:2]
    par = B.run_many(jobs, workers=2, keep_payload=True)
    assert [r["key"] in B._SCORE_CACHE for r in par] == [True, True]
    assert [r["key"] in B._PAYLOAD_CACHE for r in par] == [True, True]
    # run_day now answers from the cache the pool filled
    hit = B.run_day(jobs[0]["config"], "march:1", None, keep_payload=True)
    assert hit["ms"] == 0.0 and hit["score"] == par[0]["score"]
    assert hit["payload"] == par[0]["payload"]
    # and a second pool run is answered from the cache without the pool
    again = B.run_many(jobs, workers=2, keep_payload=True)
    assert all(r["ms"] == 0.0 for r in again)
    assert _same(par, again)
    # a sequential run fills the cache the pool reads
    B.clear_cache()
    seq = B.run_many(jobs, workers=0)
    assert all(r["key"] in B._SCORE_CACHE for r in seq)
    assert all(r["ms"] == 0.0 for r in B.run_many(jobs, workers=2))


def test_default_workers_none_means_default(monkeypatch):
    calls = []
    real = B._pool_job

    def spy(args):
        calls.append(args)
        return real(args)
    monkeypatch.setattr(B, "_pool_job", spy)
    B.set_default_workers(0)
    B.run_many(_jobs()[:1])            # None -> default 0 -> sequential
    assert calls == []
    B.set_default_workers(2)
    B.clear_cache()
    B.run_many(_jobs()[:1], workers=0)  # explicit 0 stays sequential
    assert calls == []
    assert B.default_workers() == 2


def _env_probe(_):
    return os.environ.get("MODEL_API_KEY"), [k for k in os.environ if k.startswith("META_")]


def test_pool_worker_has_no_model_api_key(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "not-a-real-key")
    monkeypatch.setenv("META_PROBE", "x")
    B.shutdown_pool()
    B.run_many(_jobs()[:1], workers=1)   # starts the pool (children inherit env)
    assert B._POOL is not None
    key, meta = B._POOL.submit(_env_probe, 0).result(timeout=120)
    assert key is None and meta == []


def _pid_probe(_):
    return os.getpid()


def test_pool_worker_exits_when_parent_is_force_killed(tmp_path):
    """A force-killed parent (TerminateProcess) must not leave workers behind."""
    import subprocess
    import sys
    import time
    pidfile = tmp_path / "pids.txt"
    code = (
        "import os, sys, time\n"
        "from opsr.lab import batch as B\n"
        "if __name__ == '__main__':\n"
        "    import concurrent.futures as f\n"
        "    import multiprocessing as m\n"
        "    p = f.ProcessPoolExecutor(max_workers=1, mp_context=m.get_context('spawn'),\n"
        "                              initializer=B._pool_init)\n"
        "    pid = p.submit(os.getpid).result(timeout=120)\n"
        "    open(sys.argv[1], 'w').write(str(pid))\n"
        "    time.sleep(600)\n"
    )
    env = dict(os.environ, MODEL_API_KEY="")
    proc = subprocess.Popen([sys.executable, "-c", code, str(pidfile)], env=env,
                            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        for _ in range(240):
            if pidfile.exists() and pidfile.read_text():
                break
            time.sleep(0.5)
        wpid = int(pidfile.read_text())
        proc.kill()
        proc.wait(timeout=30)

        def alive(pid):
            if os.name == "nt":
                out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
                                     capture_output=True, text=True).stdout
                return str(pid) in out
            try:
                os.kill(pid, 0)
                return True
            except OSError:
                return False
        for _ in range(40):
            if not alive(wpid):
                break
            time.sleep(0.5)
        assert not alive(wpid)
    finally:
        proc.kill()
