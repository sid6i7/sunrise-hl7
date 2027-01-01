"""Links a hospital's own procedure code to a standard one. The AI suggests, a person decides."""

from psycopg import Connection

from ai import Suggestion, suggest_procedure
from config import STANDARD_PROCEDURES, load_hospitals, remove_approved, save_approved
from hl7 import parse
from intake import decode
from records import lock_hospital


class CannotLink(Exception):
    """The code cannot be linked. The text tells the person why."""


def suggest_for(conn: Connection, order_id: int) -> Suggestion:
    order = conn.execute(
        "SELECT orders.*, messages.raw FROM orders JOIN messages ON messages.id = orders.source_id"
        " WHERE orders.id = %s",
        [order_id],
    ).fetchone()
    hospital = order and load_hospitals()[0].get(order["hospital"])
    if not hospital:
        return Suggestion("unavailable")
    # Only the scan is sent to the AI. Nothing about the patient.
    modality = parse(decode(order["raw"])).get(hospital.fields.modality)
    return suggest_procedure(order["local_code"], order["local_name"], modality)


def approve(conn: Connection, order_id: int, standard_code: str) -> None:
    """Save the link in the hospital's config. Every open order with this code uses it straight away."""
    if not isinstance(standard_code, str) or standard_code not in STANDARD_PROCEDURES:
        raise CannotLink("Choose a procedure from the list.")
    with conn.transaction():
        order = conn.execute("SELECT * FROM orders WHERE id = %s", [order_id]).fetchone()
        if not order or not order["local_code"]:
            raise CannotLink("This order has no procedure code to link.")
        lock_hospital(conn, order["hospital"])  # two people approving together must not overwrite each other
        hospital = load_hospitals()[0].get(order["hospital"])
        if not hospital:
            raise CannotLink("This hospital's config file is missing or has a mistake. See the message log.")
        current = hospital.procedures.get(order["local_code"])
        if current and current != standard_code:
            name = STANDARD_PROCEDURES[current]["name"]
            raise CannotLink(f"Someone already linked {order['local_code']} to {name}.")
        if not current:
            save_approved(order["hospital"], order["local_code"], standard_code)


def undo(conn: Connection, order_id: int) -> list[str]:
    """Remove a link approved on screen, so open orders with this code need mapping again.

    Final reports do not change. Returns the orders reported with this link, so a person can check them.
    """
    with conn.transaction():
        order = conn.execute("SELECT * FROM orders WHERE id = %s", [order_id]).fetchone()
        if not order:
            raise CannotLink("This order does not exist.")
        lock_hospital(conn, order["hospital"])  # so a report cannot become final with this link meanwhile
        hospital = load_hospitals()[0].get(order["hospital"])
        if not hospital:
            raise CannotLink("This hospital's config file is missing or has a mistake. See the message log.")
        standard_code = hospital.approved_on_screen(order["local_code"])
        if not standard_code:
            raise CannotLink("There is nothing to undo. This link was not approved on screen, or is already undone.")
        reported = conn.execute(
            "SELECT number FROM orders WHERE hospital = %s AND local_code = %s AND standard_code = %s"
            " AND status = 'Reported' ORDER BY id",
            [order["hospital"], order["local_code"], standard_code],
        ).fetchall()
        remove_approved(order["hospital"], order["local_code"])
    return [row["number"] for row in reported]
