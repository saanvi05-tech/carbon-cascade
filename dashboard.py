"""
CARBON CASCADE - Command center dashboard
Intelligence That Thinks Green.

A Streamlit dashboard for Carbon Cascade analytics and interactive inference.
Analytics views read the existing `routing_logs` SQLite table. The Playground
calls the existing router/providers and logs inference results through router.py.
It never invents a measurement: anything missing is shown as N/A.

Run:   streamlit run dashboard.py
Setup: optionally point at a database with the CARBON_CASCADE_DB environment
       variable, or paste the path in the sidebar.

Measurement rules enforced here
  * Missing values are NaN internally and render as "N/A" - never 0.
  * GPU energy (NVML) covers the whole GPU during the monitoring window. It does
    not isolate the model from background GPU activity.
  * Cloud (Gemini) energy is never estimated. CO2e is displayed exactly as
    recorded in the database and is never derived here.
  * Benchmark comparisons only appear when baseline rows exist in the database.
"""

from __future__ import annotations

import html
import json
import logging
import math
import os
import sqlite3
import time
from contextlib import closing, suppress
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

import cloud_baseline
import data_protection
import database as cc_db
import grid_intensity as grid
import prompt_cache
import site_features as sf
from config import get_setting
from providers import gemini_ready
from security_utils import APP_ROOT, csv_safe, safe_db_path

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

st.set_page_config(
    page_title="Carbon Cascade",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)

from constants import (
    CHART_COLORS,
    CLOUD,
    COMPLEXITY_COLORS,
    COMPLEXITY_ORDER,
    EXPECTED_COLS,
    FAILED_STATUS,
    INFERENCE_STATUSES,
    ISSUES_URL,
    LOCAL,
    NAV_LABELS,
    NON_INFERENCE_PROVIDERS,
    PAGE_BY_SLUG,
    PAGE_SLUGS,
    PAGES,
    PROOF_PAGES,
    REPO_URL,
    SUCCESS_STATUSES,
    TIER_COLORS,
    UNKNOWN,
    C,
)
from styles import CSS

# --------------------------------------------------------------------------- #
# Formatting helpers (missing -> "N/A", never 0)
# --------------------------------------------------------------------------- #

def f_int(v) -> str:
    return "N/A" if pd.isna(v) else f"{int(v):,}"

def f_num(v, digits: int = 1, unit: str = "") -> str:
    return "N/A" if pd.isna(v) else f"{v:,.{digits}f}{unit}"

def f_sig(v, unit: str = "") -> str:
    """Four significant digits - suits tiny Wh / g values."""
    return "N/A" if pd.isna(v) else f"{v:.4g}{unit}"

def f_pct(v) -> str:
    return f_num(v, 1, "%")

def rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"

# --------------------------------------------------------------------------- #
# Database access (read-only)
# --------------------------------------------------------------------------- #

def _safe_db_path(path: str, *, allow_env: bool = False) -> str:
    return safe_db_path(path, APP_ROOT, allow_env=allow_env)

def _ro_connection(path: str):
    """Validated, read-only SQLite connection; None means the path is not allowed."""
    safe = _safe_db_path(path, allow_env=True)
    if not safe:
        return None
    # as_uri() percent-encodes '#', '?' and spaces. Building the URI by hand let
    # those characters terminate the path before ?mode=ro, silently opening the
    # database read-write.
    uri = f"{Path(safe).resolve().as_uri()}?mode=ro"
    return closing(sqlite3.connect(uri, uri=True))

def _has_routing_logs(path: str) -> bool:
    connection = _ro_connection(path)
    if connection is None:
        return False
    try:
        with connection as con:
            row = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='routing_logs'"
            ).fetchone()
            return row is not None
    except (sqlite3.Error, OSError, ValueError):
        return False

def _db_candidates():
    """Likely database locations, most specific first."""
    env = os.environ.get("CARBON_CASCADE_DB")
    if env:
        yield env
    try:  # reuse the project's own configuration when it exposes a path
        import database  # type: ignore

        for attr in ("DB_PATH", "DATABASE_PATH", "DB_FILE", "DB_NAME", "DATABASE"):
            value = getattr(database, attr, None)
            if value:
                yield str(value)
    except Exception:
        pass
    yield from ("carbon_cascade.db", "routing_logs.db", "carbon.db", "logs.db")
    yield from sorted(
        str(p)
        for pattern in ("*.db", "data/*.db", "*.sqlite*")
        for p in APP_ROOT.glob(pattern)
    )

def discover_db() -> str:
    for candidate in _db_candidates():
        safe = _safe_db_path(candidate, allow_env=True)
        if safe and _has_routing_logs(safe):
            return safe
    return ""

@st.cache_data(ttl=30, show_spinner=False)
def load_logs(db_path: str, limit: int, refresh_token: int) -> pd.DataFrame:
    """Read the newest `limit` rows. `refresh_token` busts the cache on demand."""
    connection = _ro_connection(db_path)
    if connection is None:
        raise FileNotFoundError(db_path)
    limit = max(1, min(200_000, int(limit)))
    with connection as con:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='routing_logs'"
        ).fetchone()
        if not exists:
            raise LookupError("The database has no routing_logs table.")
        return pd.read_sql_query(
            "SELECT * FROM routing_logs ORDER BY rowid DESC LIMIT ?", con, params=(limit,)
        )

# --------------------------------------------------------------------------- #
# Data preparation
# --------------------------------------------------------------------------- #

def _lower(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip().str.lower()

def inference_latency(d: pd.DataFrame) -> pd.Series:
    """Latency values that represent an actual model call, not a demo or cache."""
    values = pd.to_numeric(d.get("latency_ms"), errors="coerce")
    real = (
        d["status_n"].isin(INFERENCE_STATUSES)
        & ~_lower(d["provider"]).isin(NON_INFERENCE_PROVIDERS)
        & values.notna()
        & (values > 0)
    )
    return values[real].dropna()

def _parse_time(s: pd.Series) -> pd.Series:
    try:
        t = pd.to_datetime(s, errors="coerce", utc=True, format="mixed")
    except (TypeError, ValueError):
        t = pd.to_datetime(s, errors="coerce", utc=True)
    return t.dt.tz_convert(None)

def prepare(raw: pd.DataFrame) -> pd.DataFrame:
    """Normalise raw rows. Unknown or missing values stay NaN / 'Unknown'."""
    df = raw.copy()
    missing = [c for c in EXPECTED_COLS if c not in df.columns]
    for c in missing:
        df[c] = np.nan
    df.attrs["missing"] = missing

    for c in ("latency_ms", "energy_wh", "co2e_g", "grid_intensity"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["ts"] = _parse_time(df["timestamp"])
    df["row_id"] = df["id"] if "id" not in missing else df.index

    lc = _lower(df["complexity"])
    df["complexity_n"] = lc.where(lc.isin(["simple", "moderate", "complex"]), "unknown").str.capitalize()

    blob = _lower(df["provider"]) + " " + _lower(df["selected_model"])
    df["tier"] = np.select(
        [blob.str.contains("gemini|cloud|google"), blob.str.contains("qwen|ollama|local")],
        [CLOUD, LOCAL],
        default=UNKNOWN,
    )

    df["escalated_b"] = _lower(df["escalated"]).isin(["1", "1.0", "true", "yes", "y", "t"])

    q = _lower(df["quality_check"])
    df["quality_n"] = np.select(
        [q.str.match(r"^(pass|ok|true|1|good|success)"), q.str.match(r"^(fail|false|0|bad|reject)")],
        ["Pass", "Fail"],
        default="N/A",
    )

    s, reason = _lower(df["request_status"]), _lower(df["routing_reason"])
    failed = s.str.contains("fail|error|timeout|exception")
    df["fallback_ev"] = s.str.contains("fallback") | reason.str.contains("fallback|backup")
    ok = s.str.contains("success|ok|complete|200")
    df["status_n"] = np.select(
        [failed, df["fallback_ev"], df["escalated_b"], ok],
        ["Failed", "Fallback", "Escalated", "Success"],
        default="Unknown",
    )

    m = _lower(df["measurement_method"])
    provider_l = _lower(df["provider"])
    df["energy_kind"] = np.select(
        [df["energy_wh"].isna(), m.str.contains("estimat|model|assum"), m.str.contains("nvml|measur|gpu")],
        ["Unavailable", "Estimated", "Measured (NVML)"],
        default="Unspecified method",
    )

    # Compact provenance badges: what kind of response this row actually was.
    df["is_cache"] = provider_l.str.contains("prompt cache|cache") | s.str.contains("cache")
    df["is_demo"] = provider_l.str.contains("demo|built-in") | s.str.contains("fallback")
    df["measurement_status"] = np.select(
        [df["is_cache"], df["is_demo"], df["tier"] == CLOUD,
         df["energy_wh"].notna() & m.str.contains("nvml|measur|gpu")],
        ["Cache", "Demo", "Cloud", "Measured"],
        default="N/A",
    )

    df["is_baseline"] = (m + " " + reason).str.contains("baseline|gemini_only|gemini-only|gemini only")
    return df

def group_metrics(d: pd.DataFrame) -> dict:
    """Every number the comparison tables and charts need for one group of rows."""
    n = len(d)
    known = int((d["status_n"] != "Unknown").sum())
    failed = int((d["status_n"] == FAILED_STATUS).sum())
    succeeded = int(d["status_n"].isin(SUCCESS_STATUSES).sum())
    unknown_status = int((d["status_n"] == "Unknown").sum())
    lat = inference_latency(d)
    en = d["energy_wh"].dropna()
    q_pass, q_fail = int((d["quality_n"] == "Pass").sum()), int((d["quality_n"] == "Fail").sum())
    tier_known = int(d["tier"].isin([LOCAL, CLOUD]).sum())
    cache_hits = int(d["is_cache"].sum()) if "is_cache" in d else 0
    nan = np.nan
    return {
        "requests": n,
        "succeeded": succeeded,
        "failed": failed,
        "unknown_status": unknown_status,
        "success_rate": succeeded / known * 100 if known else nan,
        "failure_rate": failed / known * 100 if known else nan,
        "latency_n": len(lat),
        "cache_hits": cache_hits,
        "cache_rate": cache_hits / n * 100 if n else nan,
        "avg_latency": lat.mean() if len(lat) else nan,
        "median_latency": lat.median() if len(lat) else nan,
        "p95_latency": lat.quantile(0.95) if len(lat) else nan,
        "energy_total": en.sum() if len(en) else nan,
        "energy_avg": en.mean() if len(en) else nan,
        "energy_cov": len(en) / n * 100 if n else nan,
        "co2e_total": d["co2e_g"].sum(min_count=1),
        "q_pass": q_pass,
        "q_fail": q_fail,
        "q_na": int((d["quality_n"] == "N/A").sum()),
        "pass_rate": q_pass / (q_pass + q_fail) * 100 if (q_pass + q_fail) else nan,
        "local_pct": (d["tier"] == LOCAL).sum() / tier_known * 100 if tier_known else nan,
        "esc_rate": d["escalated_b"].sum() / n * 100 if n else nan,
    }

METRIC_ROWS = [
    ("Requests", "requests", f_int),
    ("Successful responses", "succeeded", f_int),
    ("Success rate", "success_rate", f_pct),
    ("Failure rate", "failure_rate", f_pct),
    ("Real inference calls", "latency_n", f_int),
    ("Exact cache hits", "cache_hits", f_int),
    ("Exact cache hit rate", "cache_rate", f_pct),
    ("Average inference latency", "avg_latency", lambda v: f_num(v, 0, " ms")),
    ("Median inference latency", "median_latency", lambda v: f_num(v, 0, " ms")),
    ("P95 inference latency", "p95_latency", lambda v: f_num(v, 0, " ms")),
    ("GPU energy, total measured", "energy_total", lambda v: f_sig(v, " Wh")),
    ("GPU energy per request", "energy_avg", lambda v: f_sig(v, " Wh")),
    ("Requests with energy measured", "energy_cov", f_pct),
    ("CO₂e recorded", "co2e_total", lambda v: f_sig(v, " g")),
    ("Quality checks passed", "q_pass", f_int),
    ("Quality checks failed", "q_fail", f_int),
    ("Quality not evaluated", "q_na", f_int),
    ("Quality pass rate", "pass_rate", f_pct),
    ("Escalation rate", "esc_rate", f_pct),
]

# Side-by-side redesign: grouped rows keep every metric, but the centre column
# states the difference instead of leaving judges to compare two raw cells.
PERCENT_METRIC_KEYS = {
    "success_rate", "failure_rate", "cache_rate", "energy_cov", "pass_rate", "esc_rate",
}
RATIO_METRIC_KEYS = {
    "avg_latency", "median_latency", "p95_latency",
    "energy_total", "energy_avg", "co2e_total",
}
DIFF_GROUPS = (
    ("Routing and latency", [
        ("Requests", "requests", f_int, "none", "All logged rows"),
        ("Successful responses", "succeeded", f_int, "none", "Known successful responses"),
        ("Success rate", "success_rate", f_pct, "high", "Known statuses only"),
        ("Failure rate", "failure_rate", f_pct, "low", "Known statuses only; lower is better"),
        ("Unknown status", "unknown_status", f_int, "none", "No recorded request status"),
        ("Real inference calls", "latency_n", f_int, "none", "Demo, cache and failed rows excluded"),
        ("Average inference latency", "avg_latency", lambda v: f_num(v, 0, " ms"), "low", "Real calls only; lower is better"),
        ("Median inference latency", "median_latency", lambda v: f_num(v, 0, " ms"), "low", "Real calls only; lower is better"),
        ("P95 inference latency", "p95_latency", lambda v: f_num(v, 0, " ms"), "low", "Real calls only; lower is better"),
    ]),
    ("Cache and energy", [
        ("Exact cache hits", "cache_hits", f_int, "none", "No model call"),
        ("Exact cache hit rate", "cache_rate", f_pct, "high", "No model call"),
        ("GPU energy, total measured", "energy_total", lambda v: f_sig(v, " Wh"), "none", "Measured rows only; cloud is not estimated"),
        ("GPU energy per request", "energy_avg", lambda v: f_sig(v, " Wh"), "low", "Measured rows only; lower is better"),
        ("Requests with energy measured", "energy_cov", f_pct, "high", "Coverage of logged rows"),
        ("CO₂e recorded", "co2e_total", lambda v: f_sig(v, " g"), "none", "Exactly as recorded; never derived here"),
    ]),
    ("Quality and follow-up", [
        ("Quality checks passed", "q_pass", f_int, "high", "Checked answers that passed"),
        ("Quality checks failed", "q_fail", f_int, "low", "Checked answers that failed"),
        ("Quality not evaluated", "q_na", f_int, "low", "No recorded quality check"),
        ("Quality pass rate", "pass_rate", f_pct, "high", "Of checked answers"),
        ("Escalation rate", "esc_rate", f_pct, "low", "After a failed check or error; lower is better"),
    ]),
)

def _diff_badge(key: str, local, cloud, fmt, better: str) -> str:
    """One compact verdict for a row, with N/A never treated as zero."""
    if pd.isna(local) and pd.isna(cloud):
        return '<span class="cmp-badge tie">N/A</span>'
    if pd.isna(local):
        return '<span class="cmp-badge tie">Cloud only</span><small>Local value is unavailable</small>'
    if pd.isna(cloud):
        return '<span class="cmp-badge tie">Local only</span><small>Cloud value is unavailable</small>'
    if local == cloud:
        return '<span class="cmp-badge tie">Tie</span>'

    local_higher = local > cloud
    hi_short = "Local" if local_higher else "Cloud"
    lo_short = "Cloud" if local_higher else "Local"

    # Latency ratios from the pilot sample are not benchmarks. Show direction only.
    if key in RATIO_METRIC_KEYS:
        direction = "Cloud" if not local_higher else "Local"
        if key.startswith("energy"):
            quantity = "energy"
        elif key.startswith("co2e"):
            quantity = "CO₂e"
        else:
            quantity = "latency"
        if better == "none":
            return (f'<span class="cmp-badge tie">{hi_short} higher</span>'
                    '<small>Small sample, no ratio claimed</small>')
        good = local_higher if better == "high" else not local_higher
        return (f'<span class="cmp-badge {"good" if good else "warn"}">'
                f'{lo_short} better</span>'
                f'<small>{direction} {quantity} higher · small sample, no ratio claimed</small>')

    if key in PERCENT_METRIC_KEYS:
        magnitude, kind = f"{abs(local - cloud):.1f} pts", "pts"
    else:
        magnitude, kind = fmt(abs(local - cloud)), "value"

    if better == "high":
        cls = "good" if local_higher else "warn"
        badge = f"{hi_short} leads"
        note = f"{hi_short} +{magnitude}" if kind == "pts" else f"{hi_short} has {magnitude} more"
    elif better == "low":
        cls = "good" if not local_higher else "warn"
        badge = f"{lo_short} better"
        note = f"{hi_short} +{magnitude}" if kind == "pts" else f"{hi_short} has {magnitude} more"
    else:
        cls = "tie"
        badge = f"{hi_short} +{magnitude}"
        note = f"versus {lo_short}"

    return (
        f'<span class="cmp-badge {cls}">{html.escape(badge)}</span>'
        f'<small>{html.escape(note)}</small>'
    )

def _diff_value_cell(value, fmt, tier: str, peak: float) -> str:
    """Render a value plus a relative bar; missing values get a hatched bar."""
    if pd.isna(value):
        return (
            '<td class="cmp-num na"><span>N/A</span>'
            '<span class="cmp-track na"><i></i></span></td>'
        )
    width = max(0.0, min(100.0, abs(float(value)) / peak * 100)) if peak else 0.0
    return (
        f'<td class="cmp-num"><span>{html.escape(fmt(value))}</span>'
        f'<span class="cmp-track"><i class="{tier}" style="width:{width:.1f}%"></i></span></td>'
    )

def model_verdict_html(groups: dict[str, dict]) -> str:
    """Lead with the takeaway a judge should remember after five seconds."""
    local, cloud = groups.get(LOCAL, {}), groups.get(CLOUD, {})
    lreq, creq = local.get("requests", 0), cloud.get("requests", 0)
    known = lreq + creq
    if known:
        share = lreq / known * 100
        lead = (f"Local keeps {share:.0f}% of logged traffic on-device."
                if lreq >= creq else
                f"Cloud took {100 - share:.0f}% of logged requests by explicit choice.")
    elif groups:
        only = LOCAL if LOCAL in groups else CLOUD
        lead = f"Only {only} records are available in this database."
    else:
        lead = "No model records are available in this database."

    lat_l, lat_c = local.get("avg_latency", np.nan), cloud.get("avg_latency", np.nan)
    ratio = 0.0
    if not pd.isna(lat_l) and not pd.isna(lat_c) and lat_l > 0 and lat_c > 0:
        ratio = max(lat_l, lat_c) / min(lat_l, lat_c)
        if lat_c > lat_l:
            latency = "Cloud Gemini has higher recorded latency per real inference."
        elif lat_l > lat_c:
            latency = "Local Qwen has higher recorded latency per real inference."
        else:
            latency = "Real-inference latency is effectively tied."
    else:
        latency = "Latency comparison needs real inference calls on both paths."

    if ratio and known:
        n_local = int(local.get("latency_n", 0))
        n_cloud = int(cloud.get("latency_n", 0))
        headline = (
            f"{lead} Real-call sample: {n_local} local / {n_cloud} cloud. "
            "Directional, not a benchmark."
        )
    else:
        headline = f"{lead} {latency}"

    # Lead with the routed share; the latency ratio stays contextual, never the hero.
    if known:
        if lreq >= creq:
            stat = f"{share:.0f}%"
            stat_sub = f"of {known:,} logged requests stayed local"
        else:
            stat = f"{100 - share:.0f}%"
            stat_sub = f"of {known:,} logged requests went cloud by choice"
    elif ratio:
        stat = "N/A"
        stat_sub = "Latency ratio withheld — pilot sample is too small."
    else:
        stat, stat_sub = "N/A", "No comparable model records."

    return (
        '<section class="cmp-verdict">'
        '<div><span class="micro">The one-line read</span>'
        f'<div class="cmp-verdict-title" role="heading" aria-level="3">{html.escape(headline)}</div>'
        '</div>'
        '<div class="cmp-verdict-side">'
        f'<b>{html.escape(stat)}</b><span>{html.escape(stat_sub)}</span>'
        '</div></section>'
    )

def model_diff_table_html(groups: dict[str, dict]) -> str:
    """All recorded metrics in a scannable table with a direction column."""
    local, cloud = groups.get(LOCAL, {}), groups.get(CLOUD, {})
    parts = [
        '<div class="cmp-table-wrap" tabindex="0" role="region" '
        'aria-label="Local Qwen and Cloud Gemini comparison">',
        '<table class="cmp-table"><thead><tr>'
        '<th scope="col">Metric</th><th scope="col">Local Qwen</th>'
        '<th scope="col">Difference</th><th scope="col">Cloud Gemini</th>'
        '</tr></thead><tbody>',
    ]
    for group_label, rows in DIFF_GROUPS:
        parts.append(
            f'<tr class="cmp-group"><th colspan="4">{html.escape(group_label)}</th></tr>'
        )
        for label, key, fmt, better, subtitle in rows:
            lv, cv = local.get(key, np.nan), cloud.get(key, np.nan)
            values = [abs(float(v)) for v in (lv, cv) if not pd.isna(v)]
            peak = max(values) if values else 0.0
            parts.append(
                '<tr>'
                f'<td class="cmp-metric"><b>{html.escape(label)}</b>'
                f'<small>{html.escape(subtitle)}</small></td>'
                + _diff_value_cell(lv, fmt, "local", peak)
                + f'<td class="cmp-diff">{_diff_badge(key, lv, cv, fmt, better)}</td>'
                + _diff_value_cell(cv, fmt, "cloud", peak)
                + '</tr>'
            )
    parts.append('</tbody></table></div>')
    parts.append(
        '<p class="cmp-note">Bars are relative to the larger value in each row. '
        'N/A uses a hatched fill and explicit text so an unmeasured value is never read as zero.</p>'
    )
    return "".join(parts)

SHORT_SPAN = pd.Timedelta(days=2)

def _short_span(df: pd.DataFrame, col: str = "ts") -> bool:
    t = df[col]
    span = (t.max() - t.min()) if t.notna().any() else pd.Timedelta(0)
    return bool(span <= SHORT_SPAN)

def time_bucket(df: pd.DataFrame, col: str = "ts") -> pd.Series:
    """Hourly buckets for short spans, daily for longer ones."""
    return df[col].dt.floor("60min" if _short_span(df, col) else "D")

def latest_label(df: pd.DataFrame) -> str:
    """Human-readable newest timestamp, or N/A when no readable timestamp exists."""
    latest = df["ts"].max() if len(df) and "ts" in df else pd.NaT
    return latest.strftime("%Y-%m-%d %H:%M") if pd.notna(latest) else "N/A"

def local_share(df: pd.DataFrame) -> tuple[int, int, int]:
    """Counts of local, cloud and known routed requests; missing tiers stay uncounted."""
    if not len(df):
        return 0, 0, 0
    local = int((df["tier"] == LOCAL).sum())
    cloud = int((df["tier"] == CLOUD).sum())
    return local, cloud, local + cloud

# --------------------------------------------------------------------------- #
# UI building blocks
# --------------------------------------------------------------------------- #

def show_chart(fig: go.Figure, alt: str | None = None) -> None:
    """Render a chart with an accessible name derived from its title when possible."""
    title = getattr(fig.layout.title, "text", None)
    description = alt or (str(title) if title else "Data visualization")
    st.plotly_chart(
        fig,
        width="stretch",
        config={
            "displaylogo": False,
            "displayModeBar": False,
            "scrollZoom": False,
            "doubleClick": False,
        },
        alt=description,
    )

def show_table(
    data: pd.DataFrame,
    hide_index: bool = True,
    height: int | None = None,
    alt: str = "Data table",
) -> None:
    kwargs = {
        "hide_index": hide_index,
        "alt": alt,
        "column_config": {c: st.column_config.Column(disabled=True) for c in data.columns},
    }
    if height:
        kwargs["height"] = height
    st.dataframe(data, width="stretch", **kwargs)

def download_csv(frame: pd.DataFrame, filename: str, label: str) -> None:
    """Export a CSV with spreadsheet formulas neutralised."""
    payload = csv_safe(frame).to_csv(index=False).encode("utf-8")
    st.download_button(label, payload, filename, "text/csv")

def style_fig(fig: go.Figure, height: int = 360, title: str | None = None) -> go.Figure:
    """Apply one restrained chart theme: sparse guides, soft fills, refined marks."""
    fig.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Instrument Sans, sans-serif", color=C["secondary"], size=14),
        height=height,
        margin=dict(l=20, r=20, t=54 if title else 24, b=28),
        bargap=0.28,
        legend=dict(orientation="h", y=-0.18, x=0, xanchor="left", title=None,
                    bgcolor="rgba(0,0,0,0)", itemsizing="constant",
                    font=dict(size=11, color=C["secondary"])),
        title=dict(text=title, font=dict(size=17, color=C["text"], family="Instrument Sans, sans-serif"),
                   x=0.01, xanchor="left") if title else None,
        colorway=CHART_COLORS,
        hoverlabel=dict(bgcolor=C["panel"], font_color=C["text"], align="left",
                        bordercolor=C["line"],
                        font=dict(family="JetBrains Mono, monospace", size=11)),
    )
    axis_font = dict(family="JetBrains Mono, monospace", size=11, color=C["secondary"])
    axis_title_font = dict(family="Instrument Sans, sans-serif", size=12, color=C["secondary"])
    fig.update_xaxes(gridcolor=C["line"], gridwidth=1, griddash="dot", zeroline=False, showline=True,
                     linecolor=C["line"], tickcolor=C["line"], tickfont=axis_font,
                     title_font=axis_title_font)
    fig.update_yaxes(gridcolor=C["line"], gridwidth=1, griddash="dot", zeroline=False, showline=True,
                     linecolor=C["line"], tickcolor=C["line"], tickfont=axis_font,
                     title_font=axis_title_font)

    for trace in fig.data:
        if isinstance(trace, go.Bar):
            trace.marker.cornerradius = "0 2 2 0" if trace.orientation == "h" else "2 2 0 0"
            trace.marker.line.width = 0
            if trace.text is not None:
                trace.textfont.family = "JetBrains Mono, monospace"
                trace.textfont.size = 11
                trace.textfont.color = C["text"]
        elif isinstance(trace, go.Scatter):
            mode = trace.mode or ""
            if "lines" in mode:
                x = trace.x
                n = len(x) if x is not None and hasattr(x, "__len__") else 0
                if n:
                    sizes = [4] * n
                    sizes[-1] = 8
                    trace.marker.size = sizes
                    trace.mode = "lines+markers"
                elif "markers" in mode:
                    trace.marker.size = 4
                if trace.marker.color is None:
                    trace.marker.color = trace.line.color or CHART_COLORS[0]
                trace.line.width = 2
                trace.line.shape = "spline"
                trace.line.smoothing = 0.35
                trace.marker.line.color = C["panel"]
                trace.marker.line.width = 1
            elif "markers" in mode:
                trace.marker.line.color = C["panel"]
                trace.marker.line.width = 1
                trace.marker.opacity = 0.9
        elif isinstance(trace, go.Box):
            base = trace.marker.color
            if not isinstance(base, str) or not base.startswith("#"):
                base = CHART_COLORS[0]
            trace.fillcolor = rgba(base, 0.28)
            trace.line.color = base
            trace.line.width = 1.5
            trace.marker.size = 4
            trace.marker.opacity = 0.75
            trace.marker.line.width = 0
        elif isinstance(trace, go.Sankey):
            trace.textfont.family = "JetBrains Mono, monospace"
            trace.textfont.size = 11
            trace.textfont.color = C["text"]
            trace.node.line.color = C["panel"]
            trace.node.line.width = 1
    return fig

style_fig = sf.dark_charts(style_fig)

def kpi(label: str, value: str, sub: str = "", accent: str = "green", delta: str = "") -> str:
    na_cls = " na" if value == "N/A" else ""
    accent_cls = f" kpi--{accent}" if accent else ""
    delta_html = f'<div class="kpi-delta">{delta}</div>' if delta else ""
    sub_html = f'<div class="kpi-sub">{sub}</div>' if sub else ""
    return (
        f'<div class="kpi{accent_cls}"><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value{na_cls}">{value}</div>{sub_html}{delta_html}</div>'
    )

def kpi_row(cards: list[str]) -> None:
    st.markdown('<div class="kpis">' + "".join(cards) + "</div>", unsafe_allow_html=True)

def section(title: str, subtitle: str = "") -> None:
    sub = f"<p>{subtitle}</p>" if subtitle else ""
    st.markdown(f'<div class="sec"><h2>{title}</h2>{sub}</div>', unsafe_allow_html=True)

def note(text: str, kind: str = "") -> None:
    """Plain-text note; content is escaped so untrusted input is safe."""
    role = "alert" if kind == "bad" else "status"
    st.markdown(
        f'<div class="note {kind}" role="{role}">{html.escape(text)}</div>',
        unsafe_allow_html=True,
    )


def note_html(html_text: str, kind: str = "") -> None:
    """Trusted-HTML note; caller is responsible for escaping dynamic content."""
    role = "alert" if kind == "bad" else "status"
    st.markdown(
        f'<div class="note {kind}" role="{role}">{html_text}</div>',
        unsafe_allow_html=True,
    )

def methodology_note() -> None:
    """One visible caveat line; no hidden expander."""
    st.caption(
        "Methodology · NVML-sampled GPU energy is an upper bound · cloud energy is not "
        "measured (external estimate shown separately) · completed real calls only · "
        "pilot sample, not a benchmark."
    )

def empty_state(message: str) -> None:
    st.markdown(
        '<div class="empty-state">'
        '<span class="empty-mark" aria-hidden="true">—</span>'
        '<div class="empty-copy"><b>Nothing to show yet.</b>'
        f'<p>{html.escape(message)}</p></div></div>',
        unsafe_allow_html=True,
    )

def page_header(title: str, subtitle: str) -> None:
    nav = st.session_state.get("nav_page", PAGES[0])
    idx = PAGES.index(nav) + 1
    slug = PAGE_SLUGS.get(nav, "")
    # Judge mode and Command center embed the Playground; the rest are read-only.
    meta = "interactive · snapshot" if nav in ("Judge mode", "Command center") else "read-only · local"
    st.markdown(
        f'<div class="page-head">'
        f'<div class="page-eyebrow"><b>{idx:02d}</b><i></i><span>{html.escape(slug)}</span></div>'
        f'<div class="page-title-row"><h1>{html.escape(title)}</h1>'
        f'<span class="page-meta">{html.escape(meta)}</span></div>'
        f'<p>{html.escape(subtitle)}</p></div>',
        unsafe_allow_html=True,
    )

@st.cache_data(ttl=15, show_spinner=False)
def _worker_health() -> dict:
    """Cheap, read-only worker status for the public header. Never returns tokens."""
    url = str(get_setting("LOCAL_WORKER_URL") or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        return {"state": "unconfigured", "model": "N/A", "co2e": False}
    try:
        response = requests.get(
            f"{url.rstrip('/')}/health", timeout=2, allow_redirects=False
        )
        if response.status_code != 200:
            raise ValueError("worker returned an error")
        data = response.json()
    except (requests.RequestException, ValueError):
        return {"state": "offline", "model": "N/A", "co2e": False}
    if str(data.get("status") or "").lower() != "online":
        return {"state": "offline", "model": "N/A", "co2e": False}
    worker_grid = data.get("grid") if isinstance(data.get("grid"), dict) else {}
    return {
        "state": "online",
        "model": str(data.get("model") or "N/A"),
        "co2e": bool(data.get("co2e_intensity_configured")),
        "grid": worker_grid,
    }

def _gemini_daily_cap() -> int:
    """Optional daily cloud-run ceiling; 0 means no cap is configured."""
    raw = get_setting("CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY")
    try:
        return max(0, int(raw or 0))
    except ValueError:
        return 0

def _gemini_usage() -> int | None:
    """Persisted runs reserved today. None means the guardrail cannot be verified."""
    try:
        return cc_db.gemini_runs_today()
    except Exception:
        logging.exception("Gemini usage counter could not be read")
        return None

def _gemini_remaining() -> int | None:
    """Remaining cloud runs today, or None when no cap is configured or verifiable."""
    cap = _gemini_daily_cap()
    if cap <= 0:
        return None
    used = _gemini_usage()
    return None if used is None else max(0, cap - used)

def _gemini_allowed() -> tuple[bool, str]:
    cap = _gemini_daily_cap()
    if cap <= 0:
        return True, ""
    used = _gemini_usage()
    if used is None:
        return False, "The Gemini daily cap cannot be verified, so cloud runs are blocked."
    if used < cap:
        return True, ""
    return False, (
        f"Daily Gemini cap reached ({cap} runs). "
        "Raise CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY to allow more."
    )

def system_status() -> None:
    """Compact status rail: the facts a judge needs before pressing Run."""
    health = _worker_health()
    dot = {
        "online": "",
        "offline": " is-off",
        "unconfigured": " is-warn",
    }[health["state"]]
    label = {
        "online": "Online",
        "offline": "Offline",
        "unconfigured": "Not configured",
    }[health["state"]]

    reading = grid.get_grid()
    grid_txt = reading.display
    grid_tag = f"{reading.label} · {reading.zone}"
    if reading.value is None:
        grid_tag = "not configured"
    cache_stats = prompt_cache.stats()
    cache_txt = (
        f"Encrypted · {cache_stats['hits']:,} hits" if cache_stats["enabled"] else "Disabled"
    )
    gemini_txt = "Ready" if gemini_ready() else "Not set"
    if gemini_ready() and _gemini_daily_cap() > 0:
        remaining = _gemini_remaining()
        gemini_txt += f" · {remaining} left" if remaining is not None else " · cap unavailable"
    items = [
        ("Status", f'<i class="status-dot{dot}"></i>{label}'),
        ("Model", html.escape(health["model"])),
        ("Prompt cache", html.escape(cache_txt)),
        ("Gemini", html.escape(gemini_txt)),
        ("Storage", html.escape("Encrypted" if data_protection.secret() else "Plaintext")),
        (
            "Grid",
            f'{html.escape(grid_txt)} '
            f'<em class="status-tag{" is-live" if reading.live else ""}">'
            f'{html.escape(grid_tag)}</em>',
        ),
    ]
    cells = "".join(
        f'<span class="status-item"><span>{html.escape(name)}</span><b>{value}</b></span>'
        for name, value in items
    )
    st.html(
        '<div class="status-bar" role="status" aria-label="Live system status">'
        f'<div class="status-inner">{cells}</div>'
        f'<p class="status-note">{html.escape(reading.note)} '
        'Live values are fetched from the configured grid provider and cached; when no '
        'feed is reachable the app falls back to CARBON_CASCADE_GRID_INTENSITY and labels '
        'it STATIC.</p></div>'
    )

def footer() -> None:
    st.markdown(
        '<footer class="site-footer"><div class="foot-top">'
        '<div class="foot-brand">'
        '<span class="foot-mark">CC</span>'
        '<div><b>CARBON CASCADE</b>'
        '<p>Local-first AI routing with measured GPU energy and recorded CO₂e. Cloud calls are explicit, never automatic.</p>'
        '</div></div>'
        '<nav class="foot-links" aria-label="Footer links">'
        f'<a href="{sf.utm_url(REPO_URL, "footer", attr=True)}" target="_blank" '
        'rel="noopener noreferrer" aria-label="Repository, opens in a new tab">Repository &nearr;</a>'
        f'<a href="{sf.utm_url(ISSUES_URL, "footer", attr=True)}" target="_blank" '
        'rel="noopener noreferrer" aria-label="Issues, opens in a new tab">Issues &nearr;</a>'
        '</nav></div>'
        '<div class="foot-base">'
        '<span>&copy; 2026 Carbon Cascade &middot; Last updated ' + sf.updated_html() + '</span>'
        '<span>Read-only &middot; data stays local</span>'
        '</div></footer>',
        unsafe_allow_html=True,
    )

def _chart_card_shell(
    title: str,
    subtitle: str,
    badge: str,
    body: str,
    legend: str,
    span: int,
) -> str:
    """Wrap chart markup in the reference card frame."""
    return (
        f'<article class="chart-card span-{int(span)}">'
        '<div class="chart-head"><div>'
        f'<div class="card-title" role="heading" aria-level="3">{html.escape(title)}</div>'
        f'<p>{html.escape(subtitle)}</p></div>'
        f'<span class="chart-badge">{html.escape(badge)}</span></div>'
        f'{body}{legend}'
        '</article>'
    )

def _benchmark_short_label(name: str) -> str:
    """Keep two comparison bars readable on the shared x-axis."""
    text = str(name)
    lowered = text.lower()
    if "baseline" in lowered:
        return "Baseline"
    if "cascade" in lowered:
        return "Cascade"
    return text[:12]

def _benchmark_axis(v: float, percent: bool = False) -> str:
    """Compact y-axis labels for latency, percentages and tiny Wh values."""
    if pd.isna(v):
        return "N/A"
    value = float(v)
    if abs(value) >= 1000:
        label = f"{value / 1000:.1f}k".replace(".0k", "k")
    elif abs(value) >= 100:
        label = f"{value:,.0f}"
    elif abs(value) >= 10:
        label = f"{value:,.0f}" if value.is_integer() else f"{value:,.1f}"
    else:
        label = f"{value:.4g}"
    return label + ("%" if percent else "")

def _chart_scale(
    peak: float, *, integer: bool = False, percent: bool = False
) -> tuple[float, list[float]]:
    """Return a usable scale and five axis ticks for a bar card."""
    scale = 100.0 if percent and peak <= 0 else (1.0 if peak <= 0 else float(peak))
    ticks = [scale, scale * 0.75, scale * 0.5, scale * 0.25, 0.0]
    if integer:
        ticks = [float(round(tick)) for tick in ticks]
    return scale, ticks

def benchmark_bar_card(
    labels,
    values,
    title: str,
    subtitle: str,
    fmt,
    badge: str = "All time",
    hint: str = "",
    span: int = 4,
    bar_classes: list[str] | None = None,
) -> str:
    """Return a Command-center-style SVG bar card for benchmark comparisons."""
    names = [str(name) for name in labels]
    vals = list(values)
    valid = [float(v) for v in vals if not pd.isna(v)]
    percent = "%" in title
    integer = percent or "requests" in title.lower()
    peak, ticks = _chart_scale(
        max(valid) if valid else 0.0, integer=integer, percent=percent
    )

    chart_l, chart_r, chart_b, chart_t = 62, 406, 196, 24
    axis_x = chart_l - 8
    usable_w = chart_r - chart_l
    count = max(len(names), 1)
    gap = 40 if count == 2 else (18 if count > 1 else 0)
    bar_w = min(52, max(24, (usable_w - gap * (count - 1)) / count))
    total_w = bar_w * count + gap * (count - 1)
    start_x = chart_l + (usable_w - total_w) / 2

    def bar_class(index: int) -> str:
        if bar_classes:
            return bar_classes[index % len(bar_classes)]
        return "bar-cascade" if count == 1 else (
            "bar-baseline" if index == 0 else "bar-cascade"
        )

    tick_y = (24, 67, 110, 153, 196)
    y_svg = "".join(
        f'<text x="{axis_x}" y="{y}">{html.escape(_benchmark_axis(tick, percent))}</text>'
        for tick, y in zip(ticks, tick_y, strict=True)
    )

    bars: list[str] = []
    x_labels: list[str] = []
    aria_parts: list[str] = []
    for index, (name, raw) in enumerate(zip(names, vals, strict=True)):
        cx = start_x + index * (bar_w + gap) + bar_w / 2
        x_labels.append(
            f'<text x="{cx:.1f}" y="222">{html.escape(_benchmark_short_label(name))}</text>'
        )
        if pd.isna(raw):
            bars.append(
                f'<text class="bar-total na" x="{cx:.1f}" y="188" '
                'text-anchor="middle">N/A</text>'
            )
            aria_parts.append(f"{name} N/A")
            continue
        value = max(0.0, min(float(raw), peak))
        height = (value / peak) * (chart_b - chart_t)
        y = chart_b - height
        shown = html.escape(fmt(float(raw)))
        tooltip = html.escape(f"{name} - {fmt(float(raw))}")
        css_class = bar_class(index)
        bars.append(
            f'<rect class="{css_class}" x="{start_x + index * (bar_w + gap):.1f}" '
            f'y="{y:.1f}" width="{bar_w:.1f}" height="{height:.1f}" rx="4">'
            f'<title>{tooltip}</title></rect>'
            f'<text class="bar-total" x="{cx:.1f}" y="{max(14, y - 8):.1f}" '
            f'text-anchor="middle">{shown}</text>'
        )
        aria_parts.append(f"{name} {fmt(float(raw))}")

    if not valid:
        body = '<p class="benchmark-na">N/A &mdash; no data recorded for this metric.</p>'
        legend = ""
    else:
        svg = (
            f'<svg class="chart-svg" viewBox="0 0 420 250" role="img" '
            f'aria-label="{html.escape(title + ": " + ", ".join(aria_parts))}">'
            '<g class="grid-line">'
            f'<line x1="{chart_l}" y1="24" x2="{chart_r}" y2="24"/>'
            f'<line x1="{chart_l}" y1="67" x2="{chart_r}" y2="67"/>'
            f'<line x1="{chart_l}" y1="110" x2="{chart_r}" y2="110"/>'
            f'<line x1="{chart_l}" y1="153" x2="{chart_r}" y2="153"/>'
            '</g>'
            f'<line x1="{chart_l}" y1="196" x2="{chart_r}" y2="196" class="baseline"/>'
            f'<g class="axis-text" text-anchor="end">{y_svg}</g>'
            + "".join(bars) +
            f'<g class="axis-text" text-anchor="middle">{"".join(x_labels)}</g>'
            '</svg>'
        )
        body = svg
        legend_items = []
        for index, name in enumerate(names):
            css_class = bar_class(index)
            legend_items.append(
                f'<span><i class="{css_class}"></i>{html.escape(name)}</span>'
            )
        if hint:
            legend_items.append(
                f'<span class="legend-total">{html.escape(hint)}</span>'
            )
        legend = f'<div class="legend">{"".join(legend_items)}</div>'

    return _chart_card_shell(title, subtitle, badge, body, legend, span)

def grouped_bar_card(
    labels,
    series,
    title: str,
    subtitle: str,
    fmt,
    badge: str = "All time",
    hint: str = "",
    span: int = 6,
    stacked: bool = False,
) -> str:
    """Vertical grouped or stacked bars in the shared chart-card frame."""
    names = [str(name) for name in labels]
    rows = [(str(sname), list(vals), css) for sname, vals, css in series]
    all_values = [float(v) for _, vals, _ in rows for v in vals if not pd.isna(v)]
    if stacked:
        totals = [
            sum(float(vals[i]) for _, vals, _ in rows
                if i < len(vals) and not pd.isna(vals[i]))
            for i in range(len(names))
        ]
        raw_peak = max(totals or [0.0])
    else:
        raw_peak = max(all_values or [0.0])
    percent = "%" in title
    peak, ticks = _chart_scale(raw_peak, integer=True, percent=percent)

    chart_l, chart_r, chart_b, chart_t = 62, 406, 196, 24
    axis_x = chart_l - 8
    usable_w = chart_r - chart_l
    count = max(len(names), 1)
    slot_w = usable_w / count
    series_n = max(len(rows), 1)
    inner_gap = 4
    bar_w = (
        min(52, max(24, slot_w * 0.6)) if stacked
        else min(26, max(10, (slot_w - inner_gap * (series_n - 1)) / series_n))
    )

    tick_y = (24, 67, 110, 153, 196)
    y_svg = "".join(
        f'<text x="{axis_x}" y="{y}">{html.escape(_benchmark_axis(tick, percent))}</text>'
        for tick, y in zip(ticks, tick_y, strict=True)
    )

    bars: list[str] = []
    x_labels: list[str] = []
    aria_parts: list[str] = []
    for index, name in enumerate(names):
        center = chart_l + slot_w * (index + 0.5)
        x_labels.append(
            f'<text x="{center:.1f}" y="222">{html.escape(_benchmark_short_label(name))}</text>'
        )
        if stacked:
            cumulative = 0.0
            total = 0.0
            for sname, vals, css in rows:
                raw = vals[index] if index < len(vals) else np.nan
                if pd.isna(raw):
                    continue
                value = float(raw)
                total += value
                height = (max(0.0, min(value, peak)) / peak) * (chart_b - chart_t)
                y = chart_b - cumulative - height
                tooltip = html.escape(f"{name} - {sname}: {fmt(value)}")
                bars.append(
                    f'<rect class="{css}" x="{center - bar_w / 2:.1f}" y="{y:.1f}" '
                    f'width="{bar_w:.1f}" height="{height:.1f}" rx="3">'
                    f'<title>{tooltip}</title></rect>'
                )
                cumulative += height
            if total:
                bars.append(
                    f'<text class="bar-total" x="{center:.1f}" '
                    f'y="{max(14, chart_b - cumulative - 8):.1f}" text-anchor="middle">'
                    f'{html.escape(fmt(total))}</text>'
                )
                aria_parts.append(f"{name} total {fmt(total)}")
        else:
            group_w = series_n * bar_w + inner_gap * (series_n - 1)
            for s_index, (sname, vals, css) in enumerate(rows):
                raw = vals[index] if index < len(vals) else np.nan
                if pd.isna(raw):
                    continue
                value = float(raw)
                height = (max(0.0, min(value, peak)) / peak) * (chart_b - chart_t)
                x = center - group_w / 2 + s_index * (bar_w + inner_gap)
                y = chart_b - height
                tooltip = html.escape(f"{name} - {sname}: {fmt(value)}")
                bars.append(
                    f'<rect class="{css}" x="{x:.1f}" y="{y:.1f}" '
                    f'width="{bar_w:.1f}" height="{height:.1f}" rx="3">'
                    f'<title>{tooltip}</title></rect>'
                    f'<text class="bar-total" x="{x + bar_w / 2:.1f}" '
                    f'y="{max(14, y - 8):.1f}" text-anchor="middle">'
                    f'{html.escape(fmt(value))}</text>'
                )
                aria_parts.append(f"{name} {sname} {fmt(value)}")

    if not all_values:
        body = '<p class="benchmark-na">N/A &mdash; no data recorded for this metric.</p>'
    else:
        body = (
            f'<svg class="chart-svg" viewBox="0 0 420 250" role="img" '
            f'aria-label="{html.escape(title + ": " + ", ".join(aria_parts))}">'
            '<g class="grid-line">'
            f'<line x1="{chart_l}" y1="24" x2="{chart_r}" y2="24"/>'
            f'<line x1="{chart_l}" y1="67" x2="{chart_r}" y2="67"/>'
            f'<line x1="{chart_l}" y1="110" x2="{chart_r}" y2="110"/>'
            f'<line x1="{chart_l}" y1="153" x2="{chart_r}" y2="153"/>'
            '</g>'
            f'<line x1="{chart_l}" y1="196" x2="{chart_r}" y2="196" class="baseline"/>'
            f'<g class="axis-text" text-anchor="end">{y_svg}</g>'
            + "".join(bars) +
            f'<g class="axis-text" text-anchor="middle">{"".join(x_labels)}</g>'
            '</svg>'
        )

    legend_items = [
        f'<span><i class="{css}"></i>{html.escape(sname)}</span>'
        for sname, _, css in rows
    ]
    if hint:
        legend_items.append(f'<span class="legend-total">{html.escape(hint)}</span>')
    legend = f'<div class="legend">{"".join(legend_items)}</div>'
    return _chart_card_shell(title, subtitle, badge, body, legend, span)

# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #

PLAYGROUND_MAX_PROMPT = 4000
PLAYGROUND_MAX_RUNS = 10
PLAYGROUND_WINDOW = 600
PLAYGROUND_MIN_INTERVAL = 2.0
AB_CLOUD_TIMEOUT_SECONDS = 45.0
AB_SUCCESS_STATUSES = {"completed", "success", "ok"}

def _playground_allowed(count: int = 1) -> tuple[bool, str]:
    """Session-level rate limit for model calls (protects API spend)."""
    now = time.time()
    runs = [t for t in st.session_state.get("playground_runs", []) if now - t < PLAYGROUND_WINDOW]
    st.session_state["playground_runs"] = runs
    if runs and now - runs[-1] < PLAYGROUND_MIN_INTERVAL:
        return False, "Please wait a couple of seconds before running another prompt."
    if len(runs) + max(1, count) > PLAYGROUND_MAX_RUNS:
        return False, f"This demo allows {PLAYGROUND_MAX_RUNS} model calls per 10 minutes. Try again later."
    return True, ""

def _finalize_manual_run(prompt: str, result: dict, routing_reason: str, *, fallback: bool = False) -> dict:
    """Shared quality check, classification and logging for manual Playground modes."""
    from evaluator import check_quality
    from router import _carbon_signal, classify_prompt, log_result

    passed, quality_reason = check_quality(prompt, result.get("answer", ""))
    reading = grid.get_grid()
    grid_intensity = result.get("grid_intensity")
    if grid_intensity is None and result.get("provider", "").lower().find("gemini") < 0:
        # Local/demo runs without a worker-reported factor fall back to the current reading.
        grid_intensity = reading.value
    source = result.get("grid_source") or (reading.source if grid_intensity is not None else None)
    zone = result.get("grid_zone") or reading.zone
    label = f"{reading.label} · {reading.provider} · {zone}" if grid_intensity is not None else None
    carbon_aware, carbon_signal = _carbon_signal(grid_intensity, label)
    full_reason = f"{routing_reason} {carbon_signal}"
    result.update({
        "complexity": classify_prompt(prompt),
        "escalated": False,
        "quality_check": "Pass" if passed else "Fail",
        "routing_reason": full_reason,
        "request_status": "completed_with_fallback" if fallback else "completed",
        "error_message": "Local worker unavailable; see server log." if fallback else None,
        "quality_reason": quality_reason,
        "grid_intensity": grid_intensity,
        "grid_source": source,
        "grid_zone": zone,
        "carbon_aware": carbon_aware,
    })
    return log_result(result, prompt)

def _cached_playground_result(prompt: str, mode: str) -> dict | None:
    """Return a logged cache-hit result, or None when no cached answer exists."""
    from router import _carbon_signal, log_result
    cached = prompt_cache.get(prompt, mode)
    if cached is None:
        return None
    reading = grid.get_grid()
    result = dict(cached)
    result.update({
        "provider": "Prompt cache",
        "latency_ms": None,
        "energy_wh": None,
        "co2e_g": None,
        "measurement_method": "Exact prompt cache",
        "routing_reason": (
            "Exact prompt cache hit; original answer from "
            f"{cached.get('provider') or 'a previous run'}. "
            + _carbon_signal(cached.get("grid_intensity") or reading.value,
                             f"{reading.label} · {reading.provider} · {reading.zone}")[1]
        ),
        "request_status": "cache_hit",
        "error_message": None,
        "grid_intensity": cached.get("grid_intensity") or reading.value,
        "grid_source": cached.get("grid_source") or reading.source,
        "grid_zone": cached.get("grid_zone") or reading.zone,
        "carbon_aware": True,
    })
    return log_result(result, prompt)

def _json_value(value):
    """JSON-safe display value; missing measurements stay an explicit N/A."""
    if value is None:
        return "N/A"
    if hasattr(value, "item"):
        with suppress(ValueError, TypeError):
            value = value.item()
    try:
        if pd.isna(value):
            return "N/A"
    except (TypeError, ValueError):
        pass
    return value

def build_run_receipt(prompt: str, mode: str, result: dict) -> dict:
    """Build a privacy-safe proof of one Playground run."""
    provider = str(result.get("provider") or "")
    status = str(result.get("request_status") or "")
    method = str(result.get("measurement_method") or "")
    low_provider, low_status, low_method = provider.lower(), status.lower(), method.lower()

    if "cache" in low_provider or "cache" in low_status:
        measurement_status = "cache hit — no model call"
    elif "demo" in low_provider or "fallback" in low_status:
        measurement_status = "demo fallback — not measured"
    elif "gemini" in low_provider or "cloud" in low_provider:
        measurement_status = "cloud call — energy N/A"
    elif result.get("energy_wh") is not None and ("nvml" in low_method or "measur" in low_method):
        measurement_status = "measured (NVML)"
    else:
        measurement_status = "N/A"

    return {
        "schema": "carbon-cascade-run-receipt/v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "request_id": _json_value(result.get("request_id")),
        "logged_at": _json_value(result.get("timestamp")),
        "mode": mode,
        "provider": _json_value(provider or None),
        "model": _json_value(result.get("model")),
        "request_status": _json_value(status or None),
        "measurement_status": measurement_status,
        "latency_ms": _json_value(result.get("latency_ms")),
        "energy_wh": _json_value(result.get("energy_wh")),
        "co2e_g": _json_value(result.get("co2e_g")),
        "grid_intensity": _json_value(result.get("grid_intensity")),
        "grid_source": _json_value(result.get("grid_source")),
        "grid_zone": _json_value(result.get("grid_zone")),
        "measurement_method": _json_value(method or None),
        "quality_check": _json_value(result.get("quality_check")),
        "quality_reason": _json_value(result.get("quality_reason")),
        "routing_reason": _json_value(result.get("routing_reason")),
        "prompt_sha256_keyed": data_protection.prompt_fingerprint(prompt),
    }

def render_run_receipt(prompt: str, mode: str, result: dict) -> None:
    """Show and download the receipt without ever including the prompt text."""
    receipt = build_run_receipt(prompt, mode, result)
    with st.expander("Run receipt", icon=":material/receipt:"):
        detail = pd.DataFrame(
            [{"Field": key.replace("_", " ").title(), "Value": str(_json_value(value))}
             for key, value in receipt.items()]
        )
        show_table(detail, alt="Run receipt fields and values")
        stamp = str(receipt["request_id"]).replace(" ", "-").replace("/", "-")
        st.download_button(
            "Download receipt (JSON)",
            json.dumps(receipt, indent=2, ensure_ascii=False).encode("utf-8"),
            file_name=f"carbon-cascade-receipt-{stamp}.json",
            mime="application/json",
        )
        st.caption(
            "The receipt carries a keyed prompt fingerprint, not the question text. "
            "No answer text is included."
        )

def _is_positive(value) -> bool:
    try:
        return value is not None and not pd.isna(value) and float(value) > 0
    except (TypeError, ValueError):
        return False

def render_ab_progress(
    local_state: str,
    cloud_state: str,
    local_ms: float | None = None,
    cloud_ms: float | None = None,
) -> str:
    """Two-step progress line shown while the race is actually running."""
    icons = {"queued": "·", "running": "…", "waiting": "…",
             "done": "✓", "timeout": "!", "error": "!"}

    def detail(state: str, ms: float | None, running: str, waiting: str) -> str:
        if state == "running":
            return running
        if state in ("waiting", "queued"):
            return waiting
        if state == "done":
            return f"{float(ms):,.0f} ms" if _is_positive(ms) else "finished"
        if state == "timeout":
            return f"capped at {AB_CLOUD_TIMEOUT_SECONDS:.0f}s"
        if state == "error":
            return "failed before a result"
        return "pending"

    def step(label: str, state: str, text: str) -> str:
        return (
            f'<span class="race-step is-{state}"><i aria-hidden="true">'
            f'{icons.get(state, "·")}</i><span><b>{label}</b> · {html.escape(text)}</span></span>'
        )

    return (
        '<div class="race-progress" role="status" aria-live="polite">'
        + step("Local Qwen", local_state,
               detail(local_state, local_ms, "running now", "queued"))
        + step("Cloud Gemini", cloud_state,
               detail(cloud_state, cloud_ms,
                      f"waiting (max {AB_CLOUD_TIMEOUT_SECONDS:.0f}s)",
                      "queued"))
        + '</div>'
    )

def _ab_is_real(result: dict) -> bool:
    """A ratio needs two real inference calls, not a demo, cache, timeout or error."""
    status = str(result.get("request_status") or "").strip().lower()
    provider = str(result.get("provider") or "").strip().lower()
    return (
        status in AB_SUCCESS_STATUSES
        and "demo" not in provider
        and "cache" not in provider
        and _is_positive(result.get("latency_ms"))
    )

def _log_ab_outcome(
    prompt: str,
    result: dict,
    routing_reason: str,
    *,
    status: str,
    error_message: str,
    quality: str = "N/A",
    quality_reason: str = "",
) -> dict:
    """Log a timeout/error without letting the normal helper mark it completed."""
    from router import _carbon_signal, classify_prompt, log_result

    reading = grid.get_grid()
    grid_intensity = result.get("grid_intensity")
    if grid_intensity is None:
        grid_intensity = reading.value
    carbon_signal = _carbon_signal(
        grid_intensity, f"{reading.label} · {reading.provider} · {reading.zone}"
    )[1]
    logged = dict(result)
    logged.update({
        "complexity": classify_prompt(prompt),
        "escalated": False,
        "quality_check": quality,
        "quality_reason": quality_reason,
        "routing_reason": f"{routing_reason} {carbon_signal}",
        "request_status": status,
        "error_message": error_message,
        "grid_intensity": grid_intensity,
        "grid_source": result.get("grid_source") or reading.source,
        "grid_zone": result.get("grid_zone") or reading.zone,
        "carbon_aware": True,
    })
    return log_result(logged, prompt)

def _run_ab_pair(prompt: str, status=None) -> dict | None:
    """One fresh local call and one time-capped cloud call for the same prompt."""
    allowed, reason = _playground_allowed(count=2)
    if not allowed:
        st.warning(reason)
        return None
    if not gemini_ready():
        st.warning("Gemini is not configured, so the A/B race cannot run the cloud half.")
        return None
    if not st.session_state.get("race_cost_ack"):
        st.warning("Confirm the Gemini cost notice before running an A/B race.")
        return None
    cap_ok, cap_reason = _gemini_allowed()
    if not cap_ok:
        st.warning(cap_reason)
        return None

    def update(local_state: str, cloud_state: str,
               local_ms: float | None = None, cloud_ms: float | None = None) -> None:
        if status is not None:
            status.markdown(
                render_ab_progress(local_state, cloud_state, local_ms, cloud_ms),
                unsafe_allow_html=True,
            )

    now = time.time()
    st.session_state["playground_runs"] = [*list(st.session_state.get("playground_runs", [])), now, now]

    from providers import run_demo, run_gemini, run_local

    update("running", "queued")
    try:
        try:
            local_result = run_local(prompt)
            fallback_reason = None
        except Exception:
            logging.warning("Local worker unavailable during A/B race; using free demo")
            local_result = run_demo(prompt)
            fallback_reason = "Local worker unavailable; free built-in demo responder used."
        local_result = _finalize_manual_run(
            prompt, local_result,
            fallback_reason or "A/B race: Local Qwen (fresh call)",
            fallback=bool(fallback_reason),
        )
        local_ms = local_result.get("latency_ms")
        update("done", "waiting", local_ms)
    except Exception:
        logging.exception("Local half of A/B race failed")
        st.error("The local half could not finish. No cloud call was started.")
        return None

    # The SDK call is synchronous. A worker thread lets the UI show progress and
    # lets us stop waiting after the cap; the result is logged as a timeout.
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutureTimeout

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cc-gemini")
    try:
        # Reserve the cloud slot only once the local half has finished, so a local
        # failure can never burn a Gemini daily run without making a cloud call.
        try:
            cc_db.reserve_gemini_run()
        except Exception:
            logging.exception("Gemini run could not be reserved for A/B race")
            st.warning("The Gemini daily cap cannot be verified, so the cloud run was blocked.")
            return None
        future = executor.submit(run_gemini, prompt)
        try:
            cloud_result = future.result(timeout=AB_CLOUD_TIMEOUT_SECONDS)
            update("done", "done", local_ms, cloud_result.get("latency_ms"))
            cloud_result = _finalize_manual_run(
                prompt, cloud_result, "A/B race: Cloud Gemini (fresh call)"
            )
        except FutureTimeout:
            future.cancel()
            message = f"Gemini did not respond within {AB_CLOUD_TIMEOUT_SECONDS:.0f}s."
            logging.warning("A/B race cloud timeout: %s", message)
            # future.cancel() cannot stop a thread that is already running; if the
            # cloud call finishes late, record it instead of silently dropping the
            # (possibly billable) result.
            def _log_late(fut):
                try:
                    late_result = fut.result()
                except Exception:
                    return
                try:
                    _finalize_manual_run(
                        prompt, late_result,
                        f"A/B race: Cloud Gemini (late response after {AB_CLOUD_TIMEOUT_SECONDS:.0f}s timeout)",
                    )
                    logging.warning("A/B race cloud call finished late and was logged.")
                except Exception:
                    logging.exception("Late Gemini result could not be logged")
            future.add_done_callback(_log_late)
            update("done", "timeout", local_ms, AB_CLOUD_TIMEOUT_SECONDS * 1000)
            cloud_result = {
                "answer": "",
                "model": "Gemini",
                "provider": "Gemini Cloud",
                "latency_ms": AB_CLOUD_TIMEOUT_SECONDS * 1000,
                "request_latency_ms": AB_CLOUD_TIMEOUT_SECONDS * 1000,
                "energy_wh": None,
                "co2e_g": None,
                "grid_intensity": None,
                "measurement_method": "Cloud call timed out",
                "average_gpu_power_w": None,
            }
            cloud_result = _log_ab_outcome(
                prompt, cloud_result,
                f"A/B race: Cloud Gemini timed out after {AB_CLOUD_TIMEOUT_SECONDS:.0f}s",
                status="timeout",
                error_message=message,
                quality="N/A",
                quality_reason="No cloud response arrived before the timeout.",
            )
        except Exception as exc:
            message = f"Gemini call failed: {type(exc).__name__}: {exc}"
            logging.exception("A/B race cloud call failed")
            update("done", "error", local_ms)
            cloud_result = {
                "answer": "",
                "model": "Gemini",
                "provider": "Gemini Cloud",
                "latency_ms": None,
                "request_latency_ms": None,
                "energy_wh": None,
                "co2e_g": None,
                "grid_intensity": None,
                "measurement_method": "Gemini API",
                "average_gpu_power_w": None,
            }
            cloud_result = _log_ab_outcome(
                prompt, cloud_result, "A/B race: Cloud Gemini failed",
                status="error", error_message=message,
                quality="N/A", quality_reason="No usable cloud response was returned.",
            )
        return {
            "prompt": prompt, "local": local_result, "cloud": cloud_result,
            "at": time.time(),
        }
    except Exception:
        logging.exception("A/B race failed")
        st.error("The A/B race could not finish. The local half may still have been logged.")
        return None
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

def _race_value(result: dict, key: str, fmt=None) -> str:
    value = result.get(key)
    try:
        if value is None or pd.isna(value):
            return "N/A"
    except (TypeError, ValueError):
        pass
    return html.escape(str(fmt(value) if fmt else _json_value(value)))

def _row_to_result(row: pd.Series) -> dict:
    """Map a prepared DB row to the shape the A/B result renderer expects."""
    keys = (
        "id", "row_id", "timestamp", "prompt", "complexity", "selected_model",
        "provider", "latency_ms", "request_latency_ms", "energy_wh", "co2e_g",
        "escalated", "quality_check", "quality_reason", "routing_reason",
        "request_status", "error_message", "measurement_method", "grid_intensity",
        "grid_source", "grid_zone",
    )
    result = {key: row.get(key) for key in keys}
    result["model"] = row.get("selected_model") or row.get("model")
    rid = row.get("row_id")
    result["request_id"] = rid if not pd.isna(rid) else row.get("id")
    return result

def find_replay_pair(df: pd.DataFrame | None) -> dict | None:
    """Reuse a real logged local/cloud pair when no live cloud call is available."""
    if df is None or df.empty:
        return None
    real = (
        df["tier"].isin([LOCAL, CLOUD])
        & df["status_n"].isin(SUCCESS_STATUSES)
        & ~df["is_cache"]
        & ~df["is_demo"]
    )
    candidates = df.loc[real]
    if candidates.empty:
        return None

    prompts = candidates.sort_values("ts", ascending=False)["prompt"]
    prompts = prompts.fillna("").astype(str).str.strip().unique()
    for prompt in prompts:
        if not prompt:
            continue
        group = candidates[candidates["prompt"].fillna("").astype(str).str.strip() == prompt]
        if not {LOCAL, CLOUD}.issubset(set(group["tier"])):
            continue
        local = group[group["tier"] == LOCAL].sort_values("ts", ascending=False).iloc[0]
        cloud = group[group["tier"] == CLOUD].sort_values("ts", ascending=False).iloc[0]
        return {
            "prompt": prompt, "local": _row_to_result(local), "cloud": _row_to_result(cloud),
            "replay": True, "paired": True, "at": time.time(),
        }

    # No same-prompt pair exists: fall back to the newest real calls on each path.
    local_rows = candidates[candidates["tier"] == LOCAL].sort_values("ts", ascending=False)
    cloud_rows = candidates[candidates["tier"] == CLOUD].sort_values("ts", ascending=False)
    if local_rows.empty or cloud_rows.empty:
        return None
    return {
        "prompt": "Logged local and cloud calls",
        "local": _row_to_result(local_rows.iloc[0]),
        "cloud": _row_to_result(cloud_rows.iloc[0]),
        "replay": True, "paired": False, "at": time.time(),
    }

def render_ab_result(pair: dict) -> None:
    """Show one pair of fresh or replayed runs with explicit measurement caveats."""
    local, cloud = pair["local"], pair["cloud"]
    if pair.get("replay"):
        label = (
            "Recorded real pair · replayed from carbon_cascade.db"
            if pair.get("paired") else
            "Recorded real calls · different prompts, shown side by side"
        )
        st.markdown(
            f'<div class="race-replay"><b>{label}</b> · not a live run · not a benchmark</div>',
            unsafe_allow_html=True,
        )
    local_receipt = build_run_receipt(pair["prompt"], "Local Qwen", local)
    cloud_receipt = build_run_receipt(pair["prompt"], "Cloud Gemini", cloud)
    reading = grid.get_grid()
    grid_value = local.get("grid_intensity")
    if not _is_positive(grid_value):
        grid_value = reading.value
    cloud_estimate = cloud_baseline.estimate(grid_value)
    local_energy = local.get("energy_wh")
    delta = cloud_baseline.compare(local_energy, grid_value)
    lat_l, lat_c = local.get("latency_ms"), cloud.get("latency_ms")
    cloud_status = str(cloud.get("request_status") or "").strip().lower()
    if cloud_status == "timeout":
        verdict = (
            f"Cloud timed out after <b>{AB_CLOUD_TIMEOUT_SECONDS:.0f}s</b> — logged as a "
            "timeout, not estimated. No latency ratio is claimed."
        )
    elif cloud_status == "error":
        verdict = "Cloud call failed — logged as an error, not estimated. No latency ratio is claimed."
    elif _ab_is_real(local) and _ab_is_real(cloud):
        ratio = max(float(lat_l), float(lat_c)) / min(float(lat_l), float(lat_c))
        if float(lat_c) > float(lat_l):
            verdict = f"Local was <b>{ratio:.0f}× faster</b> on this pair (n=1)."
        elif float(lat_l) > float(lat_c):
            verdict = f"Cloud was <b>{ratio:.0f}× faster</b> on this pair (n=1)."
        else:
            verdict = "Latency was effectively tied on this pair (n=1)."
    else:
        verdict = "A latency ratio needs two successful real calls; this pair does not have them."

    def card(result: dict, receipt: dict, tier: str, name: str) -> str:
        status = str(result.get("request_status") or "").strip().lower()
        rows = [
            ("Request ID", _race_value(result, "request_id")),
            ("Recorded", _race_value(result, "timestamp")),
            ("Provider", _race_value(result, "provider")),
            ("Model", _race_value(result, "model")),
            ("Status", _race_value(result, "request_status")),
            ("Quality", _race_value(result, "quality_check")),
            ("GPU energy", _race_value(result, "energy_wh", lambda v: f"{float(v):.6g} Wh")),
            ("CO₂e", _race_value(result, "co2e_g", lambda v: f"{float(v):.6g} g")),
            ("Measurement", html.escape(str(receipt["measurement_status"]))),
            ("Method", _race_value(result, "measurement_method")),
        ]
        if tier == "cloud" and not _is_positive(result.get("energy_wh")):
            est = cloud_estimate
            energy_range = (
                f'{est["energy_wh"]:.2f} Wh '
                f'({est["energy_low_wh"]:.2f}–{est["energy_high_wh"]:.2f})'
            )
            rows.insert(6, (
                "Cloud estimate",
                f'<span class="est-badge">ESTIMATE</span> {html.escape(energy_range)}',
            ))
            if est["co2e_g"] is not None:
                co2e_range = (
                    f'{est["co2e_g"]:.4g} g '
                    f'({est["co2e_low_g"]:.4g}–{est["co2e_high_g"]:.4g})'
                )
                rows.insert(8, (
                    "Est. CO₂e",
                    f'<span class="est-badge">ESTIMATE</span> {html.escape(co2e_range)}',
                ))
        body = "".join(
            f'<div class="race-row"><span>{label}</span><b>{value}</b></div>'
            for label, value in rows
        )
        hero = _race_value(result, "latency_ms", lambda v: f"{float(v):,.0f} ms")
        hero_label = "timeout cap" if status == "timeout" else (
            "failed" if status == "error" else "latency"
        )
        run_label = "logged run" if pair.get("replay") else "fresh run"
        return (
            f'<article class="race-card {tier}">'
            f'<div class="race-name"><b>{name}</b><span>{run_label}</span></div>'
            f'<div class="race-hero">{hero}<small>{hero_label}</small></div>'
            f'<div class="race-rows">{body}</div></article>'
        )

    st.markdown(
        '<div class="race-grid">'
        + card(local, local_receipt, "local", "Local Qwen")
        + card(cloud, cloud_receipt, "cloud", "Cloud Gemini")
        + '</div>',
        unsafe_allow_html=True,
    )
    if delta:
        point = delta["savings"] * 100
        low = delta["savings_low"] * 100
        high = delta["savings_high"] * 100
        if point >= 0:
            headline = f"Local used <b>{point:.0f}% less energy</b> than the cloud estimate"
        else:
            headline = f"Local used <b>{abs(point):.0f}% more energy</b> than the cloud estimate"
        st.markdown(
            '<div class="race-delta">'
            f'<span class="est-badge">ESTIMATE-BASED</span>'
            f'<div><b>{headline}</b> '
            f'(range {low:.0f}% to {high:.0f}%).</div>'
            f'<small>Local {delta["local_energy_wh"]:.4g} Wh measured by NVML · '
            f'cloud {delta["cloud_energy_wh"]:.2f} Wh '
            f'({delta["cloud_low_wh"]:.2f}–{delta["cloud_high_wh"]:.2f}) from the '
            f'published baseline. {html.escape(delta["source"])}. '
            f'{html.escape(delta["caveat"])}</small>'
            '</div>',
            unsafe_allow_html=True,
        )
    st.markdown(f'<div class="race-verdict">{verdict}</div>', unsafe_allow_html=True)
    if pair.get("replay"):
        caveat = (
            'Recorded rows from carbon_cascade.db · cache hits, demos and failures excluded · '
            'single recorded pair (n=1) · not a live run and not a benchmark. '
            'Cloud energy is not measured here; the cloud figure is an external estimate with '
            'an explicit range, shown separately.'
        )
    else:
        caveat = (
            f'Single fresh pair · cache bypassed · cloud wait capped at '
            f'{AB_CLOUD_TIMEOUT_SECONDS:.0f}s · not a benchmark. A timeout is logged as a '
            'timeout; the provider call may still finish in the background. Cloud energy is '
            'not measured here; the cloud figure is an external estimate with an explicit range, '
            'shown separately.'
        )
    st.markdown(f'<p class="race-caveat">{caveat}</p>', unsafe_allow_html=True)

@st.fragment
def render_ab_race_panel(key: str = "playground", df: pd.DataFrame | None = None) -> None:
    """Live A/B race when possible; otherwise replay one recorded real pair."""
    default_prompt = str(st.session_state.get("playground_prompt", "") or "")
    st.session_state.setdefault(f"ab_prompt_{key}", default_prompt)
    guest = sf.is_judge_guest()
    live = gemini_ready() and not guest
    with st.container(key=f"race_{key}"):
        st.markdown(
            '<div class="race-head"><div>'
            f'<span class="micro">{"Judge demo · 45-second proof" if live else "Judge demo · recorded proof"}</span>'
            '<h3>A/B race</h3>'
            + (
                '<p>Send one prompt to both paths. Fresh calls only — the exact prompt cache is '
                'bypassed so you see a real measurement, not a replayed answer.</p>'
                if live else
                '<p>One recorded real pair from the database is shown below. No prompt input, '
                'no cloud spend, no live call.</p>' if guest else
                '<p>Live cloud calls are unavailable in this setup. One recorded real pair is '
                'shown below so the comparison still comes from the database.</p>'
            )
            + '</div><span class="race-badge">Local vs Cloud</span></div>',
            unsafe_allow_html=True,
        )
        if guest:
            prompt, clicked = "", False
        else:
            prompt = st.text_area(
                "Prompt for both models",
                height=84,
                max_chars=PLAYGROUND_MAX_PROMPT,
                key=f"ab_prompt_{key}",
                help="The same text is sent to Local Qwen and Cloud Gemini.",
            )
            if gemini_ready():
                st.checkbox(
                    "I understand the cloud half sends this prompt to Gemini and may spend credits.",
                    key="race_cost_ack",
                )
            else:
                st.caption("Gemini is not configured, so the A/B race is unavailable. Add GEMINI_API_KEY and GEMINI_MODEL to enable it.")
            clicked = st.button(
                "Run A/B race  →",
                type="primary",
                key=f"race_button_{key}",
                width="stretch",
                disabled=not prompt.strip() or not gemini_ready(),
                help="Enter a prompt and configure Gemini to enable the race." if not gemini_ready() else None,
            )
        if clicked:
            status = st.empty()
            pair = _run_ab_pair(prompt.strip(), status=status)
            status.empty()
            if pair:
                st.session_state["ab_last"] = pair
                st.session_state["refresh_token"] = st.session_state.get("refresh_token", 0) + 1
                st.rerun()
        pair = st.session_state.get("ab_last")
        if pair:
            render_ab_result(pair)
        else:
            replay = find_replay_pair(df)
            if replay:
                render_ab_result(replay)
            else:
                st.markdown(
                    '<div class="race-empty">No A/B race yet, and no recorded local/cloud pair '
                    'is available. Run one real pair to create the comparison.</div>',
                    unsafe_allow_html=True,
                )

def page_playground(embedded: bool = False, df: pd.DataFrame | None = None) -> None:
    """Interactive inference workspace; free local routing with cloud tier reference data."""
    if embedded:
        st.markdown(
            '<div class="section-head" style="padding-top:8px">'
            '<div><div class="section-title-row"><h2>Run a prompt</h2>'
            '<span class="section-count">Main demo</span></div>'
            '<p>Choose a mode, send a prompt, and inspect the real route and measurement below.</p></div>'
            '</div>',
            unsafe_allow_html=True,
        )
    else:
        page_header(
            "Playground",
            "Try local-first routing, local Qwen, or cloud Gemini. Each completed run is recorded "
            "through the existing routing logger. Cloud Gemini is optional.",
        )
        section("Your AI workspace", "Ask a question and see how Carbon Cascade handles it.")

    # Friendly introduction and clear explanation of the three original modes.
    with st.container(border=True):
        st.markdown("### Run your prompt here")
        st.write(
            "This is the core Carbon Cascade demo. Enter a prompt, pick a routing mode, and review the "
            "response with its recorded provider, latency, GPU energy, and CO₂e."
        )
        st.caption("Best for judges: start with **Local Qwen** for a full on-device measurement. Cloud Gemini is optional and may spend credits.")
        st.caption(
            "Cloud Gemini sends your prompt to the configured Gemini model. Energy and CO₂e "
            "are never measured for cloud calls and stay N/A."
        )
        mode_cards = st.columns(3)
        with mode_cards[0]:
            st.markdown("**Auto routing · local-first**")
            st.caption("Runs local Qwen first and applies basic format checks. It does not call Gemini automatically.")
        with mode_cards[1]:
            st.markdown("**Local Qwen**")
            st.caption("Runs Qwen on your connected local worker. Your computer must be on.")
        with mode_cards[2]:
            st.markdown("**Cloud Gemini**")
            st.caption("Sends your prompt to the configured Gemini cloud model.")

        st.divider()
        st.markdown("**1 · Choose how to run your prompt**")
        mode_options = ["Auto", "Local Qwen", "Cloud Gemini"]
        saved_mode = st.session_state.get("playground_mode")
        mode = st.selectbox(
            "Routing mode",
            mode_options,
            index=mode_options.index(saved_mode) if saved_mode in mode_options else 0,
            key="playground_mode",
            label_visibility="collapsed",
            help="Auto and Local Qwen are free; Cloud Gemini needs an API key and can spend credits.",
        )
        if gemini_ready():
            st.caption("Gemini is configured and ready for Cloud Gemini runs.")
        else:
            st.caption(
                "Gemini is not configured. Add GEMINI_API_KEY and GEMINI_MODEL to .env or "
                "Streamlit secrets to enable Cloud Gemini."
            )
        if mode == "Cloud Gemini":
            st.checkbox(
                "I understand this sends the prompt to Gemini and may spend credits.",
                key="gemini_cost_ack",
            )
            remaining = _gemini_remaining()
            if remaining is None:
                st.caption("No daily Gemini cap is configured; the 10-run rate limit still applies.")
            else:
                st.caption(
                    f"Daily Gemini runs remaining across this machine: {remaining}. "
                    "Cache hits do not use a cloud run."
                )

        st.markdown("**2 · Start with an example, or write your own**")
        examples = [
            ("Electronics", "Explain how a MOSFET works in simple terms."),
            ("Everyday science", "Why is the sky blue? Explain it in simple language."),
            ("Technology", "Suggest three ways AI can help reduce traffic congestion."),
        ]
        example_cols = st.columns(3)
        for col, (label, example) in zip(example_cols, examples, strict=True):
            with col:
                if st.button(label, key=f"playground_example_{label}", width="stretch"):
                    st.session_state["playground_prompt"] = example

        prompt = st.text_area(
            "Your question",
            placeholder="For example: Explain how a MOSFET works in simple terms.",
            height=125,
            max_chars=PLAYGROUND_MAX_PROMPT,
            key="playground_prompt",
            help="Be as specific as you like. A clear prompt usually produces a more useful answer.",
        )
        st.caption(
            "Your completed inference is added to the existing routing logs. "
            "Repeating the exact question reuses a cached answer when available."
        )
        clean_prompt = prompt.strip()
        run_disabled = not clean_prompt or (mode == "Cloud Gemini" and not gemini_ready())
        run_clicked = st.button(
            "Run my prompt  →",
            type="primary",
            key="playground_run",
            width="stretch",
            disabled=run_disabled,
            help="Enter a prompt to run." if not clean_prompt else (
                "Set a Gemini key to run cloud mode." if mode == "Cloud Gemini" and not gemini_ready() else None
            ),
        )

    if run_clicked:
        allowed, limit_reason = _playground_allowed()
        if not allowed:
            st.warning(limit_reason)
        elif not clean_prompt:
            st.warning("Please enter a question first, or choose one of the example prompts.")
        elif len(clean_prompt) > PLAYGROUND_MAX_PROMPT:
            st.warning(f"Please keep your prompt under {PLAYGROUND_MAX_PROMPT:,} characters.")
        elif mode == "Cloud Gemini" and not gemini_ready():
            st.warning(
                "Gemini is not configured. Add GEMINI_API_KEY and GEMINI_MODEL to .env or "
                "Streamlit secrets to enable Cloud Gemini."
            )
        elif mode == "Cloud Gemini" and not st.session_state.get("gemini_cost_ack"):
            st.warning("Confirm the Gemini cost notice above before running in Cloud Gemini mode.")
        elif mode == "Cloud Gemini":
            st.session_state.setdefault("playground_runs", []).append(time.time())
            try:
                result = _cached_playground_result(clean_prompt, mode)
                if result is not None:
                    st.caption(
                        f"Answer served from the exact prompt cache for {mode} — "
                        "no model call was made."
                    )
                else:
                    cap_ok, cap_reason = _gemini_allowed()
                    if not cap_ok:
                        st.warning(cap_reason)
                        result = None
                    else:
                        try:
                            cc_db.reserve_gemini_run()
                        except Exception:
                            logging.exception("Gemini run could not be reserved")
                            st.warning(
                                "The Gemini daily cap cannot be verified, so the cloud run was blocked."
                            )
                            result = None
                        else:
                            with st.spinner("Working on your prompt — waiting for the model response…"):
                                from providers import run_gemini
                                result = run_gemini(clean_prompt)
                                result = _finalize_manual_run(
                                    clean_prompt, result, "Manual Playground selection: Cloud Gemini"
                                )
                            prompt_cache.put(clean_prompt, result, mode)

                if result is not None:
                    st.session_state["playground_last_result"] = {
                        "prompt": clean_prompt, "mode": mode, "result": result,
                    }
                    st.session_state["refresh_token"] = st.session_state.get("refresh_token", 0) + 1
                    st.rerun()
            except Exception:
                logging.exception("Gemini Playground run failed")
                st.error("We couldn't complete that run. Please try again.")
        else:
            st.session_state.setdefault("playground_runs", []).append(time.time())
            try:
                result = _cached_playground_result(clean_prompt, mode)
                if result is not None:
                    st.caption(
                        f"Answer served from the exact prompt cache for {mode} — no model call was made."
                    )
                else:
                    with st.spinner("Working on your prompt — waiting for the model response…"):
                        if mode == "Auto":
                            from router import route_prompt
                            result = route_prompt(clean_prompt)
                        else:
                            from providers import run_demo, run_local
                            try:
                                result = run_local(clean_prompt)
                                fallback_reason = None
                            except Exception:
                                logging.warning("Local worker unavailable; using free demo")
                                result = run_demo(clean_prompt)
                                fallback_reason = (
                                    "Local worker unavailable; free built-in demo responder used."
                                )

                            result = _finalize_manual_run(
                                clean_prompt,
                                result,
                                fallback_reason or f"Manual Playground selection: {mode}",
                                fallback=bool(fallback_reason),
                            )
                    prompt_cache.put(clean_prompt, result, mode)

                if result.get("request_status") == "completed_with_fallback":
                    st.warning(
                        "The local worker was unavailable, so the free demo responder answered. "
                        "No real GPU energy or CO₂e was measured. Keep local_worker.py running "
                        "with CARBON_CASCADE_GRID_INTENSITY set to record emissions."
                    )

                st.session_state["playground_last_result"] = {
                    "prompt": clean_prompt,
                    "mode": mode,
                    "result": result,
                }
                st.session_state["refresh_token"] = st.session_state.get("refresh_token", 0) + 1
                st.rerun()
            except Exception:
                logging.exception("Playground run failed")
                st.error("We couldn't complete that run. Please try again.")

    previous = st.session_state.get("playground_last_result")
    if previous:
        result = previous["result"]
        with st.container(border=True):
            st.markdown("### Your latest response")
            st.caption(f"You asked: {previous['prompt']}")
            answer = result.get("answer") or "No answer was returned."
            st.markdown(answer)
            st.divider()

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("AI provider", result.get("provider") or "N/A")
            c2.metric("Model used", result.get("model") or "N/A")
            latency = result.get("latency_ms")
            c3.metric("Response time", f"{float(latency):,.1f} ms" if latency is not None else "N/A")
            energy = result.get("energy_wh")
            c4.metric("Measured GPU energy", f"{float(energy):.6g} Wh" if energy is not None else "N/A")

            if result.get("co2e_g") is None:
                st.caption("CO₂e: N/A — no measured value was returned for this inference.")
            elif result.get("grid_intensity") is not None:
                st.caption(
                    f"CO₂e: {result['co2e_g']} g — estimated from "
                    f"{float(result['grid_intensity']):g} gCO₂e/kWh grid factor."
                )
            else:
                st.caption(f"CO₂e: {result['co2e_g']} g")
            st.caption(
                f"Run mode: {previous['mode']} · "
                f"Status: {result.get('request_status', 'completed')} · "
                f"Quality check: {result.get('quality_check', 'N/A')}"
            )
            if result.get("carbon_aware"):
                grid = result.get("grid_intensity")
                grid_txt = f"{float(grid):g} g/kWh" if grid is not None else "not configured"
                st.caption(f"Carbon-aware: grid intensity {grid_txt} recorded with this route.")
            if result.get("error_message"):
                st.caption("A provider error was recorded for this run. Details are in the server log.")
            if result.get("quality_reason"):
                st.caption(f"Quality detail: {result['quality_reason']}")
            render_run_receipt(previous["prompt"], previous["mode"], result)

def latest_decision_receipt(df: pd.DataFrame | None) -> tuple[str, dict | None]:
    """One real logged request as a trace, plus its privacy-safe receipt."""
    if df is None or df.empty:
        return "", None
    row = df.iloc[0]

    def txt(value, limit: int | None = None) -> str:
        out = str(_json_value(value))
        if limit and len(out) > limit:
            out = out[:limit - 1] + "…"
        return html.escape(out)

    fingerprint = str(data_protection.prompt_fingerprint(str(row.get("prompt") or "")))
    fingerprint = fingerprint[:16] + ("…" if len(fingerprint) > 16 else "")
    quality = txt(row.get("quality_n") or row.get("quality_check") or "N/A")
    status = txt(row.get("status_n") or row.get("request_status") or "N/A")
    model = txt(row.get("selected_model") or row.get("provider") or "Unknown", 26)
    provider = txt(row.get("provider") or "Unknown", 26)

    steps = [
        ("01 · Prompt", "Keyed fingerprint", txt(fingerprint)),
        ("02 · Classify", "Complexity", txt(row.get("complexity_n") or "Unknown")),
        ("03 · Route", model, provider),
        ("04 · Carbon", "Grid intensity", txt(f_sig(row.get("grid_intensity"), " g/kWh"))),
        ("05 · Respond", "Latency", txt(f_sig(row.get("latency_ms"), " ms"))),
        ("06 · Measure", "GPU energy", txt(f_sig(row.get("energy_wh"), " Wh"))),
        ("07 · Verify", "Quality / status", f"{quality} · {status}"),
    ]
    flow = "".join(
        f'<div class="decision-step"><span>{html.escape(label)}</span>'
        f'<b>{value}</b><small>{detail}</small></div>'
        for label, value, detail in steps
    )
    html_out = (
        '<section class="decision-receipt" aria-label="Latest decision receipt">'
        '<div class="decision-head"><span class="micro">Latest decision receipt</span>'
        f'<b>#{txt(row.get("row_id") or row.get("id") or "N/A")} · '
        f'{txt(latest_label(df))}</b></div>'
        f'<div class="decision-flow">{flow}</div>'
        f'<div class="energy-meter">'
        '<div class="energy-meter-bar"></div>'
        f'<span class="energy-meter-label">Measured GPU energy · {html.escape(f_sig(row.get("energy_wh"), " Wh"))}</span>'
        '</div>'
        '<div class="decision-foot">'
        f'<span><b>Routing reason · </b>'
        f'{txt(row.get("routing_reason") or "No routing reason recorded.", 140)}</span>'
        f'<span><b>Measurement · </b>'
        f'{txt(row.get("measurement_method") or "No measurement method recorded.", 100)}'
        f'<br><b>CO₂e · </b>{txt(f_sig(row.get("co2e_g"), " g"))}</span>'
        '</div></section>'
    )

    tier = str(row.get("tier") or "").lower()
    mode = "Local Qwen" if tier == LOCAL else "Cloud Gemini" if tier == CLOUD else "Recorded run"
    receipt_result = _row_to_result(row)
    receipt = build_run_receipt(str(row.get("prompt") or ""), mode, receipt_result)
    return html_out, receipt

def classify_demo() -> None:
    """Show the complexity decision only: no model call, no credits, no DB write."""
    from router import classify_prompt, classify_signals

    section("See the routing decision", "Classifier only — no model call, no credits, no database write.")
    with st.container(key="classify_demo"):
        prompt = st.text_input(
            "Try a prompt",
            key="classify_prompt",
            max_chars=PLAYGROUND_MAX_PROMPT,
            placeholder="Explain a MOSFET in simple terms",
            help="This runs the same structural heuristic as the router. It does not send a prompt to any model.",
        )
        if st.button(
            "Classify prompt  →", key="classify_button", width="content",
            disabled=not prompt.strip(),
        ):
            signals = classify_signals(prompt.strip())
            complexity = str(classify_prompt(prompt.strip())).title()
            reason = (
                "Local-first default · simple prompt"
                if complexity == "Simple" else
                "Local-first default · moderate prompt"
                if complexity == "Moderate" else
                "Local-first default · complex prompt; Gemini stays a manual exception"
            )
            st.markdown(
                '<div class="classify-result">'
                f'<span><b>{html.escape(complexity)}</b> · {html.escape(reason)}</span>'
                '<small>No model call · no credits · no database write</small>'
                '</div>',
                unsafe_allow_html=True,
            )
            st.caption(
                f"Signals: {signals['word_count']} words · "
                f"{signals['sentence_count']} sentences · "
                f"{signals['technical_terms']} technical terms · "
                f"{signals['complex_keywords']} complex keywords · "
                f"{signals['code_markers']} code markers · "
                f"{'multi-part' if signals['multi_part'] else 'single question'} · "
                f"{signals['question_marks']} question mark(s)."
            )

def _metric_ci(metric: dict | None, unit: str, digits: int = 4) -> str:
    """Mean with a 95% bootstrap CI, or N/A when nothing was measured."""
    if not metric or metric.get("mean") is None:
        return "N/A"
    mean = float(metric["mean"])
    low = metric.get("ci_low")
    high = metric.get("ci_high")
    if low is None or high is None or abs(float(high) - float(low)) < 1e-12:
        return f"{mean:.{digits}g} {unit}"
    return f"{mean:.{digits}g} {unit} [{float(low):.{digits}g}–{float(high):.{digits}g}]"


@st.cache_data(ttl=60, show_spinner=False)
def benchmark_summary(token: int = 0) -> dict:
    """Controlled local benchmark aggregates; empty when nothing has been run."""
    try:
        import benchmark as cc_bench
        return cc_bench.summarize(cc_db.load_benchmark())
    except Exception:
        logging.exception("Benchmark summary could not be read")
        return {
            "n": 0, "energy_wh": {}, "latency_ms": {}, "by_class": {},
            "model": None, "grid": None,
        }


def render_benchmark_evidence(bench: dict, reading: grid.GridReading) -> None:
    """Show the controlled local benchmark and the external cloud estimate."""
    n = int(bench.get("n") or 0)
    est = cloud_baseline.estimate(reading.value)
    energy = bench.get("energy_wh") or {}
    latency = bench.get("latency_ms") or {}
    model = html.escape(str(bench.get("model") or "local model"))
    delta = cloud_baseline.compare(energy.get("mean"), reading.value)

    if n:
        headline = (
            f"{n:,} controlled local runs · {len(bench.get('by_class') or {})} prompt classes"
        )
        sub = (
            "Every run used the same model and the same NVML sampler as the worker. "
            "Means carry bootstrap 95% confidence intervals. Cloud is not benchmarked; "
            "the cloud figure below is a published estimate."
        )
        runs_value = f"{n:,}"
        energy_value = _metric_ci(energy, "Wh", 3)
        latency_value = _metric_ci(latency, "ms", 4)
    else:
        headline = "Controlled local benchmark not run yet"
        sub = (
            "Run `python benchmark.py --per-class 40 --write` to record 200 real local "
            "runs across five prompt classes. Until then no benchmark claim is made."
        )
        runs_value = "0"
        energy_value = "N/A"
        latency_value = "N/A"

    cards = (
        '<article class="evidence-card"><span>Local runs</span>'
        f'<b>{html.escape(runs_value)}</b><small>real NVML measurements</small></article>'
        '<article class="evidence-card"><span>Energy per prompt</span>'
        f'<b>{html.escape(energy_value)}</b><small>mean [95% CI]</small></article>'
        '<article class="evidence-card"><span>Latency per prompt</span>'
        f'<b>{html.escape(latency_value)}</b><small>mean [95% CI]</small></article>'
        '<article class="evidence-card"><span>Cloud baseline</span>'
        f'<b>{est["energy_wh"]:.2f} Wh</b>'
        f'<small>ESTIMATE · {est["energy_low_wh"]:.2f}–{est["energy_high_wh"]:.2f}</small></article>'
    )

    rows = ""
    for name, stats in (bench.get("by_class") or {}).items():
        rows += (
            f'<tr><td>{html.escape(name.replace("_", " "))}</td>'
            f'<td>{int(stats.get("n") or 0)}</td>'
            f'<td>{html.escape(_metric_ci(stats.get("energy_wh"), "Wh", 3))}</td>'
            f'<td>{html.escape(_metric_ci(stats.get("latency_ms"), "ms", 4))}</td></tr>'
        )
    table = (
        '<table class="bench-table"><thead><tr><th>Prompt class</th><th>n</th>'
        '<th>Energy per prompt</th><th>Latency per prompt</th></tr></thead>'
        f'<tbody>{rows}</tbody></table>'
    ) if rows else ""

    if delta:
        point, low, high = delta["savings"] * 100, delta["savings_low"] * 100, delta["savings_high"] * 100
        if point >= 0:
            delta_text = (
                f"The measured local mean is <b>{point:.0f}% lower</b> than the cloud estimate "
                f"(range {low:.0f}%–{high:.0f}%)."
            )
        else:
            delta_text = (
                f"The measured local mean is <b>{abs(point):.0f}% higher</b> than the cloud "
                f"estimate (range {low:.0f}%–{high:.0f}%)."
            )
        delta_html = (
            '<div class="evidence-delta">'
            '<span class="est-badge">ESTIMATE-BASED</span> '
            f'{delta_text} <small>{html.escape(delta["source"])}. '
            f'{html.escape(delta["caveat"])}</small></div>'
        )
    else:
        delta_html = ""

    st.markdown(
        '<section class="evidence-band" aria-label="Benchmark evidence">'
        '<div class="evidence-head"><span class="micro">Evidence · controlled benchmark</span>'
        f'<h3>{html.escape(headline)}</h3><p>{html.escape(sub)}</p></div>'
        f'<div class="evidence-grid">{cards}</div>'
        f'{table}'
        f'<div class="evidence-grid-note">Model: {model} · grid: {html.escape(reading.display)} '
        f'({html.escape(reading.label)} · {html.escape(reading.zone)})</div>'
        f'{delta_html}'
        '</section>',
        unsafe_allow_html=True,
    )


def page_judge(df: pd.DataFrame | None) -> None:
    """One screen: problem, decision, live proof, impact and methodology."""
    d = df if df is not None else pd.DataFrame()
    groups = {}
    if not d.empty:
        groups = {
            name: group_metrics(d[d["tier"] == name])
            for name in (LOCAL, CLOUD) if (d["tier"] == name).any()
        }
    local, _cloud, known = local_share(d) if not d.empty else (0, 0, 0)
    local_pct = local / known * 100 if known else np.nan
    measured = int(d["energy_wh"].notna().sum()) if not d.empty else 0
    reading = grid.get_grid()
    bench = benchmark_summary(st.session_state.get("refresh_token", 0))

    st.html(
        '<section class="judge-screen" aria-label="Judge mode">'
        '<div class="judge-lead">'
        '<span class="micro">Judge mode · one-screen proof</span>'
        '<h2>Cloud-first AI wastes energy. Route the easy work locally.</h2>'
        '<p>Carbon Cascade makes AI greener by intelligently selecting where and how a prompt '
        'is processed, while tracking its performance, energy consumption, and estimated carbon footprint.</p>'
        '</div>'
        f'<div class="judge-flow">'
        '<div><span class="micro">Problem</span><b>Every prompt goes to the biggest model</b>'
        '<p>Latency, API spend and off-device data go up; energy accountability goes down.</p></div>'
        '<div><span class="micro">Decision</span><b>Classify → local-first → verify</b>'
        '<p>Starts local, records complexity and grid intensity, and falls back to the demo responder if local checks fail.</p></div>'
        f'<div><span class="micro">Evidence</span><b>{known:,} routed · {html.escape(f_pct(local_pct))} local</b>'
        f'<p>{measured:,} measured energy rows. Every claim carries its sample size.</p></div>'
        '<div><span class="micro">Impact</span><b>Measured locally, honest on cloud</b>'
        '<p>One A/B race shows measured local energy next to a labelled cloud estimate with a range.</p></div>'
        '</div></section>'
    )

    # WebGL routing flow — full HTML (WebGL + JS) must go through the components
    # iframe; st.html sanitizes with DOMPurify and strips scripts/canvas.
    # Feed the card the same real aggregates the rest of Judge mode uses so its
    # numbers can never drift from the database.
    _flow_stats = {
        "total": 0, "local": 0, "cloud": 0, "baseline": 0, "energy": None, "grid": None,
        "grid_label": reading.label, "grid_zone": reading.zone,
        "grid_provider": reading.provider, "grid_live": reading.live,
        "grid_stale": reading.stale,
        "cloud_est": cloud_baseline.CLOUD_MEDIAN_WH,
        "cloud_low": cloud_baseline.CLOUD_LOW_WH,
        "cloud_high": cloud_baseline.CLOUD_HIGH_WH,
        "bench_n": int(bench.get("n") or 0),
        "bench_energy": (bench.get("energy_wh") or {}).get("mean"),
        "bench_energy_low": (bench.get("energy_wh") or {}).get("ci_low"),
        "bench_energy_high": (bench.get("energy_wh") or {}).get("ci_high"),
        "bench_latency": (bench.get("latency_ms") or {}).get("mean"),
        "bench_latency_low": (bench.get("latency_ms") or {}).get("ci_low"),
        "bench_latency_high": (bench.get("latency_ms") or {}).get("ci_high"),
    }
    if not d.empty:
        _flow_stats["total"] = len(d)
        _flow_stats["local"] = int((d["tier"] == LOCAL).sum())
        _flow_stats["cloud"] = int((d["tier"] == CLOUD).sum())
        if "is_baseline" in d:
            _flow_stats["baseline"] = int(d["is_baseline"].fillna(False).astype(bool).sum())
        _energy = d["energy_wh"].dropna() if "energy_wh" in d else pd.Series(dtype=float)
        if len(_energy):
            _flow_stats["energy"] = round(float(_energy.sum()), 2)
        _grid = d["grid_intensity"].dropna() if "grid_intensity" in d else pd.Series(dtype=float)
        if len(_grid):
            _flow_stats["grid"] = round(float(_grid.iloc[-1]), 1)
    if reading.value is not None:
        _flow_stats["grid"] = reading.value
    _flow_path = Path(__file__).with_name("prototype_anatomy_flow.html")
    _flow_html = _flow_path.read_text(encoding="utf-8") if _flow_path.exists() else ""
    if _flow_html.strip():
        _flow_html = _flow_html.replace(
            "/*__CC_STATS__*/",
            "window.__CC_STATS__ = " + json.dumps(_flow_stats) + ";",
        )
        st.components.v1.html(_flow_html, height=560, scrolling=False)

    render_benchmark_evidence(bench, reading)

    classify_demo()

    receipt_html, receipt_data = latest_decision_receipt(d)
    if receipt_html:
        st.markdown(receipt_html, unsafe_allow_html=True)
        if receipt_data:
            stamp = str(receipt_data.get("request_id") or "latest")
            stamp = stamp.replace(" ", "-").replace("/", "-")
            with st.container(key="receipt_download"):
                st.download_button(
                    "Download latest receipt (JSON)",
                    json.dumps(receipt_data, indent=2, ensure_ascii=False, default=str).encode("utf-8"),
                    file_name=f"carbon-cascade-receipt-{stamp}.json",
                    icon=":material/download:",
                    width="content",
                    help="Keyed prompt fingerprint only; no prompt or answer text.",
                )

    if groups:
        st.markdown(model_verdict_html(groups), unsafe_allow_html=True)
    else:
        st.html(
            '<p class="race-empty">No model records are logged yet. Run an A/B race below '
            'to create the first local and cloud pair.</p>'
        )

    local_rows = d[d["tier"] == LOCAL] if not d.empty else pd.DataFrame()
    if len(local_rows):
        local_rows = local_rows[(~local_rows["is_cache"]) & (~local_rows["is_demo"])]
    local_pass = int((local_rows["quality_n"] == "Pass").sum()) if len(local_rows) else 0
    st.caption(
        f"Basic format checks: {local_pass} of {len(local_rows)} real local rows passed. "
        "Not semantic grading."
    )
    st.markdown(
        '<div class="baseline-note"><b>External baseline only</b>'
        '<span>Cloud energy is not measured. A published estimate with an explicit range is '
        'shown; it is not a measured Gemini-only baseline.</span></div>',
        unsafe_allow_html=True,
    )

    render_ab_race_panel("judge", d)

    if reading.live:
        grid_proof = (
            f'<li>Grid intensity is fetched live from {html.escape(reading.provider)} for zone '
            f'{html.escape(reading.zone)} and recorded with each route.</li>'
        )
        grid_gap = ""
    else:
        grid_proof = (
            '<li>Grid intensity is a configured static factor, recorded with each route '
            '(not live).</li>'
        )
        grid_gap = "<li>Live grid data (no provider was reachable; a static factor is used).</li>"
    bench_proof = (
        f'<li>A controlled benchmark of {int(bench.get("n") or 0):,} local runs reports '
        'bootstrap 95% confidence intervals.</li>'
        if int(bench.get("n") or 0) else ""
    )
    st.markdown(
        '<section class="proof-split" aria-label="What this proves and does not prove">'
        '<div><span class="micro">What this proves</span><ul>'
        '<li>The classifier runs on every prompt.</li>'
        '<li>The classifier is a multi-signal structural heuristic; all signals are shown in the UI.</li>'
        '<li>Every route is logged with latency, energy and status.</li>'
        f'{grid_proof}'
        '<li>Local GPU energy is measured with NVML.</li>'
        '<li>The replay pair is a real recorded local/cloud pair.</li>'
        f'{bench_proof}'
        '</ul></div>'
        '<div class="does-not"><span class="micro">What this does not prove</span><ul>'
        '<li>Measured carbon savings versus a measured Gemini-only baseline; only an external '
        'estimate is shown.</li>'
        '<li>Automatic cloud routing or escalation.</li>'
        '<li>Measured cloud energy or CO₂e.</li>'
        f'{grid_gap}'
        '<li>That the configured grid zone matches this machine’s physical location.</li>'
        '<li>Semantic answer quality at scale.</li>'
        '</ul></div></section>',
        unsafe_allow_html=True,
    )

    st.html(
        '<div class="judge-method">'
        '<span class="micro">Methodology · read this before the numbers</span>'
        '<ul>'
        '<li>GPU energy comes from NVML sampling during the monitoring window; it is an upper '
        'bound for the model and includes other GPU work in that window.</li>'
        '<li>Cloud energy is not measured. A separately labelled external estimate is shown with '
        'its source and range; it covers the full serving stack while local NVML covers the GPU '
        'only, so the comparison is directional.</li>'
        '<li>CO₂e is computed from measured energy and the grid factor stored with that row. '
        'The grid factor is labelled LIVE or STATIC, with its zone and provider.</li>'
        '<li>Latency comparisons exclude cache hits, demo fallbacks and failed calls. Every '
        'headline chip shows how many real calls support it.</li>'
        '<li>The live routing log is a pilot sample, not a benchmark. The controlled local '
        'benchmark reports bootstrap 95% confidence intervals and covers local inference only.</li>'
        '</ul></div>'
    )

def page_overview(df: pd.DataFrame) -> None:
    n = len(df)
    local, cloud, known = local_share(df)
    local_pct = local / known * 100 if known else np.nan
    cloud_pct = cloud / known * 100 if known else np.nan
    measured = int(df["energy_wh"].notna().sum())

    latest_txt = latest_label(df)
    energy = df["energy_wh"].sum(min_count=1)
    co2e = df["co2e_g"].sum(min_count=1)
    factor = grid.get_grid()
    factor_txt = (
        f"{factor.display} · {factor.label}" if factor.value is not None else "N/A"
    )
    local_w = 0.0 if pd.isna(local_pct) else max(0.0, min(100.0, float(local_pct)))
    cloud_w = 0.0 if pd.isna(cloud_pct) else max(0.0, min(100.0, float(cloud_pct)))

    # Exact replica of the reference "Live route map" card (carbon-cascade.html),
    # with the reference copy and live numbers from the routing log. Kept as one
    # unbroken line of markup: a blank line would end the raw-HTML block in
    # markdown and the rest of the SVG would render as a code block.
    route_svg = (
        '<aside class="route-card" aria-label="Live routing map">'
        '<div class="route-head">'
        '<span class="micro">Live route map</span>'
        f'<span class="route-count"><i aria-hidden="true"></i>{n:,} requests</span>'
        '</div>'
        f'<svg class="route-svg" viewBox="0 0 480 330" role="img" aria-label="Routing map: {n:,} requests, {local:,} to local Qwen and {cloud:,} to cloud Gemini">'
        '<defs><pattern id="ccDots" width="20" height="20" patternUnits="userSpaceOnUse">'
        '<circle cx="1" cy="1" r="1" class="grid-dot"/></pattern></defs>'
        '<rect width="480" height="330" fill="url(#ccDots)"/>'
        '<rect x="8" y="137" width="76" height="56" rx="9" class="node-fill"/>'
        '<text x="46" y="160" text-anchor="middle" class="node-title">PROMPT</text>'
        '<text x="46" y="177" text-anchor="middle" class="node-name" style="font-size:12px">Inbound</text>'
        '<path d="M84 165H146" class="flow"/><path d="M84 165H146" class="flow-dash"/>'
        '<text x="115" y="156" text-anchor="middle" class="path-label">CLASSIFY</text>'
        '<rect x="146" y="117" width="104" height="96" rx="14" class="node-dark"/>'
        '<text x="198" y="164" text-anchor="middle" class="router-label">CC</text>'
        '<text x="198" y="181" text-anchor="middle" class="router-sub">ROUTER</text>'
        '<circle cx="238" cy="129" r="4" fill="var(--lime)"/>'
        '<path d="M250 149C300 149 300 94 342 94" class="flow"/>'
        '<path d="M250 149C300 149 300 94 342 94" class="flow-dash"/>'
        '<text x="298" y="137" text-anchor="middle" class="path-label">DEFAULT</text>'
        '<path d="M250 181C300 181 300 236 342 236" class="flow"/>'
        '<path d="M250 181C300 181 300 236 342 236" class="flow-dash"/>'
        '<text x="298" y="213" text-anchor="middle" class="path-label">EXPLICIT</text>'
        '<circle cx="342" cy="94" r="3.5" class="end-local"/>'
        '<circle cx="342" cy="236" r="3.5" class="end-cloud"/>'
        '<rect x="342" y="60" width="126" height="68" rx="10" class="node-fill"/>'
        '<text x="358" y="82" class="node-title">LOCAL</text>'
        '<text x="358" y="101" class="node-name">Qwen 2.5</text>'
        f'<text x="358" y="117" class="node-meta">{local:,} req<tspan class="meta-extra"> &middot; {html.escape(f_sig(energy, " Wh"))}</tspan></text>'
        '<rect x="342" y="202" width="126" height="68" rx="10" class="node-fill"/>'
        '<text x="358" y="224" class="node-title">CLOUD</text>'
        '<text x="358" y="243" class="node-name">Gemini</text>'
        f'<text x="358" y="259" class="node-meta">{cloud:,} req<tspan class="meta-extra"> &middot; API</tspan></text>'
        '</svg>'
        '<div class="route-foot">'
        '<span class="micro">On-device</span>'
        f'<div class="mini-track"><i style="width:{local_w:.1f}%"></i></div>'
        '</div>'
        '</aside>'
    )

    def metric_value(value: str) -> str:
        for unit in (" Wh", " g"):
            if value.endswith(unit):
                return (f'{html.escape(value[:-len(unit)])}'
                        f'<span class="unit">{html.escape(unit.strip())}</span>')
        return html.escape(value)

    # Real comparison only: latest calendar day with rows vs the day before it.
    per_day = (
        df.dropna(subset=["ts"])["ts"].dt.date.value_counts().sort_index(ascending=False)
        if not df.empty and df["ts"].notna().any() else None
    )
    delta_pct = None
    if per_day is not None and len(per_day) >= 2 and per_day.iloc[1]:
        delta_pct = (per_day.iloc[0] - per_day.iloc[1]) / per_day.iloc[1] * 100
    if delta_pct is None:
        total_foot = f'latest batch &middot; {html.escape(latest_txt)}'
    else:
        arrow = "↑" if delta_pct >= 0 else "↓"
        total_foot = (f'<span class="delta">{arrow} {abs(delta_pct):.1f}%</span> '
                      'vs previous batch')

    # st.html sanitizes with DOMPurify's HTML profile, which strips <svg>.
    # Use markdown's raw HTML path so the route-map SVG and its animation render.
    st.markdown(
        '<section class="hero" aria-labelledby="playground-title">'
        '<div class="hero-grid">'
        '<div class="hero-copy">'
        '<p class="kicker micro"><span class="pulse" aria-hidden="true"></span>Local-first inference</p>'
        '<h1 class="hero-title" id="playground-title">Intelligent AI routing for a <em>greener tomorrow.</em></h1>'
        '<p class="hero-lede">By default, Carbon Cascade starts every prompt on local Qwen, records its complexity, and measures the GPU energy it uses. Routing is carbon-aware: the grid factor is fetched live when a provider is reachable (and labelled with its zone and time), then recorded with the decision; a high-carbon grid keeps inference local. Cloud Gemini is available only as an explicit choice — never automatic.</p>'
        '<div class="hero-actions"><a class="btn primary" href="#playground">Run a prompt'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
        '<path d="M5 12h14M13 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round"/></svg></a>'
        '<a class="btn ghost" href="#telemetry">See supporting telemetry</a></div>'
        f'<p class="hero-note">{local:,} of {known:,} routed requests stayed on-device &middot; '
        f'<b>{html.escape(f_sig(energy, " Wh"))}</b> measured &middot; snapshot {html.escape(sf.refreshed_label())}</p>'
        '</div>'
        + route_svg +
        '</div>'
        '<div class="steps" aria-label="How routing works">'
        '<div class="step"><span class="step-num">01</span><div><b>Classify</b><p>Structural heuristic: length, sentences, code markers, technical terms.</p></div></div>'
        '<div class="step"><span class="step-num">02</span><div><b>Route</b><p>Runs local-first. Cloud is manual; failed local checks fall back to the demo responder.</p></div></div>'
        '<div class="step"><span class="step-num">03</span><div><b>Measure</b><p>Record latency, measured GPU energy and CO<sub>2</sub>e for every request.</p></div></div>'
        '</div>'
        '</section>'

        '<section class="metrics" aria-label="Key metrics">'
        '<div class="metric lead"><span class="micro">Local inference</span>'
        f'<div class="metric-value{" na" if pd.isna(local_pct) else ""}">{html.escape(f_pct(local_pct))}</div>'
        f'<div class="metric-foot">{local:,} of {known:,} requests served on-device</div>'
        f'<div class="spark" aria-hidden="true"><i class="local" style="width:{local_w:.1f}%"></i>'
        f'<i class="cloud" style="width:{cloud_w:.1f}%"></i></div></div>'
        '<div class="metric"><span class="micro">Total requests</span>'
        f'<div class="metric-value">{n:,}</div>'
        f'<div class="metric-foot">{total_foot}</div></div>'
        '<div class="metric"><span class="micro">Cloud inference</span>'
        f'<div class="metric-value{" na" if pd.isna(cloud_pct) else ""}">{html.escape(f_pct(cloud_pct))}</div>'
        f'<div class="metric-foot">{cloud:,} on Gemini</div></div>'
        '<div class="metric"><span class="micro">Measured GPU energy</span>'
        f'<div class="metric-value{" na" if pd.isna(energy) else ""}">{metric_value(f_sig(energy, " Wh"))}</div>'
        f'<div class="metric-foot">{measured:,} real measurements</div></div>'
        '<div class="metric"><span class="micro">CO<sub>2</sub>e recorded</span>'
        f'<div class="metric-value{" na" if pd.isna(co2e) else ""}">{metric_value(f_sig(co2e, " g"))}</div>'
        f'<div class="metric-foot">Grid {html.escape(factor_txt)}</div></div>'
        '</section>',
        unsafe_allow_html=True,
    )

    st.html('<div class="anchor" id="playground"></div>')
    page_playground(embedded=True, df=df)

    st.html('<div class="anchor" id="telemetry"></div>')
    # Reference-style telemetry cards
    latest_txt = latest_label(df)
    local_t, cloud_t, known_t = local_share(df)
    local_pct = local_t / known_t * 100 if known_t else np.nan
    cloud_pct = cloud_t / known_t * 100 if known_t else np.nan
    local, cloud, known = local_t, cloud_t, known_t
    buckets = None
    bucket_fmt = "%a %d"
    if n and df["ts"].notna().any():
        d_ts = df.dropna(subset=["ts"]).copy()
        bucket_fmt = "%H:%M" if _short_span(d_ts) else "%a %d"
        d_ts["bucket"] = time_bucket(d_ts)
        buckets = (d_ts.groupby(["bucket", "tier"]).size()
                    .unstack(fill_value=0)
                    .reindex(columns=[LOCAL, CLOUD], fill_value=0)
                    .tail(14))

    def width(v: float) -> float:
        return 0.0 if pd.isna(v) else max(0.0, min(100.0, float(v)))

    labels, bars_svg, peak = [], "", 1.0
    if buckets is not None and not buckets.empty:
        peak = max(1.0, float(buckets.sum(axis=1).max()))
        items = list(buckets.iterrows())
        n_b = len(items)
        chart_l, chart_r, chart_b, chart_t = 34, 406, 196, 24
        usable_w = chart_r - chart_l
        gap = 18 if n_b > 1 else 0
        bar_w = min(52, max(24, (usable_w - gap * (n_b - 1)) / max(n_b, 1)))
        total_w = bar_w * n_b + gap * (n_b - 1)
        start_x = chart_l + (usable_w - total_w) / 2
        for i, (ts, row) in enumerate(items):
            lv, cv = float(row.get(LOCAL, 0)), float(row.get(CLOUD, 0))
            total = lv + cv
            lh = (lv / peak) * (chart_b - chart_t)
            ch = (cv / peak) * (chart_b - chart_t)
            x = start_x + i * (bar_w + gap)
            ly = chart_b - lh
            cy = chart_b - lh - ch
            label = ts.strftime(bucket_fmt)
            labels.append(label)
            bars_svg += (
                f'<rect class="bar-local" x="{x:.1f}" y="{ly:.1f}" width="{bar_w:.1f}" height="{lh:.1f}"><title>{html.escape(label)} - {int(lv)} local requests</title></rect>'
                f'<rect class="bar-cloud" x="{x:.1f}" y="{cy:.1f}" width="{bar_w:.1f}" height="{max(0,ch):.1f}" rx="4"><title>{html.escape(label)} - {int(cv)} cloud requests</title></rect>'
                f'<text class="bar-total" x="{x + bar_w/2:.1f}" y="{max(14, cy - 8):.1f}" text-anchor="middle">{int(total)}</text>'
            )
    if not bars_svg:
        labels = ["No rows"]
        bars_svg = '<text class="axis-text" x="220" y="110" text-anchor="middle">No requests yet</text>'

    x_svg = ""
    if labels and labels != ["No rows"]:
        items_n = len(labels)
        chart_l, chart_r = 34, 406
        usable_w = chart_r - chart_l
        gap = 18 if items_n > 1 else 0
        bar_w = min(52, max(24, (usable_w - gap * (items_n - 1)) / max(items_n, 1)))
        total_w = bar_w * items_n + gap * (items_n - 1)
        start_x = chart_l + (usable_w - total_w) / 2
        x_positions = [start_x + i * (bar_w + gap) + bar_w / 2 for i in range(items_n)]
        x_labels = labels if len(labels) <= 8 else [labels[0], labels[len(labels)//2], labels[-1]]
        for lbl in x_labels:
            if lbl in labels:
                xi = labels.index(lbl)
                x_svg += f'<text x="{x_positions[xi]:.1f}" y="222">{html.escape(lbl)}</text>'
    if not x_svg:
        x_svg = '<text x="220" y="222">No rows</text>'

    y_top = math.ceil(peak)
    y_mid = round(y_top / 2)
    y_svg = f'<text x="26" y="27">{y_top}</text><text x="26" y="70">{max(y_mid,0)}</text><text x="26" y="113">{round(y_top/4)}</text><text x="26" y="156">{round(y_top/8) if y_top>7 else 0}</text><text x="26" y="199">0</text>'
    range_label = latest_txt

    donut_c = 2 * math.pi * 64
    donut_local = width(local_pct) / 100 * donut_c
    donut_cloud = width(cloud_pct) / 100 * donut_c
    other_pct_v = 100 - local_pct - cloud_pct if known and pd.notna(local_pct) else np.nan

    classified = int((df["complexity_n"] != "Unknown").sum()) if n else 0
    routed = int(df["tier"].isin([LOCAL, CLOUD]).sum()) if n else 0
    completed = int(df["status_n"].isin(SUCCESS_STATUSES).sum()) if n else 0
    journey = [("Received", n, ""), ("Classified", classified, ""), ("Routed", routed, ""), ("Completed", completed, " incomplete" if completed < n else "")]
    journey_html = "".join(
        f'<div class="journey-row{kind}"><span class="j-label"><i class="j-dot" aria-hidden="true"></i>{html.escape(label)}</span>'
        f'<b>{value:,}</b><span class="j-track" aria-hidden="true"><i style="width:{(value / n * 100) if n else 0:.1f}%"></i></span></div>'
        for label, value, kind in journey
    )

    st.markdown(
        '<section class="telemetry" aria-labelledby="telemetry-title">'
        '<div class="telemetry-head"><div>'
        '<span class="micro">01 / Telemetry</span>'
        f'<h2 id="telemetry-title">Where the last {n:,} prompts went.</h2>'
        '<p>After the Playground demo, this snapshot shows how requests were routed and measured. Energy is read from the local GPU when available; cloud emissions use the configured grid factor when recorded.</p></div>'
        f'<div class="telemetry-meta"><span class="meta-dot" aria-hidden="true"></span>Snapshot {html.escape(sf.refreshed_label())}<br>{html.escape(latest_txt)}</div></div>'
        '<div class="charts-grid">'

        '<article class="chart-card span-5"><div class="chart-head"><div>'
        '<div class="card-title" role="heading" aria-level="3">Requests by model</div><p>Stacked totals per batch</p></div>'
        f'<span class="chart-badge">{html.escape("Hourly" if bucket_fmt == "%H:%M" else "Daily")}</span></div>'
        f'<svg class="chart-svg" viewBox="0 0 420 250" role="img" aria-label="Stacked request counts by local and cloud model">'
        '<g class="grid-line"><line x1="34" y1="24" x2="406" y2="24"/><line x1="34" y1="67" x2="406" y2="67"/><line x1="34" y1="110" x2="406" y2="110"/><line x1="34" y1="153" x2="406" y2="153"/></g>'
        '<line x1="34" y1="196" x2="406" y2="196" class="baseline"/>'
        f'<g class="axis-text" text-anchor="end">{y_svg}</g>{bars_svg}<g class="axis-text" text-anchor="middle">{x_svg}</g></svg>'
        '<div class="legend"><span><i style="background:var(--data-local)"></i>Local Qwen</span><span><i style="background:var(--data-cloud)"></i>Cloud Gemini</span>'
        f'<span class="legend-total">{n:,} total</span></div></article>'

        '<article class="chart-card span-4"><div class="chart-head"><div>'
        '<div class="card-title" role="heading" aria-level="3">Routing split</div><p>Share of all requests</p></div>'
        '<span class="chart-badge">All time</span></div><div class="split-body">'
        f'<svg class="donut" viewBox="0 0 200 200" role="img" aria-label="Donut chart: {html.escape(f_pct(local_pct))} local, {html.escape(f_pct(cloud_pct))} cloud">'
        '<circle cx="100" cy="100" r="64" fill="none" stroke="var(--track)" stroke-width="12"/>'
        f'<g transform="rotate(-90 100 100)"><circle cx="100" cy="100" r="64" fill="none" stroke="var(--data-local)" stroke-width="12" stroke-dasharray="{donut_local:.1f} {donut_c:.1f}"/>'
        f'<circle cx="100" cy="100" r="64" fill="none" stroke="var(--data-cloud)" stroke-width="12" stroke-dasharray="{donut_cloud:.1f} {donut_c:.1f}" stroke-dashoffset="{-donut_local:.1f}"/></g>'
        f'<text class="donut-value" x="100" y="100">{html.escape(f_pct(local_pct))}</text><text class="donut-label" x="100" y="117">LOCAL</text></svg>'
        '<div class="split-legend">'
        f'<div class="split-row"><i style="background:var(--data-local)"></i><div><span class="name">Local Qwen</span><small>{local:,} requests</small></div><b>{html.escape(f_pct(local_pct))}</b></div>'
        f'<div class="split-row"><i style="background:var(--data-cloud)"></i><div><span class="name">Cloud Gemini</span><small>{cloud:,} requests</small></div><b>{html.escape(f_pct(cloud_pct))}</b></div>'
        f'<div class="split-row"><i style="background:var(--data-other)"></i><div><span class="name">Other</span><small>{max(0, known-local-cloud):,} requests</small></div><b>{html.escape(f_pct(other_pct_v))}</b></div>'
        '</div></div>'
        f'<div class="split-foot"><span>Window</span><b>{html.escape(range_label)}</b></div></article>'

        '<article class="chart-card span-3"><div class="chart-head"><div>'
        '<div class="card-title" role="heading" aria-level="3">Request journey</div><p>Receipt to response</p></div><span class="chart-badge">Last batch</span></div>'
        f'<div class="journey">{journey_html}</div><div class="journey-foot"><span>Completion</span><b>Completed {completed:,}</b></div></article>'
        '</div></section>',
        unsafe_allow_html=True,
    )

    co2e = df["co2e_g"].sum(min_count=1)

    # Summary signals and measurement coverage removed per request.
    section("Latency by provider", "Real inference only — demo, cache and failed rows are excluded.")
    provider_rows = []
    for provider, group in df.groupby(_lower(df["provider"]).replace("", "unknown")):
        values = inference_latency(group)
        if not len(values):
            continue
        provider_rows.append({
            "Provider": str(provider).title(),
            "Real calls": len(values),
            "Average": f_num(values.mean(), 0, " ms"),
            "Median": f_num(values.median(), 0, " ms"),
            "P95": f_num(values.quantile(0.95), 0, " ms"),
        })
    if provider_rows:
        show_table(
            pd.DataFrame(provider_rows).sort_values("Real calls", ascending=False),
            alt="Latency by provider for real inference calls",
        )
    else:
        empty_state("No completed inference calls with a recorded latency yet.")

    methodology_note()

def routing_flow(df: pd.DataFrame) -> str:
    def cnt(mask):
        return f"{int(mask.sum()):,}"
    tier, st_n = df["tier"], df["status_n"]
    stages = [
        ("User prompt", [("Received", cnt(pd.Series(True, index=df.index)), "ink")]),
        ("Complexity classification", [
            ("Simple", cnt(df["complexity_n"] == "Simple"), "green"),
            ("Moderate", cnt(df["complexity_n"] == "Moderate"), "cyan"),
            ("Complex", cnt(df["complexity_n"] == "Complex"), "blue"),
        ]),
        ("Routing decision", [
            ("Local Qwen", cnt(tier == LOCAL), "green"),
            ("Cloud Gemini", cnt(tier == CLOUD), "blue"),
        ]),
        ("Carbon-aware signal", [
            ("Grid factor recorded (all >=300 g/kWh)", cnt(df["grid_intensity"].notna()), "green"),
            ("No grid factor recorded", cnt(df["grid_intensity"].isna()), "grey"),
        ]),
        ("Inference", [
            ("Completed", cnt(st_n.isin(SUCCESS_STATUSES)), "green"),
            ("Fallback used", cnt(df["fallback_ev"]), "amber"),
            ("Failed", cnt(st_n == FAILED_STATUS), "red"),
        ]),
        ("Quality evaluation", [
            ("Passed", cnt(df["quality_n"] == "Pass"), "green"),
            ("Failed", cnt(df["quality_n"] == "Fail"), "red"),
            ("Not evaluated", cnt(df["quality_n"] == "N/A"), "grey"),
        ]),
        ("Final response", [
            ("Escalated to Gemini", cnt(df["escalated_b"]), "amber"),
            ("Served as routed", cnt(~df["escalated_b"] & (st_n != FAILED_STATUS)), "green"),
        ]),
    ]
    parts = []
    for title, rows in stages:
        body = "".join(
            f'<div class="row"><span>{label}</span><b class="tone-{tone}">{value}</b></div>'
            for label, value, tone in rows
        )
        parts.append(f'<div class="stage"><h2>{title}</h2>{body}</div>')
    return '<div class="routing-flow">' + "".join(parts) + "</div>"

def routing_sankey(df: pd.DataFrame) -> go.Figure:
    d = df.copy()
    d["a"] = "Prompt: " + d["complexity_n"]
    d["b"] = "Route: " + d["tier"]
    d["o"] = pd.Series(
        np.select(
            [d["status_n"] == FAILED_STATUS, d["escalated_b"], d["status_n"] == "Fallback"],
            ["Failed", "Escalated", "Fallback"],
            default="Completed",
        ),
        index=d.index,
    )
    links = pd.concat([
        d.groupby(["a", "b"]).size().reset_index().set_axis(["s", "t", "v"], axis=1),
        d.groupby(["b", "o"]).size().reset_index().set_axis(["s", "t", "v"], axis=1),
    ])
    nodes = list(dict.fromkeys(list(links["s"]) + list(links["t"])))
    idx = {name: i for i, name in enumerate(nodes)}

    def color(name: str) -> str:
        if name.startswith("Prompt: "):
            return COMPLEXITY_COLORS.get(name[8:], C["grey"])
        if name.startswith("Route: "):
            return TIER_COLORS.get(name[7:], C["grey"])
        return {"Failed": C["red"], "Escalated": C["amber"],
                "Fallback": C["amber"]}.get(name, C["green"])

    fig = go.Figure(go.Sankey(
        arrangement="snap",
        node=dict(label=nodes, color=[color(n) for n in nodes], pad=28, thickness=14,
                  line=dict(color=C["bg"], width=1)),
        link=dict(source=[idx[s] for s in links["s"]], target=[idx[t] for t in links["t"]],
                  value=list(links["v"]), color=[rgba(color(s), 0.35) for s in links["s"]]),
    ))
    fig = style_fig(fig, 460)
    fig.update_layout(margin=dict(l=20, r=90, t=24, b=28))
    return fig

def page_routing(df: pd.DataFrame) -> None:
    page_header("Routing intelligence", "How each prompt is classified, routed, checked and finished.")
    if df.empty:
        return empty_state("No requests have been logged.")
    st.markdown(routing_flow(df), unsafe_allow_html=True)

    kpi_row([
        kpi("Simple requests", f_int((df["complexity_n"] == "Simple").sum()), "", "green"),
        kpi("Moderate requests", f_int((df["complexity_n"] == "Moderate").sum()), "", "cyan"),
        kpi("Complex requests", f_int((df["complexity_n"] == "Complex").sum()), "", "blue"),
        kpi("Local decisions", f_int((df["tier"] == LOCAL).sum()), "routed to Qwen", "green"),
        kpi("Cloud decisions", f_int((df["tier"] == CLOUD).sum()), "routed to Gemini", "blue"),
        kpi("Quality-check failures", f_int((df["quality_n"] == "Fail").sum()), "", "red"),
        kpi("Gemini escalations", f_int(df["escalated_b"].sum()), "after a failed check or error", "amber"),
        kpi("Fallback events", f_int(df["fallback_ev"].sum()), "provider failover", "amber"),
    ])

    section("Request journey", "Width shows how many requests followed each path.")
    show_chart(routing_sankey(df),
               alt="Request journey from prompt through routing, inference, quality checks, and response")

    g = df.groupby(["complexity_n", "tier"]).size()
    present_complexities = {level for level, _ in g.index}
    complexity_labels = [label for label in COMPLEXITY_ORDER if label in present_complexities]
    complexity_labels.extend(sorted(present_complexities - set(complexity_labels)))
    tier_names = [tier for tier in (LOCAL, CLOUD, UNKNOWN) if any(t == tier for _, t in g.index)]
    tier_css = {LOCAL: "bar-local", CLOUD: "bar-cloud", UNKNOWN: "bar-unrated"}
    complexity_series = [
        (tier, [int(g.get((label, tier), 0)) for label in complexity_labels], tier_css[tier])
        for tier in tier_names
    ]
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(
            '<section class="charts-grid benchmark-charts">'
            + grouped_bar_card(
                complexity_labels, complexity_series,
                "Complexity by destination", "Logged requests by destination tier",
                f_int, "All time", "grouped by tier", 12,
            )
            + '</section>',
            unsafe_allow_html=True,
        )
    with c2:
        section("Most common routing reasons")
        reasons = df["routing_reason"].dropna().astype(str).str.slice(0, 70).value_counts().head(10)
        if reasons.empty:
            empty_state("No routing reasons were recorded.")
        else:
            fig = go.Figure(go.Bar(x=reasons.values[::-1], y=reasons.index[::-1], orientation="h",
                                   marker_color=C["cyan"]))
            fig.update_layout(xaxis_title="Requests")
            show_chart(style_fig(fig, 340), alt="Most common routing reasons")

def page_energy(df: pd.DataFrame) -> None:
    page_header("Energy analytics", "Measured GPU energy for local inference, and recorded CO₂e.")
    if df.empty:
        return empty_state("No requests have been logged.")

    meas = df[df["energy_wh"].notna()]
    valid = meas[(meas["energy_wh"] > 0) & (meas["status_n"] != FAILED_STATUS)]
    pw = meas[meas["latency_ms"] > 0]
    avg_power = pw["energy_wh"].sum() * 3600 / (pw["latency_ms"].sum() / 1000) if len(pw) else np.nan
    local, _, known = local_share(df)
    local_pct = local / known * 100 if known else np.nan

    kpi_row([
        kpi("GPU energy, local inference", f_sig(meas["energy_wh"].sum(min_count=1), " Wh"),
            f"{len(meas):,} requests measured", "green"),
        kpi("Average GPU power", f_num(avg_power, 1, " W"), "during monitoring windows", "cyan"),
        kpi("Energy per request", f_sig(valid["energy_wh"].mean() if len(valid) else np.nan, " Wh"),
            f"{len(valid):,} valid measurements", "green"),
        kpi("Recorded CO₂e", f_sig(df["co2e_g"].sum(min_count=1), " g"),
            f"{int(df['co2e_g'].notna().sum()):,} of {len(df):,} requests", "amber"),
        kpi("Handled locally", f_pct(local_pct), "share of routed requests", "green"),
    ])
    methodology_note()

    if meas.empty:
        return empty_state("No energy measurements exist yet. Run local requests with GPU monitoring enabled.")

    kind_colors = {"Measured (NVML)": C["green"], "Estimated": C["amber"], "Unspecified method": C["cyan"]}
    t = meas.dropna(subset=["ts"]).sort_values("ts")
    section("Energy over time", "Dots are individual requests; the line is the running total.")
    if t.empty:
        note("Measurements have no readable timestamps, so the time series is hidden.", "warn")
    else:
        fig = go.Figure()
        for kind, g in t.groupby("energy_kind"):
            fig.add_trace(go.Scatter(x=g["ts"], y=g["energy_wh"], mode="markers", name=kind,
                                     marker=dict(size=9, color=kind_colors.get(kind, C["grey"]),
                                                 line=dict(color=C["bg"], width=1)),
                                     hovertemplate="%{x}<br>%{y:.4g} Wh<extra>" + kind + "</extra>"))
        fig.add_trace(go.Scatter(x=t["ts"], y=t["energy_wh"].cumsum(), name="Running total",
                                 mode="lines", yaxis="y2", line=dict(color=C["text"], width=2),
                                 fill="tozeroy", fillcolor=rgba(C["green"], 0.14)))
        fig.update_layout(yaxis_title="Wh per request",
                          yaxis2=dict(title="Cumulative Wh", overlaying="y", side="right", showgrid=False))
        show_chart(style_fig(fig, 380), alt="Energy per request over time with cumulative total")

    c1, c2 = st.columns(2)
    with c1:
        section("Energy per request by complexity", "Valid measurements only.")
        if valid.empty:
            empty_state("No valid per-request measurements.")
        else:
            fig = px.box(valid, x="complexity_n", y="energy_wh", points="all",
                         color="complexity_n", color_discrete_map=COMPLEXITY_COLORS,
                         category_orders={"complexity_n": COMPLEXITY_ORDER})
            fig.update_layout(showlegend=False, xaxis_title=None, yaxis_title="Wh")
            show_chart(style_fig(fig, 340), alt="Energy per request by complexity")
    with c2:
        section("CO₂e over time", "Cumulative, as recorded.")
        c = df.dropna(subset=["ts", "co2e_g"]).sort_values("ts")
        if c.empty:
            empty_state("No CO₂e values are recorded in the database, so none are shown.")
        else:
            fig = go.Figure(go.Scatter(x=c["ts"], y=c["co2e_g"].cumsum(), mode="lines+markers",
                                       line=dict(color=C["text"], width=2),
                                       fill="tozeroy", fillcolor=rgba(C["green"], 0.22)))
            fig.update_layout(yaxis_title="g CO₂e")
            show_chart(style_fig(fig, 340), alt="Cumulative recorded CO2e over time")

    section("Measurement methodology", "What each energy value claims to be.")
    methods = (df.assign(method=df["measurement_method"].fillna("Not recorded"))
                 .groupby(["method", "energy_kind"]).agg(requests=("energy_kind", "size"),
                                                         energy_wh=("energy_wh", lambda s: s.sum(min_count=1)))
                 .reset_index())
    methods["energy_wh"] = methods["energy_wh"].map(lambda v: f_sig(v, " Wh"))
    methods.columns = ["Measurement method", "Value type", "Requests", "Energy"]
    show_table(methods, alt="Measurement methods and recorded energy values")

def page_models(df: pd.DataFrame) -> None:
    page_header("Model comparison", "Qwen 2.5 1.5B running locally versus Gemini cloud records.")
    if df.empty:
        return empty_state("No requests have been logged.")
    groups = {name: group_metrics(df[df["tier"] == name]) for name in (LOCAL, CLOUD) if (df["tier"] == name).any()}
    if not groups:
        return empty_state("No request could be matched to Qwen or Gemini from its provider or model fields.")

    st.markdown(model_verdict_html(groups), unsafe_allow_html=True)

    section("Side by side", "Every recorded metric, with the difference called out instead of left to the eye.")
    st.markdown(model_diff_table_html(groups), unsafe_allow_html=True)

    names = list(groups)
    tier_cards = {LOCAL: "bar-local", CLOUD: "bar-cloud", UNKNOWN: "bar-unrated"}
    tier_classes = [tier_cards[n] for n in names]
    model_cards = "".join([
        benchmark_bar_card(
            names, [groups[n]["avg_latency"] for n in names],
            "Average latency (ms)", "Real inference calls only",
            lambda v: f_num(v, 0, " ms"), "All time", "lower is better", 6,
            tier_classes,
        ),
        benchmark_bar_card(
            names, [groups[n]["energy_avg"] for n in names],
            "GPU energy per request (Wh)", "Measured rows only",
            f_sig, "All time", "lower is better", 6,
            tier_classes,
        ),
        benchmark_bar_card(
            names, [groups[n]["requests"] for n in names],
            "Requests handled", "All logged requests",
            f_int, "All time", "", 6,
            tier_classes,
        ),
        benchmark_bar_card(
            names, [groups[n]["failure_rate"] for n in names],
            "Failure rate (%)", "Known statuses only",
            f_pct, "All time", "lower is better", 6,
            tier_classes,
        ),
    ])
    st.markdown(
        f'<section class="charts-grid benchmark-charts">{model_cards}</section>',
        unsafe_allow_html=True,
    )

    c5, c6 = st.columns(2)
    with c5:
        quality_series = [
            ("Passed", [groups[n]["q_pass"] for n in names], "bar-pass"),
            ("Failed", [groups[n]["q_fail"] for n in names], "bar-fail"),
            ("Not evaluated", [groups[n]["q_na"] for n in names], "bar-unrated"),
        ]
        st.markdown(
            '<section class="charts-grid benchmark-charts">'
            + grouped_bar_card(
                names, quality_series,
                "Quality-check results", "Pass, fail and not-evaluated counts",
                f_int, "All time", "stacked totals", 12, True,
            )
            + '</section>',
            unsafe_allow_html=True,
        )
    with c6:
        lat = df[(df["status_n"] != FAILED_STATUS) & df["latency_ms"].notna() & df["tier"].isin(names)]
        if lat.empty:
            note_html("<b>Latency distribution</b><br>N/A - no latency values recorded.")
        else:
            fig = px.box(lat, x="tier", y="latency_ms", color="tier", color_discrete_map=TIER_COLORS)
            fig.update_layout(showlegend=False, xaxis_title=None, yaxis_title="ms")
            show_chart(style_fig(fig, 320, "Latency distribution"))
    note("Energy and CO₂e for Gemini appear as N/A because cloud energy is neither measured nor estimated here.")

    section("Baseline comparison", "What would have happened if every request had gone to cloud immediately.")
    n = len(df)
    grid_default = 386.0
    grids = pd.to_numeric(df.get("grid_intensity"), errors="coerce")
    baseline_energy = n * cloud_baseline.CLOUD_MEDIAN_WH
    baseline_co2e = float((cloud_baseline.CLOUD_MEDIAN_WH / 1000.0 * grids.fillna(grid_default)).sum())
    actual_energy = float(pd.to_numeric(df.get("energy_wh"), errors="coerce").fillna(0).sum())
    actual_co2e = float(pd.to_numeric(df.get("co2e_g"), errors="coerce").fillna(0).sum())
    kpi_row([
        kpi("Baseline energy", f_sig(baseline_energy, " Wh"), f"{n} requests x {cloud_baseline.CLOUD_MEDIAN_WH:.2f} Wh cloud estimate", "blue"),
        kpi("Baseline CO2e", f_sig(baseline_co2e, " g"), "Cloud estimate at recorded grid factors", "blue"),
        kpi("Actual energy", f_sig(actual_energy, " Wh"), "Measured local + recorded cloud", "green"),
        kpi("Actual CO2e", f_sig(actual_co2e, " g"), "As recorded in routing_logs", "green"),
    ])
    if baseline_energy > 0 and actual_energy > 0:
        delta = baseline_energy - actual_energy
        pct = delta / baseline_energy * 100
        note(f"Estimated difference: {delta:.3g} Wh ({pct:.1f}%) less than the all-cloud baseline. "
             "This is an estimate: the cloud side uses the published Gemini median "
             f"({cloud_baseline.CLOUD_MEDIAN_WH:.2f} Wh/prompt, range "
             f"{cloud_baseline.CLOUD_LOW_WH:.2f}\u2013{cloud_baseline.CLOUD_HIGH_WH:.2f}) and recorded grid "
             "factors; local energy is NVML-measured. Not a controlled benchmark.")
    else:
        note("Baseline comparison needs at least one recorded request with energy or a grid factor.")

    section("Privacy and cost trade-off")
    show_table(pd.DataFrame([
        {
            "Mode": "Local Qwen",
            "Cost": "No API credits",
            "Prompt data": "Stays on this machine",
            "Energy": "Measured with NVML",
            "CO₂e": "Estimated from the recorded grid factor",
        },
        {
            "Mode": "Cloud Gemini",
            "Cost": "Can spend credits when configured and selected",
            "Prompt data": "Sent to the Gemini API",
            "Energy": "N/A — not measured or estimated",
            "CO₂e": "N/A — not measured or estimated",
        },
        {
            "Mode": "Exact cache",
            "Cost": "No API credits",
            "Prompt data": "Prompt hash and encrypted answer only",
            "Energy": "N/A — no model call",
            "CO₂e": "N/A — no model call",
        },
    ]), hide_index=False, alt="Privacy, cost and measurement trade-offs by mode")
    note("Gemini is never called automatically. It is an explicit Playground choice and "
         "only works when both GEMINI_API_KEY and GEMINI_MODEL are configured.")

def log_table(d: pd.DataFrame, *, show_prompt: bool = True) -> pd.DataFrame:
    def cell(v, fmt):
        return "N/A" if pd.isna(v) else fmt(v)

    prompt = d["prompt"].fillna("").astype(str)
    if show_prompt:
        prompt = prompt.where(prompt.str.len() <= 90, prompt.str.slice(0, 89) + "…")
    else:
        # Viewer accounts see telemetry, never another person's prompt text.
        prompt = pd.Series("[private]", index=d.index, dtype="object")
    return pd.DataFrame({
        "Request ID": d["row_id"],
        "Timestamp": d["ts"].dt.strftime("%Y-%m-%d %H:%M:%S").fillna("N/A"),
        "Prompt": prompt,
        "Complexity": d["complexity_n"],
        "Selected model": d["selected_model"].fillna("N/A"),
        "Provider": d["provider"].fillna("N/A"),
        "Latency": d["latency_ms"].map(lambda v: cell(v, lambda x: f"{x:,.0f} ms")),
        "GPU energy": d["energy_wh"].map(lambda v: cell(v, lambda x: f"{x:.4g} Wh")),
        "CO₂e": d["co2e_g"].map(lambda v: cell(v, lambda x: f"{x:.4g} g")),
        "Grid factor": d["grid_intensity"].map(lambda v: cell(v, lambda x: f"{x:g} g/kWh")),
        "Quality": d["quality_n"],
        "Escalation": d["escalated_b"].map({True: "Yes", False: "No"}),
        "Request status": d["status_n"],
    })

def page_logs(df: pd.DataFrame) -> None:
    page_header("Live inference logs", "Recent requests straight from the database. Use Refresh data above to reload.")
    if df.empty:
        return empty_state("No requests have been logged.")

    tier_opts = sorted(df["tier"].unique())
    comp_opts = [c for c in COMPLEXITY_ORDER if c in set(df["complexity_n"])]
    stat_opts = sorted(df["status_n"].unique())

    r1, _r2 = st.columns([1, 5])
    with r1:
        if st.button("Reset filters", key="log_reset", icon=":material/filter_alt_off:", width="stretch"):
            for k in ["log_tier", "log_comp", "log_stat", "log_date"]:
                st.session_state.pop(k, None)
            st.rerun()

    f1, f2, f3, f4 = st.columns(4)
    providers = f1.multiselect("Destination", tier_opts, default=tier_opts, key="log_tier")
    complexities = f2.multiselect("Complexity", comp_opts, default=comp_opts, key="log_comp")
    statuses = f3.multiselect("Request status", stat_opts, default=stat_opts, key="log_stat")
    mask = df["tier"].isin(providers) & df["complexity_n"].isin(complexities) & df["status_n"].isin(statuses)
    active = []
    if set(providers) != set(tier_opts):
        active.append("Destination")
    if set(complexities) != set(comp_opts):
        active.append("Complexity")
    if set(statuses) != set(stat_opts):
        active.append("Status")

    if df["ts"].notna().any():
        lo, hi = df["ts"].min().date(), df["ts"].max().date()
        rng = f4.date_input("Date range", value=(lo, hi), min_value=lo, max_value=hi, key="log_date")
        if isinstance(rng, (tuple, list)) and len(rng) == 2 and (rng[0] > lo or rng[1] < hi):
            day = df["ts"].dt.date
            mask &= (day >= rng[0]) & (day <= rng[1])
            active.append("Date range")
    view = df[mask].sort_values(["ts", "row_id"], ascending=False, na_position="last")
    if active:
        st.caption("Active filters: " + ", ".join(active))

    kpi_row([
        kpi("Matching requests", f_int(len(view)), f"of {len(df):,} loaded", "cyan"),
        kpi("Succeeded", f_int(view["status_n"].isin(SUCCESS_STATUSES).sum()), "", "green"),
        kpi("Fallback or escalated", f_int(view["status_n"].isin(["Fallback", "Escalated"]).sum()), "", "amber"),
        kpi("Failed", f_int((view["status_n"] == FAILED_STATUS).sum()), "", "red"),
        kpi("Unavailable", f_int((view["status_n"] == "Unknown").sum()), "no recorded status", "grey"),
    ])

    section("Requests", "Successful, fallback or escalated, failed, and unavailable measurements")
    if view.empty:
        hint = " Try Reset filters or broaden " + ", ".join(active) + "." if active else ""
        empty_state("No requests match these filters." + hint)
        return
    rows = st.slider("Rows shown", 10, 500, min(100, max(10, len(view))), step=10)
    show_prompt = sf.is_admin()
    show_table(log_table(view.head(rows), show_prompt=show_prompt), height=520,
               alt="Filtered inference log rows")
    export = view[[c for c in EXPECTED_COLS if c not in df.attrs.get("missing", [])]]
    if not show_prompt and "prompt" in export.columns:
        export = export.drop(columns=["prompt"])
    download_csv(export, "carbon_cascade_logs.csv", "Download filtered logs (CSV)")

    errors = view[view["error_message"].notna() & (view["error_message"].astype(str).str.strip() != "")]
    if not errors.empty:
        with st.expander(f"Error messages ({len(errors):,})"):
            show_table(errors[["row_id", "ts", "selected_model", "error_message"]]
                       .rename(columns={"row_id": "Request ID", "ts": "Timestamp",
                                        "selected_model": "Model", "error_message": "Error"}),
                       alt="Requests with error messages")

    if "quality_reason" in view.columns:
        quality = view[view["quality_reason"].notna()
                       & (view["quality_reason"].astype(str).str.strip() != "")]
        if not quality.empty:
            with st.expander(f"Quality reasons ({len(quality):,})"):
                show_table(
                    quality[["row_id", "ts", "selected_model", "quality_n", "quality_reason",
                             "status_n"]]
                    .rename(columns={
                        "row_id": "Request ID", "ts": "Timestamp", "selected_model": "Model",
                        "quality_n": "Quality", "quality_reason": "Reason", "status_n": "Status",
                    }),
                    alt="Quality-check reasons recorded for matching requests",
                )

# Architecture tags are (label, destination) pairs so a repeated label can point
# to a different, card-specific location. GitHub links use line anchors that
# open the exact function or section being described.
ARCH_SOURCE_BASE = f"{REPO_URL}/blob/main/"

ARCH_LAYERS = [
    (
        "User interface",
        [
            ("Streamlit", "https://docs.streamlit.io/develop/api-reference/text/st.markdown"),
            ("Custom CSS", "https://developer.mozilla.org/en-US/docs/Web/CSS/Reference"),
        ],
        "Prompts go in; results and analytics come out.",
    ),
    (
        "Carbon Cascade router",
        [
            ("Python", "https://docs.python.org/3/tutorial/modules.html"),
            ("router.py", f"{ARCH_SOURCE_BASE}router.py#L56-L105"),
        ],
        "Single entry point for every request.",
    ),
    (
        "Complexity classifier",
        [
            ("Python", "https://docs.python.org/3/library/stdtypes.html#string-methods"),
            ("router.py", f"{ARCH_SOURCE_BASE}router.py#L19-L40"),
        ],
        "Labels each prompt simple, moderate or complex.",
    ),
    (
        "Routing engine",
        [
            ("Python", "https://docs.python.org/3/tutorial/errors.html#handling-exceptions"),
            ("router.py", f"{ARCH_SOURCE_BASE}router.py#L63-L105"),
        ],
        "In the original hybrid design, simple and moderate prompts went local and complex prompts went to Gemini, "
        "with fallback and escalation. This free deployment keeps every prompt local and uses the demo when no "
        "worker is available.",
    ),
    (
        "Qwen local / Gemini cloud",
        [
            ("Ollama", "https://docs.ollama.com/"),
            ("Qwen 2.5 1.5B", "https://ollama.com/library/qwen2.5:1.5b"),
            ("Gemini API", "https://ai.google.dev/gemini-api/docs/get-started/python"),
            ("providers.py", f"{ARCH_SOURCE_BASE}providers.py#L38-L104"),
            ("local_worker.py", f"{ARCH_SOURCE_BASE}local_worker.py#L213-L279"),
        ],
        "Local GPU inference in the current deployment; the archived cloud tier used the Gemini API for complex "
        "and escalated prompts.",
    ),
    (
        "Quality evaluator",
        [
            ("Python", "https://docs.python.org/3/library/re.html"),
            ("evaluator.py", f"{ARCH_SOURCE_BASE}evaluator.py#L10-L41"),
        ],
        "Checks local answers. The hybrid design escalated failures to Gemini; this free deployment uses the "
        "demo fallback.",
    ),
    (
        "SQLite database",
        [
            ("SQLite", "https://www.sqlite.org/lang_createtable.html"),
            ("database.py", f"{ARCH_SOURCE_BASE}database.py#L17-L105"),
            ("gpu_monitor.py", f"{ARCH_SOURCE_BASE}gpu_monitor.py#L7-L112"),
            ("NVML", "https://docs.nvidia.com/deploy/nvml-api/"),
            ("Grid factor", f"{ARCH_SOURCE_BASE}local_worker.py#L37-L50"),
        ],
        "routing_logs stores latency, GPU energy, CO₂e, routing decisions and failures.",
    ),
    (
        "Analytics dashboard",
        [
            ("Streamlit", "https://docs.streamlit.io/develop/api-reference/charts/st.plotly_chart"),
            ("Plotly", "https://plotly.com/python/graph-objects/"),
            ("Pandas", "https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.html"),
            ("dashboard.py", f"{ARCH_SOURCE_BASE}dashboard.py#L1-L122"),
            ("README.md", f"{ARCH_SOURCE_BASE}README.md#L32-L42"),
            ("Verification", f"{ARCH_SOURCE_BASE}README.md#L79-L85"),
        ],
        "Read-only views over routing_logs.",
    ),
]

def page_architecture(df: pd.DataFrame | None) -> None:
    page_header("System architecture", "From prompt to dashboard, and the technology at each layer.")
    def tag_markup(label: str, url: str) -> str:
        text = html.escape(label)
        return (
            f'<a class="tag" href="{html.escape(url, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">'
            f'{text}</a>'
        )

    parts = []
    for title, tags, text in ARCH_LAYERS:
        tag_html = "".join(tag_markup(label, url) for label, url in tags)
        parts.append(f'<div class="layer"><h2>{title}</h2><div>{tag_html}<p>{text}</p></div></div>')
    st.markdown("".join(parts), unsafe_allow_html=True)

    section("Design principles")
    note_html("<ul>"
         "<li>Analytics views only read from <code>routing_logs</code>. The Playground records completed "
         "local or demo runs through the project's existing logger; Gemini cloud runs are archived "
         "analytics and no paid API is called here.</li>"
         "<li>Missing measurements display as N/A rather than 0.</li>"
         "<li>Cloud energy and CO₂e are never invented or derived here.</li>"
         "<li>Benchmark comparisons appear only when Gemini-only baseline records exist.</li></ul>")

# --------------------------------------------------------------------------- #
# App shell
# --------------------------------------------------------------------------- #

def current_page() -> str:
    """Read the deep-linked view; judge guests stay on the one-screen story."""
    if sf.is_judge_guest():
        return "Judge mode"
    return PAGE_BY_SLUG.get(st.query_params.get("view", ""), PAGES[0])

def top_nav(page: str, db_path: str, limit: int, repo_url: str) -> None:
    """Five-item navbar: Judge, Command center, Proof, Logs, Architecture."""
    carry = sf.carry_params({"db": db_path, "limit": int(limit)})
    home_query = urlencode({"view": PAGE_SLUGS[PAGES[0]], **carry})
    guest = sf.is_judge_guest()

    def nav_link(name: str) -> str:
        query = urlencode({"view": PAGE_SLUGS[name], **carry})
        active = name == page
        cls = "nav-item is-active" if active else "nav-item"
        current = ' aria-current="page"' if active else ""
        label = NAV_LABELS.get(name, name)
        return (
            f'<a class="{cls}" href="?{query}"{current}>'
            f'<span>{html.escape(label)}</span></a>'
        )

    if guest:
        links = nav_link("Judge mode")
    else:
        proof_active = page in PROOF_PAGES
        proof_cls = "nav-proof is-active" if proof_active else "nav-proof"
        proof = (
            f'<details class="{proof_cls}">'
            '<summary aria-label="Proof views"><span>Proof</span>'
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
            '<path d="M6 9l6 6 6-6" stroke-linecap="round" stroke-linejoin="round"/></svg></summary>'
            '<div class="proof-panel"><nav aria-label="Proof views">'
            + "".join(nav_link(name) for name in PROOF_PAGES)
            + '</nav></div></details>'
        )
        links = (
            nav_link("Judge mode")
            + nav_link("Command center")
            + proof
            + nav_link("Live inference logs")
            + nav_link("System architecture")
        )
    mobile_links = (
        nav_link("Judge mode")
        if guest else
        (
            nav_link("Judge mode")
            + nav_link("Command center")
            + "".join(nav_link(name) for name in PROOF_PAGES)
            + nav_link("Live inference logs")
            + nav_link("System architecture")
        )
    )
    action_slot = "" if guest else '<span class="head-action-slot" aria-hidden="true"></span>'
    with st.container(key="sitehead"):
        st.html(
            '<header class="site-head">'
            '<div class="header-main">'
            f'<a class="brand" href="?{home_query}" title="Carbon Cascade home">'
            '<span class="brand-mark-frame" aria-hidden="true">CC<i></i></span>'
            '<span class="brand-copy">'
            '<span class="brand-title">Carbon Cascade</span>'
            '<span class="brand-sub">Local-first AI routing</span>'
            '</span></a>'
            f'{action_slot}'
            '</div>'
            '<div class="nav-row">'
            f'<nav class="nav main-nav" aria-label="Primary views">{links}</nav>'
            '<details class="mobile-nav">'
            '<summary class="menu-toggle" title="Toggle navigation" aria-label="Navigation menu">'
            '<span class="menu-icon" aria-hidden="true"><span></span><span></span><span></span></span>'
            '<span class="menu-label" aria-hidden="true"></span></summary>'
            f'<div class="mobile-panel"><nav class="nav" aria-label="Mobile views">{mobile_links}</nav></div>'
            '</details>'
            '</div>'
            '</header>'
        )
        if not guest:
            with st.container(key="headactions", horizontal=True, vertical_alignment="center"):
                with st.container(key="navtools"):
                    sf.site_tools(carry, repo_url)

def evidence_bar(df: pd.DataFrame, db_path: str = "") -> None:
    """Four chips max; provenance goes in one quiet note underneath."""
    n = len(df)
    local, cloud, known = local_share(df)
    local_real = int(inference_latency(df[df["tier"] == LOCAL]).shape[0]) if n else 0
    cloud_real = int(inference_latency(df[df["tier"] == CLOUD]).shape[0]) if n else 0
    measured = int(df["energy_wh"].notna().sum()) if n else 0

    chips = [
        ("", f"<b>{n:,}</b> logged rows"),
        ("", f"<b>{known:,}</b> routed · {local:,} local / {cloud:,} cloud"),
        ("", f"real calls <b>{local_real:,}</b> local / <b>{cloud_real:,}</b> cloud"),
    ]
    if local_real < 5 or cloud_real < 5:
        chips.append(("warn", "small sample · ratios are directional, not benchmarks"))

    items = "".join(
        f'<span class="evidence-chip{" " + cls if cls else ""}"><i aria-hidden="true"></i>{text}</span>'
        for cls, text in chips
    )
    source = html.escape(Path(db_path).name if db_path else "no source")
    note = (
        f'{source} · {html.escape(latest_label(df))} · '
        f'{html.escape(sf.refreshed_label())} · {measured:,} measured energy rows · '
        'counts are logged rows, not assumptions'
    )
    st.html(
        '<div class="evidence-bar" role="note" aria-label="Evidence and sample size">'
        f'{items}'
        f'<span class="evidence-note">{note}</span>'
        '</div>'
    )

def _sync_db_param() -> None:
    value = str(st.session_state.get("db_path_input", ""))[:500]
    if st.query_params.get("db") != value:
        st.query_params["db"] = value

def _sync_limit_param() -> None:
    try:
        value = str(max(100, min(200_000, int(st.session_state.get("limit_input", 20_000)))))
    except (TypeError, ValueError):
        value = "20000"
    if st.query_params.get("limit") != value:
        st.query_params["limit"] = value

def data_controls(db_path: str, limit: int) -> tuple[str, int]:
    """Utility bar: source, then the actions in the order users reach for them."""
    new_db, new_limit = db_path, int(limit)
    with st.container(key="databar", horizontal=True, vertical_alignment="center"):
        st.html('<div class="databar-spacer"></div>')
        # Data-source controls can change which file is read, so admins only.
        if sf.is_admin():
            if st.button(
                "Refresh data", icon=":material/refresh:", key="data_refresh",
                help="Reload the newest rows from this database.", width="content",
            ):
                st.session_state["refresh_token"] += 1
                st.cache_data.clear()
                st.rerun()
            with st.popover(
                "Data source", icon=":material/database:", key="source_popover"
            ):
                new_db = st.text_input(
                    "Database path", value=db_path, key="db_path_input",
                    help="Auto-detected. Set CARBON_CASCADE_DB to override.",
                    on_change=_sync_db_param,
                )
                new_limit = st.number_input(
                    "Newest rows to load", 100, 200_000, int(limit), step=1_000,
                    key="limit_input", on_change=_sync_limit_param,
                )
                sf.copy_button(new_db, "Copy path")
                sf.copy_button("", "Copy view link", mode="link")
                cache_info = prompt_cache.stats()
                if cache_info["enabled"]:
                    st.caption(
                        f"Prompt cache: {cache_info['entries']:,} answers · "
                        f"{cache_info['hits']:,} hits"
                    )
                    if st.button(
                        "Clear prompt cache", icon=":material/delete:", key="clear_cache",
                        width="content",
                    ):
                        prompt_cache.clear()
                        st.rerun()
                else:
                    st.caption("Prompt cache is off until an encryption secret is configured.")
    raw_db = str(new_db).strip()
    safe_db = _safe_db_path(raw_db, allow_env=True)
    if raw_db and not safe_db:
        st.warning("That database must be a SQLite file inside the app folder. "
                   "Set CARBON_CASCADE_DB_DIR to allow another folder.")
    return safe_db, int(new_limit)

def main() -> None:
    sf.init()
    st.markdown(CSS + sf.FEATURE_CSS + sf.theme_css(), unsafe_allow_html=True)
    if not sf.auth_gate():
        return
    sf.skip_link()
    st.session_state.setdefault("refresh_token", 0)
    page = current_page()
    st.session_state["nav_page"] = page

    params = st.query_params
    # Viewers may not switch databases by editing the URL.
    requested_db = str(params.get("db") or "") if sf.is_admin() else ""
    safe_requested = _safe_db_path(requested_db, allow_env=True)
    rejected_db = bool(requested_db and not safe_requested)
    db_default = safe_requested or discover_db()
    try:
        limit_default = int(params.get("limit") or 20_000)
    except (TypeError, ValueError):
        limit_default = 20_000
    # A viewer can edit ?limit= directly; keep that below the admin ceiling so a
    # deep link cannot force the app to load and render 200k rows.
    max_limit = 200_000 if sf.is_admin() else 20_000
    limit_default = max(100, min(max_limit, limit_default))

    top_nav(page, db_default, limit_default, REPO_URL)
    # Judge mode stays clean: no refresh button, database picker or row-limit control.
    db_path, limit = db_default, limit_default
    if page != "Judge mode":
        db_path, limit = data_controls(db_default, limit_default)
    if rejected_db:
        st.warning("That database path is not allowed. Use a SQLite file inside the app folder, "
                   "or set CARBON_CASCADE_DB_DIR.")

    df = None
    if not db_path:
        note_html("<b>No database found.</b> Set the <code>CARBON_CASCADE_DB</code> environment variable or "
             "open the data source settings above and paste the path to your SQLite file. "
             "It must contain a <code>routing_logs</code> table.", "bad")
    else:
        try:
            with st.spinner("Loading routing logs…"):
                df = prepare(load_logs(db_path, limit, st.session_state["refresh_token"]))
            sf.mark_loaded()
        except FileNotFoundError:
            note_html(f"<b>Database not found:</b> <code>{html.escape(str(db_path))}</code>. "
                 "Check the database path in the data source settings.", "bad")
        except (LookupError, sqlite3.Error, OSError, ValueError):
            logging.exception("Database read failed")
            note_html("<b>Could not read the database.</b> Check that the file is a valid SQLite "
                 "database with a <code>routing_logs</code> table.", "bad")

    sf.main_anchor()
    if df is not None:
        evidence_bar(df, db_path)
    if page != "Judge mode":
        try:
            _health = _worker_health()
        except Exception:
            _health = {"state": "offline"}
        if _health.get("state") != "online":
            if _health.get("state") == "unconfigured":
                st.info(
                    "Running in demo mode: no local worker is connected, so Playground runs "
                    "use the free demo responder and no GPU energy or CO\u2082e is measured. "
                    "To measure real inference, run `local_worker.py` on your own machine."
                )
            else:
                st.warning(
                    "Local worker is not online: runs fall back to the free demo responder and "
                    "no GPU energy or CO\u2082e is measured. Start `local_worker.py` on "
                    "`http://127.0.0.1:8000` to restore real inference."
                )
    try:
        render_page(page, df)
    except Exception as exc:  # keep the shell alive and show a clear error state
        logging.exception("Render failed for view %s", page)
        sf.error_state("This view could not be rendered",
                       f"{type(exc).__name__}: {exc}",
                       retry_key="render_retry")
    system_status()
    sf.back_to_top()
    footer()

def render_page(page: str, df: pd.DataFrame | None) -> None:
    if page == "Judge mode":
        return page_judge(df)

    if page == "System architecture":
        return page_architecture(df)

    # Always show the Playground on the Command center,
    # even when the database has no routing records yet.
    if page == "Command center":
        if df is None or df.empty:
            page_playground(embedded=True, df=df)
            if df is not None:
                empty_state(
                    "No routing records yet. Run a prompt through the Playground to get started."
                )
            return
        return page_overview(df)

    if df is None:
        return

    if df.empty:
        return empty_state(
            "The routing_logs table has no rows yet. Send a few prompts through the router and refresh."
        )

    {
        "Routing intelligence": page_routing,
        "Energy analytics": page_energy,
        "Model comparison": page_models,
        "Live inference logs": page_logs,
    }[page](df)

main()
