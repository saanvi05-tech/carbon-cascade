import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from router import _carbon_signal, _grid_intensity


def test_no_factor():
    aware, text = _carbon_signal(None)
    assert aware is False
    assert "unavailable" in text.lower()


def test_high_grid():
    aware, text = _carbon_signal(400.0)
    assert aware is True
    assert "high" in text.lower()


def test_low_grid():
    aware, text = _carbon_signal(200.0)
    assert aware is True
    assert "recorded" in text.lower()


def test_invalid_factor():
    import os
    os.environ["CARBON_CASCADE_GRID_INTENSITY"] = "abc"
    assert _grid_intensity() is None
    del os.environ["CARBON_CASCADE_GRID_INTENSITY"]

    os.environ["CARBON_CASCADE_GRID_INTENSITY"] = "5000"
    assert _grid_intensity() is None
    del os.environ["CARBON_CASCADE_GRID_INTENSITY"]
