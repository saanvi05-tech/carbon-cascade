
import logging
from datetime import datetime

from config import MAX_PROMPT_CHARS
from evaluator import check_quality
from providers import run_demo, run_local
from database import create_table, save_result

logger = logging.getLogger(__name__)
MAX_ERROR_CHARS = 500


def _safe_error(error) -> str:
    """Keep provider error text short; never persist full tracebacks."""
    return str(error)[:MAX_ERROR_CHARS]


def classify_prompt(prompt):
    text = prompt.lower()
    words = text.split()

    complex_keywords = [
        "debug", "optimize", "derive",
        "prove", "architecture",
        "implement", "algorithm",
        "compare alternatives"
    ]

    if any(word in text for word in complex_keywords):
        return "complex"

    if len(words) > 80:
        return "complex"

    if len(words) > 30:
        return "moderate"

    return "simple"


def log_result(result, prompt):
    result["prompt"] = str(prompt)[:MAX_PROMPT_CHARS]
    result.setdefault("timestamp", datetime.now().isoformat(timespec="seconds"))

    try:
        create_table()
        result["request_id"] = save_result(result)
    except Exception:
        logger.exception("Database write failed")
        result.setdefault("request_id", None)

    return result


def route_prompt(prompt):
    """Route locally, then use the free demo if no worker or valid answer is available."""
    prompt = str(prompt or "").strip()
    if not prompt:
        raise ValueError("Prompt cannot be empty.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt is limited to {MAX_PROMPT_CHARS:,} characters.")

    complexity = classify_prompt(prompt)

    try:
        result = run_local(prompt)
    except Exception as local_error:
        logger.warning("Local worker unavailable: %s", type(local_error).__name__)
        result = run_demo(prompt)
        result.update({
            "complexity": complexity,
            "routing_reason": "Local worker unavailable; free built-in demo responder used.",
            "quality_check": "Pass",
            "quality_reason": "Demo responder used; local worker unavailable.",
            "escalated": False,
            "request_status": "completed_with_fallback",
            "error_message": _safe_error(local_error),
        })
        return log_result(result, prompt)

    passed, reason = check_quality(prompt, result.get("answer", ""))
    if not passed:
        logger.warning("Local response failed quality check: %s", reason)
        demo = run_demo(prompt)
        demo.update({
            "complexity": complexity,
            "routing_reason": "Local response failed quality checks; free demo responder used.",
            "quality_check": "Fail",
            "quality_reason": reason,
            "escalated": False,
            "request_status": "completed_with_fallback",
            "error_message": None,
        })
        return log_result(demo, prompt)

    result.update({
        "complexity": complexity,
        "routing_reason": "Local model passed basic quality checks.",
        "quality_check": "Pass",
        "quality_reason": reason,
        "escalated": False,
        "request_status": "completed",
        "error_message": None,
    })
    return log_result(result, prompt)
