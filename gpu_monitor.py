
import time
import threading
import pynvml


def measure_gpu_energy(function, *args, interval=0.1, **kwargs):
    """
    Run the supplied function exactly once and measure GPU energy.

    If NVIDIA telemetry is unavailable, inference still runs and
    energy metrics are returned as None.
    """

    initialized = False

    # Initialize GPU monitoring.
    try:
        pynvml.nvmlInit()
        initialized = True

        handle = pynvml.nvmlDeviceGetHandleByIndex(0)

        start_time = time.perf_counter()
        initial_power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000

    except Exception as error:
        if initialized:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass

        # Run inference once, without GPU monitoring.
        result = function(*args, **kwargs)

        return result, {
            "energy_wh": None,
            "average_gpu_power_w": None,
            "duration_seconds": None,
            "samples": 0,
            "measurement_method": (
                "Unavailable: " + str(error)
            )
        }

    readings = [(start_time, initial_power)]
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

    monitor_thread = threading.Thread(
        target=sample_gpu,
        daemon=True
    )

    try:
        monitor_thread.start()

        # Inference is executed exactly once.
        result = function(*args, **kwargs)

        stop_time = time.perf_counter()

        try:
            final_power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000
            readings.append((stop_time, final_power))
        except Exception:
            pass

        stop_event.set()
        monitor_thread.join()

        readings.sort(key=lambda item: item[0])

        energy_wh = 0.0

        for i in range(1, len(readings)):
            t1, p1 = readings[i - 1]
            t2, p2 = readings[i]

            dt = t2 - t1
            average_power = (p1 + p2) / 2

            energy_wh += average_power * dt / 3600

        duration = stop_time - start_time

        if len(readings) < 2 or duration <= 0:
            energy_wh = None
            average_power = None
            measurement_method = "Unavailable: insufficient GPU readings"
        else:
            average_power = energy_wh * 3600 / duration
            measurement_method = "NVML GPU power monitoring"

        metrics = {
            "energy_wh": energy_wh,
            "average_gpu_power_w": average_power,
            "duration_seconds": duration,
            "samples": len(readings),
            "measurement_method": measurement_method
        }

        return result, metrics

    finally:
        stop_event.set()

        if monitor_thread.is_alive():
            monitor_thread.join()

        if initialized:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass

