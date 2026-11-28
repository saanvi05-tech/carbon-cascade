
import re


def count_sentences(text):
    parts = re.split(r'(?<=[.!?])\s+', text.strip())
    return len([p for p in parts if p.strip()])


def check_quality(prompt, answer):

    if not answer or not answer.strip():
        return False, "Empty response"

    words = len(answer.split())
    prompt_lower = prompt.lower()

    if words < 5:
        return False, "Response too short"

    # Check requested sentence count.
    # Allow a small tolerance instead of rejecting useful answers.
    if "two sentences" in prompt_lower:
        count = count_sentences(answer)

        if count < 1:
            return False, "No complete sentence detected"

        if count > 3:
            return False, f"Too many sentences: {count}"

    # Conciseness requirement for summaries
    if "summarize" in prompt_lower:
        if words > 120:
            return False, "Summary exceeds 120 words"

    # General response length check
    if words > 1000:
        return False, "Response is excessively long"

    return True, "Basic quality and format checks passed"
