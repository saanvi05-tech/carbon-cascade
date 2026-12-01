
import contextlib
import threading
import time

import pynvml


def measure_gpu_energy(function, *args, interval=0.1, **kwargs):
    """
    Execute inference exactly once.

    Measures inference latency and estimates GPU energy
    using NVML power samples and trapezoidal integration.
    """

    try:
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        initial_power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000.0

    except Exception as error:
        with contextlib.suppress(Exception):
            pynvml.nvmlShutdown()

        inference_start = time.perf_counter()
        result = function(*args, **kwargs)
        inference_end = time.perf_counter()

        return result, {
            "energy_wh": None,
            "average_gpu_power_w": None,
            "duration_seconds": None,
            "inference_latency_ms": round(
                (inference_end - inference_start) * 1000, 2
            ),
            "samples": 0,
            "measurement_method": (
                "Unavailable: NVML initialization failed: " + str(error)
            ),
        }

    start_time = time.perf_counter()
    readings = [(start_time, initial_power)]
    readings_lock = threading.Lock()
    stop_event = threading.Event()

    def sample_gpu():
        while not stop_event.wait(interval):
            try:
                sample_time = time.perf_counter()
                power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000.0

                with readings_lock:
                    readings.append((sample_time, power))

            except Exception:
                pass

    monitor_thread = threading.Thread(
        target=sample_gpu,
        daemon=True,
    )

    try:
        monitor_thread.start()

        inference_start = time.perf_counter()
        result = function(*args, **kwargs)
        inference_end = time.perf_counter()

        inference_latency_ms = round(
            (inference_end - inference_start) * 1000, 2
        )

        try:
            final_power = (
                pynvml.nvmlDeviceGetPowerUsage(handle) / 1000.0
            )
            final_sample_time = time.perf_counter()

            with readings_lock:
                readings.append((final_sample_time, final_power))

        except Exception:
            pass

        stop_event.set()
        monitor_thread.join()

        with readings_lock:
            readings_copy = sorted(readings, key=lambda item: item[0])

        energy_wh = 0.0

        for index in range(1, len(readings_copy)):
            t1, p1 = readings_copy[index - 1]
            t2, p2 = readings_copy[index]

            duration = t2 - t1
            average_power = (p1 + p2) / 2.0
            energy_wh += average_power * duration / 3600.0

        measurement_duration = (
            readings_copy[-1][0] - readings_copy[0][0]
            if len(readings_copy) >= 2 else 0
        )

        if len(readings_copy) < 2 or measurement_duration <= 0:
            energy_wh = None
            average_power = None
            measurement_method = (
                "Unavailable: insufficient GPU power samples"
            )
        else:
            average_power = (
                energy_wh * 3600.0 / measurement_duration
            )
            measurement_method = (
                "NVML sampled GPU power; trapezoidal integration"
            )

        metrics = {
            "energy_wh": energy_wh,
            "average_gpu_power_w": average_power,
            "duration_seconds": measurement_duration,
            "inference_latency_ms": inference_latency_ms,
            "samples": len(readings_copy),
            "measurement_method": measurement_method,
        }

        return result, metrics

    finally:
        stop_event.set()

        if monitor_thread.is_alive():
            monitor_thread.join()

        with contextlib.suppress(Exception):
            pynvml.nvmlShutdown()
