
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

    # Two-sentence requirement
    if "two sentences" in prompt_lower:
        count = count_sentences(answer)

        if count != 2:
            return False, f"Expected 2 sentences, got {count}"

    # Conciseness requirement for summaries
    if "summarize" in prompt_lower:
        if words > 120:
            return False, "Summary exceeds 120 words"

    return True, "Format checks passed"
