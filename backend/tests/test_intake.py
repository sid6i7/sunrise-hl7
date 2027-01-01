from datetime import datetime
from threading import Barrier, Thread

import pytest

import intake
import reports
from conftest import TEST_URL
from db import connect
from test_hl7 import sample


def send(conn, raw):
    return intake.receive(conn, raw if isinstance(raw, bytes) else raw.encode())


def new_id(raw, message_id="NEW1"):
    """The same message as a separate one, with its own message ID."""
    old = raw.split("|")[9]
    return raw.replace(old, message_id, 1)


def order(conn, number):
    return conn.execute("SELECT * FROM orders WHERE number = %s", [number]).fetchone()


def patient(conn, mrn):
    return conn.execute("SELECT * FROM patients WHERE mrn = %s", [mrn]).fetchone()


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()["count"]


def test_the_six_samples_in_order(conn):
    results = [send(conn, sample(n)) for n in range(1, 7)]
    assert [r.status for r in results] == ["accepted"] * 4 + ["rejected", "accepted"]
    assert len(results[4].errors) == 2
    assert "was not registered" in results[3].notes[0] and "needs mapping" in results[3].notes[1]
    assert order(conn, "ORD5521")["status"] == "Cancelled"
    assert order(conn, "ORD5523")["status"] == "Scheduled"
    assert order(conn, "ORD5523")["standard_code"] is None
    assert order(conn, "ORD5524") is None
    assert patient(conn, "SH-104611") is None  # nothing from the rejected message is kept
    assert patient(conn, "SH-104233")["phone"] == "9000000001"  # the order had no phone
    assert count(conn, "messages") == 6


# Nothing is lost

@pytest.mark.parametrize("raw", [b"", b"hello", b"\xff\xfe broken", b"MSH|^~\\&|A\x00B", b"MSH|^~\\&|NOBODY|NOWHERE"])
def test_unreadable_messages_are_kept_exactly_and_rejected(conn, raw):
    result = send(conn, raw)
    row = conn.execute("SELECT * FROM messages").fetchone()
    assert result.status == row["status"] == "rejected"
    assert row["raw"] == raw
    assert row["errors"]


def test_a_rejected_message_still_shows_who_sent_it(conn):
    send(conn, sample(5))
    row = conn.execute("SELECT * FROM messages").fetchone()
    assert (row["hospital"], row["message_id"], row["type"]) == ("sunrise", "SUN000106", "ORM^O01")


def test_a_crash_keeps_the_message_and_saves_nothing_else(conn, monkeypatch):
    def save_then_crash(*args):
        original(*args)
        raise RuntimeError("bug")
    original = intake.save_order
    monkeypatch.setattr(intake, "save_order", save_then_crash)
    with pytest.raises(RuntimeError):
        send(conn, sample(2))
    assert conn.execute("SELECT status FROM messages").fetchone()["status"] == "failed"
    assert count(conn, "orders") == count(conn, "patients") == 0


# Decision 1: the same message twice

def test_a_resent_message_is_accepted_and_changes_nothing(conn):
    send(conn, sample(2))
    send(conn, sample(6))
    again = send(conn, sample(2).replace("\n", "\r"))
    assert again.status == "accepted" and "again" in again.notes[0]
    assert order(conn, "ORD5521")["status"] == "Cancelled"
    assert count(conn, "orders") == 1


def test_the_same_message_id_with_different_content_is_rejected(conn):
    send(conn, sample(2))
    assert "already used" in send(conn, sample(2).replace("ORD5521", "ORD9")).errors[0]


def test_a_fixed_message_may_reuse_its_id(conn):
    send(conn, sample(5))
    assert send(conn, sample(5).replace("12-03-1990|", "19900312|M")).status == "accepted"


def test_two_copies_at_the_same_moment_make_one_order(conn):
    start, results = Barrier(8), []
    def worker():
        with connect(TEST_URL) as own:
            start.wait()
            results.append(send(own, sample(2)).status)
    threads = [Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results == ["accepted"] * 8
    assert count(conn, "orders") == count(conn, "patients") == 1


# Decision 2: a cancellation before its order

def test_a_cancellation_before_its_order_wins(conn):
    assert "before we received it" in send(conn, sample(6)).notes[0]
    late = send(conn, sample(2))
    assert late.status == "accepted" and "stays Cancelled" in late.notes[0]
    assert order(conn, "ORD5521")["status"] == "Cancelled"
    assert order(conn, "ORD5521")["local_code"] == "CTHEAD"


# Decision 3: a cancellation after the final report

def test_a_reported_order_cannot_be_cancelled(conn):
    send(conn, sample(2))
    conn.execute("UPDATE orders SET status = 'Reported'")
    assert "already has a final report" in send(conn, sample(6)).errors[0]
    assert order(conn, "ORD5521")["status"] == "Reported"


# Decision 4: a known patient ID with a different birthday

@pytest.mark.parametrize("n", [1, 2])
def test_a_different_birthday_is_rejected(conn, n):
    send(conn, sample(1))
    result = send(conn, new_id(sample(n)).replace("19780412", "19900101"))
    assert "may be a different person" in result.errors[0]
    assert str(patient(conn, "SH-104233")["birth_date"]) == "1978-04-12"
    assert count(conn, "orders") == 0


def test_a_registration_may_change_the_name_and_an_order_may_not(conn):
    send(conn, sample(1))
    kept = send(conn, sample(2).replace("Lakshmi", "Laxmi"))
    assert "We kept 'Lakshmi'" in kept.notes[0]
    changed = send(conn, new_id(sample(1)).replace("Lakshmi", "Laxmi"))
    assert "It was 'Lakshmi'" in changed.notes[0]
    assert patient(conn, "SH-104233")["first_name"] == "Laxmi"


# Decision 5: a cancellation needs the right patient ID and order number, nothing else

def test_a_cancellation_works_with_missing_details(conn):
    send(conn, sample(2))
    assert send(conn, sample(6).replace("|19780412|F", "||")).status == "accepted"
    assert order(conn, "ORD5521")["status"] == "Cancelled"


def test_a_cancellation_for_another_patient_is_rejected(conn):
    send(conn, sample(2))
    assert "different patient" in send(conn, sample(6).replace("SH-104233", "SH-1")).errors[0]
    assert order(conn, "ORD5521")["status"] == "Scheduled"


# Orders sent twice under different message IDs

def test_an_order_number_cannot_change_its_patient_or_scan(conn):
    send(conn, sample(2))
    assert "Nothing was changed" in send(conn, new_id(sample(2), "N1")).notes[0]
    assert "different patient" in send(conn, new_id(sample(2), "N2").replace("SH-104233", "SH-1")).errors[0]
    assert "already exists for CTHEAD" in send(conn, new_id(sample(2), "N3").replace("CTHEAD", "XRCHPA")).errors[0]
    assert patient(conn, "SH-1") is None


def test_a_cancelled_order_is_not_brought_back(conn):
    send(conn, sample(2))
    send(conn, sample(6))
    assert "new order number" in send(conn, new_id(sample(2))).errors[0]


# The hospital changes an order

def changed(message_id="N1", priority="S", time="20261228083000"):
    return new_id(sample(4), message_id).replace("|R|20261228110000", f"|{priority}|{time}")


def test_a_new_time_and_priority_count_straight_away(conn):
    send(conn, sample(4))
    result = send(conn, changed())
    assert result.notes == ["Order ORD5523 changed. Scan time is now 28 Dec 2026, 08:30. It was 28 Dec 2026, 11:00. "
                            "Priority is now Urgent. It was Routine."]
    saved = order(conn, "ORD5523")
    assert (saved["priority"], f"{saved['scheduled_at']:%H:%M}", saved["source_id"]) == ("S", "08:30", result.row_id)


def test_a_change_without_a_time_keeps_the_old_time(conn):
    send(conn, sample(4))
    send(conn, changed(time=""))
    assert (order(conn, "ORD5523")["priority"], order(conn, "ORD5523")["scheduled_at"].hour) == ("S", 11)


def test_a_reported_order_cannot_be_changed(conn):
    send(conn, sample(2))
    reports.finalise(conn, 1, "Normal.")
    assert "Nothing was changed" in send(conn, new_id(sample(2), "N1")).notes[0]
    assert "call radiology" in send(conn, new_id(sample(2), "N2").replace("|S|2026", "|R|2026")).errors[0]


def test_an_old_change_tried_again_does_not_replace_a_newer_one(conn, safe):
    path = safe / "sunrise.json"
    right = path.read_text()
    path.write_text(right.replace("SUNRISE_HIS", "WRONG"))
    old = send(conn, sample(4))
    path.write_text(right)
    send(conn, changed())
    assert "newer message" in intake.retry(conn, old.row_id).notes[0]
    assert order(conn, "ORD5523")["priority"] == "S"


def test_an_empty_mark_is_not_part_of_a_name(conn):
    send(conn, sample(1).replace("^K|", '^""|').replace("9000000001", '""'))
    saved = patient(conn, "SH-104233")
    assert (saved["middle_name"], saved["phone"]) == ("", "")


def test_a_time_zone_does_not_move_the_scan(conn, safe):
    path = safe / "sunrise.json"
    path.write_text(path.read_text().replace("%H%M%S", "%H%M%S%z"))
    local = datetime(2026, 12, 28, 9, 45).astimezone()
    send(conn, sample(2).replace("|20261228094500|", f"|20261228094500{local:%z}|"))
    assert f"{order(conn, 'ORD5521')['scheduled_at']:%H:%M}" == "09:45"
