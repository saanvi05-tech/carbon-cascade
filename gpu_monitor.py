
import pynvml
import time


def monitor_gpu(duration=15, interval=0.2):

    pynvml.nvmlInit()
    handle = pynvml.nvmlDeviceGetHandleByIndex(0)

    readings = []

    print("Starting GPU monitoring...")

    start_time = time.perf_counter()
    next_sample = start_time

    try:
        while time.perf_counter() - start_time < duration:

            current_time = time.perf_counter()

            power = (
                pynvml.nvmlDeviceGetPowerUsage(handle) / 1000
            )

            readings.append((current_time, power))

            next_sample += interval
            time.sleep(max(0, next_sample - time.perf_counter()))

    finally:
        pynvml.nvmlShutdown()

    elapsed = readings[-1][0] - readings[0][0]

    average_power = sum(p for _, p in readings) / len(readings)

    energy_wh = 0

    for i in range(1, len(readings)):
        dt = readings[i][0] - readings[i-1][0]
        avg_power = (readings[i][1] + readings[i-1][1]) / 2
        energy_wh += avg_power * dt / 3600

    print("\n--- GPU ENERGY REPORT ---")
    print("Samples:", len(readings))
    print("Duration:", round(elapsed, 2), "seconds")
    print("Average GPU power:", round(average_power, 3), "W")
    print("Estimated GPU energy:", energy_wh, "Wh")


if __name__ == "__main__":
    monitor_gpu()
