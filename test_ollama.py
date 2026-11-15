
import requests

url = "http://localhost:11434/api/chat"

data = {
    "model": "qwen2.5:1.5b",
    "messages": [
        {
            "role": "user",
            "content": "Explain Ohm's law in two sentences."
        }
    ],
    "stream": False
}

try:
    response = requests.post(
        url,
        json=data,
        timeout=180
    )

    response.raise_for_status()

    result = response.json()

    print("\nCARBON CASCADE - LOCAL AI")
    print("-------------------------")
    print("Model:", result["model"])
    print("Response:")
    print(result["message"]["content"])

    print("\nInput tokens:", result.get("prompt_eval_count"))
    print("Output tokens:", result.get("eval_count"))

except requests.exceptions.RequestException as e:
    print("Connection error:", e)
