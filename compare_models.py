
import json
import csv
import os
from providers import run_local, run_gemini

OUTPUT_FILE = "model_comparison.csv"


def compare_models():

    with open("prompts.json", "r", encoding="utf-8") as file:
        prompts = json.load(file)

    completed_ids = set()

    if os.path.exists(OUTPUT_FILE):
        with open(OUTPUT_FILE, "r", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                completed_ids.add(int(row["prompt_id"]))

    fields = [
        "prompt_id",
        "category",
        "prompt",
        "qwen_latency_ms",
        "gemini_latency_ms",
        "qwen_answer",
        "gemini_answer"
    ]

    if not os.path.exists(OUTPUT_FILE):
        with open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()

    for item in prompts:

        prompt_id = item["id"]

        if prompt_id in completed_ids:
            print(f"Skipping completed prompt {prompt_id}")
            continue

        print(f"\nProcessing prompt {prompt_id}/20")

        prompt = item["prompt"]

        try:
            local_result = run_local(prompt)

            print("Qwen latency:", local_result["latency_ms"])

            gemini_result = run_gemini(prompt)

            print("Gemini latency:", gemini_result["latency_ms"])

            row = {
                "prompt_id": prompt_id,
                "category": item["category"],
                "prompt": prompt,
                "qwen_latency_ms": local_result["latency_ms"],
                "gemini_latency_ms": gemini_result["latency_ms"],
                "qwen_answer": local_result["answer"],
                "gemini_answer": gemini_result["answer"]
            }

            with open(OUTPUT_FILE, "a", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writerow(row)

            print("Prompt saved successfully!")

        except Exception as error:

            print("\nAPI or inference error:", error)
            print("Stopping benchmark. Completed results are preserved.")
            break

    print("\nComparison process finished.")
    print("Saved results:", OUTPUT_FILE)


if __name__ == "__main__":
    compare_models()
