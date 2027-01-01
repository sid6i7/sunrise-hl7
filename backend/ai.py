"""Asks Gemini which standard procedure a hospital's own procedure name means."""

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from urllib.request import Request, urlopen

from config import STANDARD_PROCEDURES
from logs import WARNING, log_event

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
TIMEOUT_SECONDS = 8
NONE = "NONE"

INSTRUCTIONS = """You help radiology staff match a hospital's own procedure name to a standard procedure list.
Pick a standard procedure only if the type of scan, the body part and the use of contrast all agree with
the hospital's name. If the name does not mention contrast, treat it as without contrast.
If nothing on the list is the same scan, answer NONE. A wrong match is worse than no match.
Hospitals in India often shorten names: USG is ultrasound, Abd is abdomen, LS is lumbar spine.
Give the reason in one plain sentence of at most 15 words, for a busy staff member."""


@dataclass(frozen=True)
class Suggestion:
    status: str  # found, none (nothing on the list fits), off (no key) or unavailable (the AI is slow or down)
    code: str | None = None
    reason: str | None = None


def suggest_procedure(local_code: str, local_name: str, modality: str) -> Suggestion:
    """Never raises. Staff can always pick from the list, so an AI problem must not stop them."""
    if not os.environ.get("GEMINI_API_KEY"):
        return Suggestion("off")
    try:
        return ask(local_code, local_name, modality)
    except Exception as error:  # anything at all: no network, a timeout or a strange answer
        log_event("no_ai_suggestion", WARNING, code=local_code, error=repr(error))
        return Suggestion("unavailable")


@lru_cache(maxsize=500)  # only answers are remembered. A failure raises, so it is tried again next time
def ask(local_code: str, local_name: str, modality: str) -> Suggestion:
    standard = "\n".join(f"{code}: {p['name']} ({p['modality']})" for code, p in STANDARD_PROCEDURES.items())
    scan = json.dumps({"code": local_code, "name": local_name, "modality": modality}, ensure_ascii=False)
    body = {
        "model": MODEL,
        "store": False,
        "system_instruction": INSTRUCTIONS,
        "input": f"Standard list:\n{standard}\n\nThe hospital's procedure:\n{scan}",
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "code": {"type": "string", "enum": [*STANDARD_PROCEDURES, NONE]},
                },
                "required": ["reason", "code"],
            },
        },
    }
    headers = {
        "x-goog-api-key": os.environ["GEMINI_API_KEY"],
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }
    with urlopen(Request(URL, json.dumps(body).encode(), headers), timeout=TIMEOUT_SECONDS) as response:
        steps = json.load(response)["steps"]
    text = "".join(part["text"] for step in steps if step["type"] == "model_output" for part in step["content"])
    answer = json.loads(text)
    if answer["code"] == NONE:
        return Suggestion("none", reason=answer["reason"])
    if answer["code"] not in STANDARD_PROCEDURES:
        raise ValueError(f"the AI answered with an unknown code, {answer['code']!r}")
    return Suggestion("found", answer["code"], answer["reason"])
