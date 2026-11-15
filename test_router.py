
from router import route_prompt

test_prompts = [
    "Explain Ohm's law in two sentences.",
    "Summarize the importance of renewable energy.",
    "Debug this complex Python algorithm and optimize its time complexity."
]

for prompt in test_prompts:

    print("\n" + "=" * 55)
    print("PROMPT:", prompt)

    try:
        result = route_prompt(prompt)

        print("COMPLEXITY:", result["complexity"])
        print("SELECTED MODEL:", result["model"])
        print("PROVIDER:", result["provider"])
        print("REASON:", result["routing_reason"])
        print("LATENCY:", result["latency_ms"], "ms")
        print("ANSWER:", result["answer"])

    except Exception as error:
        print("ERROR:", error)
