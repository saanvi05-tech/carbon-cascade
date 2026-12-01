# Carbon Cascade decisions

Short, durable rationale for choices that are easy to question later. Nothing here is a secret.

## Product shape

- **Seven views stay.** Query-param routing (`?view=<slug>`) and read-only analytics over `routing_logs` are the core demo. The Playground is embedded in Command center; the other six views do not mutate analytics data.
- **No image assets.** The site is data-only; visual identity comes from CSS, typography and charts.
- **One startup command.** `START_HERE.bat` delegates to `start_site.ps1`, which checks ports and starts Ollama, the worker and Streamlit. `VERIFY.bat` runs the repo-local checks.
- **Site tools are a hide/show drawer.** Search sits in the top navigation; appearance, contact, account and repository live in a right-side `Site tools` drawer opened from one header button. SQLite source controls stay in their own labelled `Data source` bar so judges are not asked to scan the page for utilities. The header uses a three-part identity row and a separate, full-width views row; actions are grouped as one compact control cluster that cannot cover a link.

## Visual system

- **Forest leads.** Deep forest `#123A31` is the primary surface; Mist porcelain `#F2F5F3` is the canvas. Terra `#C06642`, sky `#46A8E8` and amber `#F0A93C` are semantic accents, not decoration.
- **One type system.** Fira Sans handles UI, Fira Code handles data and metadata, and Instrument Serif handles display headings. The modular scale is 11 / 12 / 13 / 15 / 16 / 17 / 24 / 32 / 46 px.
- **Quiet interactions.** Sky focus rings, short hover transitions, a reduced-motion fallback and vector/CSS icons replace emoji-style structural glyphs. Dark mode mirrors the same hierarchy with forest-derived surfaces.

## Privacy and accounts

- **Open sign-up, two roles.** Anyone can create a viewer account; an admin promotes users. There is no email verification or password reset because this is a local hackathon deployment.
- **Passwords are PBKDF2-HMAC-SHA256 hashes.** A legacy plaintext fallback exists only until a hash is configured; `CARBON_CASCADE_REQUIRE_AUTH=1` fails closed.
- **Session tokens are signed v3 tokens** carrying user id, role, expiry and password version. Role and password state are re-read from the database on every run, so demotion or password change takes effect immediately.
- **Contact, UTM and cached answers are encrypted at rest.** Without `CARBON_CASCADE_SECRET`, writes fail closed. Changing that secret makes existing encrypted data unreadable, so it must be preserved.
- **Viewers see `[private]`** instead of other users' prompt text in logs and exports. Admin-only data-source controls remain hidden from viewers.

## Model routing and honesty

- **Local first.** Auto routing and Local Qwen are free and use the connected Ollama worker. If the worker is unavailable, a clearly labelled built-in demo responder answers.
- **Gemini is explicit.** Cloud Gemini is selectable, requires both `GEMINI_API_KEY` and `GEMINI_MODEL`, and is never called automatically by Auto routing.
- **Cloud energy is estimated, never measured.** Gemini energy and CO₂e stay `N/A` as measurements. A separate published estimate (Google 2025 median, 0.24 Wh, with an explicit ×0.5–×2 sensitivity envelope) is labelled `ESTIMATE` and never mixed with measured values. Missing local measurements also stay `N/A`, never `0`.
- **Grid provenance is explicit.** The worker prefers a live grid reading (UK/GB keyless via NESO; Electricity Maps or WattTime with keys), caches it briefly, and records `grid_source` and `grid_zone` on each row. If no feed is reachable it falls back to `CARBON_CASCADE_GRID_INTENSITY` and labels the reading `STATIC`. The UI always shows which one was used.
- **CO₂e is stored, not recalculated.** The worker multiplies NVML-measured energy by the stored grid factor. It is an estimate, not a direct measurement.
- **Latency means real inference.** Demo, cache, failed and zero-latency rows are excluded. Median and p95 are reported alongside the average.
- **Benchmarks are controlled and separate.** `benchmark.py` runs 200 real local prompts across five classes and stores them in `benchmark_runs`, never `routing_logs`. Means carry bootstrap 95% confidence intervals. Cloud is not benchmarked; the comparison is directional and estimate-based.
- **The Judge card is real WebGL.** Judge mode embeds a WebGL2 perspective scene with an HTML-label overlay and a clear fallback when WebGL2 is unavailable. It uses the same database aggregates as the rest of the page.

## Cost guardrails

- **Cost acknowledgement is per browser session.** Selecting Cloud Gemini shows an explicit checkbox before the first run.
- **Daily cap is persisted.** `CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY` reserves one slot in `gemini_daily_usage` before each cloud call. If the counter cannot be verified, the run is blocked rather than allowed.
- **Cache hits are free.** Exact-prompt cache hits are logged separately, do not consume the Gemini cap, and never count as inference latency or energy.
- **Rate limit remains.** Ten runs per ten minutes per session protects both the local worker and cloud spend.

## Verification and receipts

- **Run receipts contain metadata only.** Each receipt includes the logged request id, timestamp, mode, provider/model, latency, energy, CO₂e, grid factor, quality status and a keyed prompt fingerprint. It excludes prompt text and answer text.
- **JSON download is deliberate.** A judge can inspect a run without opening SQLite or seeing private prompts.
- **Quality reasons are exposed.** The Playground and Live inference logs show why a check passed or failed; reasons are stored in `routing_logs.quality_reason`.
- **Verification is local.** `VERIFY.bat` uses a temporary SQLite database, a test encryption key and stubbed conditions. It never prints environment values or calls a paid API.

## Deliberately not done

- No eighth view, payments, custom domain email, GA4/WhatsApp UI, decorative media, auto-escalation to Gemini, or invented benchmark baselines.
- No commit or push after these changes unless explicitly requested.
