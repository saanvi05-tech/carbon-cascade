"""
Carbon Cascade - dashboard for the carbon-aware AI inference router.

Read-only view over the existing SQLite database (table: routing_logs).
Nothing is written to the database and no backend module is imported.

Run:
    streamlit run dashboard.py
"""

from __future__ import annotations

import html
import os
import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# --------------------------------------------------------------------------
# Configuration. Adjust the keyword lists if your logged values differ; the
# "Data inspector" at the bottom of the page shows what is actually stored.
# --------------------------------------------------------------------------
TABLE = "routing_logs"
DB_FILENAME = "carbon_cascade.db"

EXPECTED_COLUMNS = [
    "id", "timestamp", "prompt", "complexity", "selected_model", "provider",
    "latency_ms", "energy_wh", "co2e_g", "escalated", "quality_check",
    "routing_reason", "request_status", "error_message",
]
TEXT_COLUMNS = [
    "prompt", "complexity", "selected_model", "provider", "quality_check",
    "routing_reason", "request_status", "error_message",
]

# Provider / model text that identifies where a request ran.
LOCAL_KEYWORDS = ("ollama", "qwen", "local")
CLOUD_KEYWORDS = ("gemini", "google", "cloud")
# request_status text that means the request did not complete.
FAILURE_KEYWORDS = ("fail", "error", "timeout", "exception", "denied", "invalid")
# Text (reason / status / error / quality check) that marks a fallback event.
FALLBACK_KEYWORDS = ("fallback", "fall back", "fell back")
# Optional columns that, if present, say how energy was obtained.
METHOD_COLUMN_CANDIDATES = (
    "energy_source", "measurement_type", "measurement_method",
    "energy_method", "data_source", "measurement",
)

# Palette
BG, SURFACE, BORDER, GRID = "#070B14", "#0D1524", "#1B2842", "#1B2842"
TEXT, MUTED = "#E6EDF7", "#8A97AD"
GREEN, BLUE, ORANGE, CORAL = "#2FD38A", "#5B8DEF", "#F59E5B", "#F0716B"
GOLD, VIOLET, GREY = "#E5B84B", "#A78BFA", "#4A566B"
FONT = "Manrope, 'Segoe UI', system-ui, -apple-system, sans-serif"

DEPLOY_COLORS = {"Local": GREEN, "Cloud": BLUE, "Unclassified": GREY}
COMPLEXITY_ORDER = ["Simple", "Moderate", "Complex", "Unknown"]
COMPLEXITY_COLORS = {"Simple": GREEN, "Moderate": BLUE, "Complex": VIOLET, "Unknown": GREY}

OUT_LOCAL = "Answered locally"
OUT_CLOUD = "Routed to cloud"
OUT_ESC = "Escalated to cloud"
OUT_FAIL = "Failed"
OUT_OTHER = "Unclassified"
OUTCOME_ORDER = [OUT_LOCAL, OUT_CLOUD, OUT_ESC, OUT_FAIL, OUT_OTHER]
OUTCOME_COLORS = {
    OUT_LOCAL: GREEN, OUT_CLOUD: BLUE, OUT_ESC: ORANGE, OUT_FAIL: CORAL, OUT_OTHER: GREY,
}

ENV_MEASURED = "Measured"
ENV_ESTIMATED = "Estimated"
ENV_RECORDED = "Recorded (method not stored)"
ENV_NONE = "Unavailable"
ENV_COLORS = {
    ENV_MEASURED: GREEN, ENV_ESTIMATED: GOLD, ENV_RECORDED: "#9AA7BD", ENV_NONE: GREY,
}
ENV_ORDER = [ENV_MEASURED, ENV_ESTIMATED, ENV_RECORDED, ENV_NONE]

ASSUME_NONE = "Don't assume - show recorded values as-is"
ASSUME_SPLIT = "Local = measured (GPU monitor), Cloud = estimated"
ASSUME_ALL_EST = "All recorded values are estimates (CodeCarbon)"

st.set_page_config(
    page_title="Carbon Cascade",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --------------------------------------------------------------------------
# Styling
# --------------------------------------------------------------------------
CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap');
.stApp {{ background: {BG}; color: {TEXT}; font-family: {FONT}; }}
header[data-testid="stHeader"] {{ background: transparent; }}
#MainMenu, footer {{ visibility: hidden; }}
.block-container {{ padding-top: 2rem; padding-bottom: 4rem; max-width: 1280px; }}
[data-testid="stSidebar"] {{ background: #0A1120; border-right: 1px solid {BORDER}; }}
.stApp h1, .stApp h2, .stApp h3, .stApp h4 {{ font-family: {FONT}; color: {TEXT}; }}
.stApp p, .stApp label, .stApp li {{ font-family: {FONT}; }}

.cc-hero {{ display:flex; justify-content:space-between; align-items:flex-end;
  flex-wrap:wrap; gap:12px; margin-bottom:18px; }}
.cc-brand {{ font-size:2.1rem; font-weight:800; letter-spacing:-0.03em; color:{TEXT}; line-height:1.1; }}
.cc-brand span {{ color:{GREEN}; }}
.cc-tag {{ color:{MUTED}; font-size:0.95rem; margin-top:6px; }}
.cc-fresh {{ color:{MUTED}; font-size:0.82rem; text-align:right; }}

.cc-cascade {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px;
  padding:18px 20px; margin-bottom:8px; }}
.cc-cascade .title {{ font-size:0.9rem; font-weight:600; color:{TEXT}; margin-bottom:12px; }}
.cc-cascade .bar {{ display:flex; height:14px; border-radius:7px; overflow:hidden; background:{GREY}33; }}
.cc-cascade .bar span {{ display:block; height:100%; }}
.cc-cascade .legend {{ display:flex; flex-wrap:wrap; gap:8px 22px; margin-top:12px;
  font-size:0.82rem; color:{MUTED}; }}
.cc-cascade .legend i {{ display:inline-block; width:9px; height:9px; border-radius:50%;
  margin-right:7px; }}
.cc-cascade .legend b {{ color:{TEXT}; font-weight:700; margin-left:4px; font-variant-numeric:tabular-nums; }}

.cc-section {{ margin:46px 0 14px; padding-bottom:10px; border-bottom:1px solid {BORDER}; }}
.cc-section h2 {{ font-size:1.3rem; font-weight:700; letter-spacing:-0.01em; margin:0; padding:0; }}
.cc-section p {{ color:{MUTED}; font-size:0.88rem; margin:4px 0 0; }}

.cc-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:14px; margin:6px 0 10px; }}
.cc-card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px; padding:16px 18px; }}
.cc-card .label {{ color:{MUTED}; font-size:0.82rem; font-weight:600; }}
.cc-card .value {{ font-size:1.9rem; font-weight:700; letter-spacing:-0.02em; margin:4px 0 2px;
  font-variant-numeric:tabular-nums; color:{TEXT}; }}
.cc-card .sub {{ color:{MUTED}; font-size:0.78rem; }}
.cc-card.accent {{ border-color:{GREEN}55; }}
.cc-card.accent .value {{ color:{GREEN}; }}

.cc-note {{ background:{SURFACE}; border:1px solid {BORDER}; border-left:3px solid {GOLD};
  border-radius:8px; padding:12px 16px; color:{MUTED}; font-size:0.85rem; margin:8px 0 14px; }}
.cc-note b {{ color:{TEXT}; }}

[data-testid="stDataFrame"] {{ border:1px solid {BORDER}; border-radius:10px; }}
.stTextInput input, .stSelectbox div[data-baseweb="select"] > div {{ background:{SURFACE}; }}
.stDownloadButton button, .stButton button {{ border:1px solid {BORDER}; background:{SURFACE}; color:{TEXT}; }}
.stDownloadButton button:hover, .stButton button:hover {{ border-color:{GREEN}; color:{GREEN}; }}
:focus-visible {{ outline:2px solid {GREEN}; outline-offset:2px; }}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def esc(value) -> str:
    return html.escape(str(value))


def section(title: str, description: str | None = None) -> None:
    desc = f"<p>{esc(description)}</p>" if description else ""
    st.markdown(
        f'<div class="cc-section"><h2>{esc(title)}</h2>{desc}</div>',
        unsafe_allow_html=True,
    )


def kpi_row(items) -> None:
    """items: (label, value, sub[, accent])"""
    cards = []
    for item in items:
        label, value, sub = item[:3]
        cls = "cc-card accent" if len(item) > 3 and item[3] else "cc-card"
        cards.append(
            f'<div class="{cls}"><div class="label">{esc(label)}</div>'
            f'<div class="value">{esc(value)}</div><div class="sub">{esc(sub)}</div></div>'
        )
    st.markdown(f'<div class="cc-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def note(text_html: str) -> None:
    st.markdown(f'<div class="cc-note">{text_html}</div>', unsafe_allow_html=True)


def show_chart(fig) -> None:
    cfg = {"displayModeBar": False}
    try:
        st.plotly_chart(fig, width="stretch", config=cfg)
    except Exception:
        st.plotly_chart(fig, use_container_width=True, config=cfg)


def show_table(data, **kwargs) -> None:
    try:
        st.dataframe(data, width="stretch", hide_index=True, **kwargs)
    except Exception:
        st.dataframe(data, use_container_width=True, hide_index=True, **kwargs)


def style_fig(fig, height: int = 340, legend: bool = True):
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=TEXT, size=12),
        margin=dict(l=8, r=8, t=44, b=8),
        height=height,
        title=dict(font=dict(size=14, color=TEXT), x=0, xanchor="left"),
        showlegend=legend,
        legend=dict(orientation="h", y=-0.18, x=0, title_text="", font=dict(color=MUTED)),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=BORDER, font=dict(family=FONT, color=TEXT)),
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, linecolor=GRID, title_text=None)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    return fig


def empty_note(message: str) -> None:
    st.info(message)


def fmt_int(v) -> str:
    return "-" if pd.isna(v) else f"{int(v):,}"


def fmt_pct(n, d) -> str:
    return "-" if not d else f"{n / d * 100:.1f}%"


def fmt_ms(v) -> str:
    if pd.isna(v):
        return "-"
    return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:,.0f} ms"


def fmt_num(v, digits: int = 4) -> str:
    return "-" if pd.isna(v) else f"{v:,.{digits}f}"


def as_text(series: pd.Series) -> pd.Series:
    """NULL-safe text: NULL/NaN become an empty string."""
    return series.where(series.notna(), "").astype(str).str.strip()


# --------------------------------------------------------------------------
# Data access (read-only)
# --------------------------------------------------------------------------
def resolve_default_db() -> Path:
    env = os.environ.get("CARBON_CASCADE_DB")
    candidates = [Path(env).expanduser()] if env else []
    candidates += [Path(__file__).resolve().parent / DB_FILENAME, Path.cwd() / DB_FILENAME]
    for c in candidates:
        if c.is_file():
            return c
    return candidates[0] if candidates else Path(DB_FILENAME)


@st.cache_data(show_spinner=False, ttl=30)
def load_logs(db_path: str, mtime: float):
    """Open the database read-only and return (dataframe, column names, tables)."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        if TABLE not in tables:
            return None, [], tables
        columns = [r[1] for r in conn.execute(f'PRAGMA table_info("{TABLE}")')]
        frame = pd.read_sql_query(f'SELECT * FROM "{TABLE}"', conn)
    finally:
        conn.close()
    return frame, columns, tables


def to_flag(series: pd.Series) -> pd.Series:
    """Normalise 0/1, true/false, yes/no into a nullable boolean (NULL stays NA)."""
    t = as_text(series).str.lower()
    num = pd.to_numeric(t, errors="coerce")
    true_mask = t.isin({"true", "t", "yes", "y", "escalated"}) | (num > 0)
    false_mask = t.isin({"false", "f", "no", "n"}) | (num == 0)
    flag = pd.Series(pd.NA, index=series.index, dtype="boolean")
    flag[false_mask] = False
    flag[true_mask] = True
    return flag


def contains_any(text: pd.Series, keywords) -> pd.Series:
    pattern = "|".join(re.escape(k) for k in keywords)
    return text.str.contains(pattern, regex=True)


def classify_deployment(provider: str, model: str) -> str:
    for text in (provider.lower(), model.lower()):
        if any(k in text for k in LOCAL_KEYWORDS):
            return "Local"
        if any(k in text for k in CLOUD_KEYWORDS):
            return "Cloud"
    return "Unclassified"


def classify_family(provider: str, model: str) -> str:
    text = f"{model} {provider}".lower()
    if "qwen" in text:
        return "Qwen"
    if "gemini" in text:
        return "Gemini"
    return model or provider or "Unknown"


def label_env(df: pd.DataFrame, method_col: str | None, assumption: str) -> pd.Series:
    has_data = df["energy_wh"].notna() | df["co2e_g"].notna()
    label = pd.Series(ENV_RECORDED, index=df.index, dtype="object")
    if method_col:
        m = as_text(df[method_col]).str.lower()
        label = label.mask(contains_any(m, ("measur", "gpu", "nvml", "nvidia", "hardware", "meter")), ENV_MEASURED)
        label = label.mask(contains_any(m, ("estimat", "codecarbon", "approx", "tracker")), ENV_ESTIMATED)
    elif assumption == ASSUME_SPLIT:
        label = label.mask(df["deployment"] == "Local", ENV_MEASURED)
        label = label.mask(df["deployment"] == "Cloud", ENV_ESTIMATED)
    elif assumption == ASSUME_ALL_EST:
        label = pd.Series(ENV_ESTIMATED, index=df.index, dtype="object")
    return label.mask(~has_data, ENV_NONE)


def prepare(raw: pd.DataFrame, method_col: str | None, assumption: str) -> pd.DataFrame:
    df = raw.copy()
    for col in EXPECTED_COLUMNS:
        if col not in df.columns:
            df[col] = np.nan

    df["timestamp"] = pd.to_datetime(
    df["timestamp"], errors="coerce"
)
    for col in ("latency_ms", "energy_wh", "co2e_g"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in TEXT_COLUMNS:
        df[col] = as_text(df[col])

    complexity = df["complexity"].str.lower().str.capitalize()
    df["complexity_label"] = complexity.where(complexity != "", "Unknown")

    df["deployment"] = [classify_deployment(p, m) for p, m in zip(df["provider"], df["selected_model"])]
    df["model_family"] = [classify_family(p, m) for p, m in zip(df["provider"], df["selected_model"])]
    df["escalated_flag"] = to_flag(df["escalated"])

    status_l = df["request_status"].str.lower()
    failed_by_status = contains_any(status_l, FAILURE_KEYWORDS)
    failed_by_error = (status_l == "") & (df["error_message"] != "")
    df["is_failed"] = failed_by_status | failed_by_error

    fallback_text = (
        df["routing_reason"] + " " + df["request_status"] + " " + df["error_message"] + " " + df["quality_check"]
    ).str.lower()
    df["is_fallback"] = contains_any(fallback_text, FALLBACK_KEYWORDS)

    escalated_true = df["escalated_flag"].fillna(False).astype(bool)
    df["route_outcome"] = np.select(
        [df["is_failed"], escalated_true, df["deployment"] == "Cloud", df["deployment"] == "Local"],
        [OUT_FAIL, OUT_ESC, OUT_CLOUD, OUT_LOCAL],
        default=OUT_OTHER,
    )
    df["env_label"] = label_env(df, method_col, assumption)
    return df


# --------------------------------------------------------------------------
# Sidebar and data loading
# --------------------------------------------------------------------------
with st.sidebar:
    st.markdown(f"### Carbon <span style='color:{GREEN}'>Cascade</span>", unsafe_allow_html=True)
    st.caption("Dashboard settings")
    db_input = st.text_input("Database file", value=str(resolve_default_db()))
    if st.button("Refresh data"):
        st.cache_data.clear()
        st.rerun()

db_path = Path(db_input).expanduser()
if not db_path.is_file():
    st.error(
        f"Database not found at `{db_path}`. Put `dashboard.py` next to `{DB_FILENAME}`, "
        "set the CARBON_CASCADE_DB environment variable, or enter the full path in the sidebar."
    )
    st.stop()

try:
    raw, db_columns, db_tables = load_logs(str(db_path), db_path.stat().st_mtime)
except sqlite3.Error as exc:
    st.error(f"Could not read the database: {exc}")
    st.stop()

if raw is None:
    st.error(f"Table `{TABLE}` was not found. Tables in this database: {', '.join(db_tables) or 'none'}.")
    st.stop()

missing_cols = [c for c in EXPECTED_COLUMNS if c not in db_columns]
method_col = next((c for c in METHOD_COLUMN_CANDIDATES if c in db_columns), None)

with st.sidebar:
    if method_col:
        st.caption(f"Energy method taken from column `{method_col}`.")
        assumption = ASSUME_NONE
    else:
        st.markdown("**Energy data labels**")
        assumption = st.radio(
            "How were energy values obtained?",
            [ASSUME_NONE, ASSUME_SPLIT, ASSUME_ALL_EST],
            help="routing_logs has no column recording whether energy was measured or "
                 "estimated. Pick the option that matches how your pipeline logs it.",
            label_visibility="collapsed",
        )

if missing_cols:
    st.warning(f"Columns missing from `{TABLE}`: {', '.join(missing_cols)}. Related views will show no data.")

if raw.empty:
    st.markdown(
        '<div class="cc-hero"><div><div class="cc-brand">Carbon <span>Cascade</span></div>'
        '<div class="cc-tag">Carbon-aware AI inference router</div></div></div>',
        unsafe_allow_html=True,
    )
    st.info("No routing logs yet. Send prompts through the router, then select Refresh data.")
    st.stop()

data = prepare(raw, method_col, assumption)

# Filters
with st.sidebar:
    st.markdown("**Filters**")
    valid_ts = data["timestamp"].dropna()
    date_range = None
    if not valid_ts.empty:
        date_range = st.date_input(
            "Date range",
            value=(valid_ts.min().date(), valid_ts.max().date()),
            min_value=valid_ts.min().date(),
            max_value=valid_ts.max().date(),
        )
    deployments = sorted(data["deployment"].unique())
    sel_deploy = st.multiselect("Where it ran", deployments, default=deployments)
    complexities = [c for c in COMPLEXITY_ORDER if c in set(data["complexity_label"])] + sorted(
        set(data["complexity_label"]) - set(COMPLEXITY_ORDER)
    )
    sel_complexity = st.multiselect("Prompt complexity", complexities, default=complexities)
    st.caption(f"Loaded {len(data):,} rows. Database modified {pd.Timestamp(db_path.stat().st_mtime, unit='s'):%Y-%m-%d %H:%M} UTC.")

mask = data["deployment"].isin(sel_deploy) & data["complexity_label"].isin(sel_complexity)
if date_range is not None and isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    day = data["timestamp"].dt.date
    mask &= data["timestamp"].isna() | ((day >= date_range[0]) & (day <= date_range[1]))
d = data[mask].copy()

# --------------------------------------------------------------------------
# Header and cascade strip
# --------------------------------------------------------------------------
latest = data["timestamp"].max()
fresh = f"Latest request {latest:%Y-%m-%d %H:%M}" if pd.notna(latest) else "No valid timestamps"
st.markdown(
    f'<div class="cc-hero"><div><div class="cc-brand">Carbon <span>Cascade</span></div>'
    f'<div class="cc-tag">Carbon-aware AI inference router. Every figure below is read from your routing log.</div></div>'
    f'<div class="cc-fresh">{esc(fresh)}<br>{len(d):,} of {len(data):,} requests in view</div></div>',
    unsafe_allow_html=True,
)

if d.empty:
    st.warning("No requests match the current filters.")
    st.stop()

total = len(d)
outcome_counts = d["route_outcome"].value_counts()
segments, legend = [], []
for name in OUTCOME_ORDER:
    n = int(outcome_counts.get(name, 0))
    if n == 0:
        continue
    pct = n / total * 100
    segments.append(f'<span style="width:{pct:.3f}%;background:{OUTCOME_COLORS[name]}" title="{esc(name)}: {n}"></span>')
    legend.append(f'<span><i style="background:{OUTCOME_COLORS[name]}"></i>{esc(name)}<b>{n:,}</b>({pct:.1f}%)</span>')
st.markdown(
    f'<div class="cc-cascade"><div class="title">Where each request ended up</div>'
    f'<div class="bar">{"".join(segments)}</div><div class="legend">{"".join(legend)}</div></div>',
    unsafe_allow_html=True,
)

# --------------------------------------------------------------------------
# 1. Overview
# --------------------------------------------------------------------------
section("Overview", "Request volume, routing split and latency for the selected period.")

local_n = int((d["deployment"] == "Local").sum())
cloud_n = int((d["deployment"] == "Cloud").sum())
other_n = total - local_n - cloud_n
esc_known = int(d["escalated_flag"].notna().sum())
esc_n = int(d["escalated_flag"].fillna(False).astype(bool).sum())
lat_pool = d[d["latency_ms"].notna() & ~d["is_failed"]]

kpi_row([
    ("Total requests", fmt_int(total), f"{int(d['is_failed'].sum()):,} failed"),
    ("Local requests", fmt_int(local_n), f"{fmt_pct(local_n, total)} of requests", True),
    ("Cloud requests", fmt_int(cloud_n), f"{fmt_pct(cloud_n, total)} of requests"),
    ("Escalation rate", fmt_pct(esc_n, esc_known), f"{esc_n:,} of {esc_known:,} with a recorded flag"),
    ("Average latency", fmt_ms(lat_pool["latency_ms"].mean()), f"{len(lat_pool):,} completed requests"),
])
if other_n:
    st.caption(f"{other_n:,} requests could not be classified as local or cloud from the provider or model name.")

# --------------------------------------------------------------------------
# 2. Model usage
# --------------------------------------------------------------------------
section("Model usage", "How inference is split between the local model and the cloud model.")
col_a, col_b = st.columns([1, 1.4])

with col_a:
    split = d["deployment"].value_counts().reset_index()
    split.columns = ["deployment", "requests"]
    fig = px.pie(split, names="deployment", values="requests", hole=0.62,
                 color="deployment", color_discrete_map=DEPLOY_COLORS, title="Local vs cloud inference")
    fig.update_traces(textinfo="percent", marker=dict(line=dict(color=BG, width=3)),
                      hovertemplate="%{label}: %{value:,} requests<extra></extra>")
    fig.add_annotation(text=f"<b>{total:,}</b><br><span style='font-size:11px;color:{MUTED}'>requests</span>",
                       showarrow=False, font=dict(size=22, color=TEXT))
    show_chart(style_fig(fig, 340))

with col_b:
    ts = d.dropna(subset=["timestamp"])
    if ts.empty:
        empty_note("No valid timestamps to plot request volume over time.")
    else:
        freq = "1D" if (ts["timestamp"].max() - ts["timestamp"].min()) >= pd.Timedelta(days=3) else "60min"
        vol = (ts.assign(bucket=ts["timestamp"].dt.floor(freq))
                 .groupby(["bucket", "deployment"]).size().reset_index(name="requests"))
        fig = px.bar(vol, x="bucket", y="requests", color="deployment", barmode="stack",
                     color_discrete_map=DEPLOY_COLORS, title="Requests over time")
        fig.update_yaxes(title_text="Requests")
        show_chart(style_fig(fig, 340))

# --------------------------------------------------------------------------
# 3. Performance analytics
# --------------------------------------------------------------------------
section("Performance analytics", "Response latency by model. Failed requests are excluded.")
if lat_pool.empty:
    empty_note("No latency values are recorded for the selected requests.")
else:
    log_scale = st.checkbox("Use log scale", value=False,
                            help="Helpful when local and cloud latencies differ by an order of magnitude.")
    stats = lat_pool.groupby("model_family")["latency_ms"].agg(
        requests="count", mean="mean", median="median",
        p95=lambda s: s.quantile(0.95), fastest="min", slowest="max",
    ).reset_index()

    col_a, col_b = st.columns(2)
    with col_a:
        long = stats.melt(id_vars="model_family", value_vars=["mean", "median", "p95"],
                          var_name="statistic", value_name="latency_ms")
        long["statistic"] = long["statistic"].map({"mean": "Mean", "median": "Median", "p95": "95th percentile"})
        fig = px.bar(long, x="model_family", y="latency_ms", color="statistic", barmode="group",
                     color_discrete_sequence=[GREEN, BLUE, VIOLET], title="Latency by model (ms)")
        fig.update_yaxes(title_text="Milliseconds", type="log" if log_scale else "linear")
        show_chart(style_fig(fig, 340))
    with col_b:
        families = sorted(lat_pool["model_family"].unique())
        palette = {"Qwen": GREEN, "Gemini": BLUE}
        extra = [VIOLET, ORANGE, GOLD, CORAL]
        cmap = {f: palette.get(f, extra[i % len(extra)]) for i, f in enumerate(families)}
        fig = px.box(lat_pool, x="model_family", y="latency_ms", color="model_family",
                     color_discrete_map=cmap, points="outliers", title="Latency distribution")
        fig.update_yaxes(title_text="Milliseconds", type="log" if log_scale else "linear")
        show_chart(style_fig(fig, 340, legend=False))

    table = stats.rename(columns={"model_family": "Model", "requests": "Requests", "mean": "Mean (ms)",
                                  "median": "Median (ms)", "p95": "P95 (ms)",
                                  "fastest": "Fastest (ms)", "slowest": "Slowest (ms)"})
    show_table(table.round(0), column_config={c: st.column_config.NumberColumn(format="%.0f")
                                              for c in table.columns if c != "Model"})
    if len(families) < 2:
        st.caption("Only one model family has latency data in this selection, so no comparison is possible yet.")

# --------------------------------------------------------------------------
# 4. Environmental impact
# --------------------------------------------------------------------------
section("Environmental impact",
        "Energy and CO₂e exactly as stored in the log. Missing values are never filled in or estimated here.")

with_energy = d[d["energy_wh"].notna()]
with_co2 = d[d["co2e_g"].notna()]
unavailable_n = int((d["env_label"] == ENV_NONE).sum())

if assumption == ASSUME_NONE and not method_col and (
    not with_energy.empty or not with_co2.empty
):
    note("<b>Measurement method is not stored in the database.</b> "
         "Recorded values are shown as "
         "&ldquo;Recorded (method not stored)&rdquo;. "
         "If you know how your pipeline logs them "
         "(GPU monitor vs CodeCarbon), choose a labelling option in the sidebar.")

elif not method_col and (not with_energy.empty or not with_co2.empty):
    note(f"<b>Labels follow a sidebar assumption:</b> {esc(assumption)}. "
         "This is a label choice only; no values are changed.")

energy_total = (
    fmt_num(with_energy["energy_wh"].sum())
    if not with_energy.empty else "N/A"
)

co2_total = (
    fmt_num(with_co2["co2e_g"].sum())
    if not with_co2.empty else "N/A"
)

avg_energy = (
    fmt_num(with_energy["energy_wh"].mean(), 5)
    if not with_energy.empty else "N/A"
)

avg_co2 = (
    fmt_num(with_co2["co2e_g"].mean(), 5)
    if not with_co2.empty else "N/A"
)

kpi_row([
    ("Energy recorded", f"{energy_total} Wh",
     f"from {len(with_energy):,} of {total:,} requests", True),

    ("CO₂e recorded", f"{co2_total} g",
     f"from {len(with_co2):,} of {total:,} requests", True),

    ("Average energy per request", f"{avg_energy} Wh",
     "only requests with a value"),

    ("Average CO₂e per request", f"{avg_co2} g",
     "only requests with a value"),

    ("No energy data", fmt_pct(unavailable_n, total),
     f"{unavailable_n:,} requests unavailable"),
])

if with_energy.empty and with_co2.empty:
    empty_note("No energy or CO₂e values are recorded for the selected requests.")
else:
    col_a, col_b, col_c = st.columns([1, 1.2, 1.2])
    with col_a:
        avail = d["env_label"].value_counts().reindex(ENV_ORDER).dropna().reset_index()
        avail.columns = ["data", "requests"]
        fig = px.pie(avail, names="data", values="requests", hole=0.62, color="data",
                     color_discrete_map=ENV_COLORS, title="Data availability")
        fig.update_traces(textinfo="percent", marker=dict(line=dict(color=BG, width=3)),
                          hovertemplate="%{label}: %{value:,} requests<extra></extra>")
        show_chart(style_fig(fig, 340))
    with col_b:
        agg = with_energy.groupby(["model_family", "env_label"])["energy_wh"].sum().reset_index()
        fig = px.bar(agg, x="model_family", y="energy_wh", color="env_label", barmode="stack",
                     color_discrete_map=ENV_COLORS, category_orders={"env_label": ENV_ORDER},
                     title="Total energy by model (Wh)")
        fig.update_yaxes(title_text="Wh")
        show_chart(style_fig(fig, 340))
    with col_c:
        agg = with_co2.groupby(["model_family", "env_label"])["co2e_g"].sum().reset_index()
        fig = px.bar(agg, x="model_family", y="co2e_g", color="env_label", barmode="stack",
                     color_discrete_map=ENV_COLORS, category_orders={"env_label": ENV_ORDER},
                     title="Total CO₂e by model (g)")
        fig.update_yaxes(title_text="g CO₂e")
        show_chart(style_fig(fig, 340))

    rows = []
    for fam, g in d.groupby("model_family"):
        e, c = g["energy_wh"].dropna(), g["co2e_g"].dropna()
        rows.append({
            "Model": fam,
            "Requests": len(g),
            "With energy data": len(e),
            "Coverage": len(e) / len(g) * 100,
            "Total energy (Wh)": e.sum() if len(e) else np.nan,
            "Avg energy (Wh)": e.mean() if len(e) else np.nan,
            "Total CO₂e (g)": c.sum() if len(c) else np.nan,
            "Avg CO₂e (g)": c.mean() if len(c) else np.nan,
            "Data labels": ", ".join(x for x in ENV_ORDER if x in set(g["env_label"])),
        })
    st.caption("Totals are sums over recorded values only. Compare models using the averages and the coverage column, "
               "because models with fewer recorded values will show lower totals.")
    show_table(pd.DataFrame(rows), column_config={
        "Coverage": st.column_config.NumberColumn(format="%.1f%%"),
        "Total energy (Wh)": st.column_config.NumberColumn(format="%.5f"),
        "Avg energy (Wh)": st.column_config.NumberColumn(format="%.5f"),
        "Total CO₂e (g)": st.column_config.NumberColumn(format="%.5f"),
        "Avg CO₂e (g)": st.column_config.NumberColumn(format="%.5f"),
    })

# --------------------------------------------------------------------------
# 5. Routing analytics
# --------------------------------------------------------------------------
section("Routing analytics", "How prompts were classified and where each complexity level was sent.")
col_a, col_b = st.columns(2)
with col_a:
    comp = d["complexity_label"].value_counts().reset_index()
    comp.columns = ["complexity", "requests"]
    fig = px.bar(comp, x="complexity", y="requests", color="complexity", color_discrete_map=COMPLEXITY_COLORS,
                 category_orders={"complexity": COMPLEXITY_ORDER}, title="Prompt complexity distribution")
    fig.update_yaxes(title_text="Requests")
    show_chart(style_fig(fig, 340, legend=False))
with col_b:
    cross = d.groupby(["complexity_label", "deployment"]).size().reset_index(name="requests")
    fig = px.bar(cross, x="complexity_label", y="requests", color="deployment", barmode="stack",
                 color_discrete_map=DEPLOY_COLORS, category_orders={"complexity_label": COMPLEXITY_ORDER},
                 title="Where each complexity level ran")
    fig.update_yaxes(title_text="Requests")
    show_chart(style_fig(fig, 340))

# --------------------------------------------------------------------------
# 6. Escalation analytics
# --------------------------------------------------------------------------
section("Escalation analytics", "Successful local answers, escalations to the cloud and fallback events.")
local_ok = int((d["route_outcome"] == OUT_LOCAL).sum())
fallback_n = int(d["is_fallback"].sum())
kpi_row([
    ("Successful local responses", fmt_int(local_ok), f"{fmt_pct(local_ok, total)} of requests", True),
    ("Cloud escalations", fmt_int(esc_n), f"{fmt_pct(esc_n, esc_known)} of requests with a flag"),
    ("Fallback events", fmt_int(fallback_n), "rows mentioning a fallback"),
    ("Failed requests", fmt_int(int(d["is_failed"].sum())), "from request status"),
])
st.caption("Categories can overlap: a fallback event may also be an escalation. Fallback events are rows whose routing "
           "reason, status, error message or quality check mentions a fallback.")

col_a, col_b = st.columns(2)
with col_a:
    out = d["route_outcome"].value_counts().reindex(OUTCOME_ORDER).dropna().reset_index()
    out.columns = ["outcome", "requests"]
    fig = px.bar(out, x="requests", y="outcome", orientation="h", color="outcome",
                 color_discrete_map=OUTCOME_COLORS, title="Request outcomes")
    fig.update_yaxes(autorange="reversed", title_text=None)
    fig.update_xaxes(title_text="Requests")
    show_chart(style_fig(fig, 320, legend=False))
with col_b:
    known = d[d["escalated_flag"].notna()].copy()
    if known.empty:
        empty_note("No escalation flags are recorded for the selected requests.")
    else:
        known["esc"] = known["escalated_flag"].astype(bool)
        rate = known.groupby("complexity_label")["esc"].agg(escalated="sum", requests="count").reset_index()
        rate["rate"] = rate["escalated"] / rate["requests"] * 100
        fig = px.bar(rate, x="complexity_label", y="rate", color="complexity_label",
                     color_discrete_map=COMPLEXITY_COLORS, category_orders={"complexity_label": COMPLEXITY_ORDER},
                     custom_data=["escalated", "requests"], title="Escalation rate by complexity")
        fig.update_traces(hovertemplate="%{x}: %{y:.1f}% (%{customdata[0]} of %{customdata[1]})<extra></extra>")
        fig.update_yaxes(title_text="% escalated", range=[0, 100])
        show_chart(style_fig(fig, 320, legend=False))

col_a, col_b = st.columns(2)
with col_a:
    qc = d["quality_check"].replace("", "(not recorded)").value_counts().reset_index()
    qc.columns = ["quality_check", "requests"]
    fig = px.bar(qc.head(8), x="requests", y="quality_check", orientation="h", title="Quality check results")
    fig.update_traces(marker_color=GREEN)
    fig.update_yaxes(autorange="reversed", title_text=None)
    fig.update_xaxes(title_text="Requests")
    show_chart(style_fig(fig, 320, legend=False))
with col_b:
    esc_rows = d[d["escalated_flag"].fillna(False).astype(bool) & (d["routing_reason"] != "")]
    if esc_rows.empty:
        empty_note("No escalated requests with a routing reason in this selection.")
    else:
        why = esc_rows["routing_reason"].str.slice(0, 70).value_counts().head(8).reset_index()
        why.columns = ["reason", "requests"]
        fig = px.bar(why, x="requests", y="reason", orientation="h", title="Why requests were escalated")
        fig.update_traces(marker_color=ORANGE)
        fig.update_yaxes(autorange="reversed", title_text=None)
        fig.update_xaxes(title_text="Requests")
        show_chart(style_fig(fig, 320, legend=False))

# --------------------------------------------------------------------------
# 7. Request history
# --------------------------------------------------------------------------
section("Request history", "Search across prompts, models, providers and routing reasons.")
col_a, col_b = st.columns([3, 1])
with col_a:
    query = st.text_input("Search requests", placeholder="Search prompts, models, providers or routing reasons",
                          label_visibility="collapsed")
with col_b:
    outcome_filter = st.selectbox("Outcome", ["All outcomes"] + [o for o in OUTCOME_ORDER if o in set(d["route_outcome"])],
                                  label_visibility="collapsed")

view = d
if outcome_filter != "All outcomes":
    view = view[view["route_outcome"] == outcome_filter]
if query.strip():
    haystack = (view["prompt"] + " " + view["selected_model"] + " " + view["provider"] + " " +
                view["routing_reason"] + " " + view["request_status"] + " " + view["complexity_label"]).str.lower()
    view = view[haystack.str.contains(query.strip().lower(), regex=False)]

history = pd.DataFrame({
    "Time": view["timestamp"],
    "Prompt": view["prompt"],
    "Complexity": view["complexity_label"],
    "Model": view["selected_model"],
    "Provider": view["provider"],
    "Latency (ms)": view["latency_ms"],
    "Outcome": view["route_outcome"],
    "Escalated": view["escalated_flag"].map({True: "Yes", False: "No"}).fillna("-"),
    "Quality check": view["quality_check"],
    "Status": view["request_status"],
    "Routing reason": view["routing_reason"],
    "Energy (Wh)": view["energy_wh"],
    "CO₂e (g)": view["co2e_g"],
    "Error": view["error_message"],
}).sort_values("Time", ascending=False, na_position="last")

st.caption(f"Showing {len(history):,} of {total:,} requests.")
show_table(history, column_config={
    "Time": st.column_config.DatetimeColumn("Time", format="YYYY-MM-DD HH:mm:ss"),
    "Prompt": st.column_config.TextColumn("Prompt", width="large"),
    "Routing reason": st.column_config.TextColumn("Routing reason", width="medium"),
    "Latency (ms)": st.column_config.NumberColumn(format="%.0f"),
    "Energy (Wh)": st.column_config.NumberColumn(format="%.5f"),
    "CO₂e (g)": st.column_config.NumberColumn(format="%.5f"),
})
st.download_button("Download this view as CSV", history.to_csv(index=False).encode("utf-8"),
                   file_name="carbon_cascade_requests.csv", mime="text/csv")

# --------------------------------------------------------------------------
# Data inspector
# --------------------------------------------------------------------------
with st.expander("Data inspector: check how your log values are interpreted"):
    st.markdown("**Columns found in the table**")
    st.write(", ".join(db_columns))
    st.markdown("**How provider and model names were classified**")
    mapping = (data.groupby(["provider", "selected_model", "deployment", "model_family"]).size()
                   .reset_index(name="requests").sort_values("requests", ascending=False))
    show_table(mapping.rename(columns={"provider": "Provider", "selected_model": "Model",
                                       "deployment": "Classified as", "model_family": "Family",
                                       "requests": "Requests"}))
    for col in ("complexity", "request_status", "quality_check", "escalated"):
        if col not in raw.columns:
            continue
        st.markdown(f"**Distinct values in `{col}`**")
        values = raw[col].astype(str).where(raw[col].notna(), "NULL").value_counts().head(15).reset_index()
        values.columns = [col, "rows"]
        show_table(values)
    st.markdown("**NULL counts**")
    nulls = raw.isna().sum().reset_index()
    nulls.columns = ["column", "null rows"]
    show_table(nulls)
    st.caption("If a status or provider value is classified wrongly, adjust the keyword lists at the top of dashboard.py.")