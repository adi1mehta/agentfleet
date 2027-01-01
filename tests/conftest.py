import pytest


@pytest.fixture(autouse=True)
def set_scratch_home(tmp_path, monkeypatch):
    """A test that opens the log in its own process gets its fleet's scratch log, never the real one."""
    monkeypatch.setenv("AGENTFLEET_HOME", str(tmp_path / "home"))
