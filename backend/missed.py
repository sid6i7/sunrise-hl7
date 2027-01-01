"""Finds messages that never arrived. If SUN000103 is followed by SUN000105, SUN000104 may be lost."""

import re

from psycopg import Connection

from config import Hospital, load_hospitals

NUMBERED = re.compile(r"(.*?)(\d{1,18})")  # SUN000104 is "SUN" and 104


class NotMissing(Exception):
    """There is no gap here any more. The text says so."""


def find_missed(conn: Connection, hospitals: dict[str, Hospital]) -> list[dict]:
    """Every gap in the message IDs, newest first. Only for hospitals whose IDs go up by one."""
    gaps = []
    for hospital_id, hospital in hospitals.items():
        if not hospital.message_ids_in_sequence:
            continue
        received = conn.execute(
            "SELECT id, message_id FROM messages WHERE hospital = %s AND direction = 'in' ORDER BY id", [hospital_id]
        ).fetchall()
        checked = conn.execute("SELECT * FROM checked_gaps WHERE hospital = %s", [hospital_id]).fetchall()
        for gap in find_gaps(received):
            gap["checked"] = any(covers(row, gap) for row in checked)
            gaps.append(gap | {"hospital_id": hospital_id, "hospital": hospital.name})
    return sorted(gaps, key=lambda gap: gap["row"], reverse=True)


def find_gaps(received: list[dict]) -> list[dict]:
    """Each gap belongs to the row of the message just after it."""
    first_row = {}  # (prefix, number) -> the first message with that ID
    for row in received:
        if match := NUMBERED.fullmatch(row["message_id"] or ""):
            first_row.setdefault((match[1], int(match[2])), row)

    known = sorted(first_row)
    return [
        {"row": first_row[after]["id"], "prefix": after[0], "first": before[1] + 1, "last": after[1] - 1,
         "before": first_row[before]["message_id"], "after": first_row[after]["message_id"]}
        for before, after in zip(known, known[1:])
        if before[0] == after[0] and after[1] - before[1] > 1
    ]


def covers(checked: dict, gap: dict) -> bool:
    """A gap gets smaller when one of its messages arrives late. What is left is still checked."""
    return checked["prefix"] == gap["prefix"] and checked["first"] <= gap["first"] and gap["last"] <= checked["last"]


def show_gap(gap: dict) -> dict:
    width = len(gap["after"]) - len(gap["prefix"])
    return {
        "row": gap["row"],
        "hospital": gap["hospital"],
        "first": f"{gap['prefix']}{gap['first']:0{width}d}",
        "last": f"{gap['prefix']}{gap['last']:0{width}d}",
        "count": gap["last"] - gap["first"] + 1,
        "before": gap["before"],
        "after": gap["after"],
        "checked": gap["checked"],
    }


def mark_gap(conn: Connection, row_id: int, checked: bool) -> dict:
    """A person asked the hospital about the gap before this message, or takes that back."""
    gap = next((gap for gap in find_missed(conn, load_hospitals()[0]) if gap["row"] == row_id), None)
    if not gap:
        raise NotMissing("Nothing is missing here any more.")
    place = [gap["hospital_id"], gap["prefix"], gap["first"], gap["last"]]
    if checked:
        conn.execute(
            "INSERT INTO checked_gaps (hospital, prefix, first, last) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", place
        )
    else:
        conn.execute("DELETE FROM checked_gaps WHERE hospital = %s AND prefix = %s AND first <= %s AND last >= %s", place)
    return show_gap(gap)
