import pytest

from conftest import web_client
from intake import CannotMark, CannotRetry, mark_message, receive, retry
from missed import NotMissing, mark_gap
from test_hl7 import sample
from views import list_messages, list_orders, messages_to_fix


def send(conn, *messages):
    for raw in messages:
        receive(conn, raw.encode())


@pytest.fixture
def six(conn):
    send(conn, *[sample(n) for n in range(1, 7)])
    return conn


def another_order(number, message_id, priority="R", time="20261228100000", **changes):
    raw = sample(2).replace("ORD5521", number).replace("SUN000102", message_id)
    raw = raw.replace("|S|20261228094500", f"|{priority}|{time}")
    for old, new in changes.items():
        raw = raw.replace(old, new)
    return raw


def test_worklist_after_the_six_samples(six):
    imran, lakshmi = list_orders(six)
    assert (imran["number"], imran["status"], imran["needsMapping"]) == ("ORD5523", "Scheduled", True)
    assert (imran["procedure"], imran["modality"]) == ("USG Whole Abd", None)
    assert (lakshmi["number"], lakshmi["status"]) == ("ORD5521", "Cancelled")
    assert (lakshmi["procedure"], lakshmi["modality"]) == ("CT brain without contrast", "CT")
    assert lakshmi["patient"]["name"] == "Lakshmi K Rao"


def test_possible_duplicates_are_flagged_with_the_reason(six):
    imran, lakshmi = list_orders(six)
    assert imran["duplicates"] == []
    [other] = lakshmi["duplicates"]
    assert other["mrn"] == "SH-109871"


@pytest.mark.parametrize("old, new, flagged", [
    ("9000000001", "+91 90000-00001", True),
    ("9000000001", "9000000002", False),
    ("Laxmi||19780412|F|||||9000000001", "Lakshmi||19780412|F", True),   # same name, no phone
    ("Laxmi||19780412|F|||||9000000001", "Laxmi||19780412|F", False),    # two empty phones are not a match
    ("19780412", "19780413", False),
])
def test_what_counts_as_a_duplicate(conn, old, new, flagged):
    send(conn, sample(1), sample(2), sample(3).replace(old, new))
    assert bool(list_orders(conn)[0]["duplicates"]) == flagged


def test_open_orders_come_first_then_the_most_urgent_then_the_earliest(conn):
    send(conn,
         another_order("DONE", "M1", "S", "20261228080000"),
         another_order("ROUTINE", "M2", "R", "20261228080000"),
         another_order("ODD", "M3", "Z", "20261228090000"),
         another_order("LATE", "M4", "S", "20261228110000"),
         another_order("EARLY", "M5", "S", "20261228090000"),
         sample(6).replace("ORD5521", "DONE"))
    orders = list_orders(conn)
    assert [o["number"] for o in orders] == ["EARLY", "LATE", "ODD", "ROUTINE", "DONE"]
    assert (orders[2]["priority"], orders[2]["priorityCode"]) == ("Unknown", "Z")


def test_the_log_shows_the_newest_first_with_its_kind_and_order(six):
    log = list_messages(six)
    assert [m["kind"] for m in log["messages"]] == [
        "Cancellation", "New order", "New order", "Registration", "New order", "Registration"]
    assert (log["total"], log["toFix"], log["configProblems"]) == (6, 3, [])
    rejected = log["messages"][1]
    assert (rejected["order"], rejected["mrn"], len(rejected["errors"])) == ("ORD5524", "SH-104611", 2)


def missed(conn, **options):
    return [(gap["first"], gap["last"], gap["count"], gap["checked"]) for gap in list_messages(conn, **options)["missed"]]


def test_missed_messages_show_at_the_gap_and_count_as_to_fix(six):
    assert missed(six) == missed(six, to_fix=True) == [
        ("SUN000107", "SUN000107", 1, False), ("SUN000104", "SUN000104", 1, False)]
    log = list_messages(six)
    after = {m["id"]: m["messageId"] for m in log["messages"]}
    assert [(g["before"], g["after"], after[g["row"]]) for g in log["missed"]] == [
        ("SUN000106", "SUN000108", "SUN000108"), ("SUN000103", "SUN000105", "SUN000105")]


def test_a_gap_closes_when_the_message_arrives_late(six):
    send(six, sample(1).replace("SUN000101", "SUN000104"))
    assert [gap[0] for gap in missed(six)] == ["SUN000107"]


def test_a_checked_gap_leaves_to_fix_and_can_be_put_back(six):
    row = list_messages(six)["missed"][1]["row"]
    mark_gap(six, row, True)
    mark_gap(six, row, True)  # two people at once
    assert list_messages(six)["toFix"] == 2 and [gap[0] for gap in missed(six, to_fix=True)] == ["SUN000107"]
    assert missed(six)[1] == ("SUN000104", "SUN000104", 1, True)
    mark_gap(six, row, False)
    assert list_messages(six)["toFix"] == 3
    with pytest.raises(NotMissing):
        mark_gap(six, 1, True)


def test_a_checked_gap_stays_checked_when_part_of_it_arrives(conn):
    send(conn, sample(1), sample(1).replace("SUN000101", "SUN000105"))
    mark_gap(conn, 2, True)
    send(conn, sample(1).replace("SUN000101", "SUN000103"))
    assert missed(conn) == [("SUN000102", "SUN000102", 1, True), ("SUN000104", "SUN000104", 1, True)]
    send(conn, sample(1).replace("SUN000101", "SUN000107"))  # a new gap is not checked
    assert [gap[3] for gap in missed(conn)] == [False, True, True]


def test_a_very_long_message_number_does_not_break_the_log(conn):
    send(conn, sample(1).replace("SUN000101", "9" * 5000), sample(1))
    assert list_messages(conn)["total"] == 2


def test_a_rejected_message_can_be_marked_as_checked(six):
    [rejected] = list_messages(six, to_fix=True)["messages"]
    mark_message(six, rejected["id"], True)
    log = list_messages(six, to_fix=True, open_id=rejected["id"])
    assert (log["messages"], log["rejected"], log["open"]["checked"], messages_to_fix(six)) == ([], 0, True, [])
    mark_message(six, rejected["id"], False)
    assert messages_to_fix(six) == [rejected["id"]]
    with pytest.raises(CannotMark):
        mark_message(six, 1, True)  # an accepted one


def test_marking_over_http(six):
    client = web_client()
    [rejected] = list_messages(six, to_fix=True)["messages"]
    gap = list_messages(six)["missed"][0]
    for url in (f"/api/messages/{rejected['id']}/checked", f"/api/messages/{gap['row']}/missed/checked"):
        assert client.post(url, json={"checked": True}).status_code == 200
    assert list_messages(six)["toFix"] == 1
    for url in ("/api/messages/1/checked", "/api/messages/1/missed/checked"):
        assert client.post(url, json={"checked": True}).status_code == 409


def test_a_rejection_is_marked_fixed_once_the_message_is_accepted(six):
    send(six, sample(5).replace("12-03-1990|", "19900312|M"))
    log = list_messages(six)
    assert log["rejected"] == 0
    assert [m["fixed"] for m in log["messages"] if m["status"] == "rejected"] == [True]


def test_unreadable_messages_are_listed_too(conn):
    receive(conn, b"\xff hello")
    [message] = list_messages(conn)["messages"]
    assert (message["kind"], message["status"], message["hospital"]) == ("Unreadable", "rejected", None)


def test_the_log_is_loaded_in_parts(six):
    log = list_messages(six, limit=2)
    assert (len(log["messages"]), log["total"]) == (2, 6)


def test_the_log_can_show_only_what_is_left_to_fix(six):
    assert [m["order"] for m in list_messages(six, to_fix=True)["messages"]] == ["ORD5524"]


# Corrected messages

RIGHT = ("12-03-1990|", "19900312|M")


def test_a_correction_with_a_new_message_id_clears_the_rejected_one(six):
    send(six, sample(5).replace(*RIGHT).replace("SUN000106", "SUN000110"))
    assert list_messages(six)["rejected"] == 0


@pytest.mark.parametrize("old, new", [
    ("SH-104611", "SH-1"),    # the order of another patient
    ("ORD5524", "ORD9999"),   # another order of this patient
    ("ORC|NW", "ORC|CA"),     # the cancellation of this order
])
def test_a_message_about_something_else_does_not_clear_it(six, old, new):
    send(six, sample(5).replace(*RIGHT).replace("SUN000106", "SUN000110").replace(old, new))
    assert list_messages(six)["rejected"] == 1


def test_one_patient_does_not_hide_another_rejected_under_the_same_id(conn):
    other = sample(1).replace("SUN000101", "N1").replace("Rao^Lakshmi^K", "Kumar^Ravi").replace("19780412", "19800101")
    send(conn, sample(1), other, sample(1).replace("SUN000101", "N2"))
    assert list_messages(conn)["toFix"] == 1


def test_a_message_our_server_did_not_finish_can_be_tried_again(conn):
    add = "INSERT INTO messages (direction, status, raw, created_at) VALUES ('in', 'received', %s, now() - %s::interval)"
    conn.execute(add, [sample(1).encode(), "5 seconds"])
    assert list_messages(conn)["toFix"] == 0
    with pytest.raises(CannotRetry, match="still being processed"):
        retry(conn, 1)
    conn.execute(add, [sample(1).encode(), "5 minutes"])
    [message] = list_messages(conn, to_fix=True)["messages"]
    assert (message["status"], "server stopped" in message["errors"][0]) == ("failed", True)
    assert retry(conn, 2).status == "accepted"


def test_an_old_message_can_still_be_opened(six):
    log = list_messages(six, limit=1, open_id=1)
    assert (len(log["messages"]), log["open"]["messageId"]) == (1, "SUN000101")
    assert list_messages(six, open_id=999)["open"] is None


# To check on the worklist

@pytest.mark.parametrize("old, new, flagged", [
    ("Rao^Lakshmi^K", "Kumar^Ravi", True),
    ("19780412|F", "19780412|M", True),
    ("Rao^Lakshmi^K", "Rao^Lakshmi", False),     # no middle name
    ("Rao^Lakshmi^K", "RAO^L^KUMARI", False),    # an initial
    ("Rao^Lakshmi^K", "Lakshmi^Rao", False),     # first and last name swapped
    ("19780412|F", "19780412|U", False),         # the hospital does not know the sex
])
def test_an_order_that_names_another_person_is_flagged(conn, old, new, flagged):
    send(conn, sample(1), sample(2).replace(old, new))
    assert bool(list_orders(conn)[0]["otherPerson"]) == flagged


def test_the_flag_goes_when_the_hospital_corrects_the_order(conn):
    send(conn, sample(1), sample(2).replace("Rao^Lakshmi^K", "Kumar^Ravi"), sample(2).replace("SUN000102", "N1"))
    assert list_orders(conn)[0]["otherPerson"] is None


def test_the_same_scan_ordered_twice_is_flagged(conn):
    again = sample(2).replace("SUN000102", "N1").replace("ORD5521", "ORD6000")
    later = sample(2).replace("SUN000102", "N2").replace("ORD5521", "ORD6001").replace("20261228094500", "20261229094500")
    send(conn, sample(2), again, later)
    assert {o["number"]: o["repeats"] for o in list_orders(conn)} == {
        "ORD5521": ["ORD6000"], "ORD6000": ["ORD5521"], "ORD6001": []}
    send(conn, sample(6))
    assert all(o["repeats"] == [] for o in list_orders(conn))


def test_same_name_and_phone_with_another_birth_date_is_a_duplicate(conn):
    send(conn, sample(1), sample(2), sample(3).replace("Laxmi", "Lakshmi").replace("19780412", "19780421"))
    assert list_orders(conn)[0]["duplicates"]


def test_swapped_first_and_last_name_is_a_duplicate(conn):
    send(conn, sample(1), sample(2), sample(3).replace("Rao^Laxmi", "Lakshmi^Rao").replace("9000000001", ""))
    assert list_orders(conn)[0]["duplicates"]
