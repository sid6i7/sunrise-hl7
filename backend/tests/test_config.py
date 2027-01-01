import json
from datetime import datetime

import pytest

from config import HOSPITALS, ConfigError, UnknownSender, find_hospital, load_hospital, load_hospitals
from dates import read_date
from hl7 import parse
from test_hl7 import sample

SUNRISE = json.loads((HOSPITALS / "sunrise.json").read_text())


def save(folder, name, config):
    path = folder / f"{name}.json"
    path.write_text(config if isinstance(config, str) else json.dumps(config))
    return path


def test_every_real_config_loads():
    hospitals, problems = load_hospitals()
    assert problems == []
    assert "sunrise" in hospitals


@pytest.mark.parametrize("n", range(1, 7))
def test_all_six_samples_belong_to_sunrise(n):
    assert find_hospital(parse(sample(n)), load_hospitals()[0]) == "sunrise"


def test_a_second_hospital_needs_only_a_config(tmp_path):
    save(tmp_path, "sunrise", SUNRISE)
    save(tmp_path, "hilltop", {
        "name": "Hilltop (invented)",
        "senders": [{"application": "HT", "facility": "HILL"}],
        "mrn": {"field": "PID-2.1", "pattern": r"\d{8}"},
        "dates": {"birth_date": "%d/%m/%Y", "date_time": "%d/%m/%Y %H:%M"},
        "fields": {"phone": "PID-14.1"},
        "procedures": {"CXR": "XR-CHEST-PA"},
    })
    hospitals, problems = load_hospitals(tmp_path)
    msg = parse("MSH|^~\\&|HT|HILL\nPID|1|00012345|||Das^Mira||12/03/1990|F||||||9000000002")
    assert problems == []
    assert find_hospital(msg, hospitals) == "hilltop"
    hilltop = hospitals["hilltop"]
    assert hilltop.mrn.pattern.fullmatch(msg.get(hilltop.mrn.field))
    assert read_date(msg.get(hilltop.fields.birth_date), hilltop.dates.birth_date) == datetime(1990, 3, 12)
    assert msg.get(hilltop.fields.phone) == "9000000002"


def test_unknown_sender_is_never_guessed():
    msg = parse("MSH|^~\\&|SUNRISE_HIS|OTHER")
    with pytest.raises(UnknownSender, match="'SUNRISE_HIS' at 'OTHER'"):
        find_hospital(msg, load_hospitals()[0])


def test_two_hospitals_with_the_same_sender_are_not_guessed(tmp_path):
    save(tmp_path, "sunrise", SUNRISE)
    save(tmp_path, "copy", SUNRISE)
    with pytest.raises(UnknownSender, match="copy, sunrise"):
        find_hospital(parse(sample(1)), load_hospitals(tmp_path)[0])


def test_one_broken_file_does_not_stop_the_others(tmp_path):
    save(tmp_path, "sunrise", SUNRISE)
    save(tmp_path, "lakeview", "{ not json")
    hospitals, problems = load_hospitals(tmp_path)
    assert list(hospitals) == ["sunrise"]
    assert "lakeview.json" in problems[0]


@pytest.mark.parametrize("change, reason", [
    ({"mrn": {"field": "PID3", "pattern": "x"}}, "'PID3' is not a field path"),
    ({"mrn": {"field": "PID-3", "pattern": "("}}, "mrn.pattern"),
    ({"dates": {"birth_date": "%Y%m", "date_time": "%Y%m%d"}}, "dates.birth_date"),
    ({"dates": {"birth_date": "%d/%m/%y", "date_time": "%Y%m%d"}}, "four-digit year"),
    ({"procedures": {"CTHEAD": "CT-HEAD"}}, "'CT-HEAD' is not in the standard procedure list"),
    ({"procedure": {}}, "procedure: Extra inputs are not permitted"),
    ({"senders": []}, "senders"),
])
def test_config_mistakes_say_what_to_fix(tmp_path, change, reason):
    with pytest.raises(ConfigError) as error:
        load_hospital(save(tmp_path, "test", SUNRISE | change))
    assert reason in str(error.value)
    assert "Value error" not in str(error.value)


def test_a_code_mapped_twice_is_an_error(tmp_path):
    text = json.dumps(SUNRISE).replace('"CTAPC"', '"CTHEAD"')
    with pytest.raises(ConfigError, match="'CTHEAD' is listed twice"):
        load_hospital(save(tmp_path, "test", text))


@pytest.mark.parametrize("value", ["1978412", "197841", "12-03-1990", "19780231", "19780412 ", ""])
def test_dates_that_do_not_match_exactly_are_refused(value):
    assert read_date(value, "%Y%m%d") is None


def test_an_exact_date_is_read():
    assert read_date("19780412", "%Y%m%d") == datetime(1978, 4, 12)
    assert read_date("12-MAR-1990", "%d-%b-%Y") == datetime(1990, 3, 12)
