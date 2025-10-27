# app/ai.py
"""
Minimal Ollama client helper.
This attempts to call a local Ollama HTTP API at OLLAMA_API_URL (default: http://localhost:11434).
If your Ollama setup is different, update OLLAMA_API_URL in environment variables.

Behavior:
- POST /api/generate with JSON: { "model": "<model>", "prompt": "<prompt>", "max_tokens": N, ... }
- Returns the assistant content (string). If Ollama returns a streaming response or different shape,
  you may need to adapt this helper.
"""

import os
import requests
from typing import Optional

OLLAMA_API_URL = os.getenv("OLLAMA_API_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "mistral:7b-instruct-q4_K_M")
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "30"))

def generate_text(prompt: str, model: Optional[str] = None, max_tokens: int = 256, temperature: float = 0.0) -> str:
    """
    Ask Ollama to generate a text response for a prompt.
    Returns a string result (best-effort).
    NOTE: The exact JSON response shape of Ollama may vary by version. This function tries common shapes,
    but if you get unexpected responses, inspect the HTTP response body and adapt.
    """
    model = model or OLLAMA_MODEL
    url = OLLAMA_API_URL.rstrip("/") + "/api/generate"

    payload = {
        "model": model,
        "prompt": prompt,
        "max_tokens": max_tokens,
        "temperature": temperature
    }

    try:
        resp = requests.post(url, json=payload, timeout=OLLAMA_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as e:
        # Provide an informative message to the caller
        raise RuntimeError(f"Ollama request failed: {e}")

    # Try to extract text:
    try:
        data = resp.json()
    except ValueError:
        # Not JSON: return raw text
        return resp.text

    # Typical shapes:
    # 1) { "choices": [ { "message": { "content": "..." } } ] }
    if isinstance(data, dict):
        if "choices" in data and isinstance(data["choices"], list) and data["choices"]:
            first = data["choices"][0]
            # nested message.content
            if isinstance(first, dict) and "message" in first and isinstance(first["message"], dict):
                return first["message"].get("content", "") or ""
            # maybe "text" or "content"
            if isinstance(first, dict) and "text" in first:
                return first["text"] or ""
            if isinstance(first, dict) and "content" in first:
                return first["content"] or ""
        # fallback to any top-level 'output' or 'result' fields
        for k in ("output", "result", "text", "content"):
            if k in data and isinstance(data[k], str):
                return data[k]
    # fallback: stringify
    return str(data)
