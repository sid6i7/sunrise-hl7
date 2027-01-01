"""Saves patients and orders. Refuses anything that could mix up two people."""

from psycopg import Connection

from config import Hospital
from dates import read_date
from hl7 import Message
from rules import CANCEL, is_order


class Rejected(Exception):
    def __init__(self, *problems: str):
        super().__init__(" ".join(problems))
        self.problems = list(problems)


def read_patient(msg: Message, hospital: Hospital) -> dict:
    fields = hospital.fields
    birth_date = read_date(msg.get(fields.birth_date), hospital.dates.birth_date)
    return {
        "last_name": msg.get(fields.last_name),
        "first_name": msg.get(fields.first_name),
        "middle_name": msg.get(fields.middle_name),
        "birth_date": birth_date.date() if birth_date else None,
        "sex": hospital.sexes.get(msg.get(fields.sex), ""),
        "phone": msg.get(fields.phone),
    }


def lock_hospital(conn: Connection, hospital_id: str) -> None:
    """One change at a time per hospital, until the transaction ends. So two copies of a message cannot
    both be saved, and an order cannot be cancelled while its report is being made final."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [hospital_id])


def find_patient(conn: Connection, hospital_id: str, mrn: str) -> dict | None:
    return conn.execute("SELECT * FROM patients WHERE hospital = %s AND mrn = %s", [hospital_id, mrn]).fetchone()


def save_patient(conn: Connection, hospital_id: str, hospital: Hospital, msg: Message, notes: list[str]) -> int:
    """Add or update a patient and return their row id."""
    mrn = msg.get(hospital.mrn.field)
    new = read_patient(msg, hospital)
    old = find_patient(conn, hospital_id, mrn)
    if not old:
        if is_order(msg) and msg.get("ORC-1") != CANCEL:
            notes.append(f"Patient {mrn} was not registered before this order, so we added them from it.")
        return conn.execute(
            "INSERT INTO patients (hospital, mrn, last_name, first_name, middle_name, birth_date, sex, phone)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            [hospital_id, mrn, *new.values()],
        ).fetchone()["id"]

    if old["birth_date"] and new["birth_date"] and old["birth_date"] != new["birth_date"]:
        raise Rejected(
            f"Patient {mrn} has date of birth {new['birth_date']:%d %B %Y} in this message, "
            f"but we have {old['birth_date']:%d %B %Y}. This may be a different person. Please check the patient ID."
        )

    # A registration may change details. An order only fills in what we do not have yet.
    merged = {}
    for name, value in new.items():
        keep_old = not value or (is_order(msg) and old[name])
        merged[name] = old[name] if keep_old else value
        if value and old[name] and value != old[name] and name != "phone":
            label = name.replace("_", " ")
            action = f"We kept '{old[name]}'" if keep_old else f"It was '{old[name]}'"
            notes.append(f"Patient {mrn}: this message has {label} '{value}'. {action}.")
    conn.execute(
        "UPDATE patients SET last_name = %s, first_name = %s, middle_name = %s, birth_date = %s, sex = %s,"
        " phone = %s WHERE id = %s",
        [*merged.values(), old["id"]],
    )
    return old["id"]


def find_order(conn: Connection, hospital_id: str, number: str, mrn: str) -> dict | None:
    """The order with this number, but only if it belongs to this patient."""
    order = conn.execute(
        "SELECT orders.*, patients.mrn FROM orders JOIN patients ON patients.id = orders.patient_id"
        " WHERE orders.hospital = %s AND orders.number = %s",
        [hospital_id, number],
    ).fetchone()
    if order and order["mrn"] != mrn:
        raise Rejected(f"Order {number} belongs to a different patient, not {mrn}. Please check the patient ID.")
    return order


def save_order(
    conn: Connection, hospital_id: str, hospital: Hospital, msg: Message, notes: list[str], source_id: int
) -> None:
    fields = hospital.fields
    number, code = msg.get(fields.order_number), msg.get(fields.procedure_code)
    old = find_order(conn, hospital_id, number, msg.get(hospital.mrn.field))
    patient_id = save_patient(conn, hospital_id, hospital, msg, notes)

    patient = read_patient(msg, hospital)
    new = {
        "local_code": code,
        "local_name": msg.get(fields.procedure_name),
        "priority": msg.get(fields.priority),
        "scheduled_at": read_date(msg.get(fields.scheduled_at), hospital.dates.date_time),
        "stated_name": " ".join(filter(None, [patient["first_name"], patient["middle_name"], patient["last_name"]])),
        "stated_sex": patient["sex"],
        "source_id": source_id,
    }
    if old and old["local_code"]:
        change_order(conn, hospital, old, new, notes)
        return

    if code not in hospital.procedures:
        notes.append(f"Order {number} needs mapping: we do not know the procedure code '{code}'.")
    if old:  # only its cancellation had arrived
        update_order(conn, old["id"], new)
        notes.append(f"Order {number} arrived after its cancellation, so it stays Cancelled.")
    else:
        conn.execute(
            "INSERT INTO orders (local_code, local_name, priority, scheduled_at, stated_name, stated_sex, source_id,"
            " hospital, number, patient_id, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Scheduled')",
            [*new.values(), hospital_id, number, patient_id],
        )


def change_order(conn: Connection, hospital: Hospital, old: dict, new: dict, notes: list[str]) -> None:
    """The hospital sent an order we already have. A new scan time or priority counts straight away."""
    number = old["number"]
    if old["status"] == "Cancelled":
        raise Rejected(f"Order {number} was already cancelled. Please send a new order number.")
    if old["local_code"] != new["local_code"]:
        raise Rejected(f"Order {number} already exists for {old['local_code']}, not {new['local_code']}.")

    new = {name: value or old[name] for name, value in new.items()}  # a missing value means "not sent"
    changes = []
    if new["scheduled_at"] != old["scheduled_at"]:
        before = f"{old['scheduled_at']:%d %b %Y, %H:%M}" if old["scheduled_at"] else "not given"
        changes.append(f"Scan time is now {new['scheduled_at']:%d %b %Y, %H:%M}. It was {before}.")
    if new["priority"] != old["priority"]:
        now, before = [hospital.priorities.get(order["priority"], order["priority"]) for order in (new, old)]
        changes.append(f"Priority is now {now}. It was {before or 'not given'}.")

    if old["status"] == "Reported":
        if changes:
            raise Rejected(f"Order {number} already has a final report, so it cannot be changed. Please call radiology.")
        notes.append(f"We already had order {number}. Nothing was changed.")
    elif new["source_id"] < old["source_id"]:  # only possible when an old message is tried again
        notes.append(f"We already have a newer message for order {number}. Nothing was changed.")
    else:
        update_order(conn, old["id"], new)
        notes.append(f"Order {number} changed. {' '.join(changes)}" if changes
                     else f"We already had order {number}. Nothing was changed.")


def update_order(conn: Connection, order_id: int, values: dict) -> None:
    """The column names come from save_order, never from a message."""
    columns = ", ".join(f"{name} = %s" for name in values)
    conn.execute(f"UPDATE orders SET {columns} WHERE id = %s", [*values.values(), order_id])


def cancel_order(conn: Connection, hospital_id: str, hospital: Hospital, msg: Message, notes: list[str]) -> None:
    number, mrn = msg.get(hospital.fields.order_number), msg.get(hospital.mrn.field)
    order = find_order(conn, hospital_id, number, mrn)
    if not order:
        # Only the ID and order number matter here, so other patient details are not compared.
        patient = find_patient(conn, hospital_id, mrn)
        patient_id = patient["id"] if patient else save_patient(conn, hospital_id, hospital, msg, notes)
        conn.execute(
            "INSERT INTO orders (hospital, number, patient_id, status) VALUES (%s, %s, %s, 'Cancelled')",
            [hospital_id, number, patient_id],
        )
        notes.append(f"Order {number} was cancelled before we received it. Please check the order number.")
    elif order["status"] == "Reported":
        raise Rejected(f"Order {number} already has a final report, so it cannot be cancelled. Please call radiology.")
    elif order["status"] == "Cancelled":
        notes.append(f"Order {number} was already cancelled. Nothing was changed.")
    else:
        conn.execute("UPDATE orders SET status = 'Cancelled' WHERE id = %s", [order["id"]])
