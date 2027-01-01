"""Takes one message from a hospital: keep the original, check it, then save what it says."""

from dataclasses import dataclass, field

from psycopg import Connection

from config import Hospital, UnknownSender, find_hospital, load_hospitals
from hl7 import Message, ParseError, parse, parse_header
from records import Rejected, cancel_order, lock_hospital, save_order, save_patient
from rules import CANCEL, REGISTER, find_problems, is_order


# The server stopped halfway through this message, so nobody finished it or answered the hospital.
STUCK = "(m.status = 'received' AND m.created_at < now() - interval '1 minute')"
PROBLEM = f"(m.direction = 'in' AND (m.status IN ('rejected', 'failed') OR {STUCK}))"


@dataclass
class Result:
    row_id: int
    status: str = "accepted"  # or rejected
    hospital: str | None = None  # None if we do not know the sender
    msg: Message | None = None  # only the header if a later line is broken, None if nothing is readable
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def receive(conn: Connection, raw: bytes) -> Result:
    # Saved on its own first, so the original survives whatever happens next.
    row_id = conn.execute(
        "INSERT INTO messages (direction, status, raw) VALUES ('in', 'received', %s) RETURNING id", [raw]
    ).fetchone()["id"]
    return process(conn, row_id, raw)


def process(conn: Connection, row_id: int, raw: bytes) -> Result:
    """Check one saved message, save what it says, and write the outcome on its row."""
    result = Result(row_id)
    try:
        text = decode(raw)
        result.msg = parse_header(text)
        update(conn, row_id, message_id=result.msg.get("MSH-10"), type=result.msg.get("MSH-9"))
        hospitals, _ = load_hospitals()  # read every time, so a config edit works straight away
        result.hospital = hospital_id = find_hospital(result.msg, hospitals)
        update(conn, row_id, hospital=hospital_id)
        result.msg = parse(text)
        update(conn, row_id, topic=topic(result.msg, hospitals[hospital_id]))

        with conn.transaction():  # the order and its "accepted" mark are saved together or not at all
            save(conn, hospital_id, hospitals[hospital_id], result)
            update(conn, row_id, status="accepted", notes=result.notes, errors=[], checked_at=None)
    except (ParseError, UnknownSender, Rejected) as error:
        result.status, result.notes = "rejected", []
        result.errors = error.problems if isinstance(error, Rejected) else [str(error)]
        update(conn, row_id, status="rejected", errors=result.errors)
    except Exception:
        update(conn, row_id, status="failed", errors=["Something went wrong on our side."])
        raise
    return result


def topic(msg: Message, hospital: Hospital) -> str | None:
    """What a message is about. A rejected one is fixed once we accept another with the same topic.

    The patient is part of it, so a good message about one person never hides a rejected one about another.
    """
    fields, mrn = hospital.fields, msg.get(hospital.mrn.field)
    if is_order(msg):
        parts = [msg.get("ORC-1"), msg.get(fields.order_number), mrn]
    else:
        parts = [msg.get("MSH-9.2"), mrn, msg.get(fields.last_name), msg.get(fields.first_name)]
    return " ".join(parts).lower() if all(parts) else None


class CannotRetry(Exception):
    """This message should not be processed again. The text says why."""


def retry(conn: Connection, row_id: int) -> Result:
    """Process a rejected message again, for example after its hospital's config was fixed."""
    with conn.transaction():  # a crash leaves the message as it was
        row = conn.execute(
            f"SELECT *, {STUCK} AS stuck FROM messages m WHERE id = %s AND direction = 'in' FOR UPDATE", [row_id]
        ).fetchone()
        if not row:
            raise CannotRetry("This message does not exist.")
        if row["status"] == "received" and not row["stuck"]:
            raise CannotRetry("This message is still being processed.")
        if row["status"] == "accepted":
            raise CannotRetry("This message was already accepted.")
        result = process(conn, row_id, row["raw"])
        if result.status == "accepted":
            result.notes.append("Accepted when we tried it again. Our first reply told the hospital it was rejected.")
            update(conn, row_id, notes=result.notes)
    return result


class CannotMark(Exception):
    """This message is not one to deal with. The text says why."""


def mark_message(conn: Connection, row_id: int, checked: bool) -> None:
    """A person has dealt with a rejected message that will not be sent again, or takes that back."""
    found = conn.execute(
        f"UPDATE messages m SET checked_at = CASE WHEN %s THEN now() END WHERE id = %s AND {PROBLEM} RETURNING id",
        [checked, row_id],
    ).fetchone()
    if not found:
        raise CannotMark("This message does not need checking any more.")


def save(conn: Connection, hospital_id: str, hospital: Hospital, result: Result) -> None:
    lock_hospital(conn, hospital_id)
    msg = result.msg
    if problems := find_problems(msg, hospital):
        raise Rejected(*problems)
    if was_accepted_before(conn, hospital_id, msg):
        result.notes.append("The hospital sent this message again. Nothing was changed.")
    elif not is_order(msg) and has_newer_registration(conn, hospital_id, hospital, result):
        result.notes.append("We already have a newer registration for this patient. Nothing was changed.")
    elif not is_order(msg):
        save_patient(conn, hospital_id, hospital, msg, result.notes)
    elif msg.get("ORC-1") == CANCEL:
        cancel_order(conn, hospital_id, hospital, msg, result.notes)
    else:
        save_order(conn, hospital_id, hospital, msg, result.notes, result.row_id)


def has_newer_registration(conn: Connection, hospital_id: str, hospital: Hospital, result: Result) -> bool:
    """Only possible when an old message is tried again. Its details must not replace newer ones."""
    newer = conn.execute(
        "SELECT raw FROM messages WHERE hospital = %s AND id > %s AND type = %s AND status = 'accepted'",
        [hospital_id, result.row_id, REGISTER],
    )
    mrn = result.msg.get(hospital.mrn.field)
    return any(parse(decode(row["raw"])).get(hospital.mrn.field) == mrn for row in newer)


def was_accepted_before(conn: Connection, hospital_id: str, msg: Message) -> bool:
    """Only accepted messages count. A rejected one may be fixed and sent again under the same ID."""
    message_id = msg.get("MSH-10")
    earlier = conn.execute(
        "SELECT raw FROM messages WHERE hospital = %s AND message_id = %s AND direction = 'in'"
        " AND status = 'accepted' ORDER BY id LIMIT 1",
        [hospital_id, message_id],
    ).fetchone()
    if not earlier:
        return False
    if parse(decode(earlier["raw"])).segments != msg.segments:
        raise Rejected(f"Message ID {message_id} was already used for a different message. Please use a new ID.")
    return True


def decode(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8-sig")  # some systems add an invisible mark at the start
    except UnicodeDecodeError:
        raise ParseError("The message is not valid UTF-8 text.") from None
    if "\0" in text:
        raise ParseError("The message contains characters that are not text.")
    return text


def update(conn: Connection, row_id: int, **values) -> None:
    """The column names come from the calls above, never from a message."""
    columns = ", ".join(f"{name} = %s" for name in values)
    conn.execute(f"UPDATE messages SET {columns} WHERE id = %s", [*values.values(), row_id])
