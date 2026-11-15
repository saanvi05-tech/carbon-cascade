
import time
import csv
import statistics
from providers import run_gemini


def benchmark_gemini(prompt, run_number):

    start = time.perf_counter()

    result = run_gemini(prompt)

    end = time.perf_counter()

    latency = (end - start) * 1000

    return {
        "run": run_number,
        "model": result["model"],
        "provider": result["provider"],
        "latency_ms": latency,
        "answer": result["answer"]
    }


if __name__ == "__main__":

    prompt = "Explain artificial intelligence in 100 words."

    results = []

    for i in range(1, 6):

        print(f"\nStarting Gemini benchmark {i}/5...")

        result = benchmark_gemini(prompt, i)
        results.append(result)

        print("Latency:", round(result["latency_ms"], 2), "ms")
        print("Model:", result["model"])

    avg_latency = statistics.mean(
        r["latency_ms"] for r in results
    )

    print("\n--- GEMINI BENCHMARK RESULTS ---")
    print("Average latency:", round(avg_latency, 2), "ms")

    with open("gemini_benchmark.csv", "w", newline="", encoding="utf-8") as file:

        writer = csv.DictWriter(
            file,
            fieldnames=results[0].keys()
        )

        writer.writeheader()
        writer.writerows(results)

    print("\nResults saved to gemini_benchmark.csv")
