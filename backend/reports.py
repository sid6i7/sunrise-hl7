"""Makes a radiologist's report final and creates the message for the hospital."""

from datetime import datetime

from psycopg import Connection

from config import load_hospitals
from hl7 import parse
from intake import decode
from outgoing import build_report
from records import lock_hospital


class CannotFinalise(Exception):
    """The report cannot be made final. The text tells the radiologist why."""


def finalise(conn: Connection, order_id: int, findings: str) -> None:
    if not findings.strip():
        raise CannotFinalise("Write the findings first.")
    with conn.transaction():  # the report, its message and the new status are saved together
        order = find(conn, order_id)
        lock_hospital(conn, order["hospital"])
        order = find(conn, order_id)  # again, because a cancellation may have arrived just before the lock
        if order["status"] == "Cancelled":
            raise CannotFinalise("The hospital has cancelled this order.")
        if order["status"] == "Reported":
            raise CannotFinalise("This order already has a final report.")

        hospital = load_hospitals()[0].get(order["hospital"])
        if not hospital:
            raise CannotFinalise("This hospital's config file is missing or has a mistake. See the message log.")
        standard_code = hospital.procedures.get(order["local_code"])
        if not standard_code:
            raise CannotFinalise("The procedure needs mapping first.")
        source = conn.execute("SELECT raw FROM messages WHERE id = %s", [order["source_id"]]).fetchone()
        message_id = f"RPT{order_id}"  # an order gets one final report, so this is never reused
        oru = build_report(
            message_id, parse(decode(source["raw"])), findings, datetime.now().strftime(hospital.dates.date_time)
        )
        row_id = conn.execute(
            "INSERT INTO messages (direction, status, raw, hospital, message_id, type)"
            " VALUES ('out', 'created', %s, %s, %s, 'ORU^R01') RETURNING id",
            [oru.encode(), order["hospital"], message_id],
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO reports (order_id, findings, message_id) VALUES (%s, %s, %s)",
            [order_id, findings.strip(), row_id],
        )
        conn.execute(
            "UPDATE orders SET status = 'Reported', standard_code = %s WHERE id = %s", [standard_code, order_id]
        )


def find(conn: Connection, order_id: int) -> dict:
    order = conn.execute("SELECT * FROM orders WHERE id = %s", [order_id]).fetchone()
    if not order:
        raise CannotFinalise("This order does not exist.")
    return order
