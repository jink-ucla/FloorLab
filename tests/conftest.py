"""Shared test setup.

So that no test reaches Meta through the shell's settings, the model settings
opsr reads are removed from the environment before any test module is
imported: MODEL_API_KEY (with it a test could call Muse for real),
FLOORLAB_MUSE and FLOORLAB_PHOTO_READER (they change the model path) and the
META_* names opsr/search/llm.py reads (its ledger and budget). A test that
needs one sets it itself, with monkeypatch or with env= for a subprocess.
"""
import os

import pytest

MODEL_ENV = ("MODEL_API_KEY", "FLOORLAB_MUSE", "FLOORLAB_PHOTO_READER",
             "META_LEDGER", "META_BUDGET_USD", "META_LABEL")
_REMOVED: list = []


def pytest_configure(config):
    for name in MODEL_ENV:
        if name in os.environ:
            del os.environ[name]
            _REMOVED.append(name)


def pytest_report_header(config):
    if _REMOVED:
        return "model settings removed from the environment for this run: " + ", ".join(_REMOVED)


@pytest.fixture(autouse=True)
def _reset_shared_mock():
    import opsr.lab.muse as muse

    if hasattr(muse, "_SHARED_MOCK"):
        muse._SHARED_MOCK = None
    yield
