
import os
import time
from pathlib import Path

import requests

from dotenv import load_dotenv
from google import genai
from gpu_monitor import measure_gpu_energy

load_dotenv(Path(__file__).resolve().with_name(".env"))

# Local AI configuration
LOCAL_MODEL = "qwen2.5:1.5b"
OLLAMA_URL = "http://localhost:11434/api/chat"
MAX_PROMPT_CHARS = 8_000


def _secret(name):
    """Prefer environment variables, then Streamlit Cloud secrets."""
    value = os.getenv(name)
    if value:
        return str(value)
    try:
        import streamlit as st
        value = st.secrets.get(name)
        if value:
            return str(value)
    except Exception:
        pass
    return None


# Cloud AI configuration
GEMINI_API_KEY = _secret("GEMINI_API_KEY")
GEMINI_MODEL = _secret("GEMINI_MODEL")

client = (
    genai.Client(api_key=GEMINI_API_KEY)
    if GEMINI_API_KEY else None
)


def _get_worker_setting(name):
    return _secret(name)


def _clean_prompt(prompt):
    text = str(prompt or "").strip()
    if not text:
        raise ValueError("Prompt cannot be empty.")
    if len(text) > MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt is limited to {MAX_PROMPT_CHARS:,} characters.")
    return text



def run_local(prompt):
    prompt = _clean_prompt(prompt)
    worker_url = _get_worker_setting("LOCAL_WORKER_URL")
    worker_token = _get_worker_setting("CARBON_WORKER_TOKEN")

    if not worker_url or not worker_token:
        raise RuntimeError("Local worker URL or authentication token is missing.")
    if not str(worker_url).startswith(("http://", "https://")):
        raise RuntimeError("Local worker URL must be an http(s) URL.")

    response = requests.post(
        f"{worker_url.rstrip('/')}/infer",
        headers={
            "Authorization": f"Bearer {worker_token}",
            "Content-Type": "application/json"
        },
        json={"prompt": prompt},
        timeout=190,
        allow_redirects=False,
    )

    response.raise_for_status()
    data = response.json()

    return {
        "answer": data["answer"],
        "model": data["model"],
        "provider": data["provider"],
        "latency_ms": data["latency_ms"],
        "input_tokens": data.get("input_tokens", 0),
        "output_tokens": data.get("output_tokens", 0),
        "energy_wh": data.get("energy_wh"),
        "co2e_g": data.get("co2e_g"),
        "measurement_method": data.get("measurement_method"),
        "average_gpu_power_w": data.get("average_gpu_power_w")
    }



def run_gemini(prompt):
    prompt = _clean_prompt(prompt)
    if client is None:
        raise RuntimeError("Gemini API key not configured.")

    start = time.perf_counter()

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt
    )

    return {
        "answer": getattr(response, "text", None) or "",
        "model": GEMINI_MODEL,
        "provider": "Gemini Cloud",
        "latency_ms": round(
            (time.perf_counter() - start) * 1000, 2
        ),
        "input_tokens": None,
        "output_tokens": None,
        "energy_wh": None,
        "co2e_g": None
    }

