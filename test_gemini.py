
import os
from dotenv import load_dotenv
from google import genai

# Load API key
load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")
model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

if not api_key:
    raise ValueError("Gemini API key not found in .env")

# Connect to Gemini
client = genai.Client(api_key=api_key)

# Send test prompt
response = client.models.generate_content(
    model=model,
    contents="Explain Ohm's law in two sentences."
)

print("\nCARBON CASCADE - CLOUD AI")
print("-------------------------")
print("Model:", model)
print("Response:")
print(response.text)
