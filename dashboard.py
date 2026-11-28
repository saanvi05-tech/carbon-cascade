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
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

import data_protection
import database as cc_db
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

C = {
    "bg": "#F2F5F3",
    "panel": "#FFFFFF",
    "line": "#D5DDD8",
    "text": "#17342C",
    "secondary": "#65746B",
    "green": "#123A31",
    "cyan": "#46A8E8",
    "blue": "#C06642",
    "amber": "#F0A93C",
    "red": "#C06642",
    "grey": "#D5DDD8",
}

CHART_COLORS = [C["green"], C["cyan"], C["blue"], C["amber"], C["secondary"]]

REPO_URL = "https://github.com/saanvi05-tech/carbon-cascade"
ISSUES_URL = f"{REPO_URL}/issues"

LOCAL = "Local Qwen"
CLOUD = "Cloud Gemini"
UNKNOWN = "Unknown"
FAILED_STATUS = "Failed"
SUCCESS_STATUSES = ("Success", "Fallback", "Escalated")
INFERENCE_STATUSES = ("Success", "Escalated")
NON_INFERENCE_PROVIDERS = {"local demo", "unavailable", "prompt cache", "none"}
TIER_COLORS = {LOCAL: C["green"], CLOUD: C["cyan"], UNKNOWN: C["grey"]}
COMPLEXITY_ORDER = ["Simple", "Moderate", "Complex", "Unknown"]
COMPLEXITY_COLORS = {
    "Simple": C["green"],
    "Moderate": C["cyan"],
    "Complex": C["blue"],
    "Unknown": C["grey"],
}

EXPECTED_COLS = [
    "id", "timestamp", "prompt", "complexity", "selected_model", "provider",
    "latency_ms", "energy_wh", "co2e_g", "escalated", "quality_check",
    "quality_reason", "routing_reason", "request_status", "error_message", "measurement_method",
    "grid_intensity",
]

PAGES = [
    "Command center",
    "Routing intelligence",
    "Energy analytics",
    "Model comparison",
    "Live inference logs",
    "Benchmark analysis",
    "System architecture",
]
PAGE_SLUGS = {
    "Command center": "command-center",
    "Routing intelligence": "routing-intelligence",
    "Energy analytics": "energy-analytics",
    "Model comparison": "model-comparison",
    "Live inference logs": "live-inference-logs",
    "Benchmark analysis": "benchmark-analysis",
    "System architecture": "system-architecture",
}
PAGE_BY_SLUG = {v: k for k, v in PAGE_SLUGS.items()}

METHODOLOGY = [
    "GPU energy comes from NVML power sampling during the monitoring window. "
    "It includes everything the GPU did in that window (display output, other "
    "processes), so it is an upper bound on what the model itself used.",
    "Cloud (Gemini) energy is not measured and not estimated. It is shown as N/A.",
    "CO₂e is displayed exactly as recorded in the database. This dashboard does "
    "not calculate or infer it, and totals are partial when some rows have no value.",
    "When the local worker has a configured grid intensity (gCO₂e/kWh), it records "
    "CO₂e from measured NVML energy and stores the factor used with each row. It is "
    "an estimate based on that factor, not a direct measurement; without it CO₂e "
    "stays N/A.",
    "Energy per request is only meaningful when the monitoring window covered a "
    "single request. Concurrent requests share one window.",
    "Average GPU power is total measured energy divided by total latency of the "
    "same requests, so it describes the monitoring windows, not an idle baseline.",
    "Latency figures use completed inference calls only. Demo, cache, unknown and "
    "failed rows are excluded because they are not model inference.",
    "Median and p95 latency are shown next to the average: a single slow cloud call "
    "can dominate the mean, but not the typical experience.",
    "The exact-prompt cache stores only a keyed hash of the question and an "
    "encrypted answer. Cache hits are logged separately and never billed as inference.",
    "Run receipts include the logged request id and a keyed prompt fingerprint, "
    "never the question text. They can be downloaded as JSON for verification.",
    "Cloud Gemini requires an explicit cost acknowledgement on every browser "
    "session, and an optional daily cap can stop further cloud runs.",
]

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Fira+Code:wght@400;500;600&family=Fira+Sans:wght@400;500;600;700&family=Instrument+Serif:ital@0;1&display=swap');

:root {
  /* Approved semantic palette - forest leads, the rest are accents */
  --forest: #123A31;
  --forest-deep: #0D2B24;
  --terra: #C06642;
  --sky: #46A8E8;
  --amber: #F0A93C;
  --forest-wash: #E7EFEA;
  --sky-wash: #E6F3FB;
  --terra-wash: #F8E7DE;
  --amber-wash: #FDF1D9;

  /* Legacy token names keep every component consistent without a rewrite */
  --ink: var(--forest);
  --canvas: #F2F5F3;
  --surface: #FFFFFF;
  --sage: var(--forest-wash);
  --mist: #BFE7FA;
  --lavender: var(--amber-wash);
  --line: #D5DDD8;
  --moss: var(--forest);
  --text: #17342C;
  --secondary: #65746B;
  --caption: #65746B;
  --white: #FFFFFF;
  --local: var(--forest);
  --bad: var(--terra);

  --sans: 'Fira Sans', system-ui, sans-serif;
  --serif: 'Instrument Serif', Georgia, serif;
  --mono: 'Fira Code', ui-monospace, monospace;

  /* Modular type scale */
  --fs-micro: 11px;
  --fs-small: 13px;
  --fs-body: 15px;
  --fs-lede: 16px;
  --fs-title: 17px;
  --fs-card-title: 24px;
  --fs-value: 32px;
  --fs-display: 46px;

  --ease: cubic-bezier(.22, 1, .36, 1);
  --head-actions-width: 236px;
  --radius: 4px;
  --radius-sm: 2px;
  --wash: rgba(18, 58, 49, .04);
}

html, main.stMain { scroll-behavior: smooth; scroll-padding-top: 108px; }
.stApp :is(h1, h2, h3) { scroll-margin-top: 108px; }
html, body { overflow-x: hidden; }
.stApp, .stApp *, .stApp *::before, .stApp *::after { box-sizing: border-box; }
.stApp { color: var(--text); font-family: var(--sans); font-size: var(--fs-body);
  background: var(--canvas); counter-reset: sec; }
.stApp p, .stApp label, .stApp input, .stApp textarea, .stApp button,
.stApp select, .stApp li, .stApp a,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6 { font-family: var(--sans); }
.stApp p { line-height: 1.6; }
.stApp [data-testid="stCaptionContainer"] { opacity: 1; }
.stApp [data-testid="stCaptionContainer"] p { color: var(--caption); }
.stApp :is(code, pre, kbd, .kpi-label, .kpi-value, .kpi-delta, .tag,
  .stage .row b, .page-meta, .page-eyebrow, .db-chip, .head-status,
  .nav-item i, .share-row b, .lead-label, .lead-value, .lead-sub,
  .panel-note, .chart-axis, .legend, .dark-value, .dark-copy,
  .split-row, .flow-step) {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
}
::selection { background: var(--sky-wash); color: var(--forest); }

/* Streamlit chrome ------------------------------------------------------- */
[data-testid="stHeader"] {
  min-height: 40px;
  background: var(--canvas);
  border-bottom: 1px solid var(--line);
}
[data-testid="stAppDeployButton"], [data-testid="stSidebar"],
[data-testid="stSidebarCollapsedControl"], [data-testid="stBottomBlockContainer"],
.stAppHeader, [data-testid="stHeader"] {
  display: none !important;
}
[data-testid="stMainBlockContainer"] {
  max-width: 1480px;
  margin: 0 auto;
  padding: 0 clamp(20px, 3vw, 48px) 0;
  background: var(--canvas);
}
footer { visibility: hidden; }
.stApp :focus-visible, .stApp a:focus-visible, .stApp button:focus-visible,
.stApp input:focus-visible, .stApp select:focus-visible {
  outline: 2px solid var(--sky); outline-offset: 3px; border-radius: var(--radius-sm);
}

/* Top rail --------------------------------------------------------------- */
.stApp .st-key-sitehead { position: sticky; top: 0; z-index: 100; }
.site-head {
  display: grid;
  grid-template-columns: auto 1fr auto;
  grid-template-rows: auto auto;
  align-items: center;
  position: relative;
  column-gap: 20px;
  row-gap: 12px;
  box-sizing: border-box;
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
  background: var(--canvas);
}
.brand {
  grid-column: 1; grid-row: 1; justify-self: start;
  display: inline-flex; align-items: center; gap: 11px; width: auto; min-width: 0;
  padding-right: 18px; border-right: 1px solid var(--line);
  color: var(--text); text-decoration: none;
}
.stApp .brand-mark-frame {
  position: relative;
  display: inline-flex; align-items: center; justify-content: center;
  width: 32px; height: 32px; flex: 0 0 32px;
  border: 1px solid var(--ink); border-radius: var(--radius-sm); background: var(--ink);
  color: var(--canvas); font-family: var(--mono); font-size: 11px; font-weight: 600;
  letter-spacing: -.06em; box-shadow: 2px 2px 0 var(--terra);
  transition: box-shadow 160ms var(--ease), transform 160ms var(--ease);
}
.brand-mark-frame::after {
  content: ""; position: absolute; right: 4px; bottom: 4px;
  width: 4px; height: 4px; border: 1px solid var(--canvas);
  border-radius: 1px; background: var(--terra);
}
.brand:hover .brand-mark-frame { transform: translateY(-1px); box-shadow: 3px 3px 0 var(--terra); }
.brand-copy { min-width: 0; }
.brand-title { display: block; font-size: 13px; font-weight: 600; line-height: 17px;
  letter-spacing: .13em; text-transform: uppercase; }
.brand-sub { display: block; margin-top: 2px; color: var(--secondary);
  font-family: var(--mono); font-size: 11px; line-height: 14px; letter-spacing: .08em;
  text-transform: uppercase; }
.nav {
  grid-column: 1 / -1; grid-row: 2;
  display: flex; align-items: center; gap: 2px; min-width: 0;
  min-height: 42px; padding: 0; overflow-x: auto; scrollbar-width: none;
  scroll-snap-type: x proximity;
}
.nav::-webkit-scrollbar { display: none; }
.nav-label {
  flex: 0 0 auto; margin-right: 8px; padding: 0 12px 0 2px;
  border-right: 1px solid var(--line); color: var(--secondary);
  font: 600 var(--fs-micro) var(--mono); letter-spacing: .1em; line-height: 15px;
  text-transform: uppercase; white-space: nowrap;
}
.nav-item {
  position: relative; display: inline-flex; align-items: center; gap: 7px;
  min-height: 36px; padding: 6px 10px; border: 1px solid transparent;
  border-radius: var(--radius-sm); color: var(--text);
  font-size: var(--fs-small); line-height: 18px; white-space: nowrap; text-decoration: none;
  scroll-snap-align: start;
  transition: color 160ms var(--ease), background-color 160ms var(--ease),
    border-color 160ms var(--ease), transform 160ms var(--ease);
}
.nav-item i { display: inline-block; width: 4px; height: 4px; flex: 0 0 4px;
  border-radius: 50%; background: var(--line);
  transition: background-color 160ms var(--ease), transform 160ms var(--ease); }
.nav-item span { position: relative; }
.nav-item span::after {
  content: ""; position: absolute; left: 0; right: 0; bottom: -5px; height: 1px;
  background: var(--ink); transform: scaleX(0); transform-origin: left;
  transition: transform 180ms var(--ease);
}
.nav-item:hover { color: var(--text); background: var(--surface); border-color: var(--line);
  transform: translateY(-1px); }
.nav-item:hover i, .nav-item.is-active i { background: var(--sky); transform: scale(1.25); }
.nav-item:hover span::after, .nav-item.is-active span::after { transform: scaleX(1); }
.nav-item:focus-visible { outline-offset: -3px; }
.nav-item.is-active { color: var(--forest); background: var(--surface);
  border-color: var(--line); font-weight: 600; box-shadow: inset 0 -2px 0 var(--sky); }
.head-status {
  grid-column: 2; grid-row: 1; justify-self: start;
  display: inline-flex; align-items: center; gap: 7px; padding: 5px 10px;
  border: 1px solid #CDE7F8; border-radius: 999px; background: var(--sky-wash);
  color: var(--secondary); font-family: var(--mono); font-size: var(--fs-micro);
  line-height: 15px; letter-spacing: .05em; white-space: nowrap;
}
.head-status i { width: 6px; height: 6px; border-radius: 50%; background: var(--sky);
  box-shadow: 0 0 0 3px rgba(70, 168, 232, .18); }
.head-status b { color: #17627F; font-weight: 600; }
.head-action-slot { grid-column: 3; grid-row: 1; display: block;
  width: var(--head-actions-width); height: 42px; }
.st-key-sitehead .st-key-headactions {
  position: absolute; top: 12px; right: 0; z-index: 120;
  display: flex; align-items: center; justify-content: flex-end; gap: 4px;
  width: var(--head-actions-width) !important; height: 42px;
  padding: 3px; border: 1px solid var(--line); border-radius: var(--radius);
  background: var(--surface); box-shadow: 0 2px 8px rgba(18, 58, 49, .06);
  pointer-events: none;
}
.st-key-headactions > div, .st-key-headactions > div > div {
  flex: 0 0 auto !important; width: auto !important; pointer-events: auto;
}
/* The portal is anchored to the trigger, so pull it back to the header edge. */
[data-testid="stPopoverBody"][aria-label="Search"] {
  translate: calc(var(--head-actions-width) - 340px) 0 !important;
}
.stApp .nav-cta {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  min-height: 36px; margin-left: auto; padding: 7px 11px;
  border: 1px solid var(--ink); border-radius: var(--radius-sm); background: var(--ink);
  color: var(--canvas); font-family: var(--mono); font-size: var(--fs-micro); font-weight: 600;
  letter-spacing: .08em; line-height: 15px; text-decoration: none; text-transform: uppercase;
  white-space: nowrap; scroll-snap-align: end;
  transition: background-color 160ms var(--ease), border-color 160ms var(--ease),
    color 160ms var(--ease), transform 160ms var(--ease), box-shadow 160ms var(--ease);
}
.nav-cta::after { content: ""; width: 7px; height: 7px; flex: 0 0 7px;
  border-top: 1.5px solid currentColor; border-right: 1.5px solid currentColor;
  transform: rotate(45deg); transition: transform 180ms var(--ease); }
.stApp .nav-cta:hover { background: var(--forest); border-color: var(--forest);
  color: var(--white); transform: translateY(-1px); box-shadow: 0 5px 14px rgba(18, 58, 49, .20); }
.nav-cta:hover::after { transform: translate(2px, -2px); }
.nav-cta:focus-visible { outline-offset: 2px; }

.mobile-nav { grid-column: 1 / -1; grid-row: 2; display: none; }
.menu-toggle {
  display: inline-flex; align-items: center; gap: 9px; min-height: 40px; padding: 8px 11px;
  border: 1px solid var(--ink); border-radius: var(--radius-sm); background: var(--ink);
  color: var(--canvas); font-family: var(--mono); font-size: var(--fs-micro); font-weight: 600;
  letter-spacing: .08em; line-height: 15px; text-transform: uppercase; cursor: pointer;
  list-style: none; transition: background-color 160ms var(--ease), transform 160ms var(--ease);
}
.menu-toggle::-webkit-details-marker { display: none; }
.menu-toggle::marker { content: ""; }
.menu-toggle:hover { background: var(--forest); transform: translateY(-1px); }
.menu-label::after { content: "Menu"; }
.mobile-nav[open] .menu-label::after { content: "Close"; }
.menu-icon { display: grid; gap: 3px; width: 14px; flex: 0 0 14px; }
.menu-icon span { display: block; height: 1px; background: currentColor;
  transition: transform 160ms var(--ease), opacity 160ms var(--ease); }
.mobile-nav[open] .menu-icon span:nth-child(1) { transform: translateY(4px) rotate(45deg); }
.mobile-nav[open] .menu-icon span:nth-child(2) { opacity: 0; }
.mobile-nav[open] .menu-icon span:nth-child(3) { transform: translateY(-4px) rotate(-45deg); }
.mobile-panel {
  position: absolute; top: calc(100% + 1px); left: 0; right: 0; z-index: 110;
  padding: 8px; border: 1px solid var(--line); border-radius: var(--radius);
  background: var(--surface); box-shadow: 0 18px 44px rgba(18, 58, 49, .16);
  animation: cc-in 160ms var(--ease) backwards;
}
.mobile-panel .nav { display: grid; grid-template-columns: 1fr; width: 100%;
  gap: 2px; min-height: 0; padding: 0; overflow: visible; scroll-snap-type: none; }
.mobile-panel .nav-label { display: none; }
.mobile-panel .nav-item { width: 100%; min-height: 42px; font-size: var(--fs-small); }
.mobile-panel .nav-cta { width: 100%; justify-content: space-between; margin: 4px 0 0; }

/* Header actions and data controls --------------------------------------- */
.st-key-headactions button,
.st-key-headactions [data-testid="stButton"] button {
  display: inline-flex; align-items: center; gap: 6px; height: 32px !important;
  min-height: 32px !important; padding: 0 10px !important; border-radius: 2px;
  font-size: 12px; font-weight: 600; box-shadow: none;
  transition: background-color 140ms var(--ease), border-color 140ms var(--ease),
    box-shadow 140ms var(--ease), transform 140ms var(--ease); }
.st-key-navsearch button { border: 1px solid var(--line) !important;
  background: var(--canvas) !important; color: var(--text) !important; }
.st-key-navsearch button:hover,
.st-key-navsearch button[aria-expanded="true"] {
  border-color: var(--sky) !important; background: var(--sky-wash) !important; color: var(--forest) !important; }
.st-key-navtools button { border: 1px solid var(--ink) !important;
  background: var(--ink) !important; color: var(--canvas) !important; }
.st-key-navtools button:hover { background: var(--forest) !important;
  border-color: var(--forest) !important; color: var(--white) !important; transform: none;
  box-shadow: 0 3px 10px rgba(18, 58, 49, .18); }
.st-key-headactions button p { color: inherit !important; font-size: inherit; font-weight: 600; }
.st-key-databar { display: flex; align-items: center; gap: 10px; min-height: 54px;
  padding: 8px 0 10px; border-bottom: 1px solid var(--line); }
.st-key-databar > div { flex: 0 0 auto !important; width: auto !important; }
.st-key-databar > div:has(.databar-spacer) { flex: 1 1 auto !important; min-width: 12px; }
.databar-label { flex: 0 0 auto; padding-right: 12px; border-right: 1px solid var(--line);
  color: var(--secondary); font: 600 var(--fs-micro) var(--mono); letter-spacing: .1em;
  line-height: 15px; text-transform: uppercase; white-space: nowrap; }
.databar-spacer { flex: 1 1 auto !important; min-width: 12px; }
.db-chip { display: inline-flex; align-items: center; gap: 8px; padding: 0;
  border: 0; background: transparent; color: var(--text); font-size: 12px;
  letter-spacing: .06em; white-space: nowrap; }
.db-chip i { width: 5px; height: 5px; border-radius: 50%; background: var(--moss); }
.db-chip b { color: var(--text); font-weight: 600; }
.db-chip span { color: var(--moss); }
.st-key-databar button,
.st-key-databar [data-testid="stButton"] button,
.st-key-databar [data-testid="stBaseButton-secondary"] {
  min-height: 34px; border-radius: var(--radius-sm); border: 1px solid var(--ink);
  background: var(--ink); color: var(--white); font-size: 12px;
  font-weight: 600; box-shadow: 0 1px 2px rgba(18, 58, 49, .12);
  transition: background-color 140ms var(--ease), border-color 140ms var(--ease),
    box-shadow 140ms var(--ease); }
.st-key-databar button:hover,
.st-key-databar [data-testid="stButton"] button:hover,
.st-key-databar [data-testid="stBaseButton-secondary"]:hover {
  background: var(--forest); border-color: var(--forest); color: var(--white);
  box-shadow: 0 4px 12px rgba(18, 58, 49, .18); }
.st-key-databar button p,
.st-key-databar [data-testid="stButton"] button p,
.st-key-databar [data-testid="stBaseButton-secondary"] p { color: var(--white); font-weight: 600; }
.st-key-databar [data-testid="stLinkButton"] a {
  display: inline-flex; align-items: center; min-height: 34px; padding: 0 11px;
  border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--surface);
  color: var(--text) !important; font-size: var(--fs-small); text-decoration: none !important;
  transition: color 140ms var(--ease), border-color 140ms var(--ease),
    background-color 140ms var(--ease); }
.st-key-databar [data-testid="stLinkButton"] a:hover { color: var(--text) !important;
  border-color: var(--ink); background: var(--sage); }
.context-strip { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px;
  min-height: 36px; margin-top: 8px; padding: 8px 12px;
  border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface);
  color: var(--text); font-family: var(--mono); font-size: 11px; line-height: 15px; }
.context-strip b { color: var(--text); font-weight: 600; }
.context-strip i { display: inline-block; width: 5px; height: 5px; margin-right: 7px;
  background: var(--ink); vertical-align: middle; }
.context-strip span + span::before { content: "/"; margin-right: 14px; color: var(--moss); }
[data-testid="stPopover"] { border: 1px solid var(--line) !important;
  background: var(--surface) !important; box-shadow: 0 16px 40px rgba(37,59,55,.16) !important; }
[data-testid="stPopover"] [data-testid="stTextInputRootElement"],
[data-testid="stPopover"] [data-testid="stNumberInputContainer"] {
  border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--surface); }
[data-testid="stPopover"] [data-testid="stTextInputField"] input,
[data-testid="stPopover"] [data-testid="stNumberInputField"] { color: var(--text); }
[data-testid="stPopover"] [data-testid="stWidgetLabel"] p { color: var(--text);
  font-family: var(--mono); font-size: var(--fs-micro); letter-spacing: .06em; }
[data-testid="stWidgetLabel"] p { color: var(--text); font-size: var(--fs-small); }

/* Buttons elsewhere ------------------------------------------------------ */
.stApp [data-testid="stBaseButton-primary"] {
  min-height: 36px; border-radius: var(--radius-sm); border: 1px solid var(--ink);
  background: var(--ink); color: var(--white); box-shadow: 0 1px 2px rgba(18, 58, 49, .12); }
.stApp [data-testid="stBaseButton-primary"] p { color: var(--white); font-weight: 600; }
.stApp [data-testid="stBaseButton-primary"]:hover { background: var(--forest-deep);
  border-color: var(--forest-deep); }
.stApp [data-testid="stBaseButton-secondary"] {
  min-height: 36px; border-radius: var(--radius-sm); border: 1px solid var(--ink);
  background: var(--ink); color: var(--white); }
.stApp [data-testid="stBaseButton-secondary"] p { color: var(--white); font-weight: 600; }
.stApp [data-testid="stBaseButton-secondary"]:hover { background: var(--forest-deep);
  border-color: var(--forest-deep); }
.stApp [data-testid="stDownloadButton"] button {
  min-height: 36px; border-radius: var(--radius-sm); border: 1px solid var(--ink);
  background: var(--ink); color: var(--white); }
.stApp [data-testid="stDownloadButton"] button p { color: var(--white); font-weight: 600; }
.stApp [data-testid="stLinkButton"] a, .stLinkButton a {
  min-height: 36px; border-radius: var(--radius-sm); border: 1px solid var(--line);
  background: var(--surface); color: var(--text) !important;
  font-size: 12px; font-weight: 600; text-decoration: none !important; }
.stApp [data-testid="stIconMaterial"] { font-size: 16px; line-height: 1; opacity: .85; }
.stApp :is(button, a):hover [data-testid="stIconMaterial"] { opacity: 1; }
.stApp :is([data-testid="stBaseButton-primary"], [data-testid="stBaseButton-secondary"],
  [data-testid="stDownloadButton"] button, [data-testid="stLinkButton"] a,
  [data-testid="stPopoverButton"] button, [data-testid="stButton"] button) {
  transition: background-color 140ms var(--ease), border-color 140ms var(--ease),
    color 140ms var(--ease), box-shadow 140ms var(--ease), transform 120ms var(--ease); }
.stApp :is([data-testid="stBaseButton-primary"], [data-testid="stBaseButton-secondary"],
  [data-testid="stDownloadButton"] button, [data-testid="stLinkButton"] a,
  [data-testid="stPopoverButton"] button, [data-testid="stButton"] button):active,
.nav-item:active { transform: translateY(1px) scale(.985); }
.stApp [data-testid="stDataFrame"] { max-width: 100%; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius); }
.stApp [data-testid="stDataFrame"] [role="columnheader"] {
  background: var(--sage); color: var(--text);
  font-family: var(--sans); font-weight: 600; letter-spacing: .06em;
  font-size: var(--fs-micro); text-transform: uppercase; font-variant-numeric: tabular-nums; }
.stApp [data-testid="stDataFrame"] [role="gridcell"] { color: var(--text);
  font-size: var(--fs-small); font-variant-numeric: tabular-nums; }
.stApp [data-testid="stDataFrame"] tbody tr:nth-child(even) [role="gridcell"] {
  background: var(--wash); }
.stApp [data-testid="stDataFrame"] tbody tr:hover [role="gridcell"] {
  background: var(--sage); }
.stApp [data-testid="stExpander"] { border: 1px solid var(--line);
  border-radius: var(--radius); background: var(--surface); }
.stApp [data-testid="stPlotlyChart"] { border: 1px solid var(--line);
  border-radius: var(--radius); background: var(--surface); padding: 8px 8px 4px; }
.stApp [data-testid="stPlotlyChart"] .modebar { opacity: .14;
  transition: opacity 140ms var(--ease); }
.stApp [data-testid="stPlotlyChart"]:hover .modebar { opacity: .75; }

/* Landing workspace ------------------------------------------------------ */
.hero { display: grid; grid-template-columns: minmax(0, 2.15fr) minmax(280px, .85fr);
  gap: 16px; margin: 20px 0 0; }
.hero > * { min-width: 0; }
.primary { display: grid; gap: 16px; align-content: start; }
.side { display: grid; grid-template-rows: auto 1fr; gap: 16px; align-content: start; }
.lead-row { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px; background: var(--line); border: 1px solid var(--line);
  border-radius: var(--radius); overflow: hidden; }
.lead { padding: 14px 16px; background: var(--surface); }
.lead.primary-cell { background: var(--sage); }
.lead-label { color: var(--secondary); font-size: var(--fs-micro); line-height: 15px;
  letter-spacing: .1em; text-transform: uppercase; }
.lead-value { margin-top: 8px; color: var(--forest); font-size: var(--fs-value); font-weight: 600;
  line-height: 34px; letter-spacing: -.035em; }
.lead-value small { font-size: var(--fs-small); font-weight: 500; color: var(--secondary);
  letter-spacing: 0; }
.lead-sub { margin-top: 5px; color: var(--secondary); font-size: var(--fs-small); line-height: 18px; }
.panel { padding: 16px 18px; border: 1px solid var(--line); border-radius: var(--radius);
  background: var(--surface); }
.panel-head { display: flex; align-items: baseline; justify-content: space-between;
  gap: 16px; margin-bottom: 12px; }
.eyebrow { color: var(--terra); font-family: var(--mono); font-size: var(--fs-micro);
  line-height: 15px; letter-spacing: .1em; text-transform: uppercase; }
.panel-title { margin: 5px 0 0; font-size: var(--fs-title); font-weight: 600;
  line-height: 23px; letter-spacing: -.02em; }
.panel-title em { font-family: var(--serif); font-weight: 400; font-style: italic; }
.panel-note { color: var(--secondary); font-size: var(--fs-small); white-space: nowrap; }
.chart-panel { padding-bottom: 12px; }
.chart-grid { position: relative; height: 200px; border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line); }
.gridline { position: absolute; left: 0; right: 0; border-top: 1px dashed var(--line); }
.gridline.g1 { top: 25%; } .gridline.g2 { top: 50%; } .gridline.g3 { top: 75%; }
.bars { position: absolute; inset: 16px 8px 12px; display: flex; align-items: flex-end;
  gap: 5px; }
.bar { flex: 1; min-height: 3px; border-radius: 2px 2px 0 0; background: var(--mist); }
.bar.local { background: var(--local); }
.bar.cloud { background: var(--lavender); }
.chart-axis { display: flex; justify-content: space-between; margin-top: 8px;
  color: var(--secondary); font-size: var(--fs-micro); letter-spacing: .05em; }
.legend { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 10px;
  color: var(--secondary); font-size: var(--fs-small); }
.legend i { display: inline-block; width: 6px; height: 6px; margin-right: 6px;
  border-radius: 50%; vertical-align: 1px; }
.dark-panel { padding: 18px; border: 1px solid var(--ink); border-radius: var(--radius);
  background: var(--ink); color: var(--canvas); }
.dark-panel .eyebrow { color: var(--mist); }
.dark-value { margin: 10px 0 4px; color: var(--canvas); font-size: var(--fs-value); font-weight: 600;
  line-height: 1; letter-spacing: -.035em; }
.dark-value small { font-size: var(--fs-small); color: var(--mist); }
.dark-copy { color: var(--mist); font-size: var(--fs-small); line-height: 19px; }
.split { display: grid; gap: 8px; margin-top: 16px; }
.split-row { display: grid; grid-template-columns: 66px 1fr 44px; gap: 9px;
  align-items: center; color: var(--mist); font-size: var(--fs-micro); }
.split-row b { color: var(--canvas); font-weight: 600; text-align: right; }
.split-track { height: 4px; overflow: hidden; border-radius: 2px;
  background: rgba(18, 58, 49, .18); }
.split-track i { display: block; height: 100%; border-radius: 2px; background: var(--sky); }
.flow-panel { padding: 16px 18px; }
.flow-step { display: grid; grid-template-columns: 14px 1fr auto; gap: 10px;
  align-items: center; min-height: 36px; border-bottom: 1px solid var(--line);
  font-size: var(--fs-small); }
.flow-step:last-child { border-bottom: 0; }
.flow-step .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--moss); }
.flow-step b { color: var(--text); font-weight: 600; }
.flow-step span { color: var(--text); font-family: var(--sans); }
.flow-step em { color: var(--text); font-style: normal; font-weight: 500; }

/* Page header and sections ---------------------------------------------- */
.page-head { margin: 20px 0 6px; }
.page-eyebrow { display: flex; align-items: center; gap: 12px; color: var(--secondary);
  font-size: var(--fs-micro); line-height: 15px; letter-spacing: .1em; text-transform: uppercase; }
.page-eyebrow b { color: var(--terra); font-weight: 600; }
.page-eyebrow i { flex: 1 1 auto; height: 1px; background: var(--line); }
.page-title-row { display: flex; align-items: baseline; justify-content: space-between;
  gap: 24px; margin-top: 10px; }
.page-head h1 { margin: 0; max-width: 24ch; color: var(--forest);
  font-family: var(--serif); font-size: var(--fs-display); font-weight: 400; line-height: 1.06;
  letter-spacing: -.02em; text-wrap: balance; }
.page-meta { padding: 6px 9px; border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--surface); color: var(--secondary); font-size: var(--fs-micro);
  letter-spacing: .08em; text-transform: uppercase; white-space: nowrap; }
.page-head p { margin: 8px 0 0; max-width: 76ch; color: var(--secondary);
  font-size: var(--fs-lede); line-height: 1.6; }
.sec { counter-increment: sec; display: grid;
  grid-template-columns: 36px minmax(0, 1fr); gap: 10px; align-items: start;
  margin: 24px 0 10px; }
.sec::before { content: counter(sec, decimal-leading-zero); padding-top: 4px;
  color: var(--terra); font-family: var(--mono); font-size: var(--fs-micro); letter-spacing: .06em; }
.sec h2 { grid-column: 2; margin: 0; font-size: var(--fs-title); font-weight: 600;
  line-height: 23px; letter-spacing: -.015em; }
.sec p { grid-column: 2; margin: 4px 0 0; color: var(--secondary);
  font-size: var(--fs-small); line-height: 20px; }

/* KPI band --------------------------------------------------------------- */
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 1px; margin: 10px 0 20px; border: 1px solid var(--ink);
  border-radius: var(--radius); background: var(--forest-wash); overflow: hidden; }
.kpi { position: relative; display: flex; flex-direction: column; min-height: 136px;
  padding: 16px 18px; background: var(--ink); color: var(--canvas);
  transition: background-color 140ms var(--ease), transform 140ms var(--ease);
  animation: cc-in 260ms var(--ease) backwards; }
.kpi::before { content: ""; position: absolute; top: 0; left: 0; right: 0; height: 2px;
  background: var(--kpi-accent, var(--sky)); }
.kpi--green { --kpi-accent: var(--forest); }
.kpi--cyan { --kpi-accent: var(--sky); }
.kpi--blue { --kpi-accent: var(--terra); }
.kpi--amber { --kpi-accent: var(--amber); }
.kpi--red { --kpi-accent: var(--terra); }
.kpi:first-child { background: var(--forest-deep); }
.kpi:hover { background: var(--forest-deep); transform: translateY(-2px); }
.kpi-label { color: var(--mist); font-size: var(--fs-micro); line-height: 15px;
  letter-spacing: .1em; text-transform: uppercase; }
.kpi-value { margin: 10px 0 3px; color: var(--canvas); font-family: var(--sans);
  font-size: var(--fs-value); font-weight: 600; line-height: 34px; letter-spacing: -.035em; }
.kpi-value.na { color: var(--mist); }
.kpi-sub { color: var(--mist); font-size: var(--fs-small); line-height: 18px; }
.kpi-delta { margin-top: auto; padding-top: 8px; color: var(--mist);
  font-size: var(--fs-micro); line-height: 15px; letter-spacing: .04em; }
.kpi:nth-child(2) { animation-delay: 30ms; } .kpi:nth-child(3) { animation-delay: 60ms; }
.kpi:nth-child(4) { animation-delay: 90ms; } .kpi:nth-child(5) { animation-delay: 120ms; }
.kpi:nth-child(6) { animation-delay: 150ms; } .kpi:nth-child(7) { animation-delay: 180ms; }
.kpi:nth-child(8) { animation-delay: 210ms; }

/* Ranked share ----------------------------------------------------------- */
.share-panel { padding: 14px 16px; border: 1px solid var(--line);
  border-radius: var(--radius); background: var(--surface); }
.share-row { display: grid; grid-template-columns: 110px minmax(0, 1fr) 54px; gap: 12px;
  align-items: center; min-height: 32px; border-bottom: 1px solid var(--line); }
.share-row:last-child { border-bottom: 0; }
.share-row:hover { background: var(--wash); }
.share-row span { color: var(--text); font-size: var(--fs-small); }
.share-bar { height: 4px; border-radius: var(--radius-sm); background: var(--forest-wash); }
.share-bar i { display: block; height: 100%; }
.share-bar i.local { background: var(--forest); }
.share-bar i.cloud { background: var(--sky); }
.share-bar i.other { background: var(--terra); }
.share-row b { color: var(--forest); font-size: var(--fs-small); font-weight: 600; text-align: right; }

/* Flow and architecture -------------------------------------------------- */
.flow { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 1px; margin: 10px 0 20px; border: 1px solid var(--line);
  border-radius: var(--radius); background: var(--line); }
.stage { min-width: 0; padding: 12px 14px; border-radius: var(--radius-sm);
  background: var(--surface); transition: background-color 140ms var(--ease); }
.stage:hover { background: var(--sage); }
.stage h2 { margin: 0 0 10px; color: var(--text); font-size: var(--fs-small); font-weight: 600;
  letter-spacing: .01em; }
.stage .row { display: flex; justify-content: space-between; gap: 8px;
  padding: 4px 0; border-top: 1px solid var(--line); color: var(--text);
  font-size: 12px; line-height: 17px; }
.stage .row b { color: var(--text); font-weight: 600; font-size: 12px; }
.stage .row b[class]::before { content: ""; display: inline-block; width: 5px; height: 5px;
  margin-right: 6px; border-radius: 50%; vertical-align: middle; }
.stage .row b.tone-ink::before { background: var(--forest); }
.stage .row b.tone-green::before { background: var(--forest); }
.stage .row b.tone-cyan::before { background: var(--sky); }
.stage .row b.tone-blue::before { background: var(--terra); }
.stage .row b.tone-amber::before { background: var(--amber); }
.stage .row b.tone-red::before { background: var(--terra); }
.stage .row b.tone-grey::before { background: var(--secondary); }
.layer { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 20px;
  align-items: start; padding: 13px 16px; border: 1px solid var(--line);
  border-top: 0; border-radius: var(--radius-sm); background: var(--surface);
  transition: background-color 140ms var(--ease); }
.layer:first-of-type { border-top: 1px solid var(--line); }
.layer:hover { background: var(--sage); }
.layer h2 { margin: 0; font-size: 14px; font-weight: 600; }
.layer h2::before { content: "— "; color: var(--terra); }
.layer p { margin: 0; color: var(--text); font-size: var(--fs-small); line-height: 20px; }
.tag { display: inline-block; margin: 0 4px 4px 0; padding: 2px 6px;
  border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--forest-wash); color: var(--forest);
  font-family: var(--mono); font-size: var(--fs-micro); line-height: 17px; }

/* Notes ------------------------------------------------------------------ */
.note { margin: 12px 0; padding: 14px 16px; border: 1px solid var(--line);
  border-radius: var(--radius); border-left: 2px solid var(--forest); background: var(--surface);
  color: var(--text); font-size: var(--fs-small); line-height: 20px; }
.note.warn { border-left-color: var(--amber); background: var(--amber-wash); }
.note.bad { border-left-color: var(--terra); background: var(--terra-wash); }
.note b { color: var(--text); font-weight: 600; }
.note code { padding: 0 4px; border: 1px solid var(--line);
  color: var(--forest); font-family: var(--mono); font-size: var(--fs-micro); }
.note ul { margin: 7px 0 0 18px; padding: 0; }
.note li { margin: 4px 0; }

/* Empty states ------------------------------------------------------------ */
.empty-state { display: flex; align-items: center; gap: 14px; margin: 12px 0; padding: 16px;
  border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); }
.empty-mark { width: 30px; height: 30px; flex: 0 0 30px; display: grid; place-items: center;
  border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--sage); color: var(--text); font-family: var(--mono); font-size: 14px; }
.empty-copy b { display: block; color: var(--forest); font-size: 14px; font-weight: 600; }
.empty-copy p { margin: 5px 0 0; color: var(--secondary); font-size: var(--fs-small); line-height: 20px; }

/* Footer ----------------------------------------------------------------- */
.site-footer { margin: 28px 0 0; border-top: 1px solid var(--line); }
.foot-top { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: 14px 28px; padding: 16px 0; }
.foot-brand { display: flex; gap: 11px; align-items: center; }
.foot-mark { display: inline-flex; align-items: center; justify-content: center;
  width: 28px; height: 28px; flex: 0 0 28px; border: 1px solid var(--line);
  border-radius: var(--radius-sm); background: var(--surface); color: var(--text);
  font-family: var(--mono); font-size: 10px; font-weight: 600; }
.foot-brand b { display: block; font-size: var(--fs-small); font-weight: 600; letter-spacing: .1em; }
.foot-brand p { margin: 3px 0 0; max-width: 52ch; color: var(--secondary);
  font-size: 12px; line-height: 18px; }
.foot-links { display: flex; flex-wrap: wrap; gap: 8px 20px; }
.foot-links a { display: inline-flex; align-items: center; min-height: 40px;
  color: var(--text); font-size: var(--fs-small); text-decoration: underline;
  text-underline-offset: 4px; transition: color 140ms var(--ease); }
.foot-links a:hover { color: var(--forest); }
.foot-base { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 16px;
  padding: 8px 0 14px; border-top: 1px solid var(--line);
  color: var(--secondary); font-family: var(--mono); font-size: var(--fs-micro);
  line-height: 16px; letter-spacing: .04em; }

@keyframes cc-in {
  from { opacity: 0; transform: translateY(5px); }
  to { opacity: 1; transform: none; }
}
.page-head, .share-panel, .stage, .layer, .note, .site-footer {
  animation: cc-in 240ms var(--ease) backwards;
}

/* Responsive ------------------------------------------------------------- */
@media (max-width: 1180px) {
  .head-status { display: none; }
  .hero { grid-template-columns: 1fr; }
  .side { grid-template-columns: 1fr 1fr; grid-template-rows: auto; }
  .flow { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 980px) {
  :root { --head-actions-width: 220px; }
  .site-head { grid-template-columns: auto 1fr; grid-template-rows: auto auto;
    row-gap: 8px; padding: 10px 0; }
  .brand { padding-right: 0; border-right: 0; }
  .st-key-sitehead .st-key-headactions { top: 10px; }
  .nav { display: none; }
  .mobile-nav { display: block; }
  .lead-row { grid-template-columns: 1fr; }
}
@media (max-width: 900px) {
  .side { grid-template-columns: 1fr; }
  .layer { grid-template-columns: 1fr; gap: 8px; }
  .foot-top { align-items: flex-start; flex-direction: column; }
}
@media (max-width: 640px) {
  :root { --head-actions-width: 206px; }
  [data-testid="stMainBlockContainer"] { padding: 0 16px; }
  .site-head { grid-template-columns: 1fr auto; }
  .st-key-sitehead .st-key-headactions { top: 10px; padding: 2px; }
  .st-key-headactions [data-testid="stPopoverButton"] button,
  .st-key-headactions [data-testid="stButton"] button { min-height: 30px; padding: 0 8px; font-size: 11px; }
  .brand-sub { display: none; }
  .brand-title { font-size: 11px; }
  .nav-item { min-height: 44px; padding: 10px; font-size: var(--fs-small); }
  .panel, .dark-panel, .flow-panel { padding: 16px; }
  .panel-head { flex-direction: column; gap: 4px; }
  .chart-grid { height: 170px; }
  .lead { padding: 14px 16px; }
  .kpis { grid-template-columns: 1fr; }
  .kpi { min-height: 110px; }
  .page-head { margin-top: 22px; }
  .page-title-row { flex-direction: column; gap: 8px; }
  .page-head h1 { font-size: 28px; }
  .sec { grid-template-columns: 32px minmax(0, 1fr); }
  .flow { grid-template-columns: 1fr; }
  .share-row { grid-template-columns: 92px minmax(0, 1fr) 48px; }
  .foot-links { flex-direction: column; gap: 0; }
  .foot-base { flex-direction: column; }
}
/* Judge path and live status --------------------------------------------- */
.status-grid {
  display: grid; grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 1px; margin: 12px 0 18px; border: 1px solid var(--line);
  background: var(--line); border-radius: var(--radius-sm); overflow: hidden;
}
.status-item { min-width: 0; padding: 10px 12px; background: var(--surface); }
.status-item span { display: block; color: var(--secondary);
  font-family: var(--mono); font-size: var(--fs-micro); letter-spacing: .08em; text-transform: uppercase; }
.status-item b { display: block; margin-top: 4px; color: var(--forest);
  font-family: var(--mono); font-size: var(--fs-small); font-weight: 600; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }
.status-dot { display: inline-block; width: 6px; height: 6px; margin-right: 6px;
  border-radius: 50%; background: var(--moss); vertical-align: 1px; }
.status-dot.is-off { background: var(--secondary); }
.status-dot.is-warn { background: var(--ink); }
.judge-card {
  display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  gap: 0; margin: 0 0 18px; border: 1px solid var(--ink);
  border-radius: var(--radius-sm); background: var(--surface); overflow: hidden;
}
.judge-copy { padding: 16px 18px; }
.judge-copy .eyebrow { color: var(--secondary); }
.judge-copy h2 { margin: 6px 0 6px; font-family: var(--serif); font-size: var(--fs-card-title); font-weight: 400; }
.judge-copy p { margin: 0; color: var(--secondary); font-size: var(--fs-small); line-height: 1.55; }
.judge-steps { display: grid; align-content: center; gap: 8px; padding: 16px 18px;
  background: var(--sage); border-left: 1px solid var(--line); }
.judge-step { display: flex; gap: 10px; align-items: baseline; color: var(--text);
  font-family: var(--mono); font-size: 12px; line-height: 1.45; }
.judge-step i { flex: 0 0 18px; font-style: normal; font-weight: 600; }
@media (max-width: 900px) {
  .status-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .judge-card { grid-template-columns: 1fr; }
  .judge-steps { border-left: 0; border-top: 1px solid var(--line); }
}
@media (max-width: 640px) {
  .status-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .judge-copy h2 { font-size: 21px; }
}
@media (prefers-reduced-motion: reduce) {
  html, main.stMain { scroll-behavior: auto; }
  *, *::before, *::after { animation-duration: .001ms !important;
    animation-delay: 0ms !important; transition-duration: .001ms !important; }
}
</style>
"""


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
    uri = f"file:{Path(safe).as_posix()}?mode=ro"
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


def metrics_table(groups: dict[str, dict]) -> pd.DataFrame:
    rows = {label: {name: fmt(m[key]) for name, m in groups.items()} for label, key, fmt in METRIC_ROWS}
    return pd.DataFrame(rows).T.rename_axis("Metric")


def trend_label(df: pd.DataFrame, fn, min_rows: int = 5) -> str:
    """Last 7 days vs the 7 days before. Empty unless both windows hold enough rows."""
    t = df.dropna(subset=["ts"])
    if t.empty:
        return ""
    end = t["ts"].max()
    cur = t[t["ts"] > end - pd.Timedelta(days=7)]
    prev = t[(t["ts"] <= end - pd.Timedelta(days=7)) & (t["ts"] > end - pd.Timedelta(days=14))]
    if len(cur) < min_rows or len(prev) < min_rows:
        return ""
    a, b = fn(cur), fn(prev)
    if pd.isna(a) or pd.isna(b) or b == 0:
        return ""
    pct = (a - b) / abs(b) * 100
    return f"{'up' if pct >= 0 else 'down'} {abs(pct):.1f}% vs prior 7 days"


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
    st.plotly_chart(fig, width="stretch", config={"displaylogo": False}, alt=description)


def show_table(
    data: pd.DataFrame,
    hide_index: bool = True,
    height: int | None = None,
    alt: str = "Data table",
) -> None:
    kwargs = {"hide_index": hide_index, "alt": alt}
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
        font=dict(family="Fira Sans, sans-serif", color=C["secondary"], size=14),
        height=height,
        margin=dict(l=20, r=20, t=54 if title else 24, b=28),
        bargap=0.28,
        legend=dict(orientation="h", y=-0.18, x=0, xanchor="left", title=None,
                    bgcolor="rgba(0,0,0,0)", itemsizing="constant",
                    font=dict(size=11, color=C["secondary"])),
        title=dict(text=title, font=dict(size=17, color=C["text"], family="Fira Sans, sans-serif"),
                   x=0.01, xanchor="left") if title else None,
        colorway=CHART_COLORS,
        hoverlabel=dict(bgcolor=C["panel"], font_color=C["text"], align="left",
                        bordercolor=C["line"],
                        font=dict(family="Fira Code, monospace", size=11)),
    )
    axis_font = dict(family="Fira Code, monospace", size=11, color=C["secondary"])
    axis_title_font = dict(family="Fira Sans, sans-serif", size=12, color=C["secondary"])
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
                trace.textfont.family = "Fira Code, monospace"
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
            trace.textfont.family = "Fira Code, monospace"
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
    role = "alert" if kind == "bad" else "status"
    st.markdown(f'<div class="note {kind}" role="{role}">{text}</div>', unsafe_allow_html=True)


def methodology_note() -> None:
    """Keep measurement caveats available without crowding the default view."""
    with st.expander("How to read these numbers", icon=":material/info:", expanded=False):
        for item in METHODOLOGY:
            st.markdown(f"- {item}")


def empty_state(message: str) -> None:
    st.markdown(
        '<div class="empty-state">'
        '<span class="empty-mark" aria-hidden="true">—</span>'
        '<div class="empty-copy"><b>Nothing to show yet.</b>'
        f'<p>{html.escape(message)}</p></div></div>',
        unsafe_allow_html=True,
    )


def hero(df: pd.DataFrame) -> None:
    """Data-only landing workspace: lead metrics, real CSS bars, routing split, flow."""
    n_rows = len(df)
    latest_txt = latest_label(df)
    local, cloud, known = local_share(df)
    local_pct = local / known * 100 if known else np.nan
    cloud_pct = cloud / known * 100 if known else np.nan
    other_pct = 100 - local_pct - cloud_pct if known and pd.notna(local_pct) else np.nan
    measured = int(df["energy_wh"].notna().sum())
    energy = df["energy_wh"].sum(min_count=1)

    buckets = None
    bucket_fmt = "%a %d"
    if n_rows and df["ts"].notna().any():
        d = df.dropna(subset=["ts"]).copy()
        bucket_fmt = "%H:%M" if _short_span(d) else "%a %d"
        d["bucket"] = time_bucket(d)
        buckets = (d.groupby(["bucket", "tier"]).size()
                    .unstack(fill_value=0)
                    .reindex(columns=[LOCAL, CLOUD], fill_value=0)
                    .tail(14))

    bars_html = ""
    axis = ["", "", ""]
    if buckets is not None and not buckets.empty:
        peak = float(buckets.sum(axis=1).max()) if len(buckets) else 0.0
        for _, row in buckets.iterrows():
            local_v, cloud_v = float(row.get(LOCAL, 0)), float(row.get(CLOUD, 0))
            local_h = local_v / peak * 100 if peak else 0.0
            cloud_h = cloud_v / peak * 100 if peak else 0.0
            bars_html += (
                f'<span class="bar local" style="height:{local_h:.1f}%"></span>'
                f'<span class="bar cloud" style="height:{cloud_h:.1f}%"></span>'
            )
        labels = [ts.strftime(bucket_fmt) for ts in buckets.index]
        axis = [labels[0], labels[len(labels) // 2], labels[-1]]
    else:
        bars_html = '<span class="bar" style="height:0"></span>'

    def width(v: float) -> float:
        return 0.0 if pd.isna(v) else float(v)

    split_rows = [
        ("LOCAL", f_pct(local_pct), width(local_pct), "var(--moss)"),
        ("CLOUD", f_pct(cloud_pct), width(cloud_pct), "var(--lavender)"),
        ("OTHER", f_pct(other_pct), width(other_pct), "var(--moss)"),
    ]
    split_html = "".join(
        f'<div class="split-row"><span>{label}</span>'
        f'<div class="split-track"><i style="width:{w:.1f}%;background:{color}"></i></div>'
        f'<b>{value}</b></div>'
        for label, value, w, color in split_rows
    )

    classified = int((df["complexity_n"] != "Unknown").sum()) if n_rows else 0
    routed = int(df["tier"].isin([LOCAL, CLOUD]).sum()) if n_rows else 0
    completed = int(df["status_n"].isin(SUCCESS_STATUSES).sum()) if n_rows else 0
    steps = [
        ("Received", n_rows, "var(--ink)"),
        ("Classified", classified, "var(--mist)"),
        ("Routed", routed, "var(--lavender)"),
        ("Completed", completed, "var(--moss)"),
    ]
    flow_html = "".join(
        f'<div class="flow-step"><span class="dot" style="background:{color}"></span>'
        f'<span>{html.escape(label)}</span><b>{value:,}</b></div>'
        for label, value, color in steps
    )

    st.html(
        '<div class="hero">'
        '<div class="primary">'
        '<div class="lead-row">'
        '<div class="lead primary-cell"><div class="lead-label">Total requests</div>'
        f'<div class="lead-value">{n_rows:,} <small>rows</small></div>'
        f'<div class="lead-sub">latest batch &middot; {html.escape(latest_txt)}</div></div>'
        '<div class="lead"><div class="lead-label">Local inference</div>'
        f'<div class="lead-value">{html.escape(f_pct(local_pct))}</div>'
        f'<div class="lead-sub">{local:,} on Qwen</div></div>'
        '<div class="lead"><div class="lead-label">Measured GPU energy</div>'
        f'<div class="lead-value">{html.escape(f_sig(energy, " Wh"))}</div>'
        f'<div class="lead-sub">{measured:,} measurements</div></div>'
        '</div>'
        '<section class="panel chart-panel">'
        '<div class="panel-head"><div><div class="eyebrow">01 / signal over time</div>'
        '<h2 class="panel-title">Requests by model, <em>over time</em></h2></div>'
        f'<div class="panel-note">{html.escape("hourly" if bucket_fmt == "%H:%M" else "daily")} buckets &middot; latest {len(buckets) if buckets is not None else 0}</div></div>'
        '<div class="chart-grid" role="img" aria-label="Stacked request counts by local and cloud model over recent time buckets">'
        '<span class="gridline g1" aria-hidden="true"></span>'
        '<span class="gridline g2" aria-hidden="true"></span>'
        '<span class="gridline g3" aria-hidden="true"></span>'
        f'<div class="bars">{bars_html}</div></div>'
        f'<div class="chart-axis"><span>{html.escape(axis[0])}</span>'
        f'<span>{html.escape(axis[1])}</span><span>{html.escape(axis[2])}</span></div>'
        '<div class="legend"><span><i style="background:var(--moss)"></i>Local Qwen</span>'
        '<span><i style="background:var(--lavender)"></i>Cloud Gemini</span></div>'
        '</section></div>'
        '<aside class="side">'
        '<section class="dark-panel"><div class="eyebrow">Routing split / all requests</div>'
        f'<div class="dark-value">{html.escape(f_pct(local_pct))}<small> local</small></div>'
        f'<div class="dark-copy">{local:,} of {known:,} routed requests served locally. '
        f'Cloud decisions: {cloud:,}.</div>'
        f'<div class="split">{split_html}</div></section>'
        '<section class="panel flow-panel"><div class="eyebrow">Request journey</div>'
        f'<div style="margin-top:10px">{flow_html}</div></section>'
        '</aside></div>'
    )


def page_header(title: str, subtitle: str) -> None:
    nav = st.session_state.get("nav_page", PAGES[0])
    idx = PAGES.index(nav) + 1
    slug = PAGE_SLUGS.get(nav, "")
    # Command center embeds the Playground; the other six views are read-only.
    meta = "interactive · live" if nav == PAGES[0] else "read-only · local"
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
    return {
        "state": "online",
        "model": str(data.get("model") or "N/A"),
        "co2e": bool(data.get("co2e_intensity_configured")),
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
    """Show the facts a judge needs before pressing Run."""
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

    factor = str(get_setting("CARBON_CASCADE_GRID_INTENSITY", use_secrets=False) or "").strip()
    try:
        factor_txt = f"{float(factor):g} g/kWh" if factor and health["co2e"] else "N/A"
    except ValueError:
        factor_txt = "N/A"
    cache_stats = prompt_cache.stats()
    cache_txt = (
        f"Encrypted · {cache_stats['hits']:,} hits" if cache_stats["enabled"] else "Disabled"
    )
    gemini_txt = "Ready" if gemini_ready() else "Not set"
    if gemini_ready() and _gemini_daily_cap() > 0:
        remaining = _gemini_remaining()
        gemini_txt += f" · {remaining} left" if remaining is not None else " · cap unavailable"
    items = [
        ("Local worker", f'<i class="status-dot{dot}"></i>{label}'),
        ("Model", html.escape(health["model"])),
        ("CO₂e factor", factor_txt),
        ("Prompt cache", html.escape(cache_txt)),
        ("Gemini", html.escape(gemini_txt)),
        ("Storage", html.escape("Encrypted" if data_protection.secret() else "Plaintext")),
    ]
    cells = "".join(
        f'<div class="status-item"><span>{html.escape(name)}</span><b>{value}</b></div>'
        for name, value in items
    )
    st.html(f'<div class="status-grid" aria-label="Live system status">{cells}</div>')
    st.caption(
        "CO₂e factor is an assumption set by CARBON_CASCADE_GRID_INTENSITY and stored "
        "with each row; it is not a direct measurement."
    )


def judge_path() -> None:
    """A short, honest path through the app for first-time visitors and judges."""
    st.html(
        '<div class="judge-card">'
        '<div class="judge-copy"><div class="eyebrow">60-second demo</div>'
        '<h2>One prompt. One real measurement.</h2>'
        '<p>Run the Playground below in Local Qwen mode, then check the recorded '
        'provider, GPU energy, CO₂e and grid factor. Cloud Gemini stays optional.</p>'
        '</div>'
        '<div class="judge-steps">'
        '<div class="judge-step"><i>01</i><span>Choose Local Qwen and enter a question.</span></div>'
        '<div class="judge-step"><i>02</i><span>Click <b>Run my prompt</b>.</span></div>'
        '<div class="judge-step"><i>03</i><span>Open Benchmark analysis for median, '
        'p95 and sample size.</span></div>'
        '</div></div>'
    )


def footer() -> None:
    st.markdown(
        '<footer class="site-footer"><div class="foot-top">'
        '<div class="foot-brand">'
        '<span class="foot-mark">CC</span>'
        '<div><b>CARBON CASCADE</b>'
        '<p>Carbon-aware AI inference routing. Local-first, Gemini-aware; cloud calls are optional.</p>'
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


def bar_or_na(labels, values, title: str, fmt, colors=None, height: int = 300) -> None:
    """Bar chart that says N/A instead of drawing zero-height bars for missing data."""
    vals = list(values)
    if all(pd.isna(v) for v in vals):
        note(f"<b>{title}</b><br>N/A - no data recorded for this metric.")
        return
    colors = colors or CHART_COLORS[: len(vals)]
    fig = go.Figure(
        go.Bar(
            x=list(labels),
            y=[None if pd.isna(v) else v for v in vals],
            marker_color=colors,
            text=[fmt(v) for v in vals],
            textposition="outside",
            cliponaxis=False,
        )
    )
    show_chart(style_fig(fig, height, title), alt=title)


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #

PLAYGROUND_MAX_PROMPT = 4000
PLAYGROUND_MAX_RUNS = 10
PLAYGROUND_WINDOW = 600
PLAYGROUND_MIN_INTERVAL = 2.0


def _playground_allowed() -> tuple[bool, str]:
    """Session-level rate limit for model calls (protects API spend)."""
    now = time.time()
    runs = [t for t in st.session_state.get("playground_runs", []) if now - t < PLAYGROUND_WINDOW]
    st.session_state["playground_runs"] = runs
    if runs and now - runs[-1] < PLAYGROUND_MIN_INTERVAL:
        return False, "Please wait a couple of seconds before running another prompt."
    if len(runs) >= PLAYGROUND_MAX_RUNS:
        return False, "You have reached the limit of 10 runs per 10 minutes. Try again later."
    return True, ""


def _finalize_manual_run(prompt: str, result: dict, routing_reason: str, *, fallback: bool = False) -> dict:
    """Shared quality check, classification and logging for manual Playground modes."""
    from evaluator import check_quality
    from router import classify_prompt, log_result

    passed, quality_reason = check_quality(prompt, result.get("answer", ""))
    result.update({
        "complexity": classify_prompt(prompt),
        "escalated": False,
        "quality_check": "Pass" if passed else "Fail",
        "routing_reason": routing_reason,
        "request_status": "completed_with_fallback" if fallback else "completed",
        "error_message": "Local worker unavailable; see server log." if fallback else None,
        "quality_reason": quality_reason,
    })
    return log_result(result, prompt)


def _cached_playground_result(prompt: str, mode: str) -> dict | None:
    """Return a logged cache-hit result, or None when no cached answer exists."""
    cached = prompt_cache.get(prompt, mode)
    if cached is None:
        return None
    result = dict(cached)
    result.update({
        "provider": "Prompt cache",
        "latency_ms": 0.01,
        "energy_wh": None,
        "co2e_g": None,
        "measurement_method": "Exact prompt cache",
        "routing_reason": (
            "Exact prompt cache hit; original answer from "
            f"{cached.get('provider') or 'a previous run'}."
        ),
        "request_status": "cache_hit",
        "error_message": None,
    })
    from router import log_result
    return log_result(result, prompt)


def _json_value(value):
    """JSON-safe display value; missing measurements stay an explicit N/A."""
    if value is None:
        return "N/A"
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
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


def page_playground(embedded: bool = False) -> None:
    """Interactive inference workspace; free local routing with archived Gemini info."""
    if embedded:
        section(
            "Try Carbon Cascade",
            "Your AI workspace — ask a question, choose how it is processed, and explore the result.",
        )
    else:
        page_header(
            "Playground",
            "Try automatic routing, local Qwen, or cloud Gemini. Each completed run is recorded "
            "through the existing routing logger. Cloud Gemini is optional.",
        )
        section("Your AI workspace", "Ask a question and see how Carbon Cascade handles it.")

    # Friendly introduction and clear explanation of the three original modes.
    with st.container(border=True):
        st.markdown("### What would you like to explore?")
        st.write(
            "Type a question below. Carbon Cascade will send it to an AI model and show "
            "you the response alongside the performance measurements that are available."
        )
        st.caption("Free by default. Cloud Gemini is optional and can spend credits when selected.")
        st.caption(
            "Cloud Gemini sends your prompt to the configured Gemini model. Energy and CO₂e "
            "are never measured for cloud calls and stay N/A."
        )
        mode_cards = st.columns(3)
        with mode_cards[0]:
            st.markdown("**⚡ Auto routing**")
            st.caption("Carbon Cascade chooses a model using its routing and quality-check logic.")
        with mode_cards[1]:
            st.markdown("**💻 Local Qwen**")
            st.caption("Runs Qwen on your connected local worker. Your computer must be on.")
        with mode_cards[2]:
            st.markdown("**☁️ Cloud Gemini**")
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
        for col, (label, example) in zip(example_cols, examples):
            with col:
                if st.button(label, key=f"playground_example_{label}", use_container_width=True):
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
        run_clicked = st.button(
            "Run my prompt  →",
            type="primary",
            key="playground_run",
            use_container_width=True,
        )

    if run_clicked:
        allowed, limit_reason = _playground_allowed()
        clean_prompt = prompt.strip()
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
                        elif mode == "Cloud Gemini":
                            from providers import run_gemini
                            result = run_gemini(clean_prompt)
                            result = _finalize_manual_run(
                                clean_prompt, result, "Manual Playground selection: Cloud Gemini"
                            )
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
            if result.get("error_message"):
                st.caption("A provider error was recorded for this run. Details are in the server log.")
            if result.get("quality_reason"):
                st.caption(f"Quality detail: {result['quality_reason']}")
            render_run_receipt(previous["prompt"], previous["mode"], result)


def page_overview(df: pd.DataFrame) -> None:
    # The Playground is open to every signed-in account; runs are rate-limited.
    page_playground(embedded=True)

    n = len(df)
    lat = inference_latency(df)
    lat_avg = lat.mean() if len(lat) else np.nan
    lat_med = lat.median() if len(lat) else np.nan
    lat_p95 = lat.quantile(0.95) if len(lat) else np.nan
    co2e = df["co2e_g"].sum(min_count=1)
    evaluated = int(df["quality_n"].isin(["Pass", "Fail"]).sum())
    pass_rate = int((df["quality_n"] == "Pass").sum()) / evaluated * 100 if evaluated else np.nan
    escalations = int(df["escalated_b"].sum())
    logged_cache_hits = int(df["is_cache"].sum()) if "is_cache" in df else 0
    cache_stats = prompt_cache.stats()

    section("Summary signals", "Derived only from recorded values; missing measurements stay N/A.")
    kpi_row([
        kpi("Median inference latency", f_num(lat_med, 0, " ms"),
            f"avg {f_num(lat_avg, 0, ' ms')} · p95 {f_num(lat_p95, 0, ' ms')} · {len(lat):,} calls",
            "cyan", trend_label(df, lambda d: inference_latency(d).median())),
        kpi("Quality pass rate", f_pct(pass_rate), f"{evaluated:,} evaluated", "green"),
        kpi("Recorded CO₂e", f_sig(co2e, " g"),
            f"{int(df['co2e_g'].notna().sum()):,} of {n:,} requests recorded", "amber"),
        kpi("Exact cache hits", f_int(logged_cache_hits),
            f"{cache_stats['entries']:,} cached answers · {cache_stats['hits']:,} lookups" if cache_stats["enabled"]
            else "cache disabled", "blue"),
        kpi("Escalations", f_int(escalations), "after a failed check or error", "blue"),
    ])

    sf.coverage_bars(df)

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

    if df["ts"].notna().any():
        d = df.dropna(subset=["ts"]).copy()
        d["bucket"] = time_bucket(d)
        c1, c2 = st.columns([2, 1])
        with c1:
            section("Requests over time", "Stacked by the model that handled the request.")
            g = d.groupby(["bucket", "tier"]).size().reset_index(name="requests")
            fig = px.bar(g, x="bucket", y="requests", color="tier", color_discrete_map=TIER_COLORS)
            fig.update_layout(barmode="stack", xaxis_title=None, yaxis_title="Requests")
            show_chart(style_fig(fig, 340), alt="Requests over time, stacked by model")
        with c2:
            section("Where inference ran")
            counts = df["tier"].value_counts().reindex([LOCAL, CLOUD, UNKNOWN]).dropna()
            total = int(counts.sum())
            share_rows = []
            for tier, n in counts.items():
                pct = n / total * 100 if total else np.nan
                kind = "local" if tier == LOCAL else "cloud" if tier == CLOUD else "other"
                share_rows.append(
                    f'<div class="share-row"><span>{html.escape(str(tier))}</span>'
                    f'<div class="share-bar"><i class="{kind}" '
                    f'style="width:{0 if pd.isna(pct) else pct:.1f}%"></i></div>'
                    f'<b>{f_pct(pct)}</b></div>'
                )
            st.markdown(
                '<div class="share-panel">' + "".join(share_rows) + "</div>",
                unsafe_allow_html=True,
            )

        section("Latency over time", "Median latency of real inference calls per time bucket.")
        ok = d.copy()
        ok["real_latency"] = inference_latency(ok)
        ok = ok[ok["real_latency"].notna()]
        if ok.empty:
            empty_state("No real inference latency values have been recorded yet.")
        else:
            g = ok.groupby(["bucket", "tier"])["real_latency"].median().reset_index()
            fig = px.line(g, x="bucket", y="real_latency", color="tier", markers=True,
                          color_discrete_map=TIER_COLORS)
            fig.update_layout(xaxis_title=None, yaxis_title="Latency (ms)")
            show_chart(style_fig(fig, 320), alt="Median inference latency over time by model")
    else:
        note("Timestamps are missing or unreadable, so time-series charts are hidden.", "warn")

    methodology_note()


def routing_flow(df: pd.DataFrame) -> str:
    cnt = lambda mask: f"{int(mask.sum()):,}"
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
    return '<div class="flow">' + "".join(parts) + "</div>"


def routing_sankey(df: pd.DataFrame) -> go.Figure:
    d = df.copy()
    d["a"] = "Prompt: " + d["complexity_n"]
    d["b"] = "Route: " + d["tier"]
    d["o"] = "Result: " + pd.Series(
        np.select(
            [d["status_n"] == FAILED_STATUS, d["escalated_b"], d["status_n"] == "Fallback"],
            ["Failed", "Escalated to Gemini", "Fallback used"],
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
        return {"Failed": C["red"], "Escalated to Gemini": C["amber"],
                "Fallback used": C["amber"]}.get(name[8:], C["green"])

    fig = go.Figure(go.Sankey(
        arrangement="snap",
        node=dict(label=nodes, color=[color(n) for n in nodes], pad=18, thickness=16,
                  line=dict(color=C["bg"], width=1)),
        link=dict(source=[idx[s] for s in links["s"]], target=[idx[t] for t in links["t"]],
                  value=list(links["v"]), color=[rgba(color(s), 0.35) for s in links["s"]]),
    ))
    return style_fig(fig, 420)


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

    c1, c2 = st.columns(2)
    with c1:
        section("Complexity by destination")
        g = df.groupby(["complexity_n", "tier"]).size().reset_index(name="requests")
        fig = px.bar(g, x="complexity_n", y="requests", color="tier", barmode="group",
                     color_discrete_map=TIER_COLORS,
                     category_orders={"complexity_n": COMPLEXITY_ORDER})
        fig.update_layout(xaxis_title=None, yaxis_title="Requests")
        show_chart(style_fig(fig, 340), alt="Complexity counts by destination")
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

    section("Side by side")
    show_table(metrics_table(groups), hide_index=False, alt="Local and cloud model comparison")

    names = list(groups)
    colors = [TIER_COLORS[n] for n in names]
    c1, c2 = st.columns(2)
    with c1:
        bar_or_na(names, [groups[n]["avg_latency"] for n in names], "Average latency (ms)",
                  lambda v: f_num(v, 0), colors)
    with c2:
        bar_or_na(names, [groups[n]["energy_avg"] for n in names],
                  "GPU energy per request (Wh, measured only)", f_sig, colors)
    c3, c4 = st.columns(2)
    with c3:
        bar_or_na(names, [groups[n]["requests"] for n in names], "Requests handled", f_int, colors)
    with c4:
        bar_or_na(names, [groups[n]["failure_rate"] for n in names], "Failure rate (%)", f_pct, colors)

    c5, c6 = st.columns(2)
    with c5:
        fig = go.Figure([
            go.Bar(name="Passed", x=names, y=[groups[n]["q_pass"] for n in names], marker_color=C["green"]),
            go.Bar(name="Failed", x=names, y=[groups[n]["q_fail"] for n in names], marker_color=C["red"]),
            go.Bar(name="Not evaluated", x=names, y=[groups[n]["q_na"] for n in names], marker_color=C["grey"]),
        ])
        fig.update_layout(barmode="stack", yaxis_title="Requests")
        show_chart(style_fig(fig, 320, "Quality-check results"))
    with c6:
        lat = df[(df["status_n"] != FAILED_STATUS) & df["latency_ms"].notna() & df["tier"].isin(names)]
        if lat.empty:
            note("<b>Latency distribution</b><br>N/A - no latency values recorded.")
        else:
            fig = px.box(lat, x="tier", y="latency_ms", color="tier", color_discrete_map=TIER_COLORS)
            fig.update_layout(showlegend=False, xaxis_title=None, yaxis_title="ms")
            show_chart(style_fig(fig, 320, "Latency distribution"))
    note("Energy and CO₂e for Gemini appear as N/A because cloud energy is neither measured nor estimated here.")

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

    f1, f2, f3, f4 = st.columns(4)
    providers = f1.multiselect("Destination", sorted(df["tier"].unique()), default=sorted(df["tier"].unique()))
    complexities = f2.multiselect("Complexity", [c for c in COMPLEXITY_ORDER if c in set(df["complexity_n"])],
                                  default=[c for c in COMPLEXITY_ORDER if c in set(df["complexity_n"])])
    statuses = f3.multiselect("Request status", sorted(df["status_n"].unique()),
                              default=sorted(df["status_n"].unique()))
    mask = df["tier"].isin(providers) & df["complexity_n"].isin(complexities) & df["status_n"].isin(statuses)

    if df["ts"].notna().any():
        lo, hi = df["ts"].min().date(), df["ts"].max().date()
        rng = f4.date_input("Date range", value=(lo, hi), min_value=lo, max_value=hi)
        if isinstance(rng, (tuple, list)) and len(rng) == 2 and (rng[0] > lo or rng[1] < hi):
            day = df["ts"].dt.date
            mask &= (day >= rng[0]) & (day <= rng[1])
    view = df[mask].sort_values(["ts", "row_id"], ascending=False, na_position="last")

    kpi_row([
        kpi("Matching requests", f_int(len(view)), f"of {len(df):,} loaded", "cyan"),
        kpi("Succeeded", f_int(view["status_n"].isin(SUCCESS_STATUSES).sum()), "", "green"),
        kpi("Fallback or escalated", f_int(view["status_n"].isin(["Fallback", "Escalated"]).sum()), "", "amber"),
        kpi("Failed", f_int((view["status_n"] == FAILED_STATUS).sum()), "", "red"),
    ])

    section("Requests", "Successful, fallback or escalated, failed, and unavailable measurements")
    if view.empty:
        empty_state("No requests match these filters.")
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


def page_benchmark(df: pd.DataFrame) -> None:
    page_header("Benchmark analysis", "Gemini-only baseline versus Carbon Cascade routing.")
    if df.empty:
        return empty_state("No requests have been logged.")

    base, cascade = df[df["is_baseline"]], df[~df["is_baseline"]]
    if base.empty:
        note("<b>No Gemini-only baseline found.</b> To compare against a baseline, log those runs into "
             "<code>routing_logs</code> with <code>baseline</code> (or <code>gemini_only</code>) in "
             "<code>routing_reason</code> or <code>measurement_method</code>. Until then, this page "
             "shows Carbon Cascade results only and makes no savings claim.", "warn")
    groups = {"Carbon Cascade": group_metrics(cascade)}
    if not base.empty:
        groups = {"Gemini-only baseline": group_metrics(base), **groups}

    proof = groups["Carbon Cascade"]
    energy_rows = int(cascade["energy_wh"].notna().sum()) if not cascade.empty else 0
    co2e_rows = int(cascade["co2e_g"].notna().sum()) if not cascade.empty else 0
    kpi_row([
        kpi("Real inference calls", f_int(proof["latency_n"]),
            "demo, cache, failed and zero-latency rows excluded", "green"),
        kpi("Median latency", f_num(proof["median_latency"], 0, " ms"),
            f"p95 {f_num(proof['p95_latency'], 0, ' ms')}", "cyan"),
        kpi("Energy measured", f_int(energy_rows),
            f"total {f_sig(proof['energy_total'], ' Wh')}", "amber"),
        kpi("CO₂e recorded", f_int(co2e_rows),
            f"total {f_sig(proof['co2e_total'], ' g')}", "blue"),
    ])

    section("Summary")
    show_table(metrics_table(groups), hide_index=False, alt="Benchmark summary metrics")

    names = list(groups)
    colors = [C["blue"], C["green"]][-len(names):]
    c1, c2, c3 = st.columns(3)
    with c1:
        bar_or_na(names, [groups[n]["avg_latency"] for n in names], "Average latency (ms)", lambda v: f_num(v, 0), colors)
    with c2:
        bar_or_na(names, [groups[n]["pass_rate"] for n in names], "Quality pass rate (%)", f_pct, colors)
    with c3:
        bar_or_na(names, [groups[n]["failure_rate"] for n in names], "Failure rate (%)", f_pct, colors)
    c4, c5 = st.columns(2)
    with c4:
        bar_or_na(names, [groups[n]["local_pct"] for n in names], "Requests handled locally (%)", f_pct, colors)
    with c5:
        bar_or_na(names, [groups[n]["energy_avg"] for n in names],
                  "GPU energy per request (Wh, measured only)", f_sig, colors)
    note("A lower cloud share is not a measured energy or carbon saving. Cloud energy is not measured, "
         "so this dashboard reports the share of requests kept local and the GPU energy actually "
         "recorded for them, and stops there.")

    section("Local versus cloud within Carbon Cascade")
    lc = {n: group_metrics(cascade[cascade["tier"] == n]) for n in (LOCAL, CLOUD) if (cascade["tier"] == n).any()}
    if lc:
        show_table(metrics_table(lc), hide_index=False, alt="Local and cloud metrics within Carbon Cascade")
    else:
        empty_state("No Carbon Cascade requests could be matched to Qwen or Gemini.")

    section("Export")
    label = "baseline" if not base.empty else "all available"
    present = [c for c in EXPECTED_COLS if c not in df.attrs.get("missing", [])]
    out = pd.concat([df[df["is_baseline"]].assign(group="Gemini-only baseline"),
                     df[~df["is_baseline"]].assign(group="Carbon Cascade")])[present + ["group"]]
    if not sf.is_admin() and "prompt" in out.columns:
        out = out.drop(columns=["prompt"])
    download_csv(out, "carbon_cascade_benchmark.csv",
                 f"Download benchmark records (CSV, {len(out):,} rows)")
    if base.empty:
        st.caption(f"No baseline rows exist, so the export contains {label} records.")


ARCH_LAYERS = [
    ("User interface", ["Streamlit", "Custom CSS"], "Prompts go in; results and analytics come out."),
    ("Carbon Cascade router", ["Python", "router.py"], "Single entry point for every request."),
    ("Complexity classifier", ["Python", "router.py"], "Labels each prompt simple, moderate or complex."),
    ("Routing engine", ["Python", "router.py"],
     "In the original hybrid design, simple and moderate prompts went local and complex prompts went to Gemini, "
     "with fallback and escalation. This free deployment keeps every prompt local and uses the demo when no "
     "worker is available."),
    ("Qwen local / Gemini cloud", ["Ollama", "Qwen 2.5 1.5B", "Gemini API", "providers.py"],
     "Local GPU inference in the current deployment; the archived cloud tier used the Gemini API for complex "
     "and escalated prompts."),
    ("Quality evaluator", ["Python", "evaluator.py"],
     "Checks local answers. The hybrid design escalated failures to Gemini; this free deployment uses the "
     "demo fallback."),
    ("SQLite database", ["SQLite", "database.py", "gpu_monitor.py", "NVML"],
     "routing_logs stores latency, GPU energy, CO₂e, routing decisions and failures."),
    ("Analytics dashboard", ["Streamlit", "Plotly", "Pandas", "dashboard.py"], "Read-only views over routing_logs."),
]


def page_architecture(df: pd.DataFrame | None) -> None:
    page_header("System architecture", "From prompt to dashboard, and the technology at each layer.")
    parts = []
    for title, tags, text in ARCH_LAYERS:
        tag_html = "".join(f'<span class="tag">{t}</span>' for t in tags)
        parts.append(f'<div class="layer"><h2>{title}</h2><div>{tag_html}<p>{text}</p></div></div>')
    st.markdown("".join(parts), unsafe_allow_html=True)

    section("Design principles")
    note("<ul>"
         "<li>Analytics views only read from <code>routing_logs</code>. The Playground records completed "
         "local or demo runs through the project's existing logger; Gemini cloud runs are archived "
         "analytics and no paid API is called here.</li>"
         "<li>Missing measurements display as N/A rather than 0.</li>"
         "<li>Cloud energy and CO₂e are never invented or derived here.</li>"
         "<li>Benchmark comparisons appear only when Gemini-only baseline records exist.</li></ul>")

    sf.faq_section()

    section("Data health", "Which expected columns exist in the connected database and how complete they are.")
    if df is None or df.empty:
        return empty_state("Connect a database with logged requests to see column coverage.")
    missing = df.attrs.get("missing", [])
    health = pd.DataFrame({
        "Column": EXPECTED_COLS,
        "Present": ["No" if c in missing else "Yes" for c in EXPECTED_COLS],
        "Filled": [("N/A" if c in missing else f"{df[c].notna().mean() * 100:.0f}%") for c in EXPECTED_COLS],
    })
    show_table(health, alt="Database column coverage and completeness")
    if missing:
        note(f"Missing columns: <b>{html.escape(', '.join(missing))}</b>. Dependent metrics show N/A.", "warn")


# --------------------------------------------------------------------------- #
# App shell
# --------------------------------------------------------------------------- #

def current_page() -> str:
    """Read the deep-linked view; fall back to the command center."""
    return PAGE_BY_SLUG.get(st.query_params.get("view", ""), PAGES[0])


def top_nav(page: str, db_path: str, limit: int, repo_url: str) -> None:
    """Sticky editorial navbar. Every link is a deep link carrying the data source."""
    carry = sf.carry_params({"db": db_path, "limit": int(limit)})
    home_query = urlencode({"view": PAGE_SLUGS[PAGES[0]], **carry})
    cta_query = urlencode({"view": PAGE_SLUGS["Live inference logs"], **carry})

    def nav_link(name: str) -> str:
        query = urlencode({"view": PAGE_SLUGS[name], **carry})
        active = name == page
        cls = "nav-item is-active" if active else "nav-item"
        current = ' aria-current="page"' if active else ""
        return (
            f'<a class="{cls}" href="?{query}"{current}>'
            f'<i aria-hidden="true"></i><span>{html.escape(name)}</span></a>'
        )

    links = "".join(nav_link(name) for name in PAGES)
    cta = f'<a class="nav-cta" href="?{cta_query}">Live logs</a>'
    with st.container(key="sitehead"):
        st.html(
            '<header class="site-head">'
            f'<a class="brand" href="?{home_query}" title="Carbon Cascade home">'
            '<span class="brand-mark-frame" aria-hidden="true">CC</span>'
            '<span class="brand-copy">'
            '<span class="brand-title">CARBON CASCADE</span>'
            '<span class="brand-sub">ROUTING TELEMETRY</span>'
            '</span></a>'
            f'<nav class="nav" aria-label="Primary views">'
            '<span class="nav-label" aria-hidden="true">Views</span>'
            f'{links}{cta}</nav>'
            '<details class="mobile-nav">'
            '<summary class="menu-toggle" title="Toggle navigation" aria-label="Navigation menu">'
            '<span class="menu-icon" aria-hidden="true">'
            '<span></span><span></span><span></span></span>'
            '<span class="menu-label" aria-hidden="true"></span>'
            '</summary>'
            '<div class="mobile-panel"><nav class="nav" aria-label="Mobile views">'
            f'{links}{cta}</nav></div>'
            '</details>'
            '<div class="head-status"><i></i><b>LIVE</b> / read-only</div>'
            '<span class="head-action-slot" aria-hidden="true"></span>'
            '</header>'
        )
        with st.container(key="headactions", horizontal=True, vertical_alignment="center"):
            with st.container(key="navsearch"):
                sf.search_popover(carry)
            with st.container(key="navtools"):
                sf.site_tools(carry, repo_url)


def context_strip(db_path: str, df: pd.DataFrame) -> None:
    """One-line context on analytical pages; the full hero stays on the landing page."""
    latest_txt = latest_label(df)
    local, _, known = local_share(df)
    local_pct = local / known * 100 if known else np.nan
    st.html(
        '<div class="context-strip" aria-label="Current data selection">'
        f'<span><i></i><b>{len(df):,}</b> requests</span>'
        f'<span>source <b>{html.escape(Path(db_path).name if db_path else "no source")}</b></span>'
        f'<span>latest <b>{html.escape(latest_txt)}</b></span>'
        f'<span>local <b>{f_pct(local_pct)}</b></span>'
        f'<span>refreshed <b>{sf.refreshed_label()}</b></span>'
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
        st.html('<span class="databar-label">Data source</span>')
        st.html(
            '<div class="db-chip"><i></i><b>SQLITE</b><span>/</span>'
            f'{html.escape(Path(db_path).name if db_path else "no source")}</div>'
        )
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
    limit_default = max(100, min(200_000, limit_default))

    top_nav(page, db_default, limit_default, REPO_URL)
    db_path, limit = data_controls(db_default, limit_default)
    system_status()
    if page == PAGES[0]:
        judge_path()
    if rejected_db:
        st.warning("That database path is not allowed. Use a SQLite file inside the app folder, "
                   "or set CARBON_CASCADE_DB_DIR.")

    df = None
    if not db_path:
        note("<b>No database found.</b> Set the <code>CARBON_CASCADE_DB</code> environment variable or "
             "open <b>Data source</b> above and paste the path to your SQLite file. "
             "It must contain a <code>routing_logs</code> table.", "bad")
    else:
        try:
            with st.spinner("Loading routing logs…"):
                df = prepare(load_logs(db_path, limit, st.session_state["refresh_token"]))
            sf.mark_loaded()
        except FileNotFoundError:
            note(f"<b>Database not found:</b> <code>{html.escape(str(db_path))}</code>. "
                 "Check the path in <b>Data source</b>.", "bad")
        except (LookupError, sqlite3.Error, OSError, ValueError):
            logging.exception("Database read failed")
            note("<b>Could not read the database.</b> Check that the file is a valid SQLite "
                 "database with a <code>routing_logs</code> table.", "bad")

    sf.main_anchor()
    if df is not None:
        if page == "Command center":
            hero(df)
        else:
            context_strip(db_path, df)
    try:
        render_page(page, df)
    except Exception:  # keep the shell alive and show a clear error state
        logging.exception("Render failed for view %s", page)
        sf.error_state("This view could not be rendered",
                       "An unexpected error occurred. Check the server log for details.",
                       retry_key="render_retry")
    sf.back_to_top()
    footer()
    sf.cookie_banner()


def render_page(page: str, df: pd.DataFrame | None) -> None:
    if page == "System architecture":
        return page_architecture(df)
    if df is None:
        return
    if df.empty:
        return empty_state("The routing_logs table has no rows yet. Send a few prompts through the router and refresh.")

    {
        "Command center": page_overview,
        "Routing intelligence": page_routing,
        "Energy analytics": page_energy,
        "Model comparison": page_models,
        "Live inference logs": page_logs,
        "Benchmark analysis": page_benchmark,
    }[page](df)


main()