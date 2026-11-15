
import time
import threading
import pynvml
from providers import run_local


def benchmark_local(prompt):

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

    monitor_thread = threading.Thread(target=monitor_gpu)

    print("Starting GPU monitoring...")

    monitor_thread.start()

    start = time.perf_counter()

    try:
        result = run_local(prompt)
    finally:
        end = time.perf_counter()
        stop_event.set()
        monitor_thread.join()

    energy_wh = 0

    for i in range(1, len(readings)):
        dt = readings[i][0] - readings[i - 1][0]

        avg_power = (
            readings[i][1] + readings[i - 1][1]
        ) / 2

        energy_wh += avg_power * dt / 3600

    print("\n--- LOCAL INFERENCE BENCHMARK ---")
    print("Model:", result["model"])
    print("Provider:", result["provider"])
    print("Inference latency:", round((end - start) * 1000, 2), "ms")
    print("GPU samples:", len(readings))
    print("Estimated GPU energy:", round(energy_wh, 8), "Wh")
    print("Answer:", result["answer"])


if __name__ == "__main__":

    prompt = "Explain artificial intelligence in 100 words."

    benchmark_local(prompt)
