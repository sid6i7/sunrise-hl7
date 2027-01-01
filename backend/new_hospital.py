"""Starts the config file for a new hospital from its sample messages.

    python new_hospital.py "Lakeview Diagnostics" messages.txt

It fills in what the messages make clear. Anything a person must decide is left as "", and the app does not
use the file until every "" is gone. It never changes an existing file.
"""

import json
import re
import sys
from collections import Counter
from itertools import product
from pathlib import Path

import config
from config import STANDARD_PROCEDURES, Fields, Hospital
from dates import read_date
from hl7 import Message, ParseError, parse
from send_samples import read_messages

DAYS = [order.replace("-", mark) for mark in ("", "-", "/", ".", " ")
        for order in ("%Y-%m-%d", "%d-%m-%Y", "%m-%d-%Y", "%d-%b-%Y")]
TIMES = ["%H%M%S", "%H%M", "%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p"]
DATE_TIMES = DAYS + [day + gap + time for day, gap, time in product(DAYS, ("", " ", "T"), TIMES)]

USUAL = Fields()  # where HL7 normally keeps each value
PRIORITIES = Hospital.model_fields["priorities"].default
SEXES = Hospital.model_fields["sexes"].default
WORK_PHONE = "PID-14.1"


class CannotStart(Exception):
    """The config file was not created. The text says why."""


def values(messages: list[Message], path: str) -> list[str]:
    """The different values found at one position, in the order they first appear."""
    return list(dict.fromkeys(value for msg in messages if (value := msg.get(path))))


def find_formats(dates: list[str], formats: list[str]) -> list[str]:
    """The formats that read the most dates. More than one means the day and month could be swapped."""
    fits = {f: sum(read_date(date, f) is not None for date in dates) for f in formats}
    most = max(fits.values())
    return [f for f in formats if fits[f] == most] if most else []


def find_ids(messages: list[Message]) -> dict[str, list[str]]:
    """Every position on the PID line that could hold the patient ID, with its values."""
    known = {int(re.search(r"PID-(\d+)", path)[1]) for path in [*dict(USUAL).values(), WORK_PHONE] if "PID" in path}
    found = {}
    for msg in messages:
        repeat_mark = msg.separators["R"]
        for position, value in enumerate(msg.find_segment("PID")):
            if position < 2 or position in known:  # 0 is "PID" itself and 1 is only a line number
                continue
            for repeat in range(1, value.count(repeat_mark) + 2):
                path = f"PID-{position}{f'[{repeat}]' if repeat > 1 else ''}.1"
                if re.search(r"\d", msg.get(path)):
                    found[path] = values(messages, path)
    return found


def pattern_for(ids: list[str]) -> str:
    """RB-2026-0412 becomes RB-\\d+-\\d+. If the IDs differ in shape, the most common shape wins."""
    shapes = Counter(re.sub(r"\d+", r"\\d+", re.sub(r"([.^$*+?{}\[\]\\|()])", r"\\\1", id)) for id in ids)
    return shapes.most_common(1)[0][0]


class Summary:
    """What we tell the person who finishes the config."""

    def __init__(self):
        self.filled, self.to_do, self.look = [], [], []

    def __str__(self) -> str:
        sections = {"Filled in, please check": self.filled, "For you to fill in": self.to_do, "Also look at": self.look}
        return "\n".join(line for title, lines in sections.items() for line in ["", title, *(f"  {line}" for line in lines)])


def draft(name: str, messages: list[Message]) -> tuple[dict, str]:
    """The new config, and a summary of what was filled in and what a person must decide."""
    summary = Summary()
    hospital = {
        "name": name,
        "senders": draft_senders(messages, summary),
        "mrn": draft_patient_id(messages, summary),
        "dates": draft_dates(messages, summary),
        **draft_fields(messages, summary),
        "procedures": draft_procedures(messages, summary),
        **draft_codes("priorities", "Priorities", USUAL.priority, PRIORITIES, "Urgent, ASAP or Routine", messages, summary),
        **draft_codes("sexes", "Sexes", USUAL.sex, SEXES, "F, M, O or U", messages, summary),
        "message_ids_in_sequence": False,
    }
    summary.look.append("Message IDs are " + ", ".join(values(messages, "MSH-10")) + ".")
    summary.look.append("If they go up by one, set message_ids_in_sequence to true.")
    return hospital, str(summary)


def draft_senders(messages: list[Message], summary: Summary) -> list[dict]:
    senders = list(dict.fromkeys((msg.get("MSH-3"), msg.get("MSH-4")) for msg in messages))
    summary.filled += [f"Sender        {application} / {facility}" for application, facility in senders]
    if len(senders) > 1:
        summary.look.append("There is more than one sender. Check that they all belong to this hospital.")
    return [{"application": application, "facility": facility} for application, facility in senders]


def draft_patient_id(messages: list[Message], summary: Summary) -> dict:
    """Always left blank. A wrong patient ID mixes up patients, so a person picks from the choices."""
    summary.to_do.append("Patient ID    Use the line whose IDs look like the ones the hospital described:")
    for path, ids in find_ids(messages).items():
        summary.to_do.append(f"  {', '.join(ids[:3])}")
        summary.to_do.append(f'      "mrn": {json.dumps({"field": path, "pattern": pattern_for(ids)})},')
    return {"field": "", "pattern": ""}


def draft_dates(messages: list[Message], summary: Summary) -> dict:
    scan_times = values(messages, USUAL.scheduled_at) or values(messages, "MSH-7")
    return {
        "birth_date": draft_date("Birth date", values(messages, USUAL.birth_date), DAYS, summary),
        "date_time": draft_date("Scan time", scan_times, DATE_TIMES, summary),
    }


def draft_date(label: str, dates: list[str], formats: list[str], summary: Summary) -> str:
    """The one format that fits, or "" if a person must decide."""
    fits = find_formats(dates, formats)
    if not fits:
        examples = ", ".join(dates[:3]) or "(no dates in the messages)"
        summary.to_do.append(f"{label:<13} No format found for: {examples}")
        return ""
    if len(fits) > 1:
        summary.to_do.append(
            f"{label:<13} {dates[0]} fits {' and '.join(fits)}. See if another date settles it, or ask the hospital.")
        return ""
    good = [date for date in dates if read_date(date, fits[0])]
    summary.filled.append(f"{label:<13} {fits[0]}   so {good[0]} is {read_date(good[0], fits[0]):%d %B %Y}")
    summary.look += [f"{label} '{date}' does not fit {fits[0]}." for date in dates if date not in good]
    return fits[0]


def draft_fields(messages: list[Message], summary: Summary) -> dict:
    """Only the values this hospital keeps somewhere unusual."""
    fields = {}
    empty = {field: path for field, path in USUAL if not values(messages, path)}
    if "phone" in empty and (phones := values(messages, WORK_PHONE)):
        del empty["phone"]
        fields["phone"] = WORK_PHONE
        summary.filled.append(f"Phone         {WORK_PHONE}   {phones[0]}. Nothing in the usual {USUAL.phone}")
    empty.pop("middle_name", None)  # many people have none
    for field, path in empty.items():
        name = field.replace("_", " ")
        summary.look.append(f'No {name} in the usual {path}. If it is somewhere else, add it to "fields".')
    return {"fields": fields} if fields else {}


def draft_procedures(messages: list[Message], summary: Summary) -> dict:
    procedures = {msg.get(USUAL.procedure_code): msg.get(USUAL.procedure_name) for msg in messages}
    procedures.pop("", None)  # registrations have no procedure
    if procedures:
        summary.to_do.append("Procedures    Put 5C's code next to each one. Delete the line if none is the same scan:")
        summary.to_do += [f"  {code:<18} {label}" for code, label in procedures.items()]
        summary.to_do.append("5C's codes")
        summary.to_do += [f"  {code:<18} {scan['name']}" for code, scan in STANDARD_PROCEDURES.items()]
    return dict.fromkeys(procedures, "")


def draft_codes(
    setting: str, label: str, path: str, usual: dict, choices: str, messages: list[Message], summary: Summary
) -> dict:
    """A hospital's own codes, with a blank for each one we do not know. Nothing if all are the usual ones."""
    codes = values(messages, path)
    if not set(codes) - set(usual):
        return {}
    summary.to_do.append(f"{label:<13} Put {choices} next to: {', '.join(codes)}")
    return {setting: {code: usual.get(code, "") for code in codes}}


def start(name: str, text: str) -> tuple[Path, str]:
    """Create the config file. Returns its path and the summary to print."""
    messages, skipped = [], []
    for number, raw in enumerate(read_messages(text), start=1):
        try:
            messages.append(parse(raw))
        except ParseError as error:
            skipped.append(f"Could not read message {number}. {error}")
    if not messages:
        raise CannotStart("\n".join(["There are no readable messages in the file.", *skipped]))

    hospital_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not hospital_id:
        raise CannotStart("Give the hospital's name in quotes.")
    path = config.HOSPITALS / f"{hospital_id}.json"
    if path.exists():
        raise CannotStart(f"{path.name} already exists. Nothing was changed.")

    hospital, summary = draft(name, messages)
    for other_id, other in config.load_hospitals()[0].items():
        if any(sender.model_dump() in hospital["senders"] for sender in other.senders):
            raise CannotStart(f"{other_id}.json already has this sender. The app refuses messages that two files claim.")

    path.write_text(json.dumps(hospital, indent=2, ensure_ascii=False) + "\n")
    return path, "\n".join([*skipped, summary])


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        path, summary = start(sys.argv[1], Path(sys.argv[2]).read_text())
    except (CannotStart, OSError) as error:
        sys.exit(str(error))
    print(f"Created {path}{summary}")


if __name__ == "__main__":
    main()
