
import os
import time
import requests

from dotenv import load_dotenv
from google import genai

load_dotenv()

# Local AI configuration
LOCAL_MODEL = "qwen2.5:1.5b"
OLLAMA_URL = "http://localhost:11434/api/chat"

# Cloud AI configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL")

client = (
    genai.Client(api_key=GEMINI_API_KEY)
    if GEMINI_API_KEY else None
)


def run_local(prompt):
    start = time.perf_counter()

    response = requests.post(
        OLLAMA_URL,
        json={
            "model": LOCAL_MODEL,
            "messages": [
    {
        "role": "system",
        "content": (
            "Follow the user's requested format exactly. "
            "If asked for two sentences, produce exactly "
            "two complete sentences. Keep answers concise. "
            "Do not add unnecessary bullet points or headings."
        )
    },
    {"role": "user", "content": prompt}
],
            "stream": False
        },
        timeout=180
    )

    response.raise_for_status()
    data = response.json()

    return {
        "answer": data["message"]["content"],
        "model": LOCAL_MODEL,
        "provider": "Ollama Local",
        "latency_ms": round(
            (time.perf_counter() - start) * 1000, 2
        ),
        "input_tokens": data.get("prompt_eval_count"),
        "output_tokens": data.get("eval_count"),
        "energy_wh": None,
        "co2e_g": None
    }


def run_gemini(prompt):
    if client is None:
        raise RuntimeError("Gemini API key not configured.")

    start = time.perf_counter()

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt
    )

    return {
        "answer": response.text,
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
