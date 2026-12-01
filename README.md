# Carbon Cascade

**Local-first AI routing with measured GPU energy, live grid provenance, honest CO₂e, and an explicitly estimated cloud comparison.**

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
6. Open **Model comparison** for the side-by-side latency, energy and quality metrics.

If the worker is offline, the site clearly says the free demo responder answered. Demo answers are excluded from real-inference metrics and never produce energy or CO₂e measurements.

## What makes this project defensible

| Claim | What the site does |
| --- | --- |
| Local-first | Local Qwen runs through Ollama; prompts stay on the machine. |
| Carbon-aware routing | Grid intensity is fetched live when a provider is reachable (UK/GB keyless via NESO; Electricity Maps or WattTime with keys), labelled with provider, zone and time, and recorded with the decision. A high factor reinforces local-first routing; cloud stays a manual choice. |
| Auditable classifier | Multi-signal structural heuristic (length, sentences, code markers, technical terms, question structure). Every signal is shown in the UI. |
| Honest measurement | Missing values render as `N/A`, never `0`. |
| Real CO₂e | The worker estimates CO₂e from NVML energy and the grid factor stored with each row. The factor is labelled LIVE or STATIC, with provider and zone; it is not a direct measurement. |
| Privacy | Viewers see `[private]` instead of other users' prompt text. Contact and UTM data are encrypted at rest. |
| Cost control | Gemini is opt-in, gated by configuration, requires a cost acknowledgement, and supports a persisted daily run cap. Its energy is not measured; a separately labelled external estimate is shown. |
| Reproducible | Real-inference metrics exclude demo, cache, failed and zero-latency rows; each run has a downloadable JSON receipt. |

## Measurement rules

- GPU energy comes from NVML power sampling during the inference window. It includes all GPU activity in that window, so it is an upper bound for the model itself.
- CO₂e is computed in the worker as `energy_wh / 1000 × grid factor`. The factor is a live reading when a provider is reachable, otherwise the configured static fallback; either way it is an assumption, not a direct measurement.
- The dashboard never recalculates CO₂e. It displays exactly what is stored, or `N/A`.
- Cloud Gemini energy is not measured. A published estimate (Google 2025 median, 0.24 Wh per text prompt, with an explicit ×0.5–×2 sensitivity envelope) is shown separately and labelled `ESTIMATE`. It is not a measured Gemini-only baseline.
- The controlled local benchmark records 200 real local runs across five prompt classes in its own `benchmark_runs` table and reports bootstrap 95% confidence intervals. It does not benchmark cloud.
- Exact-prompt cache hits are logged separately and do not count as inference.

## Configuration

Copy `.env.example` to `.env` and edit only what you need. The app fails closed when authentication or encryption is configured but missing.

| Setting | Purpose |
| --- | --- |
| `LOCAL_WORKER_URL` | Worker endpoint, normally `http://127.0.0.1:8000`. |
| `CARBON_WORKER_TOKEN` | Long random token shared by the site and worker. |
| `CARBON_CASCADE_GRID_LIVE` | `1` (default) tries a live provider; `0` forces the static fallback. |
| `CARBON_CASCADE_GRID_ZONE` | Grid zone shown in the UI; default `GB`. |
| `CARBON_CASCADE_GRID_TTL` | Live-reading cache lifetime in seconds; default `900`. |
| `CARBON_CASCADE_GRID_INTENSITY` | Static fallback factor (gCO₂e/kWh), labelled `STATIC`. Unset with no live feed means CO₂e stays `N/A`. |
| `ELECTRICITY_MAPS_TOKEN`, `WATTTIME_USERNAME`, `WATTTIME_PASSWORD`, `WATTTIME_BA` | Optional live grid providers. UK/GB works without a key via NESO. |
| `CARBON_CASCADE_SECRET` | Encryption key for contact/UTM data and cached answers. Do not change it after data is written. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional Cloud Gemini mode. Can spend credits. |
| `CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY` | Optional persisted cap on Gemini model calls. Cache hits do not count. |
| `CARBON_CASCADE_GA4_ID` | Optional GA4 measurement ID; loads only after cookie consent. |

Never commit `.env`, `.admin-password.txt`, `.db` files, or other local data.

## Views

1. Judge mode (one-screen proof + WebGL routing card)
2. Command center (Playground + overview)
3. Routing intelligence
4. Energy analytics
5. Model comparison
6. Live inference logs
7. System architecture

Deep links use `?view=<slug>`. The same query string carries the selected database and row limit where allowed.

## Pre-flight checklist (before judging)

Run through this once, 10 minutes before anyone sees the demo:

1. `ollama serve` is running and `qwen2.5:1.5b` is pulled (`ollama list`).
2. `local_worker.py` is running on `http://127.0.0.1:8000` (open `/health`; `status` must be `online`).
3. `CARBON_CASCADE_GRID_LIVE=1` and `CARBON_CASCADE_GRID_ZONE=GB` are set in `.env`. Check that the status bar says `LIVE`; if the feed is unreachable it says `STATIC` and uses `CARBON_CASCADE_GRID_INTENSITY`.
4. `CARBON_CASCADE_SECRET` is set (otherwise the prompt cache and protected files are disabled).
5. `GEMINI_API_KEY` + `GEMINI_MODEL` are set **only** if you plan to run the A/B race live; otherwise leave them unset so Gemini stays "Not set".
6. Open `http://localhost:8501/?judge=<token>` in a private window and confirm: only Judge mode is in the nav, the token disappears from the URL, and there are no console errors.
7. Confirm the live database row count is unchanged (`verify_project.py` uses a temporary database).
8. Run `VERIFY.bat` — it must print `VERIFY PROJECT: 46/46 passed`.

If step 2 fails, the site still runs but every prompt answers from the demo responder and no GPU energy is measured. The on-screen warning will say so.

Double-click **`VERIFY.bat`** (or run `venv\Scripts\python.exe verify_project.py`) for a repo-local check of routing, privacy, Gemini gating, receipts, cache isolation, seven views, syntax and dependencies. It prints only pass/fail labels; it never prints secrets or `.env` values.

The deeper Streamlit `AppTest` suites cover accounts, viewer access, backups, HTTP exposure and CO₂e calculation. Run them from the project folder with the project virtual environment before presenting.

See `DECISIONS.md` for the design trade-offs and `DEPLOYMENT.md` for hosting, HTTPS, search indexing and backup notes.
