
import time
import threading
import statistics
import pynvml
import csv
from providers import run_local


def run_benchmark(prompt, run_number):

    readings = []
    stop_event = threading.Event()

    def monitor_gpu():
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)

        try:
            while not stop_event.is_set():
                now = time.perf_counter()
                power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000
                readings.append((now, power))
                stop_event.wait(0.1)
        finally:
            pynvml.nvmlShutdown()

    thread = threading.Thread(target=monitor_gpu)
    thread.start()

    start = time.perf_counter()

    try:
        result = run_local(prompt)
    finally:
        end = time.perf_counter()
        stop_event.set()
        thread.join()

    energy_wh = 0

    for i in range(1, len(readings)):
        dt = readings[i][0] - readings[i-1][0]
        avg_power = (readings[i][1] + readings[i-1][1]) / 2
        energy_wh += avg_power * dt / 3600

    latency = (end - start) * 1000

    return {
        "run": run_number,
        "latency_ms": latency,
        "gpu_energy_wh": energy_wh,
        "gpu_samples": len(readings)
    }


if __name__ == "__main__":

    prompt = "Explain artificial intelligence in 100 words."

    results = []

    for i in range(1, 6):
        print(f"\nStarting benchmark {i}/5...")

        result = run_benchmark(prompt, i)
        results.append(result)

        print("Latency:", round(result["latency_ms"], 2), "ms")
        print("GPU energy:", round(result["gpu_energy_wh"], 8), "Wh")
        print("GPU samples:", result["gpu_samples"])

    avg_latency = statistics.mean(
        r["latency_ms"] for r in results
    )

    avg_energy = statistics.mean(
        r["gpu_energy_wh"] for r in results
    )

    print("\n--- FINAL BENCHMARK RESULTS ---")
    print("Average latency:", round(avg_latency, 2), "ms")
    print("Average GPU energy:", round(avg_energy, 8), "Wh")

    with open("local_benchmark.csv", "w", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=results[0].keys()
        )
        writer.writeheader()
        writer.writerows(results)

    print("\nResults saved to local_benchmark.csv")
