"""Grid carbon-intensity readings with an explicit live/static label.

Provider priority (first configured provider wins):

1. Electricity Maps  — set ``ELECTRICITY_MAPS_TOKEN`` and ``CARBON_CASCADE_GRID_ZONE``.
2. WattTime          — set ``WATTTIME_USERNAME``, ``WATTTIME_PASSWORD`` and ``WATTTIME_BA``.
3. UK Carbon Intensity — keyless; used when the zone is ``GB``/``UK`` (the default demo zone).
4. Configured constant — ``CARBON_CASCADE_GRID_INTENSITY``; this is an assumption, never "live".

Every result carries the provider, zone, fetch time and a ``live`` flag so the
UI can label it precisely. Readings are cached for ``CARBON_CASCADE_GRID_TTL``
seconds (default 900) in a shared temp file, so the dashboard and the worker see
the same value and a short network outage keeps the last real reading, clearly
marked stale. Nothing here raises: a failure returns the configured fallback.
"""

from __future__ import annotations

import json
import math
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import requests

from config import get_setting

DEFAULT_ZONE = "GB"
DEFAULT_TTL = 900
STALE_LIMIT = 6 * 3600
MIN_VALUE = 0.0
MAX_VALUE = 2000.0

_CACHE: dict | None = None
_CACHE_PATH = Path(tempfile.gettempdir()) / "carbon-cascade-grid.json"


@dataclass(frozen=True)
class GridReading:
    """One grid factor plus the provenance needed to describe it honestly."""

    value: float | None
    source: str  # live | configured | none
    provider: str
    zone: str
    fetched_at: str | None
    age_seconds: int | None
    live: bool
    stale: bool
    note: str

    @property
    def label(self) -> str:
        if self.source == "live":
            return "LIVE" if not self.stale else "LIVE (cached)"
        if self.source == "configured":
            return "STATIC"
        return "N/A"

    @property
    def display(self) -> str:
        if self.value is None:
            return "N/A"
        return f"{self.value:g} g/kWh"

    def as_dict(self) -> dict:
        data = asdict(self)
        data["label"] = self.label
        data["display"] = self.display
        return data


def _valid(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < MIN_VALUE or number > MAX_VALUE:
        return None
    return round(number, 2)


def configured_value() -> float | None:
    """The static assumption from CARBON_CASCADE_GRID_INTENSITY, if any."""
    return _valid(get_setting("CARBON_CASCADE_GRID_INTENSITY"))


def _live_enabled() -> bool:
    raw = str(get_setting("CARBON_CASCADE_GRID_LIVE", "1") or "1").strip().lower()
    return raw not in {"0", "false", "off", "no", "disabled"}


def _zone() -> str:
    return str(get_setting("CARBON_CASCADE_GRID_ZONE", DEFAULT_ZONE) or DEFAULT_ZONE).strip()


def _ttl() -> int:
    raw = str(get_setting("CARBON_CASCADE_GRID_TTL", str(DEFAULT_TTL)) or "").strip()
    try:
        return max(60, min(86_400, int(raw)))
    except ValueError:
        return DEFAULT_TTL


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read_cache() -> dict | None:
    try:
        data = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if _valid(data.get("value")) is None or not isinstance(data.get("ts"), (int, float)):
        return None
    return data


def _write_cache(value: float, provider: str, zone: str) -> dict:
    entry = {
        "value": value,
        "provider": provider,
        "zone": zone,
        "ts": time.time(),
        "fetched_at": _now_iso(),
    }
    try:
        tmp = _CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry), encoding="utf-8")
        tmp.replace(_CACHE_PATH)
    except OSError:
        pass
    return entry


def _fetch_electricity_maps(zone: str, token: str) -> tuple[float | None, str]:
    response = requests.get(
        "https://api.electricitymap.org/v3/carbon-intensity/latest",
        params={"zone": zone},
        headers={"auth-token": token},
        timeout=6,
        allow_redirects=False,
    )
    response.raise_for_status()
    payload = response.json()
    return _valid(payload.get("carbonIntensity")), "Electricity Maps"


def _fetch_watttime(ba: str, username: str, password: str) -> tuple[float | None, str]:
    session = requests.Session()
    login = session.get(
        "https://api.watttime.org/v3/login",
        auth=(username, password),
        timeout=6,
        allow_redirects=False,
    )
    login.raise_for_status()
    token = str(login.json().get("token") or "")
    if not token:
        return None, "WattTime"
    response = session.get(
        "https://api.watttime.org/v3/forecast",
        params={"ba": ba},
        headers={"Authorization": f"Bearer {token}"},
        timeout=6,
        allow_redirects=False,
    )
    response.raise_for_status()
    points = response.json().get("data") or []
    value = points[0].get("value") if points else None
    return _valid(value), "WattTime"


def _fetch_uk() -> tuple[float | None, str]:
    response = requests.get(
        "https://api.carbonintensity.org.uk/intensity",
        timeout=6,
        allow_redirects=False,
    )
    response.raise_for_status()
    window = (response.json().get("data") or [{}])[0]
    intensity = window.get("intensity") or {}
    value = intensity.get("actual")
    if value is None:
        value = intensity.get("forecast")
    return _valid(value), "UK Carbon Intensity (NESO)"


def _live_provider(zone: str) -> tuple[Callable[[], tuple[float | None, str]], str] | None:
    token = str(get_setting("ELECTRICITY_MAPS_TOKEN") or "").strip()
    if token:
        return (lambda: _fetch_electricity_maps(zone, token)), "Electricity Maps"

    username = str(get_setting("WATTTIME_USERNAME") or "").strip()
    password = str(get_setting("WATTTIME_PASSWORD") or "").strip()
    ba = str(get_setting("WATTTIME_BA") or "").strip()
    if username and password and ba:
        return (lambda: _fetch_watttime(ba, username, password)), "WattTime"

    if zone.upper() in {"GB", "UK", "GB-UKM", "GB-LONDON"}:
        return _fetch_uk, "UK Carbon Intensity (NESO)"

    return None


def _from_cache(entry: dict, now: float, *, stale: bool) -> GridReading:
    age = max(0, int(now - float(entry.get("ts") or now)))
    value = _valid(entry.get("value"))
    provider = str(entry.get("provider") or "live grid")
    zone = str(entry.get("zone") or _zone())
    fetched_at = str(entry.get("fetched_at") or "") or None
    if stale:
        note = (
            f"Last live reading from {provider} for zone {zone}, {age // 60} min old. "
            "The live feed is unreachable right now; this is a cached reading, not a new one."
        )
    else:
        note = f"Live {zone} grid via {provider}, fetched {max(1, age // 60)} min ago."
    return GridReading(
        value=value,
        source="live",
        provider=provider,
        zone=zone,
        fetched_at=fetched_at,
        age_seconds=age,
        live=True,
        stale=stale,
        note=note,
    )


def _configured(now: float) -> GridReading:
    value = configured_value()
    zone = _zone()
    if value is None:
        return GridReading(
            value=None,
            source="none",
            provider="unavailable",
            zone=zone,
            fetched_at=None,
            age_seconds=None,
            live=False,
            stale=False,
            note="No live grid feed and no configured grid factor; CO2e stays N/A.",
        )
    return GridReading(
        value=value,
        source="configured",
        provider="configured constant",
        zone=zone,
        fetched_at=None,
        age_seconds=None,
        live=False,
        stale=False,
        note=(
            f"Static assumption from CARBON_CASCADE_GRID_INTENSITY ({value:g} g/kWh). "
            "This is not a live grid reading."
        ),
    )


def get_grid(force: bool = False) -> GridReading:
    """Return the best available grid reading, labelled live or configured."""
    global _CACHE
    now = time.time()
    ttl = _ttl()

    if not force and _CACHE is not None:
        age = now - float(_CACHE.get("ts") or 0)
        if age < ttl:
            return _from_cache(_CACHE, now, stale=False)

    if _live_enabled():
        disk = _read_cache()
        if not force and disk is not None and now - float(disk.get("ts") or 0) < ttl:
            _CACHE = disk
            return _from_cache(disk, now, stale=False)

        provider = _live_provider(_zone())
        if provider is not None:
            fetch, _name = provider
            try:
                value, provider_name = fetch()
            except (requests.RequestException, ValueError, KeyError, TypeError, OSError):
                value, provider_name = None, "live grid"
            if value is not None:
                entry = _write_cache(value, provider_name, _zone())
                _CACHE = entry
                return _from_cache(entry, now, stale=False)

        # Live failed or unsupported: keep the newest real reading for a while.
        for entry in (_CACHE, _read_cache()):
            if entry is None:
                continue
            age = now - float(entry.get("ts") or 0)
            if 0 <= age < STALE_LIMIT:
                _CACHE = entry
                return _from_cache(entry, now, stale=True)

    return _configured(now)


def grid_value() -> float | None:
    """Just the number, for callers that only need a factor."""
    return get_grid().value


def summary() -> dict:
    """Small JSON-safe payload for the dashboard, worker health and the card."""
    reading = get_grid()
    return {
        "value": reading.value,
        "display": reading.display,
        "label": reading.label,
        "source": reading.source,
        "provider": reading.provider,
        "zone": reading.zone,
        "live": reading.live,
        "stale": reading.stale,
        "age_seconds": reading.age_seconds,
        "fetched_at": reading.fetched_at,
        "note": reading.note,
    }


def invalidate() -> None:
    """Drop the in-process cache so the next call re-checks the live feed."""
    global _CACHE
    _CACHE = None
