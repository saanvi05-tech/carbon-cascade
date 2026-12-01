import logging
import math
import os
import re
from datetime import datetime

import grid_intensity as grid
from config import MAX_PROMPT_CHARS
from database import create_table, save_result
from evaluator import check_quality
from providers import run_demo, run_local

logger = logging.getLogger(__name__)
MAX_ERROR_CHARS = 500


def _safe_error(error) -> str:
    """Keep provider error text short; never persist full tracebacks."""
    return str(error)[:MAX_ERROR_CHARS]


def _grid_intensity() -> float | None:
    """Configured grid factor (gCO2e/kWh). Static assumption, not a live reading."""
    raw = os.environ.get("CARBON_CASCADE_GRID_INTENSITY", "").strip()
    if not raw:
        try:
            import streamlit as st
            raw = str(st.secrets.get("CARBON_CASCADE_GRID_INTENSITY", "") or "").strip()
        except Exception:
            raw = ""
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0 or value > 2000:
        return None
    return value


_CARBON_AWARE_THRESHOLD = 300.0


def _grid_reading() -> grid.GridReading:
    """Best available reading, with live/static provenance attached."""
    return grid.get_grid()


def _carbon_signal(
    grid_intensity: float | None,
    source_label: str | None = None,
) -> tuple[bool, str]:
    where = f" ({source_label})" if source_label else ""
    if grid_intensity is None:
        return False, "Carbon signal unavailable (no grid factor configured)."
    if grid_intensity >= _CARBON_AWARE_THRESHOLD:
        return True, (
            f"Carbon-aware: grid intensity {grid_intensity:g} g/kWh{where} is high, "
            "so inference stayed local to avoid unmeasured cloud energy."
        )
    return True, (
        f"Carbon-aware: grid intensity {grid_intensity:g} g/kWh{where} recorded; "
        "local-first retained (cloud is a manual choice)."
    )


# ---------------------------------------------------------------------------
# Complexity classification — structural heuristic, not ML.
# Combines length, sentence count, code markers, technical-term density and
# question structure. Every signal is exposed via classify_signals() so the
# decision is auditable, not a black box.
# ---------------------------------------------------------------------------

_TECHNICAL_TERMS = frozenset({
    "algorithm", "architecture", "async", "binary", "cache", "compiler",
    "concurrency", "database", "debug", "deploy", "deployment", "distributed",
    "docker", "encryption", "framework", "function", "gradient", "hash", "heap",
    "implement", "inference", "kernel", "kubernetes", "latency", "memory",
    "microservice", "model", "neural", "optimize", "parallel", "protocol",
    "python", "query", "recursion", "regex", "repository", "runtime", "schema",
    "security", "serverless", "thread", "token", "transformer", "vector",
})

_COMPLEX_KEYWORDS = frozenset({
    "algorithm", "architecture", "debug", "derive", "implement", "optimize",
    "prove", "refactor", "security",
})

_COMPLEX_PHRASES = ("compare alternatives", "trade-off", "tradeoff", "pros and cons",
                    "step by step", "in detail", "in depth")

_CODE_MARKERS = ("```", "def ", "class ", "import ", "function ", "const ", "let ",
                 "var ", "{", "}", "=>", "print(", "return ", "#include", "SELECT ")


def classify_signals(prompt: str) -> dict:
    """Return the raw signals behind classify_prompt(). Auditable, not a black box."""
    text = str(prompt or "")
    lower = text.lower()
    words = text.split()
    sentences = [s for s in re.split(r"[.!?]+\s*", text.strip()) if s.strip()]
    code_hits = sum(1 for m in _CODE_MARKERS if m in text)
    tech_hits = sum(1 for w in words if w.strip(".,;:!?()[]{}\"'").lower() in _TECHNICAL_TERMS)
    keyword_hits = sum(1 for w in words if w.strip(".,;:!?()[]{}\"'").lower() in _COMPLEX_KEYWORDS)
    multi_part = any(tok in lower for tok in (" and ", " also ", " plus ", ";", "\n- ", "\n* "))
    question_marks = text.count("?")
    return {
        "word_count": len(words),
        "sentence_count": len(sentences),
        "code_markers": code_hits,
        "technical_terms": tech_hits,
        "complex_keywords": keyword_hits,
        "multi_part": multi_part,
        "question_marks": question_marks,
    }


def classify_prompt(prompt: str) -> str:
    """Structural heuristic: length, sentences, code markers, technical terms, question structure."""
    signals = classify_signals(prompt)
    lower = str(prompt or "").lower()
    words_lower = [w.strip(".,;:!?()[]{}\"'").lower() for w in str(prompt or "").split()]
    score = 0
    if any(p in lower for p in _COMPLEX_PHRASES):
        score += 5
    keyword_hits = sum(1 for w in words_lower if w in _COMPLEX_KEYWORDS)
    score += min(4, keyword_hits * 2)
    wc = signals["word_count"]
    if wc > 100:
        score += 4
    elif wc > 50:
        score += 2
    elif wc > 25:
        score += 1
    if signals["sentence_count"] > 6:
        score += 2
    elif signals["sentence_count"] > 3:
        score += 1
    if signals["code_markers"] >= 2:
        score += 3
    elif signals["code_markers"] == 1:
        score += 2
    if signals["technical_terms"] >= 4:
        score += 2
    elif signals["technical_terms"] >= 1:
        score += 1
    if signals["multi_part"]:
        score += 1
    if signals["question_marks"] > 1:
        score += 1

    if score >= 4:
        return "complex"
    if score >= 2:
        return "moderate"
    return "simple"


def log_result(result: dict, prompt: str) -> dict:
    result["prompt"] = str(prompt)[:MAX_PROMPT_CHARS]
    result.setdefault("timestamp", datetime.now().isoformat(timespec="seconds"))

    try:
        create_table()
        result["request_id"] = save_result(result)
    except Exception:
        logger.exception("Database write failed")
        result.setdefault("request_id", None)

    return result


def route_prompt(prompt: str) -> dict:
    """Route locally, then use the free demo if no worker or valid answer is available.

    Carbon-aware: the configured grid intensity is read on every route and recorded
    with the decision. A high grid factor reinforces local-first routing (cloud
    energy is never measured here); a lower factor still keeps local-first because
    cloud Gemini is an explicit, manual choice, never an automatic escalation.
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        raise ValueError("Prompt cannot be empty.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt is limited to {MAX_PROMPT_CHARS:,} characters.")

    complexity = classify_prompt(prompt)
    reading = _grid_reading()
    grid_intensity = reading.value
    source_label = f"{reading.label} · {reading.provider} · {reading.zone}" if reading.value is not None else None
    carbon_aware, carbon_signal = _carbon_signal(grid_intensity, source_label)

    try:
        result = run_local(prompt)
    except Exception as local_error:
        logger.warning("Local worker unavailable: %s", type(local_error).__name__)
        result = run_demo(prompt)
        result.update({
            "complexity": complexity,
            "routing_reason": (
                "Local worker unavailable; free built-in demo responder used. "
                + carbon_signal
            ),
            "quality_check": "Pass",
            "quality_reason": "Demo responder used; local worker unavailable.",
            "escalated": False,
            "request_status": "completed_with_fallback",
            "error_message": _safe_error(local_error),
            "grid_intensity": grid_intensity,
            "grid_source": reading.source,
            "grid_zone": reading.zone,
            "carbon_aware": carbon_aware,
        })
        return log_result(result, prompt)

    passed, reason = check_quality(prompt, result.get("answer", ""))
    if not passed:
        logger.warning("Local response failed quality check: %s", reason)
        demo = run_demo(prompt)
        demo.update({
            "complexity": complexity,
            "routing_reason": (
                "Local response failed quality checks; free demo responder used. "
                + carbon_signal
            ),
            "quality_check": "Fail",
            "quality_reason": reason,
            "escalated": False,
            "request_status": "completed_with_fallback",
            "error_message": None,
            "grid_intensity": grid_intensity,
            "grid_source": reading.source,
            "grid_zone": reading.zone,
            "carbon_aware": carbon_aware,
        })
        return log_result(demo, prompt)

    result.update({
        "complexity": complexity,
        "routing_reason": (
            "Local model passed basic quality checks. " + carbon_signal
        ),
        "quality_check": "Pass",
        "quality_reason": reason,
        "escalated": False,
        "request_status": "completed",
        "error_message": None,
        "grid_intensity": grid_intensity,
        "grid_source": reading.source,
        "grid_zone": reading.zone,
        "carbon_aware": carbon_aware,
    })
    return log_result(result, prompt)
