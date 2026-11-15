
from codecarbon import EmissionsTracker
from providers import run_local


def measure_local_energy(prompt):

    tracker = EmissionsTracker(
        project_name="Carbon_Cascade",
        measure_power_secs=1,
        save_to_file=False,
        log_level="error"
    )

    tracker.start()

    try:
        result = run_local(prompt)
    finally:
        tracker.stop()

    data = tracker.final_emissions_data

    if data:
        result["energy_kwh"] = data.energy_consumed
        result["co2e_g"] = data.emissions * 1000
    else:
        result["energy_kwh"] = None
        result["co2e_g"] = None

    return result


if __name__ == "__main__":

    prompt = "Explain Ohm's law in two sentences."

    result = measure_local_energy(prompt)

    print("\n--- CARBON CASCADE MEASUREMENT ---")
    print("Model:", result["model"])
    print("Provider:", result["provider"])
    print("Latency:", result["latency_ms"], "ms")
    print("Energy:", result["energy_kwh"], "kWh")
    print("Emissions:", result["co2e_g"], "g CO2eq")
    print("Answer:", result["answer"])
