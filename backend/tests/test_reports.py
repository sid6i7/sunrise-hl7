from threading import Barrier, Thread

import pytest

from conftest import TEST_URL, web_client
from db import connect
from hl7 import parse
from intake import receive
from outgoing import build_report
from reports import CannotFinalise, finalise
from test_hl7 import sample
from views import list_messages, list_orders


def send(conn, *messages):
    for raw in messages:
        assert receive(conn, raw.encode()).status == "accepted"


def report_message(conn):
    [row] = conn.execute("SELECT * FROM messages WHERE type = 'ORU^R01'").fetchall()
    return row, parse(row["raw"].decode())


def test_a_final_report_becomes_an_oru_the_hospital_can_match(conn):
    send(conn, sample(2))
    finalise(conn, 1, "No bleed.\n\nImpression: normal & stable.\n")
    row, oru = report_message(conn)
    assert (row["direction"], row["status"]) == ("out", "created")
    assert (oru.get("MSH-3"), oru.get("MSH-5"), oru.get("MSH-6")) == ("SUPERPACS", "SUNRISE_HIS", "SUNRISE")
    assert oru.get("MSH-9") == "ORU^R01"
    assert (oru.get("PID-3"), oru.get("PID-5"), oru.get("PID-7")) == ("SH-104233^^^SUNRISE^MR", "Rao^Lakshmi^K", "19780412")
    assert (oru.get("ORC-1"), oru.get("ORC-2"), oru.get("OBR-2"), oru.get("OBR-4.1")) == ("RE", "ORD5521", "ORD5521", "CTHEAD")
    assert (oru.get("OBR-25"), len(oru.get("OBR-22"))) == ("F", 14)
    lines = [segment for segment in oru.segments if segment[0] == "OBX"]
    assert [oru.unescape(line[5]) for line in lines] == ["No bleed.", "", "Impression: normal & stable."]
    assert [line[11] for line in lines] == ["F", "F", "F"]


def test_the_worklist_and_log_show_the_report(conn):
    send(conn, sample(2))
    finalise(conn, 1, "Normal.")
    [order] = list_orders(conn)
    newest = list_messages(conn)["messages"][0]
    assert (order["status"], order["report"]["findings"]) == ("Reported", "Normal.")
    assert (newest["kind"], newest["order"], newest["id"]) == ("Report", "ORD5521", order["report"]["messageRow"])


def test_a_hospital_with_its_own_layout_and_separators_gets_them_back():
    order = parse("MSH#*~\\&#HT#HILL\nPID#1#00012345###Das*Mira##12/03/1990\nORC#NW#A1\nOBR#1#A1##CXR*Chest")
    oru = build_report("RPT1", order, "Size 3#4 cm", "01/01/2027 09:30")
    assert "PID#1#00012345###Das*Mira##12/03/1990\r" in oru
    assert "Size 3\\F\\4 cm" in oru
    assert parse(oru).get("OBX-5") == "Size 3#4 cm"
    assert parse(oru).get("OBR-22") == "01/01/2027 09:30"


@pytest.mark.parametrize("messages, findings, reason", [
    ([sample(4)], "Normal.", "needs mapping"),
    ([sample(2), sample(6)], "Normal.", "cancelled"),
    ([sample(6)], "Normal.", "cancelled"),
    ([sample(2)], " \n ", "Write the findings"),
    ([], "Normal.", "does not exist"),
])
def test_when_a_report_cannot_be_final(conn, messages, findings, reason):
    send(conn, *messages)
    with pytest.raises(CannotFinalise, match=reason):
        finalise(conn, 1, findings)
    assert conn.execute("SELECT count(*) FROM reports").fetchone()["count"] == 0
    assert conn.execute("SELECT count(*) FROM messages WHERE direction = 'out'").fetchone()["count"] == 0


def test_a_final_report_cannot_be_replaced_or_cancelled(conn):
    send(conn, sample(2))
    finalise(conn, 1, "First.")
    with pytest.raises(CannotFinalise, match="already has a final report"):
        finalise(conn, 1, "Second.")
    assert "already has a final report" in receive(conn, sample(6).encode()).errors[0]
    assert list_orders(conn)[0]["report"]["findings"] == "First."


def test_a_cancellation_and_a_report_at_the_same_moment_never_both_win(conn):
    for round in range(10):
        conn.execute("TRUNCATE messages, patients, orders, reports RESTART IDENTITY CASCADE")
        send(conn, sample(2))
        start, outcome = Barrier(2), {}

        def cancel():
            with connect(TEST_URL) as own:
                start.wait()
                outcome["cancelled"] = receive(own, sample(6).encode()).status == "accepted"

        def report():
            with connect(TEST_URL) as own:
                start.wait()
                try:
                    finalise(own, 1, "Normal.")
                    outcome["reported"] = True
                except CannotFinalise:
                    outcome["reported"] = False

        threads = [Thread(target=cancel), Thread(target=report)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        status = conn.execute("SELECT status FROM orders").fetchone()["status"]
        assert outcome["cancelled"] != outcome["reported"]
        assert status == ("Cancelled" if outcome["cancelled"] else "Reported")


def test_the_address_the_screen_uses(conn):
    client = web_client()
    send(conn, sample(2))
    assert client.post("/api/orders/1/report", json={}).json() == {"error": "Write the findings first."}
    assert client.post("/api/orders/1/report", json={"findings": "Normal."}).status_code == 200
    again = client.post("/api/orders/1/report", json={"findings": "Normal."})
    assert (again.status_code, again.json()) == (409, {"error": "This order already has a final report."})
