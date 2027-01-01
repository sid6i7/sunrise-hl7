import json
from pathlib import Path

import pytest

import config
from intake import receive
from new_hospital import CannotStart, find_formats, pattern_for, start, DATE_TIMES, DAYS
from send_samples import read_messages
from views import list_orders

PRACTICE = Path(__file__).parents[2] / "samples" / "practice"
RIVERBEND = (PRACTICE / "riverbend.txt").read_text()
HILLCREST = (PRACTICE / "hillcrest.txt").read_text()


@pytest.fixture(autouse=True)
def no_hospitals(safe):
    for path in safe.glob("*.json"):
        path.unlink()


def created(name, text):
    path, summary = start(name, text)
    return path, json.loads(path.read_text()), summary


def test_fills_in_what_the_messages_make_clear():
    path, hospital, summary = created("Riverbend Clinic", RIVERBEND)
    assert path.name == "riverbend-clinic.json"
    assert hospital["senders"] == [{"application": "RBCARE", "facility": "RIVERBEND"}]
    assert hospital["dates"] == {"birth_date": "%d/%m/%Y", "date_time": "%d/%m/%Y %H:%M"}
    assert hospital["fields"] == {"phone": "PID-14.1"}
    assert '"field": "PID-3.1"' in summary and '"field": "PID-4.1"' in summary


def test_leaves_the_decisions_blank_and_the_app_waits_for_them():
    _, hospital, _ = created("Riverbend Clinic", RIVERBEND)
    assert hospital["mrn"] == {"field": "", "pattern": ""}
    assert hospital["procedures"] == {"7001": "", "7014": "", "7033": "", "7020": ""}
    assert hospital["priorities"] == {"STAT": "", "ROUTINE": ""}
    hospitals, [problem] = config.load_hospitals()
    assert hospitals == {}
    for part in ("mrn.field", "mrn.pattern", "procedures.7001", "priorities.STAT"):
        assert part in problem


def test_works_once_the_blanks_are_filled(conn):
    path, hospital, _ = created("Riverbend Clinic", RIVERBEND)
    hospital["mrn"] = {"field": "PID-4.1", "pattern": r"RB-\d+-\d+"}
    hospital["procedures"] = {"7001": "XR-CHEST-PA", "7014": "CT-BRAIN-PLAIN", "7020": "MR-LSPINE-PLAIN"}
    hospital["priorities"] = {"STAT": "Urgent", "ROUTINE": "Routine"}
    path.write_text(json.dumps(hospital))
    statuses = [receive(conn, message.encode()).status for message in read_messages(RIVERBEND)]
    assert statuses == ["accepted"] * 5 + ["rejected", "accepted"]
    orders = {order["number"]: order for order in list_orders(conn)}
    assert orders["RX-3301"]["priority"] == "Urgent" and orders["RX-3301"]["duplicates"]


def test_day_and_month_that_could_swap_are_left_blank():
    _, hospital, summary = created("Hillcrest Imaging", HILLCREST)
    assert hospital["dates"] == {"birth_date": "", "date_time": ""}
    assert "04-07-1961 fits %d-%m-%Y and %m-%d-%Y. See if another date settles it" in summary
    assert "priorities" not in hospital  # S and R are already known


@pytest.mark.parametrize("dates, formats, expected", [
    (["04/07/1988", "25/03/1969"], DAYS, ["%d/%m/%Y"]),  # the second date settles it
    (["19780412", "19850921", "12-03-1990"], DAYS, ["%Y%m%d"]),  # one bad date does not change the answer
    (["04-JUL-1988"], DAYS, ["%d-%b-%Y"]),
    (["20261228094500"], DATE_TIMES, ["%Y%m%d%H%M%S"]),
    (["202612280945"], DATE_TIMES, ["%Y%m%d%H%M"]),
    (["2026-12-28T09:45:00"], DATE_TIMES, ["%Y-%m-%dT%H:%M:%S"]),
    (["28.12.2026 02:45 PM"], DATE_TIMES, ["%d.%m.%Y %I:%M %p"]),
    (["28/12/2026"], DATE_TIMES, ["%d/%m/%Y"]),
    (["yesterday"], DAYS, []),
    ([], DAYS, []),
])
def test_finds_date_formats(dates, formats, expected):
    assert find_formats(dates, formats) == expected


@pytest.mark.parametrize("ids, expected", [
    (["RB-2026-0412", "RB-2026-0498"], r"RB-\d+-\d+"),
    (["104233"], r"\d+"),
    (["A.1(2)"], r"A\.\d+\(\d+\)"),
    (["SH-1", "SH-22", "104"], r"SH-\d+"),  # the most common shape wins
])
def test_suggests_a_pattern_that_matches(ids, expected):
    assert pattern_for(ids) == expected


def test_shows_an_id_in_a_repeated_value():
    text = "MSH|^~\\&|A|B|||1||ADT^A04|1|P|2.3\nPID|1||555^^^X~LK-77^^^Y||Rao^Asha||19780412|F\n"
    _, _, summary = created("Lakeview", text)
    assert '{"field": "PID-3[2].1", "pattern": "LK-\\\\d+"}' in summary


def test_says_what_is_missing_from_its_usual_place():
    text = "MSH|^~\\&|A|B|||1||ADT^A04|1|P|2.3\nPID|1||LK-77||Rao^Asha||19780412\n"
    _, _, summary = created("Lakeview", text)
    assert "No sex in the usual PID-8." in summary and "No phone in the usual PID-13.1." in summary
    assert "middle name" not in summary


def test_skips_a_message_it_cannot_read():
    _, _, summary = created("Lakeview", "MSH|broken\n" + RIVERBEND)
    assert "Could not read message 1." in summary


def test_never_changes_an_existing_file():
    path, _, _ = created("Riverbend Clinic", RIVERBEND)
    path.write_text("mine")
    with pytest.raises(CannotStart, match="already exists"):
        start("Riverbend Clinic", RIVERBEND)
    assert path.read_text() == "mine"


def test_refuses_a_sender_that_another_file_has(safe):
    (safe / "other.json").write_text(json.dumps({
        "name": "Other", "senders": [{"application": "RBCARE", "facility": "RIVERBEND"}],
        "mrn": {"field": "PID-3.1", "pattern": r"\d+"}, "dates": {"birth_date": "%Y%m%d", "date_time": "%Y%m%d%H%M"},
    }))
    with pytest.raises(CannotStart, match="other.json already has this sender"):
        start("Riverbend Clinic", RIVERBEND)
    assert [path.name for path in safe.glob("*.json")] == ["other.json"]


@pytest.mark.parametrize("name, text, reason", [
    ("Lakeview", "nothing here", "no readable messages"),
    ("!!", RIVERBEND, "Give the hospital's name"),
])
def test_refuses_when_there_is_nothing_to_work_with(name, text, reason):
    with pytest.raises(CannotStart, match=reason):
        start(name, text)


def test_asks_about_codes_for_sex_it_does_not_know():
    text = "MSH|^~\\&|A|B|||1||ADT^A04|1|P|2.3\nPID|1||LK-77||Rao^Asha||19780412|Female\n"
    _, hospital, summary = created("Lakeview", text)
    assert hospital["sexes"] == {"Female": ""} and "Put F, M, O or U next to: Female" in summary
