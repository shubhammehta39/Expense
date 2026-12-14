"""Optional: talk to an AI model running on YOUR computer (Ollama or LM Studio).

Only localhost addresses are allowed, so statement data can never be sent to an outside server.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

import requests

BACKENDS = {"Ollama": "http://localhost:11434", "LM Studio": "http://localhost:1234"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _check_local(url: str):
    if urlparse(url).hostname not in _LOCAL_HOSTS:
        raise ValueError("For privacy, only AI servers on this computer (localhost) are allowed.")


def list_models(backend: str, url: str) -> list[str]:
    _check_local(url)
    try:
        if backend == "Ollama":
            r = requests.get(f"{url}/api/tags", timeout=3)
            return [m["name"] for m in r.json().get("models", [])]
        r = requests.get(f"{url}/v1/models", timeout=3)
        return [m["id"] for m in r.json().get("data", [])]
    except Exception:
        return []


def chat(backend: str, url: str, model: str, messages: list[dict], json_mode=False, timeout=300) -> str:
    _check_local(url)
    if backend == "Ollama":
        body = {"model": model, "messages": messages, "stream": False, "options": {"temperature": 0.1}}
        if json_mode:
            body["format"] = "json"
        r = requests.post(f"{url}/api/chat", json=body, timeout=timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]
    body = {"model": model, "messages": messages, "temperature": 0.1}
    r = requests.post(f"{url}/v1/chat/completions", json=body, timeout=timeout)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def _extract_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else {}


def categorize_with_ai(backend, url, model, items: list[tuple[str, float]], categories: list[str],
                       batch=30, progress=None) -> dict[int, str]:
    """items: list of (description, amount). Returns {index: category}."""
    result = {}
    for start in range(0, len(items), batch):
        chunk = items[start:start + batch]
        lines = "\n".join(f"{start + i}: {d[:90]} | {'IN' if a > 0 else 'OUT'} {abs(a):.0f}"
                          for i, (d, a) in enumerate(chunk))
        prompt = ("Categorise each bank transaction into exactly one of these categories:\n"
                  f"{', '.join(categories)}\n\n"
                  "Transactions (index: description | direction amount):\n"
                  f"{lines}\n\n"
                  'Reply with JSON only, like {"12": "Food & Dining", "13": "Other"}. '
                  "If unsure, use \"Other\". Person-to-person UPI payments with only a name are \"Transfers & UPI\".")
        try:
            out = _extract_json(chat(backend, url, model, [{"role": "user", "content": prompt}], json_mode=True))
            for k, v in out.items():
                if str(k).isdigit() and v in categories:
                    result[int(k)] = v
        except Exception:
            pass
        if progress:
            progress(min(1.0, (start + batch) / len(items)))
    return result


SYSTEM_PROMPT = ("You are a personal finance analyst. Answer the user's question using ONLY the data below, "
                 "which is a summary of their own bank/credit-card statements. Negative amounts are money out. "
                 "Show the key numbers, keep it short, and say so if the data can't answer the question.\n\n")

EXPLAIN_PROMPT = ("You explain personal-finance facts in 1-3 friendly sentences. Use ONLY the computed facts given; "
                  "never invent numbers. Add one practical, specific suggestion if relevant.")
