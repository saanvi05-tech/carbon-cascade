
import logging

from providers import run_local, run_gemini
from evaluator import check_quality
from database import create_table, save_result

logger = logging.getLogger(__name__)
MAX_PROMPT_CHARS = 8_000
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

    try:
        create_table()
        save_result(result)
    except Exception:
        logger.exception("Database write failed")

    return result


def failed_result(prompt, complexity, error, latency=0):
    return {
        "answer": "Sorry, both AI providers are currently unavailable.",
        "model": "None",
        "provider": "Unavailable",
        "complexity": complexity,
        "latency_ms": latency,
        "energy_wh": None,
        "co2e_g": None,
        "escalated": False,
        "quality_check": "Not completed",
        "routing_reason": "All available providers failed.",
        "request_status": "failed",
        "error_message": _safe_error(error)
    }


def route_prompt(prompt):
    prompt = str(prompt or "").strip()
    if not prompt:
        raise ValueError("Prompt cannot be empty.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt is limited to {MAX_PROMPT_CHARS:,} characters.")

    complexity = classify_prompt(prompt)

    # COMPLEX PROMPTS: TRY GEMINI FIRST
    if complexity == "complex":
        try:
            result = run_gemini(prompt)

            result["complexity"] = complexity
            result["routing_reason"] = (
                "Cloud model selected for a complex request."
            )
            result["quality_check"] = "Not checked"
            result["escalated"] = False
            result["request_status"] = "completed"

            return log_result(result, prompt)

        except Exception as cloud_error:
            logger.warning("Gemini unavailable: %s", type(cloud_error).__name__)
            logger.info("Falling back to local Qwen")

            try:
                result = run_local(prompt)
                result["complexity"] = complexity
                result["routing_reason"] = (
                    "Gemini unavailable; local Qwen used as backup."
                )
                result["quality_check"] = "Not checked"
                result["escalated"] = False
                result["request_status"] = "completed_with_fallback"
                result["error_message"] = _safe_error(cloud_error)

                return log_result(result, prompt)

            except Exception as local_error:
                result = failed_result(
                    prompt,
                    complexity,
                    f"Gemini: {cloud_error}; Qwen: {local_error}"
                )
                return log_result(result, prompt)

    # SIMPLE / MODERATE PROMPTS: TRY LOCAL QWEN
    try:
        local_result = run_local(prompt)

    except Exception as local_error:
        logger.warning("Local Qwen unavailable: %s", type(local_error).__name__)
        logger.info("Falling back to Gemini")

        try:
            result = run_gemini(prompt)
            result["complexity"] = complexity
            result["routing_reason"] = (
                "Local model unavailable; Gemini fallback used."
            )
            result["quality_check"] = "Local inference failed"
            result["escalated"] = True
            result["request_status"] = "completed_with_fallback"
            result["error_message"] = _safe_error(local_error)

            return log_result(result, prompt)

        except Exception as cloud_error:
            result = failed_result(
                prompt,
                complexity,
                f"Qwen: {local_error}; Gemini: {cloud_error}"
            )
            return log_result(result, prompt)

    # CHECK LOCAL RESPONSE QUALITY
    passed, reason = check_quality(
        prompt, local_result["answer"]
    )

    if passed:
        local_result["complexity"] = complexity
        local_result["routing_reason"] = (
            "Local model passed basic quality checks."
        )
        local_result["quality_check"] = reason
        local_result["escalated"] = False
        local_result["request_status"] = "completed"

        return log_result(local_result, prompt)

    # LOCAL QUALITY CHECK FAILED: TRY GEMINI
    try:
        cloud_result = run_gemini(prompt)

        cloud_result["complexity"] = complexity
        cloud_result["routing_reason"] = (
            "Local response failed quality checks; "
            "Gemini escalation used."
        )
        cloud_result["quality_check"] = reason
        cloud_result["escalated"] = True
        cloud_result["request_status"] = "completed_with_fallback"

        cloud_result["latency_ms"] += local_result["latency_ms"]

        return log_result(cloud_result, prompt)

    except Exception as cloud_error:
        # Preserve the Qwen response if Gemini is unavailable.
        local_result["complexity"] = complexity
        local_result["routing_reason"] = (
            "Local response failed quality checks; "
            "Gemini was unavailable. Preserved local response."
        )
        local_result["quality_check"] = reason
        local_result["escalated"] = True
        local_result["request_status"] = "completed_with_fallback"
        local_result["error_message"] = _safe_error(cloud_error)

        return log_result(local_result, prompt)
