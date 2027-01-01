import pytest

import app as app_module
import intake
from conftest import web_client
from intake import CannotRetry, mark_message, receive, retry
from test_hl7 import sample
from views import list_messages, list_orders


@pytest.fixture
def client(conn):
    return web_client()


@pytest.fixture
def wrong_sender(safe):
    """Sunrise's config has a mistake in it. Call the result to fix the mistake."""
    path = safe / "sunrise.json"
    right = path.read_text()
    path.write_text(right.replace("SUNRISE_HIS", "SUNRISE"))
    return lambda: path.write_text(right)


def send(conn, *messages):
    return [receive(conn, raw.encode()) for raw in messages]


def test_a_config_mistake_can_be_fixed_and_every_message_tried_again(client, conn, wrong_sender):
    for number in range(1, 7):
        client.post("/hl7", content=sample(number))
    assert list_messages(conn)["toFix"] == 6 and list_orders(conn) == []

    wrong_sender()
    assert client.post("/api/messages/retry").json() == {"accepted": 5, "rejected": 1}

    log = list_messages(conn)
    assert (log["total"], log["rejected"]) == (6, 1)  # no extra rows, and sample 5 is really wrong
    assert {o["number"]: o["status"] for o in list_orders(conn)} == {"ORD5521": "Cancelled", "ORD5523": "Scheduled"}
    first = log["messages"][-1]
    assert first["errors"] == [] and "Accepted when we tried it again" in first["notes"][-1]
    assert "MSA|AE" in first["reply"]  # what the hospital was really told


def test_one_message(client, conn, wrong_sender):
    [result] = send(conn, sample(1))
    assert client.post(f"/api/messages/{result.row_id}/retry").json() == {"accepted": False}
    wrong_sender()
    assert client.post(f"/api/messages/{result.row_id}/retry").json() == {"accepted": True}
    refused = client.post(f"/api/messages/{result.row_id}/retry")
    assert refused.status_code == 409 and "already accepted" in refused.json()["error"]


def test_a_second_rejection_shows_the_new_reasons(conn, wrong_sender):
    [result] = send(conn, sample(5))
    wrong_sender()
    assert retry(conn, result.row_id).status == "rejected"
    [message] = list_messages(conn)["messages"]
    assert len(message["errors"]) == 2 and message["hospital"]


def test_an_old_registration_does_not_replace_a_newer_one(conn, wrong_sender):
    [old] = send(conn, sample(1))
    wrong_sender()
    send(conn, sample(1).replace("SUN000101", "SUN000110").replace("^Lakshmi^", "^Lakshmi Devi^"))
    result = retry(conn, old.row_id)
    assert result.status == "accepted" and "newer registration" in result.notes[0]
    assert conn.execute("SELECT first_name FROM patients").fetchone()["first_name"] == "Lakshmi Devi"


def test_a_message_the_hospital_already_sent_again_is_not_left_to_fix(conn, wrong_sender):
    send(conn, sample(1))
    wrong_sender()
    send(conn, sample(1))
    assert list_messages(conn)["toFix"] == 0


def test_a_crash_leaves_the_message_as_it_was(client, conn, wrong_sender, monkeypatch):
    [result] = send(conn, sample(1))
    wrong_sender()
    monkeypatch.setattr(intake, "save", lambda *_: 1 / 0)
    assert client.post(f"/api/messages/{result.row_id}/retry").status_code == 500
    row = conn.execute("SELECT * FROM messages").fetchone()
    assert row["status"] == "rejected" and "do not recognise the sender" in row["errors"][0]


def test_only_received_messages_can_be_tried_again(client, conn):
    client.post("/hl7", content=sample(5))
    reply = conn.execute("SELECT id FROM messages WHERE direction = 'out'").fetchone()["id"]
    for row_id in (reply, 999):
        with pytest.raises(CannotRetry, match="does not exist"):
            retry(conn, row_id)


def test_trying_all_again_skips_one_that_somebody_else_just_fixed(client, conn, wrong_sender, monkeypatch):
    first, second = send(conn, sample(1), sample(3))
    wrong_sender()
    retry(conn, first.row_id)
    monkeypatch.setattr(app_module, "messages_to_fix", lambda conn: [first.row_id, second.row_id])
    assert client.post("/api/messages/retry").json() == {"accepted": 1, "rejected": 0}


def test_a_checked_message_shows_as_accepted_once_it_is(conn, wrong_sender):
    [result] = send(conn, sample(1))
    mark_message(conn, result.row_id, True)
    wrong_sender()
    retry(conn, result.row_id)
    [message] = list_messages(conn)["messages"]
    assert (message["status"], message["checked"]) == ("accepted", False)
