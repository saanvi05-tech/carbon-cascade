"""Shared environment and Streamlit-secrets lookup.

Every active entry point reads settings the same way: environment first, then
Streamlit secrets. Values are stripped so a stray newline never becomes part of
a key, token or toggle. Secrets are imported lazily so non-Streamlit scripts
can use this module too.
"""

from __future__ import annotations

import os

# Shared upper bound for prompt text stored in routing_logs.
# The Playground applies a stricter UI limit; the worker accepts a larger request.
MAX_PROMPT_CHARS = 8_000


def get_setting(name: str, default: str = "", *, use_secrets: bool = True) -> str:
    """Return a trimmed setting, preferring the process environment."""
    value = os.environ.get(name, "")
    if not value and use_secrets:
        try:
            import streamlit as st

            value = st.secrets.get(name, default)
        except Exception:
            value = default
    return str(value or "").strip()
