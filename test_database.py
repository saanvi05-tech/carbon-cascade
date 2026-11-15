
from router import route_prompt

prompt = "Explain Ohm's law in two sentences."

result = route_prompt(prompt)

print("\n========== FINAL RESULT ==========")
print("Answer:", result["answer"])
print("Model:", result["model"])
print("Provider:", result["provider"])
print("Complexity:", result["complexity"])
print("Latency:", result["latency_ms"], "ms")
print("Escalated:", result["escalated"])
print("==================================")
