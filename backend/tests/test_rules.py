import pytest

from config import Fields, load_hospitals
from dates import read_date
from hl7 import parse
from rules import find_problems
from test_hl7 import sample

SUNRISE = load_hospitals()[0]["sunrise"]


def problems(raw):
    return find_problems(parse(raw), SUNRISE)


@pytest.mark.parametrize("n", [1, 2, 3, 4, 6])
def test_samples_we_accept(n):
    assert problems(sample(n)) == []


def test_sample_5_reports_both_problems_at_once():
    assert problems(sample(5)) == [
        "Order ORD5524 has date of birth '12-03-1990' in PID-7, which we cannot read safely. "
        "Please send it like 19780412 for 12 April 1978.",
        "Order ORD5524 has no patient sex in PID-8.",
    ]


@pytest.mark.parametrize("mrn, accepted", [
    ("SH-104233", True), ("SH-98765", True), ("SH-1042331", True),
    ("104233", False), ("LV-104233", False), ("SH-", False), ("SH-10A", False), ("", False),
])
def test_patient_id(mrn, accepted):
    assert (problems(sample(1).replace("SH-104233", mrn)) == []) == accepted


def test_a_cancellation_gets_through_with_incomplete_patient_details():
    assert problems(sample(5).replace("ORC|NW", "ORC|CA")) == []


def test_a_cancellation_still_needs_a_patient_id_and_order_number():
    raw = sample(6).replace("SH-104233", "").replace("ORD5521", "")
    assert problems(raw) == [
        "The message has no patient ID in PID-3.1.",
        "The message has no order number in ORC-2.1.",
    ]


@pytest.mark.parametrize("n, old, new, reason", [
    (2, "ORM^O01", "ORU^R01", "This one is 'ORU^R01' (MSH-9)"),
    (2, "SUN000102", "", "no message ID in MSH-10"),
    (2, "ORC|NW", "ORC|XX", "action 'XX' in ORC-1"),
    (2, "OBR|1|ORD5521", "OBR|1|ORD9999", "different order number, ORD9999, in OBR-2"),
    (2, "CTHEAD^", "^", "no procedure code in OBR-4.1"),
    (2, "|S|20261228094500", "|S|28-12-2026", "scan time '28-12-2026' in OBR-6"),
    (2, "|19780412|F", "||F", "no date of birth in PID-7"),
    (2, "|19780412|F", "|19780412|X", "sex 'X' in PID-8"),
    (2, "Rao^Lakshmi^K", "", "no patient name in PID-5.1"),
])
def test_each_problem_is_named(n, old, new, reason):
    assert old in sample(n)
    found = problems(sample(n).replace(old, new, 1))
    assert len(found) == 1 and reason in found[0]


@pytest.mark.parametrize("n, extra, reason", [
    (1, "PID|2||SH-999999", "2 patients (PID lines)"),
    (2, "OBR|2|ORD5521||XRCHPA^XR Chest PA", "2 scans (OBR lines)"),
    (2, "ORC|NW|ORD9999\nOBR|1|ORD9999||XRCHPA^XR", "2 orders (ORC lines)"),
])
def test_repeated_lines_are_refused(n, extra, reason):
    found = problems(sample(n) + extra)
    assert len(found) == 1 and reason in found[0]


def test_an_order_message_without_an_order_is_refused():
    raw = "\n".join(line for line in sample(2).split("\n") if line[:3] not in ("ORC", "OBR"))
    assert "The message has no order number in ORC-2.1." in problems(raw)


def test_a_birth_date_in_the_future_is_rejected():
    assert problems(sample(1).replace("19780412", "20990101")) == [
        "Patient SH-104233 has date of birth 01 January 2099 in PID-7, which is in the future."]


def test_a_hospital_can_use_its_own_codes_for_sex():
    hospital = SUNRISE.model_copy(update={"sexes": {"Female": "F", "Male": "M"}})
    assert find_problems(parse(sample(1).replace("19780412|F", "19780412|Female")), hospital) == []
    [problem] = find_problems(parse(sample(1)), hospital)
    assert "Use one of: Female, Male." in problem


def test_an_order_number_kept_elsewhere_may_differ_from_obr_2():
    hospital = SUNRISE.model_copy(update={"fields": Fields(order_number="ORC-3.1")})
    raw = sample(2).replace("ORC|NW|ORD5521|", "ORC|NW|P77|F900").replace("OBR|1|ORD5521", "OBR|1|P77")
    assert find_problems(parse(raw), hospital) == []


@pytest.mark.parametrize("value, readable", [("12/4/1978", True), ("12/04/1978", True), ("12/4/78", False)])
def test_dates_may_leave_out_leading_zeros(value, readable):
    assert bool(read_date(value, "%d/%m/%Y")) == readable
