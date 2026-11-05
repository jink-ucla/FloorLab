import pytest


@pytest.fixture(autouse=True)
def _reset_shared_mock():
    import opsr.lab.muse as muse

    if hasattr(muse, "_SHARED_MOCK"):
        muse._SHARED_MOCK = None
    yield
