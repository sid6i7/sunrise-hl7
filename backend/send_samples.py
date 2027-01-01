"""Plays the hospital: sends messages to the app and prints each reply.

    python send_samples.py                    the six Sunrise messages, waiting for Enter before each one
    python send_samples.py --all              the six Sunrise messages, without waiting
    python send_samples.py messages.txt       every message in a file, even if copied from a PDF
"""

import re
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from hl7 import Message, parse

URL = "http://localhost:8000/hl7"
SAMPLES = Path(__file__).parent.parent / "samples"


def read_messages(text: str) -> list[str]:
    """Split a file into messages. Lines that wrapped when copied are joined back to the line above."""
    messages: list[list[str]] = []
    for line in filter(None, map(str.strip, text.splitlines())):
        if line.startswith("MSH"):
            messages.append([line])
        elif re.fullmatch(r"Message \d+:?", line, re.IGNORECASE) or not messages:
            continue  # a heading
        elif re.match(r"[A-Z][A-Z0-9]{2}\|", line):
            messages[-1].append(line)
        else:
            print(f"(joined a wrapped line: ...{messages[-1][-1][-20:]} + {line[:20]}...)")
            messages[-1][-1] += " " + line
    return ["\r".join(lines) + "\r" for lines in messages]


def describe(msg: Message) -> str:
    """What one of the Sunrise messages asks for, in words."""
    name = f"{msg.get('PID-5.2')} {msg.get('PID-5.1')}"
    if msg.get("MSH-9.1") == "ADT":
        return f"register {name}, {msg.get('PID-3.1')}"
    if msg.get("ORC-1") == "CA":
        return f"cancel order {msg.get('ORC-2')} for {name}"
    return f"new order {msg.get('ORC-2')} for {name}, {msg.get('OBR-4.2')}"


def send(message: str) -> str:
    with urlopen(Request(URL, message.encode(), {"Content-Type": "text/plain"})) as response:
        reply = parse(response.read().decode())
    code, reasons = reply.get("MSA-1"), reply.get("MSA-3")
    return f"{code}, accepted" if code == "AA" else f"{code}, rejected. {reasons}"


def main() -> None:
    names = [name for name in sys.argv[1:] if name != "--all"]
    files = [Path(name) for name in names] or sorted(SAMPLES.glob("*.hl7"))
    messages = [message for file in files for message in read_messages(file.read_text())]
    if not messages:
        sys.exit(f"Found no messages in {', '.join(names) or SAMPLES.resolve()}.")
    if names or "--all" in sys.argv or not sys.stdin.isatty():
        for number, message in enumerate(messages, start=1):
            print(f"{number}. {parse(message).get('MSH-10')}: {send(message)}")
        return
    for number, message in enumerate(messages, start=1):
        print(f"\nMessage {number} of {len(messages)}: {describe(parse(message))}")
        input("Press Enter to send ")
        print(f"  Reply: {send(message)}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
    except URLError as error:
        sys.exit(f"Could not send the message: {error}. Check that the app is running.")
