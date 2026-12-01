import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import local_worker


def test_co2e_none_energy():
    assert local_worker.co2e_from_energy(None) is None


def test_co2e_none_grid():
    # Grid intensity is set from env; if not set, returns None.
    # Temporarily unset.
    orig = local_worker.GRID_INTENSITY
    local_worker.GRID_INTENSITY = None
    assert local_worker.co2e_from_energy(1.0) is None
    local_worker.GRID_INTENSITY = orig


def test_co2e_valid():
    local_worker.GRID_INTENSITY = 386.0
    result = local_worker.co2e_from_energy(1.0)
    assert result is not None
    assert result > 0
    # 1 Wh = 0.001 kWh * 386 = 0.386 g
    assert abs(result - 0.386) < 0.001


def test_co2e_negative():
    local_worker.GRID_INTENSITY = 386.0
    assert local_worker.co2e_from_energy(-1.0) is None


def test_co2e_non_numeric():
    local_worker.GRID_INTENSITY = 386.0
    assert local_worker.co2e_from_energy("abc") is None
