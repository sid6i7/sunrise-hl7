"""Asks Gemini which standard procedure a hospital's own procedure name means."""

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from urllib.request import Request, urlopen

from config import STANDARD_PROCEDURES
from logs import WARNING, log_event

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
TIMEOUT_SECONDS = 8
NONE = "NONE"
# The usual codes for the type of scan. CR and DX are both X-rays.
SCAN_TYPES = {"CT": "CT", "MR": "MRI", "US": "ultrasound", "DX": "X-ray", "CR": "X-ray", "MG": "mammogram"}

# Words in a hospital's name that settle the contrast or the view. Without one, staff are told it was assumed.
SAYS_WITHOUT = re.compile(r"plain|without|w/o|\bnon\b|\bnc", re.IGNORECASE)
SAYS_PA = re.compile(r"\bp\.?a\b|postero", re.IGNORECASE)

INSTRUCTIONS = """You help radiology staff match a hospital's own procedure name to a standard procedure list.
First say what the hospital's name says about contrast and about the X-ray view. Do not guess: if the name does not say
it, answer NOT_SAID. Plain, NC and NCCT mean WITHOUT. CECT and CE mean WITH. "Plain and contrast" and P+C mean
BOTH, which is a different scan from either one. CXR and "1 view" do not say which view: NOT_SAID. Use OTHER for any
view that is not only PA, such as AP, lateral, 2 views, or PA and lateral.
Then pick the standard procedure that is the same scan. The type of scan, the body part, the contrast and the view must
all agree. If the name does not say the contrast, take it as without. If an X-ray name does not say the view, PA is fine.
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
        "generation_config": {"thinking_level": "low"},  # with the default, "minimal", it once misread CECT
        "system_instruction": INSTRUCTIONS,
        "input": f"Standard list:\n{standard}\n\nThe hospital's procedure:\n{scan}",
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": {
                "type": "object",
                "properties": {
                    "contrast": {"type": "string", "enum": ["WITH", "WITHOUT", "BOTH", "NOT_SAID"]},
                    "view": {"type": "string", "enum": ["PA", "OTHER", "NOT_SAID"]},
                    "reason": {"type": "string"},
                    "code": {"type": "string", "enum": [*STANDARD_PROCEDURES, NONE]},
                },
                "required": ["contrast", "view", "reason", "code"],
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
    return check(answer, local_name, modality)


def check(answer: dict, local_name: str, modality: str) -> Suggestion:
    """Hide a suggestion that contradicts the hospital's message, and say what had to be assumed.

    The AI sometimes reads the name correctly and still picks the wrong scan, so we compare the two ourselves.
    """
    standard = STANDARD_PROCEDURES[answer["code"]]
    name, contrast, view = standard["name"], answer["contrast"], answer["view"]
    sent, suggested = SCAN_TYPES.get(modality), SCAN_TYPES[standard["modality"]]
    if sent and sent != suggested:
        return Suggestion("none", reason=f"The closest one is {suggested}, but the message says {sent}.")
    if ("with contrast" in name and contrast != "WITH") or ("without contrast" in name and contrast in ("WITH", "BOTH")):
        return Suggestion("none", reason=f"The closest one is {name}, but the contrast does not match.")
    if "PA view" in name and view == "OTHER":
        return Suggestion("none", reason=f"The closest one is {name}, but the view does not match.")
    assumed = ""
    if "without contrast" in name and not SAYS_WITHOUT.search(local_name):
        assumed = " The name does not mention contrast."
    if "PA view" in name and not SAYS_PA.search(local_name):
        assumed = " The name does not say which view."
    return Suggestion("found", answer["code"], answer["reason"] + assumed)
