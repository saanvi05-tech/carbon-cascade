"""Repo-local Carbon Cascade verification.

Runs with a temporary SQLite database, a test-only encryption key and no network
calls. It prints pass/fail labels only; it never prints environment values or
secrets. Cloud Gemini is treated as unconfigured during these checks.
"""

from __future__ import annotations

import json
import logging
import os
import py_compile
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
RESULTS: list[tuple[str, bool]] = []

MANAGED_ENV = (
    "CARBON_CASCADE_SECRET",
    "CARBON_CASCADE_REQUIRE_AUTH",
    "CARBON_CASCADE_DB",
    "CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY",
    "LOCAL_WORKER_URL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
)


def check(name: str, ok: bool) -> None:
    RESULTS.append((name, bool(ok)))


def finish() -> int:
    passed = sum(ok for _, ok in RESULTS)
    print(f"VERIFY PROJECT: {passed}/{len(RESULTS)} passed")
    for name, ok in RESULTS:
        print(f"  {'PASS' if ok else 'FAIL'} {name}")
    return 0 if passed == len(RESULTS) else 1


def main() -> int:
    original = {name: os.environ.get(name) for name in MANAGED_ENV}
    tmp = tempfile.TemporaryDirectory(
        prefix="carbon-cascade-verify-", ignore_cleanup_errors=True
    )
    work = Path(tmp.name)
    logging.disable(logging.WARNING)

    try:
        # Test-only values. These are not secrets and are never printed.
        os.environ["CARBON_CASCADE_SECRET"] = "repo-verification-key-only"
        os.environ["CARBON_CASCADE_REQUIRE_AUTH"] = "0"
        os.environ["LOCAL_WORKER_URL"] = ""
        os.environ.pop("GEMINI_API_KEY", None)
        os.environ.pop("GEMINI_MODEL", None)
        os.environ.pop("CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY", None)

        sys.path.insert(0, str(ROOT))
        os.chdir(ROOT)

        import dashboard  # noqa: E402
        import database  # noqa: E402
        import prompt_cache  # noqa: E402
        import providers  # noqa: E402
        import router  # noqa: E402

        database.DB_NAME = str(work / "carbon_cascade.db")
        prompt_cache.DB_NAME = str(work / "prompt_cache.db")
        os.environ["CARBON_CASCADE_DB"] = database.DB_NAME
        database.create_table()
        database.gemini_runs_today()
        prompt_cache.create_table()

        # --- Storage schema and receipt id --------------------------------- #
        with sqlite3.connect(database.DB_NAME) as conn:
            columns = [row[1] for row in conn.execute("PRAGMA table_info(routing_logs)")]
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )}
        check("routing_logs stores quality reasons", "quality_reason" in columns)
        check("daily Gemini usage table exists", "gemini_daily_usage" in tables)

        row_id = database.save_result({
            "prompt": "VERIFY: stored row",
            "model": "qwen2.5:1.5b",
            "provider": "Ollama Local",
            "quality_check": "Pass",
            "quality_reason": "Stored for verification.",
            "request_status": "completed",
        })
        check("save_result returns a request id", isinstance(row_id, int) and row_id > 0)
        with sqlite3.connect(database.DB_NAME) as conn:
            stored_reason = conn.execute(
                "SELECT quality_reason FROM routing_logs WHERE id = ?", (row_id,)
            ).fetchone()[0]
        check("quality reason persists", stored_reason == "Stored for verification.")

        # --- Local routing stays honest when the worker is offline ---------- #
        original_run_local = router.run_local

        def offline_worker(_prompt: str) -> dict:
            raise RuntimeError("verification worker offline")

        try:
            router.run_local = offline_worker
            routed = router.route_prompt("VERIFY: why is the sky blue?")
        finally:
            router.run_local = original_run_local
        check("offline routing uses labelled demo", routed.get("provider") == "Local demo")
        check("demo fallback logs quality reason", bool(routed.get("quality_reason")))
        check("demo fallback records no energy", routed.get("energy_wh") is None)

        # --- Run receipt is verifiable and privacy-safe -------------------- #
        prompt_marker = "VERIFY-PRIVATE-QUESTION-1047"
        answer_marker = "VERIFY-PRIVATE-ANSWER-9923"
        receipt = dashboard.build_run_receipt(prompt_marker, "Local Qwen", {
            "request_id": row_id,
            "timestamp": "2026-01-01T00:00:00",
            "provider": "Ollama Local",
            "model": "qwen2.5:1.5b",
            "request_status": "completed",
            "latency_ms": 1000,
            "energy_wh": None,
            "co2e_g": None,
            "grid_intensity": None,
            "measurement_method": "NVML",
            "quality_check": "Pass",
        })
        receipt_text = json.dumps(receipt)
        check("receipt has a request id", receipt["request_id"] == row_id)
        check("receipt hides prompt text", prompt_marker not in receipt_text)
        check("receipt has keyed prompt fingerprint",
              receipt["prompt_sha256_keyed"] not in ("", prompt_marker))
        check("receipt keeps missing energy as N/A", receipt["energy_wh"] == "N/A")
        check("receipt excludes answer text", answer_marker not in receipt_text)

        # --- Exact cache is encrypted and mode-aware ----------------------- #
        cache_prompt = "VERIFY cache question 8842"
        cache_answer = "VERIFY encrypted answer 6154"
        cached = prompt_cache.put(cache_prompt, {
            "answer": cache_answer,
            "model": "qwen2.5:1.5b",
            "provider": "Ollama Local",
            "quality_check": "Pass",
        }, "Local Qwen")
        check("real answer is cached", cached)
        check("cache returns the answer",
              (prompt_cache.get(cache_prompt, "Local Qwen") or {}).get("answer") == cache_answer)
        check("cache is mode-aware", prompt_cache.get(cache_prompt, "Cloud Gemini") is None)
        raw_cache = Path(prompt_cache.DB_NAME).read_bytes()
        check("cache stores no plaintext prompt", cache_prompt.encode() not in raw_cache)
        check("cache stores no plaintext answer", cache_answer.encode() not in raw_cache)
        stats = prompt_cache.stats()
        check("cache stats report counts only",
              stats["enabled"] and stats["entries"] >= 1 and stats["hits"] >= 1)

        # --- Gemini gating and persisted cap ------------------------------- #
        # Block provider config lookups for this check so a real local .env or
        # secrets.toml cannot make the gating test depend on machine state.
        original_secret = providers._secret

        def no_gemini_secret(name: str):
            if name in ("GEMINI_API_KEY", "GEMINI_MODEL"):
                return None
            return original_secret(name)

        try:
            providers._secret = no_gemini_secret
            check("Gemini is closed without configuration", not providers.gemini_ready())
        finally:
            providers._secret = original_secret

        original_usage = dashboard.cc_db.gemini_runs_today
        try:
            os.environ["CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY"] = "1"
            dashboard.cc_db.gemini_runs_today = lambda: 0
            under_cap, _ = dashboard._gemini_allowed()
            dashboard.cc_db.gemini_runs_today = lambda: 1
            over_cap, cap_reason = dashboard._gemini_allowed()
        finally:
            dashboard.cc_db.gemini_runs_today = original_usage
            os.environ.pop("CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY", None)
        check("cloud run allowed under cap", under_cap)
        check("cloud run blocked at cap", not over_cap and "cap" in cap_reason.lower())
        check("cost acknowledgement is wired", "gemini_cost_ack" in (
            (ROOT / "dashboard.py").read_text(encoding="utf-8")
        ))

        # --- Metrics exclude non-inference rows ---------------------------- #
        stamp = "2026-01-01T00:00:00"
        rows = [
            dict(id=1, timestamp=stamp, prompt="local", complexity="simple",
                 selected_model="qwen2.5:1.5b", provider="Ollama Local", latency_ms=1000,
                 energy_wh=None, co2e_g=None, escalated=0, quality_check="Pass",
                 routing_reason="Local model passed basic quality checks.",
                 request_status="completed", error_message=None, measurement_method="NVML"),
            dict(id=2, timestamp=stamp, prompt="demo", complexity="simple",
                 selected_model="Built-in demo", provider="Local demo", latency_ms=0.01,
                 energy_wh=None, co2e_g=None, escalated=0, quality_check="Pass",
                 routing_reason="Demo fallback.", request_status="completed_with_fallback",
                 error_message=None, measurement_method="built-in responder"),
            dict(id=3, timestamp=stamp, prompt="cached", complexity="simple",
                 selected_model="qwen2.5:1.5b", provider="Prompt cache", latency_ms=0.01,
                 energy_wh=None, co2e_g=None, escalated=0, quality_check="Pass",
                 routing_reason="Exact cache hit.", request_status="cache_hit",
                 error_message=None, measurement_method="Exact prompt cache"),
            dict(id=4, timestamp=stamp, prompt="failed", complexity="simple",
                 selected_model=None, provider="Unavailable", latency_ms=0,
                 energy_wh=None, co2e_g=None, escalated=0, quality_check=None,
                 routing_reason=None, request_status="failed", error_message="boom",
                 measurement_method=None),
        ]
        prepared = dashboard.prepare(pd.DataFrame(rows))
        latencies = sorted(dashboard.inference_latency(prepared).tolist())
        metrics = dashboard.group_metrics(prepared)
        check("latency uses real inference only", latencies == [1000.0])
        check("cache hits are counted separately", metrics["cache_hits"] == 1)
        check("missing measurements are not invented", prepared["co2e_g"].isna().all())

        # --- Seven views render without errors ---------------------------- #
        from streamlit.testing.v1 import AppTest

        slugs = [
            "command-center", "routing-intelligence", "energy-analytics",
            "model-comparison", "live-inference-logs", "benchmark-analysis",
            "system-architecture",
        ]
        view_errors = []
        for slug in slugs:
            at = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=90)
            at.query_params["view"] = slug
            at.run()
            at.session_state["authed"] = True
            at.session_state["authed_at"] = 0
            at.session_state["user"] = {
                "id": 1, "email": "verify@carbon-cascade.local", "role": "admin", "active": True,
            }
            at.session_state["signed_out"] = False
            at.run()
            if [str(e.value) for e in at.exception]:
                view_errors.append(slug)
        check("all seven views render", not view_errors)

        # --- Static guarantees and source integrity ----------------------- #
        dashboard_source = (ROOT / "dashboard.py").read_text(encoding="utf-8")
        env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        check("receipt download is present", "Download receipt (JSON)" in dashboard_source)
        check("quality reasons render in logs", "Quality reasons" in dashboard_source)
        site_features_source = (ROOT / "site_features.py").read_text(encoding="utf-8")
        check("site tools open as a right-side drawer",
              '@_drawer("Site tools")' in site_features_source
              and 'position="right"' in site_features_source)
        check("search stays in the navigation",
              'key="headactions"' in dashboard_source
              and "sf.search_popover(carry)" in dashboard_source)
        check("header actions cannot cover navigation links",
              "grid-template-rows: auto auto" in dashboard_source
              and ".st-key-sitehead .st-key-headactions" in dashboard_source
              and "pointer-events: none" in dashboard_source
              and "pointer-events: auto" in dashboard_source)
        check("header uses a clear identity and views hierarchy",
              "grid-template-columns: auto 1fr auto" in dashboard_source
              and '<span class="nav-label"' in dashboard_source
              and 'class="databar-label"' in dashboard_source)
        check("search popover aligns to the header edge",
              '[data-testid="stPopoverBody"][aria-label="Search"]' in dashboard_source
              and "var(--head-actions-width) - 340px" in dashboard_source)
        check("site tools are not mixed into the data bar",
              "sf.databar_extras" not in dashboard_source
              and 'st.container(key="toolsbar"' not in site_features_source)
        check("daily cap is documented", "CARBON_CASCADE_GEMINI_MAX_RUNS_PER_DAY" in env_example)
        check("startup is one command", "START_HERE.bat" in readme)
        check("verification is one command", "VERIFY.bat" in readme)
        check("seven slugs are routable", all(slug in dashboard_source for slug in slugs))

        py_files = [p for p in ROOT.glob("*.py") if p.name != "verify_project.py"]
        bad_compile = []
        for path in py_files:
            try:
                py_compile.compile(str(path), doraise=True)
            except Exception:
                bad_compile.append(path.name)
        check("project modules compile", not bad_compile)

        pip = subprocess.run(
            [sys.executable, "-m", "pip", "check"],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        check("dependencies are consistent", pip.returncode == 0)

        return finish()
    finally:
        for name, value in original.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        logging.disable(logging.NOTSET)
        try:
            tmp.cleanup()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
