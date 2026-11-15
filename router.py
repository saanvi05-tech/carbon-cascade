
from providers import run_local, run_gemini
from evaluator import check_quality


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

def route_prompt(prompt):
    complexity = classify_prompt(prompt)

    if complexity == "complex":
        result = run_gemini(prompt)
        result["complexity"] = complexity
        result["routing_reason"] = (
            "Cloud model selected for a complex request."
        )
        result["escalated"] = False
        return result

    try:
        local_result = run_local(prompt)
    except Exception as error:
        cloud_result = run_gemini(prompt)
        cloud_result["complexity"] = complexity
        cloud_result["routing_reason"] = (
            "Local model unavailable; cloud fallback used."
        )
        cloud_result["escalated"] = True
        cloud_result["fallback_reason"] = str(error)
        return cloud_result

    passed, reason = check_quality(
        prompt, local_result["answer"]
    )
    print("\n--- LOCAL QUALITY CHECK ---")
    print("Local answer:", local_result["answer"])
    print("Passed:", passed)
    print("Reason:", reason)
    print("---------------------------")

    if passed:
        local_result["complexity"] = complexity
        local_result["routing_reason"] = (
            "Local model passed basic quality checks."
        )
        local_result["quality_check"] = reason
        local_result["escalated"] = False
        return local_result

    cloud_result = run_gemini(prompt)

    cloud_result["complexity"] = complexity
    cloud_result["routing_reason"] = (
        "Local response failed the quality check; "
        "escalated to Gemini."
    )
    cloud_result["quality_check"] = reason
    cloud_result["escalated"] = True

    # Total request latency includes both inference attempts.
    cloud_result["latency_ms"] += local_result["latency_ms"]

    return cloud_result

