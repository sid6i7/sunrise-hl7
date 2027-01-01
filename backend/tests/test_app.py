import pytest

import app as app_module
from conftest import web_client
from hl7 import parse
from outgoing import build_ack
from test_hl7 import sample


@pytest.fixture
def post(conn):
    client = web_client()
    return lambda raw, **options: client.post("/hl7", content=raw, **options)


def test_an_accepted_message(post):
    response = post(sample(1))
    ack = parse(response.text)
    assert response.status_code == 200
    assert (ack.get("MSA-1"), ack.get("MSA-2"), ack.get("MSA-3")) == ("AA", "SUN000101", "")
    assert (ack.get("MSH-3"), ack.get("MSH-5"), ack.get("MSH-6")) == ("SUPERPACS", "SUNRISE_HIS", "SUNRISE")
    assert (ack.get("MSH-9"), ack.get("MSH-12")) == ("ACK", "2.3")


def test_a_rejected_message_gets_every_reason(post):
    response = post(sample(5))
    ack = parse(response.text)
    assert response.status_code == 200
    assert (ack.get("MSA-1"), ack.get("MSA-2")) == ("AE", "SUN000106")
    assert "12-03-1990" in ack.get("MSA-3") and "sex in PID-8" in ack.get("MSA-3")


def test_the_reply_names_the_message_even_when_a_later_line_is_broken(post, conn):
    ack = parse(post(sample(2).replace("CT Head Plain", "CT Head\nPlain")).text)
    assert (ack.get("MSA-1"), ack.get("MSA-2")) == ("AE", "SUN000102")
    assert conn.execute("SELECT hospital FROM messages WHERE direction = 'in'").fetchone()["hospital"] == "sunrise"


@pytest.mark.parametrize("raw", ["", "hello", b"\xff\xfe"])
def test_text_that_is_not_hl7_still_gets_a_reply(post, raw):
    ack = parse(post(raw).text)
    assert (ack.get("MSA-1"), ack.get("MSA-2")) == ("AE", "")
    assert ack.get("MSA-3")


@pytest.mark.parametrize("content_type", [None, "text/plain", "application/json", "application/x-www-form-urlencoded"])
def test_any_content_type_is_fine(post, content_type):
    headers = {"Content-Type": content_type} if content_type else {}
    assert "MSA|AA|SUN000101" in post(sample(1), headers=headers).text


def test_a_byte_mark_at_the_start_is_ignored(post):
    assert "MSA|AA|" in post(b"\xef\xbb\xbf" + sample(1).encode()).text


def test_both_the_message_and_our_reply_are_logged(post, conn):
    reply = post(sample(5)).text
    received, sent = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    assert (received["direction"], received["status"]) == ("in", "rejected")
    assert (sent["direction"], sent["status"], sent["type"]) == ("out", "sent", "ACK")
    assert sent["reply_to"] == received["id"]
    assert sent["raw"].decode() == reply


def test_a_crash_asks_the_hospital_to_send_again_and_the_retry_works(post, conn, monkeypatch):
    def crash(*args):
        raise RuntimeError("bug")
    with monkeypatch.context() as broken:
        broken.setattr("intake.save_patient", crash)
        response = post(sample(1))
        assert (response.status_code, response.text) == (500, "The message was not processed. Please send it again.")
    assert "MSA|AA|" in post(sample(1)).text
    assert conn.execute("SELECT count(*) FROM patients").fetchone()["count"] == 1


def test_separators_inside_a_reason_do_not_break_the_reply():
    reason = r"Code 'A|B^C&D~E\F' is wrong"
    ack = parse(build_ack("ACK1", parse(sample(1)), [reason, "Second\nline"]))
    assert ack.get("MSA-3") == reason + " Second line"


def test_the_screens_can_read_orders_and_messages(conn):
    client = web_client()
    client.post("/hl7", content=sample(2))
    [order] = client.get("/api/orders").json()
    log = client.get("/api/messages?limit=10").json()
    assert order["patient"]["birthDate"] == "1978-04-12"
    assert log["total"] == 1 and "MSA|AA|" in log["messages"][0]["reply"]


def test_when_the_database_is_down_every_address_still_answers_clearly(conn, monkeypatch):
    client = web_client()
    monkeypatch.setattr(app_module, "connect", lambda url: 1 / 0)
    assert client.post("/hl7", content=sample(1)).text == "The message was not processed. Please send it again."
    response = client.get("/api/orders")
    assert (response.status_code, response.json()) == (500, {"error": "Something went wrong on our side."})
    assert client.get("/nothing-here").status_code == 404


def test_each_message_leaves_one_searchable_line_without_patient_details(post, caplog):
    post(sample(5))
    [line] = [record.getMessage() for record in caplog.records if record.name == "superpacs"]
    assert line.startswith('message id="SUN000106" hospital="sunrise" result="rejected" row=1 ms=')
    for private in ("Gowda", "SH-104611", "1990"):
        assert private not in line
