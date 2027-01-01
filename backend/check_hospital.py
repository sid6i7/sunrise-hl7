"""Shows how the app would read a hospital's messages. Nothing is sent or saved.

    python check_hospital.py messages.txt

Use it before sending, to catch a wrong setting while it is still easy to fix.
"""

import sys
from pathlib import Path

from config import STANDARD_PROCEDURES, Hospital, UnknownSender, find_hospital, load_hospitals
from dates import read_date
from hl7 import Message, ParseError, parse
from records import read_patient
from rules import CANCEL, find_problems, is_order
from send_samples import read_messages


def describe_patient(msg: Message, hospital: Hospital) -> str:
    patient = read_patient(msg, hospital)
    name = " ".join(filter(None, [patient["first_name"], patient["middle_name"], patient["last_name"]]))
    # The month as a word, so a swapped day and month is easy to see.
    born = f"{patient['birth_date']:%d %B %Y}" if patient["birth_date"] else "not read"
    parts = [msg.get(hospital.mrn.field) or "no ID", name or "no name", f"born {born}"]
    return ", ".join([*parts, f"sex {patient['sex'] or 'not read'}", f"phone {patient['phone'] or 'not given'}"])


def describe_order(msg: Message, hospital: Hospital) -> str:
    fields = hospital.fields
    number, code = msg.get(fields.order_number) or "no number", msg.get(fields.procedure_code)
    action = "cancel" if msg.get("ORC-1") == CANCEL else "new"
    standard = STANDARD_PROCEDURES.get(hospital.procedures.get(code), {}).get("name", "needs mapping")
    return f"{action} {number}, {code} ({msg.get(fields.procedure_name)}) is: {standard}"


def describe_scan(msg: Message, hospital: Hospital) -> str:
    fields = hospital.fields
    time = read_date(msg.get(fields.scheduled_at), hospital.dates.date_time)
    priority = msg.get(fields.priority)
    return f"{f'{time:%d %B %Y, %H:%M}' if time else 'time not read'}, {hospital.priorities.get(priority, 'Unknown')} ({priority})"


def check(raw: str, hospitals: dict[str, Hospital]) -> list[str]:
    """One message, as lines to print."""
    try:
        msg = parse(raw)
        hospital = hospitals[find_hospital(msg, hospitals)]
    except (ParseError, UnknownSender) as error:
        return [f"  REJECT   {error}"]
    lines = [f"  Patient  {describe_patient(msg, hospital)}"]
    if is_order(msg):
        lines += [f"  Order    {describe_order(msg, hospital)}", f"  Scan     {describe_scan(msg, hospital)}"]
    problems = find_problems(msg, hospital)
    return lines + ([f"  REJECT   {problem}" for problem in problems] or ["  ACCEPT"])


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    hospitals, config_problems = load_hospitals()
    for problem in config_problems:
        print(f"Config not usable: {problem}")
    for number, raw in enumerate(read_messages(Path(sys.argv[1]).read_text()), start=1):
        print("\n".join([f"\nMessage {number}", *check(raw, hospitals)]))


if __name__ == "__main__":
    main()
