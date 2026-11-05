"""Gallery story pins and build_stories budget accounting."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

from opsr.lab.floor_config import floor_hash, preset_config

ROOT = Path(__file__).resolve().parent.parent
PINS = {
    "floor_A": "7228ca17afd1d8bd2290c06baf9c5001c6f7f95f9d463d40b17a4710a261a9f6",
    "A": "f5d30515716770de374ea77b1cb8e31c65fe47324f03301a2ca3254f09104a0d",
    "B": "eb5c8b99a3f62232f170df77519801083bc679b0813ba9fc31da6a0a1c7b3b24",
    "C": "168356ce690608d9ee05c0f31bfc1b812073c125ef87d3a549c711d555159e27",
    "D": "4e07a5fc8f27d81daac3ba773b6f3ffd97c45295c291a8b2d2d6e0516b9aa16d",
}


def test_pins():
    assert floor_hash(preset_config("A")) == PINS["floor_A"]
    for pid in ("A", "B", "C", "D"):
        raw = (ROOT / "data" / "stories" / ("%s.json" % pid)).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == PINS[pid]


def test_build_one_budget_and_out(monkeypatch, tmp_path):
    import scripts.build_stories as bs
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps(
        {"story_id": "A", "improve": {"muse": {"mode": "mock", "calls": 2, "usd": 0.05}}}),
        encoding="utf-8")

    def _fake_job(prepared, ctx):
        return {"story_id": "A", "path": str(bundle)}

    monkeypatch.setattr("opsr.lab.story_bundle.job_story", _fake_job)
    out_dir = tmp_path / "out"
    budget = {"calls": 0, "usd": 0.0}
    res = bs.build_one("A", "mock", out_dir, budget)
    assert Path(res["path"]).parent == out_dir
    assert Path(res["path"]).is_file()
    cache = json.loads((out_dir / "muse_cache_A.json").read_text(encoding="utf-8"))
    assert cache == {"mode": "mock", "calls": 2, "usd": 0.05}
    assert budget == {"calls": 2, "usd": 0.05}


def test_build_one_strict_patch(monkeypatch, tmp_path):
    import scripts.build_stories as bs
    import pytest
    entry = json.loads((ROOT / "data" / "stories" / "A.json").read_text(encoding="utf-8"))
    entry["patch"] = {"nope": {"x": 1}}
    monkeypatch.setattr(bs, "_load_entry", lambda pid: entry)
    try:
        bs.build_one("A", "mock", tmp_path / "o2", {"calls": 0, "usd": 0.0})
    except Exception:
        return
    raise AssertionError("invalid patch must raise")
