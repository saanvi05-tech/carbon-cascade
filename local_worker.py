
import logging
import math
import secrets
import time
from pathlib import Path

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

import grid_intensity as grid
from config import get_setting
from gpu_monitor import measure_gpu_energy

load_dotenv(Path(__file__).resolve().with_name(".env"))

logger = logging.getLogger(__name__)

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

OLLAMA_BASE_URL = (
    get_setting("OLLAMA_BASE_URL", use_secrets=False)
    or "http://127.0.0.1:11434"
).rstrip("/")

OLLAMA_URL = f"{OLLAMA_BASE_URL}/api/chat"
OLLAMA_TAGS_URL = f"{OLLAMA_BASE_URL}/api/tags"

DEFAULT_LOCAL_MODEL = "qwen2.5:1.5b"

LOCAL_MODEL = (
    get_setting("OLLAMA_MODEL", use_secrets=False)
    or DEFAULT_LOCAL_MODEL
)

MAX_PROMPT_CHARS = 12_000
RATE_WINDOW = 60
try:
    RATE_MAX = max(1, int(get_setting("CARBON_WORKER_RATE_MAX", "30", use_secrets=False) or 30))
except ValueError:
    RATE_MAX = 30

WORKER_TOKEN = (
    get_setting("CARBON_WORKER_TOKEN", use_secrets=False)
    or None
)


def _grid_intensity():
    """Optional gCO2e/kWh factor."""

    raw = get_setting(
        "CARBON_CASCADE_GRID_INTENSITY",
        use_secrets=False
    )

    if not raw:
        return None

    try:
        value = float(raw)
    except ValueError:
        logger.warning("Invalid grid intensity setting.")
        return None

    if not math.isfinite(value) or value < 0 or value > 2000:
        logger.warning("Grid intensity setting out of range.")
        return None

    return value


GRID_INTENSITY = _grid_intensity()


def co2e_from_energy(energy_wh, intensity=None):
    """Convert GPU energy to CO2e with an explicit grid factor.

    ``intensity`` lets the inference path pass the live reading; the module-level
    GRID_INTENSITY remains the configured static fallback.
    """

    factor = GRID_INTENSITY if intensity is None else intensity

    if energy_wh is None or factor is None:
        return None

    try:
        wh = float(energy_wh)
        grid_value = float(factor)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(wh) or wh < 0 or not math.isfinite(grid_value) or grid_value < 0:
        return None

    return round(
        wh / 1000.0 * grid_value,
        6
    )


# --------------------------------------------------
# FASTAPI APPLICATION
# --------------------------------------------------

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
    prompt: str = Field(
        min_length=1,
        max_length=MAX_PROMPT_CHARS
    )


# --------------------------------------------------
# RATE LIMITING
# --------------------------------------------------

_RATE_LIMIT: dict[str, list[float]] = {}


def _client_host(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _rate_limited(host: str) -> bool:
    now = time.time()

    # Drop hosts whose window has fully expired so the dict cannot grow without
    # bound as new client addresses appear.
    for stale_host in [h for h, stamps in _RATE_LIMIT.items() if not stamps or now - stamps[-1] >= RATE_WINDOW]:
        _RATE_LIMIT.pop(stale_host, None)

    hits = [
        timestamp
        for timestamp in _RATE_LIMIT.get(host, [])
        if now - timestamp < RATE_WINDOW
    ]

    if hits:
        _RATE_LIMIT[host] = hits
    else:
        _RATE_LIMIT.pop(host, None)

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

    # compare_digest needs equal-type inputs and rejects non-ASCII str values,
    # which would raise TypeError (500) instead of a clean 401.
    if not authorization or not secrets.compare_digest(
        authorization.encode("utf-8", "replace"),
        expected.encode("utf-8", "replace"),
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication token."
        ) from None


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
            "stream": False,
            "keep_alive": "10m"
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

        reading = grid.get_grid()

        return {
            "status": "online",
            "provider": "Ollama",
            "model": LOCAL_MODEL,
            "model_available": LOCAL_MODEL in models,
            "co2e_intensity_configured": reading.value is not None,
            "grid": reading.as_dict(),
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

    # Authentication
    verify_token(authorization)

    # Rate limiting
    host = _client_host(http_request)

    if _rate_limited(host):
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again shortly."
        )

    _record_hit(host)

    # Validate prompt
    prompt = payload.prompt.strip()

    if not prompt:
        raise HTTPException(
            status_code=400,
            detail="Prompt cannot be empty."
        )

    request_start = time.perf_counter()

    try:

        # Execute Ollama inference exactly once.
        data, metrics = measure_gpu_energy(
            call_ollama,
            prompt,
            interval=0.1
        )

        request_latency_ms = round(
            (time.perf_counter() - request_start) * 1000,
            2
        )

        # Inference latency excludes monitoring overhead.
        inference_latency_ms = metrics.get(
            "inference_latency_ms"
        )

        energy_wh = metrics.get("energy_wh")

        average_power = metrics.get(
            "average_gpu_power_w"
        )

        reading = grid.get_grid()

        co2e_g = co2e_from_energy(energy_wh, reading.value)

        # Validate Ollama response.
        answer = data["message"]["content"]

        return {
            "answer": answer,

            "model": LOCAL_MODEL,
            "provider": "Ollama Local",

            # Timing measurements
            "latency_ms": inference_latency_ms,
            "request_latency_ms": request_latency_ms,

            # Token measurements
            "input_tokens": data.get("prompt_eval_count"),
            "output_tokens": data.get("eval_count"),

            # GPU energy measurements
            "energy_wh": energy_wh,
            "average_gpu_power_w": average_power,
            "measurement_duration_seconds": (
                metrics.get("duration_seconds")
            ),
            "gpu_samples": metrics.get("samples", 0),

            # Carbon measurements
            "co2e_g": co2e_g,
            "grid_intensity": (
                reading.value
                if co2e_g is not None
                else None
            ),
            "grid_source": reading.source,
            "grid_zone": reading.zone,
            "grid_provider": reading.provider,
            "grid_live": reading.live,
            "grid_stale": reading.stale,
            "grid_label": reading.label,
            "grid_fetched_at": reading.fetched_at,

            # Measurement information
            "measurement_method": metrics.get(
                "measurement_method"
            ),
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception(
            "Local inference or measurement failed"
        )

        raise HTTPException(
            status_code=502,
            detail="Local inference failed."
        ) from None


# --------------------------------------------------
# RUN WORKER
# --------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000
    )

