"""A defensible external baseline for one cloud text prompt.

Cloud providers do not expose per-request energy, so Carbon Cascade never shows
a cloud number as "measured". Instead it offers one clearly-labelled estimate
from a published source, with an explicit uncertainty envelope:

    Google (2025), "Measuring the environmental impact of delivering AI at
    Google Scale" reports a median of 0.24 Wh per Gemini Apps text prompt.

The x0.5-x2 envelope below is our own sensitivity range, not a published
confidence interval. The Google figure covers the whole serving stack (model,
accelerators, host, idle overhead); local NVML energy covers the GPU only, so a
local-vs-cloud comparison is directional and likely understates local energy.
Every string here is designed to travel with the number.
"""

from __future__ import annotations

import math

SOURCE = (
    "Google (2025), “Measuring the environmental impact of delivering AI at "
    "Google Scale” — median Gemini Apps text prompt"
)
ENVELOPE = "×0.5–×2 sensitivity envelope (our assumption, not a published CI)"
CLOUD_MEDIAN_WH = 0.24
CLOUD_LOW_WH = 0.12
CLOUD_HIGH_WH = 0.48

CAVEAT = (
    "Cloud energy is not measured on this machine. The point value is a published "
    "median and the range is an explicit sensitivity envelope. Google's figure "
    "covers the full serving stack; local NVML energy covers the GPU only, so the "
    "comparison is directional, not a benchmark."
)


def _positive(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def estimate(grid_intensity: float | None) -> dict:
    """Cloud energy/CO2e estimate for one prompt, with its range and source."""
    grid = _positive(grid_intensity)
    if grid is None:
        return {
            "energy_wh": CLOUD_MEDIAN_WH,
            "energy_low_wh": CLOUD_LOW_WH,
            "energy_high_wh": CLOUD_HIGH_WH,
            "co2e_g": None,
            "co2e_low_g": None,
            "co2e_high_g": None,
            "source": SOURCE,
            "envelope": ENVELOPE,
            "caveat": CAVEAT,
            "estimated": True,
        }
    return {
        "energy_wh": CLOUD_MEDIAN_WH,
        "energy_low_wh": CLOUD_LOW_WH,
        "energy_high_wh": CLOUD_HIGH_WH,
        "co2e_g": round(CLOUD_MEDIAN_WH / 1000.0 * grid, 6),
        "co2e_low_g": round(CLOUD_LOW_WH / 1000.0 * grid, 6),
        "co2e_high_g": round(CLOUD_HIGH_WH / 1000.0 * grid, 6),
        "source": SOURCE,
        "envelope": ENVELOPE,
        "caveat": CAVEAT,
        "estimated": True,
    }


def compare(local_energy_wh, grid_intensity: float | None) -> dict | None:
    """Local measured energy vs the cloud estimate, with a savings range.

    Returns None when the local measurement is missing or non-positive; the
    dashboard must not turn a missing measurement into a ratio.
    """
    local = _positive(local_energy_wh)
    if local is None:
        return None
    cloud = estimate(grid_intensity)
    savings = 1.0 - local / CLOUD_MEDIAN_WH
    # Lowest saving uses the largest plausible cloud value; highest uses the smallest.
    savings_low = 1.0 - local / CLOUD_HIGH_WH
    savings_high = 1.0 - local / CLOUD_LOW_WH
    return {
        "local_energy_wh": local,
        "cloud_energy_wh": CLOUD_MEDIAN_WH,
        "cloud_low_wh": CLOUD_LOW_WH,
        "cloud_high_wh": CLOUD_HIGH_WH,
        "savings": savings,
        "savings_low": min(savings_low, savings_high),
        "savings_high": max(savings_low, savings_high),
        "local_co2e_g": (round(local / 1000.0 * float(grid_intensity), 6)
                         if _positive(grid_intensity) else None),
        "cloud_co2e_g": cloud["co2e_g"],
        "cloud_co2e_low_g": cloud["co2e_low_g"],
        "cloud_co2e_high_g": cloud["co2e_high_g"],
        "source": SOURCE,
        "envelope": ENVELOPE,
        "caveat": CAVEAT,
        "estimated": True,
    }
