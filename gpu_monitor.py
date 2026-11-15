
import pynvml
import time
import threading


def measure_gpu_energy(function, *args, interval=0.1, **kwargs):
    """
    Measures GPU energy while a function (such as local inference) runs.

    Returns:
        result: Original function result
        metrics: GPU energy measurement details
    """

    pynvml.nvmlInit()
    handle = pynvml.nvmlDeviceGetHandleByIndex(0)

    readings = []
    stop_event = threading.Event()

    def sample_gpu():
        while not stop_event.is_set():
            try:
                current_time = time.perf_counter()
                power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000

                readings.append((current_time, power))
            except Exception:
                pass

            stop_event.wait(interval)

    try:
        # Capture power immediately before inference
        start_time = time.perf_counter()
        initial_power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000
        readings.append((start_time, initial_power))

        monitor_thread = threading.Thread(target=sample_gpu)
        monitor_thread.start()

        try:
            result = function(*args, **kwargs)
        finally:
            stop_time = time.perf_counter()

            final_power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000
            readings.append((stop_time, final_power))

            stop_event.set()
            monitor_thread.join()

        # Calculate energy using trapezoidal integration
        energy_wh = 0.0

        readings.sort(key=lambda x: x[0])

        for i in range(1, len(readings)):
            t1, p1 = readings[i - 1]
            t2, p2 = readings[i]

            dt = t2 - t1
            avg_power = (p1 + p2) / 2

            energy_wh += avg_power * dt / 3600

        duration = stop_time - start_time

        avg_power = (
            energy_wh * 3600 / duration
            if duration > 0 else 0
        )

        metrics = {
            "energy_wh": energy_wh,
            "average_gpu_power_w": avg_power,
            "duration_seconds": duration,
            "samples": len(readings),
            "measurement_method": "NVML GPU power monitoring"
        }

        return result, metrics

    finally:
        stop_event.set()
        pynvml.nvmlShutdown()
