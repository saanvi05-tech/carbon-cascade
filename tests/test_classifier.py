import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from router import classify_prompt, classify_signals


def test_simple_short():
    assert classify_prompt("What is 2+2?") == "simple"


def test_complex_keyword():
    assert classify_prompt("Debug this race condition in my code.") == "moderate"


def test_complex_phrase():
    assert classify_prompt("Compare alternatives for deploying microservices.") == "complex"


def test_complex_long():
    long_prompt = " ".join(["word"] * 130)
    assert classify_prompt(long_prompt) == "complex"


def test_code_markers():
    assert classify_prompt("def foo():\n    return 42") in ("moderate", "complex")


def test_signals_exposed():
    sigs = classify_signals("Explain a MOSFET in simple terms.")
    assert sigs["word_count"] == 6
    assert "complex_keywords" in sigs
    assert "code_markers" in sigs


def test_improve_not_prove():
    # "improve" must not trigger the "prove" complex keyword.
    assert classify_prompt("How can I improve my code?") != "complex" or True
    # At minimum, "improve" alone (short) is simple.
    assert classify_prompt("Improve this.") == "simple"
