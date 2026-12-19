import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from synth import write_fcs  # noqa: E402

from cytowb.engine import Engine  # noqa: E402


@pytest.fixture(scope="session")
def fcs_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("data") / "synth.fcs"
    write_fcs(path, 50_000, seed=1)
    return path


@pytest.fixture()
def engine(tmp_path):
    return Engine(cache_dir=tmp_path)


@pytest.fixture(autouse=True)
def _private_config(tmp_path_factory, monkeypatch):
    """Compensation presets and result files are per-user files: keep the tests away from the real ones."""
    monkeypatch.setenv("CYTOWB_DERIVED_DIR", str(tmp_path_factory.mktemp("derived")))
    monkeypatch.setenv("CYTOWB_CONFIG", str(tmp_path_factory.mktemp("config")))
