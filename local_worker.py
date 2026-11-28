
import logging
import math
import secrets
import time
from pathlib import Path

import requests

from config import get_setting
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from gpu_monitor import measure_gpu_energy

load_dotenv(Path(__file__).resolve().with_name(".env"))

logger = logging.getLogger(__name__)

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

OLLAMA_BASE_URL = (get_setting("OLLAMA_BASE_URL", use_secrets=False) or "http://127.0.0.1:11434").rstrip("/")
OLLAMA_URL = f"{OLLAMA_BASE_URL}/api/chat"
OLLAMA_TAGS_URL = f"{OLLAMA_BASE_URL}/api/tags"
DEFAULT_LOCAL_MODEL = "qwen2.5:1.5b"
LOCAL_MODEL = get_setting("OLLAMA_MODEL", use_secrets=False) or DEFAULT_LOCAL_MODEL
MAX_PROMPT_CHARS = 12_000
RATE_WINDOW = 60
RATE_MAX = 30

WORKER_TOKEN = get_setting("CARBON_WORKER_TOKEN", use_secrets=False) or None


def _grid_intensity():
    """Optional gCO2e/kWh factor. No value means CO2e stays N/A."""
    raw = get_setting("CARBON_CASCADE_GRID_INTENSITY", use_secrets=False)
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        logging.warning("Invalid grid intensity setting; CO2e will stay N/A")
        return None
    if not math.isfinite(value) or value < 0 or value > 2_000:
        logging.warning("Grid intensity setting out of range; CO2e will stay N/A")
        return None
    return value


GRID_INTENSITY = _grid_intensity()


def co2e_from_energy(energy_wh):
    """Convert measured GPU energy to CO2e using the configured grid factor."""
    if energy_wh is None or GRID_INTENSITY is None:
        return None
    try:
        wh = float(energy_wh)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(wh) or wh < 0:
        return None
    return round(wh / 1_000.0 * GRID_INTENSITY, 6)


app = FastAPI(
    title="Carbon Cascade Local Worker",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# --------------------------------------------------
# REQUEST FORMAT
# --------------------------------------------------

class InferenceRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_CHARS)


# --------------------------------------------------
# RATE LIMITING (per client, in memory)
# --------------------------------------------------

_RATE_LIMIT: dict[str, list[float]] = {}


def _client_host(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _rate_limited(host: str) -> bool:
    now = time.time()
    hits = [t for t in _RATE_LIMIT.get(host, []) if now - t < RATE_WINDOW]
    _RATE_LIMIT[host] = hits
    return len(hits) >= RATE_MAX


def _record_hit(host: str) -> None:
    _RATE_LIMIT.setdefault(host, []).append(time.time())


# --------------------------------------------------
# AUTHENTICATION
# --------------------------------------------------

def verify_token(authorization: str | None):

    if not WORKER_TOKEN:
        raise HTTPException(
            status_code=503,
            detail="Worker authentication is not configured."
        )

    expected = f"Bearer {WORKER_TOKEN}"

    if not authorization or not secrets.compare_digest(
        authorization, expected
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token."
        )


# --------------------------------------------------
# OLLAMA INFERENCE
# --------------------------------------------------

def call_ollama(prompt):

    response = requests.post(
        OLLAMA_URL,
        json={
            "model": LOCAL_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Answer accurately and follow the "
                        "user's requested format."
                    )
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "stream": False
        },
        timeout=180,
        allow_redirects=False,
    )

    response.raise_for_status()

    return response.json()


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.get("/health")
def health():

    try:
        response = requests.get(
            OLLAMA_TAGS_URL,
            timeout=5,
            allow_redirects=False,
        )
        response.raise_for_status()

        models = [
            item["name"]
            for item in response.json().get("models", [])
        ]

        return {
            "status": "online",
            "provider": "Ollama",
            "model": LOCAL_MODEL,
            "model_available": LOCAL_MODEL in models,
            "co2e_intensity_configured": GRID_INTENSITY is not None,
        }

    except (requests.RequestException, KeyError, TypeError):
        return {
            "status": "offline",
            "provider": "Ollama"
        }


# --------------------------------------------------
# INFERENCE ENDPOINT
# --------------------------------------------------

@app.post("/infer")
def infer(
    payload: InferenceRequest,
    http_request: Request,
    authorization: str = Header(default=None)
):

    verify_token(authorization)

    host = _client_host(http_request)
    if _rate_limited(host):
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again shortly."
        )
    _record_hit(host)

    prompt = payload.prompt.strip()

    if not prompt:
        raise HTTPException(
            status_code=400,
            detail="Prompt cannot be empty."
        )

    start = time.perf_counter()

    try:

        try:
            data, metrics = measure_gpu_energy(
                call_ollama,
                prompt
            )

            energy_wh = metrics["energy_wh"]
            average_power = metrics["average_gpu_power_w"]
            measurement_method = metrics["measurement_method"]

        except Exception:

            # Do not fail inference if GPU telemetry is unavailable.
            data = call_ollama(prompt)

            energy_wh = None
            average_power = None
            measurement_method = "Unavailable: GPU telemetry error"

        latency_ms = round(
            (time.perf_counter() - start) * 1000,
            2
        )
        co2e_g = co2e_from_energy(energy_wh)

        return {
            "answer": data["message"]["content"],
            "model": LOCAL_MODEL,
            "provider": "Ollama Local",
            "latency_ms": latency_ms,
            "input_tokens": data.get("prompt_eval_count"),
            "output_tokens": data.get("eval_count"),
            "energy_wh": energy_wh,
            "average_gpu_power_w": average_power,
            "co2e_g": co2e_g,
            "grid_intensity": GRID_INTENSITY if co2e_g is not None else None,
            "measurement_method": measurement_method
        }

    except (requests.RequestException, KeyError, TypeError):
        logger.exception("Ollama inference failed")
        raise HTTPException(
            status_code=502,
            detail="Ollama inference failed."
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
