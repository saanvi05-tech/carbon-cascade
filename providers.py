
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

from config import MAX_PROMPT_CHARS, get_setting

load_dotenv(Path(__file__).resolve().with_name(".env"))


def _secret(name):
    """Prefer environment variables, then Streamlit Cloud secrets."""
    return get_setting(name) or None


def _gemini_config():
    """Read the optional Gemini settings once, without exposing either value."""
    return _secret("GEMINI_API_KEY"), _secret("GEMINI_MODEL")


def gemini_ready() -> bool:
    """Return True when both Gemini settings exist, without exposing either value."""
    key, model = _gemini_config()
    return bool(key and model)


def _clean_prompt(prompt):
    text = str(prompt or "").strip()
    if not text:
        raise ValueError("Prompt cannot be empty.")
    if len(text) > MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt is limited to {MAX_PROMPT_CHARS:,} characters.")
    return text


def run_local(prompt):
    prompt = _clean_prompt(prompt)
    worker_url = _secret("LOCAL_WORKER_URL")
    worker_token = _secret("CARBON_WORKER_TOKEN")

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
        "request_latency_ms": data.get("request_latency_ms"),
        "measurement_duration_seconds": data.get(
            "measurement_duration_seconds"
        ),
        "gpu_samples": data.get("gpu_samples"),
        "input_tokens": data.get("input_tokens", 0),
        "output_tokens": data.get("output_tokens", 0),
        "energy_wh": data.get("energy_wh"),
        "co2e_g": data.get("co2e_g"),
        "measurement_method": data.get("measurement_method"),
        "average_gpu_power_w": data.get("average_gpu_power_w"),
        "grid_intensity": data.get("grid_intensity"),
        "grid_source": data.get("grid_source"),
        "grid_zone": data.get("grid_zone"),
        "grid_provider": data.get("grid_provider"),
        "grid_live": data.get("grid_live"),
        "grid_stale": data.get("grid_stale"),
        "grid_label": data.get("grid_label"),
        "grid_fetched_at": data.get("grid_fetched_at"),
    }



def run_gemini(prompt):
    """Call the configured Gemini model; energy and CO2e stay unmeasured (N/A)."""
    prompt = _clean_prompt(prompt)
    api_key, model = _gemini_config()
    if not api_key or not model:
        raise RuntimeError("Gemini API key or model is not configured.")

    # Imported lazily so the dashboard still starts when the optional SDK is absent.
    from google import genai

    client = genai.Client(api_key=api_key)
    start = time.perf_counter()
    response = client.models.generate_content(model=model, contents=prompt)

    return {
        "answer": getattr(response, "text", None) or "",
        "model": model,
        "provider": "Gemini Cloud",
        "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        "input_tokens": None,
        "output_tokens": None,
        "energy_wh": None,
        "co2e_g": None,
        "measurement_method": "Gemini API",
        "average_gpu_power_w": None,
    }


def run_demo(prompt):
    """Answer locally with no network call, API key, model download or credit spend."""
    prompt = _clean_prompt(prompt)
    start = time.perf_counter()
    text = prompt.lower()

    if "two sentences" in text:
        answer = (
            "This is a free local demo response. "
            "Connect a local worker for real model inference."
        )
    elif "mosfet" in text:
        answer = (
            "A MOSFET works like an electronically controlled switch: a small gate voltage "
            "changes how easily current flows between the source and drain."
        )
    elif "sky" in text and "blue" in text:
        answer = (
            "The sky looks blue because air molecules scatter shorter blue wavelengths of "
            "sunlight more strongly than longer red wavelengths. This is called Rayleigh scattering."
        )
    elif "traffic" in text:
        answer = (
            "AI can help reduce traffic congestion by adapting signal timing to live demand, "
            "suggesting smoother routes and predicting bottlenecks before they form."
        )
    elif "summary" in text or "summarize" in text:
        answer = (
            "Here is a concise local demo summary: the main idea is to keep inference local, "
            "avoid paid cloud calls and report measurements honestly whenever they exist."
        )
    else:
        answer = (
            "This is a free built-in demo response, not a cloud model. Your question was "
            "handled locally with no API calls or credits. Connect a local Ollama worker "
            "for real Qwen inference."
        )

    return {
        "answer": answer,
        "model": "Built-in demo",
        "provider": "Local demo",
        "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        "input_tokens": None,
        "output_tokens": None,
        "energy_wh": None,
        "co2e_g": None,
        "measurement_method": "built-in deterministic responder",
        "average_gpu_power_w": None,
    }
