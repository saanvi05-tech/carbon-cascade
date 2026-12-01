"""Shared constants for the Carbon Cascade dashboard."""

from __future__ import annotations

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
    "Judge mode",
    "Command center",
    "Routing intelligence",
    "Energy analytics",
    "Model comparison",
    "Live inference logs",
    "System architecture",
]
PAGE_SLUGS = {
    "Judge mode": "judge-mode",
    "Command center": "command-center",
    "Routing intelligence": "routing-intelligence",
    "Energy analytics": "energy-analytics",
    "Model comparison": "model-comparison",
    "Live inference logs": "live-inference-logs",
    "System architecture": "system-architecture",
}
PAGE_BY_SLUG = {v: k for k, v in PAGE_SLUGS.items()}
PROOF_PAGES = (
    "Routing intelligence", "Energy analytics", "Model comparison",
)
NAV_LABELS = {"Live inference logs": "Logs", "System architecture": "Architecture"}

METHODOLOGY = [
    "GPU energy comes from NVML power sampling during the monitoring window. "
    "It includes everything the GPU did in that window (display output, other "
    "processes), so it is an upper bound on what the model itself used.",
    "Cloud (Gemini) energy is not measured on this machine. A published external "
    "estimate is shown separately and labelled ESTIMATE; it is never mixed with "
    "measured values.",
    "CO₂e is displayed exactly as recorded in the database. This dashboard does "
    "not calculate or infer it, and totals are partial when some rows have no value.",
    "The local worker computes CO₂e from measured NVML energy and the grid factor "
    "stored with each row. That factor is labelled LIVE or STATIC, with provider and "
    "zone; it is an estimate, not a direct measurement. Without a factor CO₂e stays N/A.",
    "The controlled local benchmark runs the same model many times and reports "
    "bootstrap 95% confidence intervals. It covers local inference only; cloud is "
    "an external estimate, not a benchmarked comparison.",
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

