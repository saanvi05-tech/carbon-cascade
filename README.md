# Carbon Cascade

**Local-first AI routing with measured GPU energy, honest CO₂e estimation, and optional cloud escalation.**

Carbon Cascade is a Streamlit site with seven views. It reads a SQLite `routing_logs` table and lets signed-in visitors run prompts through a local Ollama/Qwen worker. Gemini is available as an explicit opt-in mode; it is never called automatically.

## Quick start (Windows)

Double-click **`START_HERE.bat`**.

It starts:

1. Ollama, if it is not already running, and pulls `qwen2.5:1.5b` on first use
2. the local inference worker on `http://127.0.0.1:8000`
3. the site on `http://localhost:8501`

Then open <http://localhost:8501>.

Install [Ollama](https://ollama.com) first. If a port is already in use, stop the existing process instead of starting a second copy.

## 60-second demo

1. On **Command center**, check the live status strip. The local worker should say **Online**.
2. In the Playground, choose **Local Qwen**.
3. Enter a question and click **Run my prompt**.
4. Read the result: provider, model, latency, GPU energy, CO₂e and grid factor.
5. Open **Run receipt** under the response and download the JSON proof (no prompt or answer text).
6. Open **Benchmark analysis** for median, p95, sample size and methodology.

If the worker is offline, the site clearly says the free demo responder answered. Demo answers are excluded from real-inference metrics and never produce energy or CO₂e measurements.

## What makes this project defensible

| Claim | What the site does |
| --- | --- |
| Local-first | Local Qwen runs through Ollama; prompts stay on the machine. |
| Honest measurement | Missing values render as `N/A`, never `0`. |
| Real CO₂e | The worker estimates CO₂e from NVML energy and a configured grid factor, and stores the factor on the row. |
| Privacy | Viewers see `[private]` instead of other users' prompt text. Contact and UTM data are encrypted at rest. |
| Cost control | Gemini is opt-in, gated by configuration, requires a cost acknowledgement, and supports a persisted daily run cap. It remains N/A for energy and CO₂e. |
| Reproducible | Real-inference metrics exclude demo, cache, failed and zero-latency rows; each run has a downloadable JSON receipt. |

## Measurement rules

- GPU energy comes from NVML power sampling during the inference window. It includes all GPU activity in that window, so it is an upper bound for the model itself.
- CO₂e is computed in the worker as `energy_wh / 1000 × CARBON_CASCADE_GRID_INTENSITY`. It is an estimate based on the chosen grid factor, not a direct measurement.
- The dashboard never recalculates CO₂e. It displays exactly what is stored, or `N/A`.
- Cloud Gemini energy and CO₂e are never measured or estimated.
- Exact-prompt cache hits are logged separately and do not count as inference.

## Configuration

Copy `.env.example` to `.env` and edit only what you need. The app fails closed when authentication or encryption is configured but missing.

| Setting | Purpose |
| --- | --- |
| `LOCAL_WORKER_URL` | Worker endpoint, normally `http://127.0.0.1:8000`. |
| `CARBON_WORKER_TOKEN` | Long random token shared by the site and worker. |
| `CARBON_CASCADE_GRID_INTENSITY` | Optional gCO₂e/kWh factor used by the worker. Unset means CO₂e stays `N/A`. |
| `CARBON_CASCADE_SECRET` | Encryption key for contact/UTM data and cached answers. Do not change it after data is written. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional Cloud Gemini mode. Can spend credits. |
| `CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY` | Optional persisted cap on Gemini model calls. Cache hits do not count. |
| `CARBON_CASCADE_GA4_ID` | Optional GA4 measurement ID; loads only after cookie consent. |

Never commit `.env`, `.admin-password.txt`, `.db` files, or other local data.

## Views

1. Command center (Playground + overview)
2. Routing intelligence
3. Energy analytics
4. Model comparison
5. Live inference logs
6. Benchmark analysis
7. System architecture

Deep links use `?view=<slug>`. The same query string carries the selected database and row limit where allowed.

## Verification

Double-click **`VERIFY.bat`** (or run `venv\Scripts\python.exe verify_project.py`) for a repo-local check of routing, privacy, Gemini gating, receipts, cache isolation, seven views, syntax and dependencies. It prints only pass/fail labels; it never prints secrets or `.env` values.

The deeper Streamlit `AppTest` suites cover accounts, viewer access, backups, HTTP exposure and CO₂e calculation. Run them from the project folder with the project virtual environment before presenting.

See `DECISIONS.md` for the design trade-offs and `DEPLOYMENT.md` for hosting, HTTPS, search indexing and backup notes.
