"""Reads what the two screens show. Nothing here changes data."""

import re
from collections import defaultdict

from psycopg import Connection

from config import STANDARD_PROCEDURES, load_hospitals
from hl7 import Message, ParseError, parse
from intake import PROBLEM, STUCK
from missed import find_missed, show_gap
from rules import CANCEL, is_order

# A priority we do not know sits above Routine, so it is seen and not quietly treated as Routine.
PRIORITY_ORDER = ["Urgent", "ASAP", "Unknown", "Routine"]

# People who may be one person with two IDs: two of birth date, phone and name must be the same.
# The last 10 digits, so +91 90000 00001 and 9000000001 count as the same phone.
# The name in alphabetical order, so first and last name can be swapped.
DUPLICATES = r"""
WITH people AS (
    SELECT id, hospital, birth_date,
           nullif(right(regexp_replace(phone, '\D', '', 'g'), 10), '') AS phone,
           nullif(least(lower(first_name), lower(last_name)) || ' ' || greatest(lower(first_name), lower(last_name)), ' ') AS name
    FROM patients
), pairs AS (
    SELECT a.id, b.id AS other FROM people a JOIN people b USING (hospital, birth_date, phone)
    UNION SELECT a.id, b.id FROM people a JOIN people b USING (hospital, birth_date, name)
    UNION SELECT a.id, b.id FROM people a JOIN people b USING (hospital, phone, name)
)
SELECT pairs.id AS patient_id, patients.* FROM pairs JOIN patients ON patients.id = pairs.other
WHERE pairs.id <> pairs.other ORDER BY patients.mrn
"""


def person(row: dict) -> dict:
    names = [row["first_name"], row["middle_name"], row["last_name"]]
    return {
        "mrn": row["mrn"],
        "name": " ".join(name for name in names if name),
        "birthDate": row["birth_date"].isoformat() if row["birth_date"] else None,
        "sex": row["sex"],
        "phone": row["phone"],
    }


def names_agree(one: str, other: str) -> bool:
    """True if these could be one person's name. A missing middle name, an initial or another order is fine."""
    short, long = sorted([re.findall(r"\w+", one.lower()), re.findall(r"\w+", other.lower())], key=len)
    return all(any(a == b or a == b[0] or b == a[0] for b in long) for a in short)


def other_person(row: dict) -> dict | None:
    """Who the order names, if that does not look like the patient we have under this ID."""
    patient_name = f"{row['first_name']} {row['middle_name']} {row['last_name']}"
    sex_differs = {row["stated_sex"], row["sex"]} == {"F", "M"}
    if names_agree(row["stated_name"] or "", patient_name) and not sex_differs:
        return None
    return {"name": row["stated_name"], "sex": row["stated_sex"]}


def find_repeats(rows: list[dict]) -> dict[int, list[str]]:
    """Orders for the same patient, scan and time, by order row id. Somebody may have clicked twice."""
    same = defaultdict(list)
    for row in rows:
        if row["local_code"] and row["status"] != "Cancelled":
            same[row["patient_id"], row["local_code"], row["scheduled_at"]].append(row)
    return {row["id"]: [other["number"] for other in group if other is not row] for group in same.values() for row in group}


def list_orders(conn: Connection) -> list[dict]:
    """Open orders first, the most urgent and earliest at the top. Then reported and cancelled ones."""
    hospitals, _ = load_hospitals()
    duplicates: dict[int, list[dict]] = {}
    for row in conn.execute(DUPLICATES):
        duplicates.setdefault(row["patient_id"], []).append(person(row))

    orders = []
    rows = conn.execute(
        "SELECT patients.*, reports.findings, reports.finalised_at, reports.message_id, orders.*"
        " FROM orders JOIN patients ON patients.id = orders.patient_id"
        " LEFT JOIN reports ON reports.order_id = orders.id"
        " ORDER BY orders.scheduled_at NULLS FIRST, orders.id"
    ).fetchall()
    repeats = find_repeats(rows)
    for row in rows:
        hospital = hospitals.get(row["hospital"])
        standard_code = row["standard_code"] or (hospital and hospital.procedures.get(row["local_code"]))
        standard = STANDARD_PROCEDURES.get(standard_code, {})
        approved = hospital and hospital.approved_on_screen(row["local_code"])
        priorities = hospital.priorities if hospital else {}
        orders.append({
            "id": row["id"],
            "number": row["number"],
            "hospital": hospital.name if hospital else row["hospital"],
            "patient": person(row),
            "duplicates": duplicates.get(row["patient_id"], []),
            "otherPerson": other_person(row) if row["status"] == "Scheduled" else None,
            "repeats": repeats.get(row["id"], []) if row["status"] == "Scheduled" else [],
            "procedure": standard.get("name") or row["local_name"] or row["local_code"],
            "modality": standard.get("modality"),
            "localCode": row["local_code"],
            "localName": row["local_name"],
            "standardCode": standard_code,
            "needsMapping": bool(row["local_code"]) and not standard_code,
            "approvedOnScreen": bool(approved) and approved == standard_code,
            "priority": priorities.get(row["priority"], "Unknown"),
            "priorityCode": row["priority"],
            "scheduledAt": row["scheduled_at"].isoformat() if row["scheduled_at"] else None,
            "status": row["status"],
            "report": {
                "findings": row["findings"],
                "finalisedAt": row["finalised_at"].isoformat(),
                "messageRow": row["message_id"],
            } if row["findings"] else None,
        })
    return sorted(orders, key=lambda o: (o["status"] != "Scheduled", PRIORITY_ORDER.index(o["priority"])))


# A rejected message is fixed once we accept it again, or accept a corrected one about the same thing. The same
# text also counts, because a message from a sender we did not know has no hospital to compare.
FIXED = """EXISTS (
    SELECT 1 FROM messages later
    WHERE later.id > m.id AND later.status = 'accepted'
      AND ((later.hospital = m.hospital AND later.message_id = m.message_id)
        OR (later.hospital = m.hospital AND later.topic = m.topic)
        OR md5(later.raw) = md5(m.raw))
)"""
TO_FIX = f"({PROBLEM} AND m.checked_at IS NULL AND NOT {FIXED})"
MESSAGES = f"""
SELECT m.*, reply.raw AS reply, {STUCK} AS stuck, {PROBLEM} AND {FIXED} AS fixed
FROM messages m LEFT JOIN messages reply ON reply.reply_to = m.id
WHERE m.reply_to IS NULL
"""


def messages_to_fix(conn: Connection) -> list[int]:
    """Row ids of the rejected messages nobody has fixed or checked yet, oldest first."""
    return [row["id"] for row in conn.execute(f"SELECT m.id FROM messages m WHERE {TO_FIX} ORDER BY m.id")]


def list_messages(conn: Connection, limit: int = 50, to_fix: bool = False, open_id: int | None = None) -> dict:
    """Newest first, or only what is still to fix. Our reply is shown with the message it answers.

    open_id is the message open on screen. It may be too old to be in the list.
    """
    hospitals, config_problems = load_hospitals()
    only = f"AND {TO_FIX}" if to_fix else ""
    rows = conn.execute(f"{MESSAGES} {only} ORDER BY m.id DESC LIMIT %s", [limit]).fetchall()
    opened = conn.execute(f"{MESSAGES} AND m.id = %s", [open_id]).fetchone() if open_id else None
    counts = conn.execute(
        f"SELECT count(*) AS total, count(*) FILTER (WHERE {TO_FIX}) AS rejected FROM messages m WHERE reply_to IS NULL"
    ).fetchone()

    gaps = find_missed(conn, hospitals)
    unchecked = [gap for gap in gaps if not gap["checked"]]
    listed = {row["id"] for row in rows}
    missed = unchecked[:limit] if to_fix else [gap for gap in gaps if gap["row"] in listed]
    return {
        "messages": [show_message(row, hospitals) for row in rows],
        "missed": [show_gap(gap) for gap in missed],
        "open": show_message(opened, hospitals) if opened else None,
        "total": counts["total"],
        "rejected": counts["rejected"],
        "toFix": counts["rejected"] + len(unchecked),
        "more": max(counts["rejected"], len(unchecked)) > limit if to_fix else counts["total"] > limit,
        "configProblems": config_problems,
    }


def show_message(row: dict, hospitals: dict) -> dict:
    hospital = hospitals.get(row["hospital"])
    text = row["raw"].decode("utf-8", "replace")
    stopped = ["Our server stopped before it finished this message."] if row["stuck"] else []
    return {
        "id": row["id"],
        "direction": row["direction"],
        "status": "failed" if row["stuck"] else row["status"],
        "fixed": row["fixed"],
        "checked": row["checked_at"] is not None,
        "messageId": row["message_id"],
        "hospital": hospital.name if hospital else None,
        "errors": row["errors"] or stopped,
        "notes": row["notes"],
        "raw": text,
        "reply": row["reply"].decode() if row["reply"] else None,
        "createdAt": row["created_at"].isoformat(),
        **describe(text, hospital),
    }


def describe(text: str, hospital) -> dict:
    """What a message is about, in words: its kind, and the order and patient it names."""
    try:
        msg = parse(text)
    except ParseError:
        return {"kind": "Unreadable", "order": None, "mrn": None}
    order = msg.get(hospital.fields.order_number) if hospital else ""
    mrn = msg.get(hospital.mrn.field) if hospital else ""
    return {"kind": kind(msg), "order": order or None, "mrn": mrn or None}


def kind(msg: Message) -> str:
    if msg.get("MSH-9.1") == "ADT":
        return "Registration"
    if msg.get("MSH-9.1") == "ORU":
        return "Report"
    if is_order(msg):
        return "Cancellation" if msg.get("ORC-1") == CANCEL else "New order"
    return msg.get("MSH-9") or "Unknown"
