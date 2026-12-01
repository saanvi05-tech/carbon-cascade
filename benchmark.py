"""Controlled local benchmark with confidence intervals.

This is the honest way to answer "how much energy does a local prompt use?":
run the same model many times across prompt classes, measure every run with the
same NVML sampler the worker uses, and report means with bootstrap 95% CIs.

    python benchmark.py --per-class 40 --write
    python benchmark.py --summary

Rows go to ``benchmark_runs``, never to ``routing_logs``, so a benchmark cannot
inflate the live routing percentages. Only a keyed prompt fingerprint is stored.
Cloud runs are not part of this benchmark: they are neither measured nor free.
"""

from __future__ import annotations

import argparse
import random
import time
from datetime import datetime

import numpy as np

import data_protection
import database
import grid_intensity as grid
import local_worker
from gpu_monitor import measure_gpu_energy

BOOTSTRAP_ROUNDS = 4000
RNG_SEED = 42

TOPICS = [
    "photosynthesis", "the water cycle", "TCP congestion control", "compound interest",
    "supply and demand", "the Doppler effect", "public-key cryptography", "the immune system",
    "how tides work", "sorting algorithms", "the greenhouse effect", "electric circuits",
    "plate tectonics", "probability", "the digestive system", "binary numbers",
    "cloud computing", "the nitrogen cycle", "how batteries work", "machine learning",
]

SHORT_TEMPLATES = [
    "What is {topic}? Answer in one sentence.",
    "Define {topic} in plain language.",
    "Give one example of {topic}.",
    "Why does {topic} matter?",
    "What does {topic} mean? Keep it brief.",
]

EXPLAIN_TEMPLATES = [
    "Explain {topic} in two sentences for a curious beginner.",
    "Describe how {topic} works, step by step, in under 80 words.",
    "What is {topic} and why is it useful? Use a simple analogy.",
    "Compare {topic} with a related idea in two sentences.",
    "Explain {topic} to a high-school student with one concrete example.",
]

CODE_TEMPLATES = [
    "Write a Python function that validates whether a string is a palindrome. Include a short example.",
    "Write a Python function that returns the nth Fibonacci number iteratively.",
    "Write a Python function that merges two sorted lists into one sorted list.",
    "Write a Python function that counts word frequencies in a string.",
    "Write a Python function that checks whether two strings are anagrams.",
    "Write a Python function that finds the maximum subarray sum.",
    "Write a Python function that removes duplicates from a list while preserving order.",
    "Write a Python function that parses an ISO date string and returns the weekday.",
]

REASONING_TEMPLATES = [
    "A train travels 120 km in 1.5 hours. What is its average speed? Show the calculation.",
    "If 3 workers finish a job in 8 hours, how long would 4 workers take at the same rate?",
    "A shirt costs 800 and is discounted by 15%. What is the final price?",
    "A tank fills in 6 hours and drains in 9 hours. How long to fill it with both open?",
    "You have 12 coins and one is heavier. Find it in at most 3 weighings. Explain.",
    "A recipe for 4 people needs 300 g of rice. How much for 10 people?",
    "A car uses 6 litres per 100 km. How much fuel for a 250 km trip?",
    "Two dice are rolled. What is the probability the sum is 7?",
]

LONG_TEMPLATES = [
    (
        "A small team is building an internal question-answering tool. They can run a "
        "1.5B-parameter model on a laptop GPU or call a hosted model per request. "
        "Describe the trade-offs in latency, privacy, cost and energy accountability. "
        "Recommend a default policy and one exception, in about 120 words."
    ),
    (
        "A university lab wants to measure the energy of its AI experiments. It has one "
        "GPU with NVML support, several shared workstations and no dedicated power meter. "
        "Outline a measurement plan, the confounders it must disclose, and how results "
        "should be reported. Keep it under 130 words."
    ),
    (
        "An operations team sees rising cloud AI spend and wants to route simple support "
        "questions to a local model. Explain how they should validate answer quality, "
        "what data should stay on-device, and which failures should fall back to a human. "
        "Give a short rollout plan."
    ),
    (
        "A city wants to publish a dashboard of AI energy use. The data mixes measured GPU "
        "energy, vendor estimates and missing values. Describe how the dashboard should "
        "label each number so residents are not misled, and list two claims it must avoid."
    ),
    (
        "A developer claims their local model is greener than a cloud API. Describe the "
        "experiment needed to support that claim, including sample size, baseline choice, "
        "uncertainty and the limits of comparing GPU-only energy with a full serving stack."
    ),
]


def _build_prompts(per_class: int) -> dict[str, list[str]]:
    """Deterministic, unique prompts per class so runs are reproducible."""
    rng = random.Random(RNG_SEED)
    classes: dict[str, list[str]] = {}

    short: list[str] = []
    while len(short) < per_class:
        topic = TOPICS[len(short) % len(TOPICS)]
        template = SHORT_TEMPLATES[(len(short) // len(TOPICS)) % len(SHORT_TEMPLATES)]
        text = template.format(topic=topic)
        if text not in short:
            short.append(text)
    classes["short_factual"] = short

    explain: list[str] = []
    while len(explain) < per_class:
        topic = TOPICS[len(explain) % len(TOPICS)]
        template = EXPLAIN_TEMPLATES[(len(explain) // len(TOPICS)) % len(EXPLAIN_TEMPLATES)]
        text = template.format(topic=topic)
        if text not in explain:
            explain.append(text)
    classes["explain"] = explain

    code: list[str] = []
    while len(code) < per_class:
        base = CODE_TEMPLATES[len(code) % len(CODE_TEMPLATES)]
        text = base if len(code) < len(CODE_TEMPLATES) else (
            f"{base} Use clear variable names and add a docstring. Variant {len(code) + 1}."
        )
        code.append(text)
    classes["code"] = code

    reasoning: list[str] = []
    while len(reasoning) < per_class:
        base = REASONING_TEMPLATES[len(reasoning) % len(REASONING_TEMPLATES)]
        text = base if len(reasoning) < len(REASONING_TEMPLATES) else (
            f"{base} Variant {len(reasoning) + 1}: round the answer to two decimals."
        )
        reasoning.append(text)
    classes["reasoning"] = reasoning

    long_context: list[str] = []
    while len(long_context) < per_class:
        base = LONG_TEMPLATES[len(long_context) % len(LONG_TEMPLATES)]
        text = base if len(long_context) < len(LONG_TEMPLATES) else (
            f"{base} Add one sentence about measurement uncertainty. Variant {len(long_context) + 1}."
        )
        long_context.append(text)
    classes["long_context"] = long_context

    # Shuffle within each class only; the class order stays stable.
    for items in classes.values():
        rng.shuffle(items)
    return classes


def _bootstrap_ci(values: list[float]) -> tuple[float | None, float | None, float | None]:
    """Mean and percentile bootstrap 95% CI. Returns (mean, low, high)."""
    clean = [float(v) for v in values if v is not None and np.isfinite(float(v))]
    if not clean:
        return None, None, None
    array = np.asarray(clean, dtype=float)
    mean = float(array.mean())
    if array.size < 2:
        return mean, mean, mean
    rng = np.random.default_rng(RNG_SEED)
    samples = rng.choice(array, size=(BOOTSTRAP_ROUNDS, array.size), replace=True)
    means = samples.mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return mean, float(low), float(high)


def _metric(values: list[float]) -> dict:
    clean = [float(v) for v in values if v is not None and np.isfinite(float(v))]
    mean, low, high = _bootstrap_ci(clean)
    if not clean:
        return {"n": 0, "mean": None, "ci_low": None, "ci_high": None,
                "median": None, "p95": None, "std": None}
    array = np.asarray(clean, dtype=float)
    return {
        "n": int(array.size),
        "mean": mean,
        "ci_low": low,
        "ci_high": high,
        "median": float(np.median(array)),
        "p95": float(np.percentile(array, 95)),
        "std": float(array.std(ddof=1)) if array.size > 1 else 0.0,
    }


def summarize(rows: list[dict]) -> dict:
    """Aggregate benchmark rows into overall and per-class statistics."""
    rows = [row for row in rows if str(row.get("status") or "completed") == "completed"]
    overall = {
        "n": len(rows),
        "energy_wh": _metric([row.get("energy_wh") for row in rows]),
        "latency_ms": _metric([row.get("latency_ms") for row in rows]),
        "co2e_g": _metric([row.get("co2e_g") for row in rows]),
    }
    by_class: dict[str, dict] = {}
    for name in sorted({str(row.get("prompt_class") or "unknown") for row in rows}):
        subset = [row for row in rows if str(row.get("prompt_class") or "unknown") == name]
        by_class[name] = {
            "n": len(subset),
            "energy_wh": _metric([row.get("energy_wh") for row in subset]),
            "latency_ms": _metric([row.get("latency_ms") for row in subset]),
        }
    overall["by_class"] = by_class
    overall["model"] = next((row.get("model") for row in rows if row.get("model")), None)
    overall["grid"] = next(
        ({"value": row.get("grid_intensity"), "source": row.get("grid_source"),
          "zone": row.get("grid_zone")} for row in rows if row.get("grid_intensity") is not None),
        None,
    )
    return overall


def run(
    per_class: int = 40,
    *,
    write: bool = False,
    classes: list[str] | None = None,
    pause: float = 0.05,
) -> dict:
    """Run the benchmark and optionally persist every real measurement."""
    prompts = _build_prompts(per_class)
    if classes:
        prompts = {name: items for name, items in prompts.items() if name in classes}

    reading = grid.get_grid()
    benchmark_id = "bench-" + datetime.now().strftime("%Y%m%dT%H%M%S")
    total = sum(len(items) for items in prompts.values())
    done = 0
    stored = 0
    rows: list[dict] = []

    print(
        f"Benchmark {benchmark_id}: {total} prompts across {len(prompts)} classes; "
        f"grid {reading.display} ({reading.label}, {reading.zone}); "
        f"write={'yes' if write else 'no'}",
        flush=True,
    )

    for name, items in prompts.items():
        for prompt in items:
            done += 1
            started = time.perf_counter()
            data = None
            try:
                data, metrics = measure_gpu_energy(local_worker.call_ollama, prompt, interval=0.1)
                answer = str(((data or {}).get("message") or {}).get("content") or "")
                energy = metrics.get("energy_wh")
                latency = metrics.get("inference_latency_ms")
                status = "completed" if answer.strip() else "failed"
            except Exception as exc:  # keep the batch alive; record the failure
                metrics, energy, latency = {}, None, None
                status = f"failed: {type(exc).__name__}"

            row = {
                "benchmark_id": benchmark_id,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "prompt_class": name,
                "prompt_sha256_keyed": data_protection.prompt_fingerprint(prompt),
                "model": local_worker.LOCAL_MODEL,
                "provider": "Ollama Local",
                "latency_ms": latency,
                "energy_wh": energy,
                "co2e_g": local_worker.co2e_from_energy(energy, reading.value),
                "grid_intensity": reading.value,
                "grid_source": reading.source,
                "grid_zone": reading.zone,
                "input_tokens": (data or {}).get("prompt_eval_count"),
                "output_tokens": (data or {}).get("eval_count"),
                "measurement_method": metrics.get("measurement_method"),
                "status": status,
            }
            if write:
                database.save_benchmark(row)
                stored += 1
            rows.append(row)
            elapsed = time.perf_counter() - started
            print(
                f"[{done:>3}/{total}] {name:<12} {elapsed:5.2f}s "
                f"energy={row['energy_wh']} Wh latency={row['latency_ms']} ms {status}",
                flush=True,
            )
            if pause:
                time.sleep(pause)

    summary = summarize(rows)
    summary["benchmark_id"] = benchmark_id
    summary["stored"] = stored
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Carbon Cascade local benchmark")
    parser.add_argument("--per-class", type=int, default=40,
                        help="prompts per class (5 classes; 40 = 200 runs)")
    parser.add_argument("--write", action="store_true",
                        help="persist real measurements to benchmark_runs")
    parser.add_argument("--classes", default="",
                        help="comma-separated subset: short_factual,explain,code,reasoning,long_context")
    parser.add_argument("--summary", action="store_true",
                        help="print the stored summary without running anything")
    args = parser.parse_args()

    if args.summary:
        data = summarize(database.load_benchmark())
        print(f"n={data['n']} model={data.get('model')} grid={data.get('grid')}")
        print(f"energy_wh={data['energy_wh']}")
        print(f"latency_ms={data['latency_ms']}")
        for name, stats in data["by_class"].items():
            print(f"{name}: n={stats['n']} energy={stats['energy_wh']} latency={stats['latency_ms']}")
        return 0

    classes = [c.strip() for c in args.classes.split(",") if c.strip()] or None
    result = run(args.per_class, write=args.write, classes=classes)
    print("SUMMARY", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
