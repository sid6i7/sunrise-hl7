from pathlib import Path

import pytest

from hl7 import ParseError, parse

SAMPLES = Path(__file__).parents[2] / "samples"


def sample(n):
    return (SAMPLES / f"{n}.hl7").read_text()


# Step 1: split into lines and fields

def test_reads_a_whole_field():
    assert parse(sample(1)).get("PID-7") == "19780412"


@pytest.mark.parametrize("line_break", ["\r", "\n", "\r\n"])
def test_accepts_any_line_break(line_break):
    raw = sample(1).replace("\n", line_break)
    assert parse(raw).get("PID-13") == "9000000001"


def test_ignores_blank_lines_and_outer_spaces():
    raw = "\n\n  " + sample(1).replace("\n", " \n\n") + "\n"
    assert parse(raw).get("MSH-12") == "2.3"


# Step 2: pieces inside a field

def test_reads_a_piece_of_a_field():
    msg = parse(sample(2))
    assert msg.get("PID-3.1") == "SH-104233"
    assert msg.get("PID-5.2") == "Lakshmi"
    assert msg.get("OBR-4.2") == "CT Head Plain"


def test_field_without_a_piece_number_returns_all_of_it():
    assert parse(sample(1)).get("PID-3") == "SH-104233^^^SUNRISE^MR"


# Step 3: MSH counts one higher

def test_msh_numbering():
    msg = parse(sample(1))
    assert msg.get("MSH-1") == "|"
    assert msg.get("MSH-2") == "^~\\&"
    assert msg.get("MSH-3") == "SUNRISE_HIS"
    assert msg.get("MSH-9.2") == "A04"
    assert msg.get("MSH-10") == "SUN000101"


# Step 4: missing values are empty, never a crash

@pytest.mark.parametrize("path", ["PID-8", "PID-40", "PID-7.5", "ZZZ-1"])
def test_missing_values_are_empty(path):
    assert parse(sample(5)).get(path) == ""


# Step 5: fields that hold several values

def test_repeated_values():
    raw = "MSH|^~\\&|A|B\rPID|1||111^^^X^OLD~222^^^X^MR"
    msg = parse(raw)
    assert msg.get("PID-3.1") == "111"
    assert msg.get("PID-3[2].1") == "222"
    assert msg.get("PID-3[2].5") == "MR"
    assert msg.get("PID-3[3].1") == ""


# Step 6: separators come from the message, not from our code

def test_uses_the_separators_the_message_declares():
    raw = "MSH#*~\\&#A#B\rPID#1##777*x"
    msg = parse(raw)
    assert msg.get("MSH-1") == "#"
    assert msg.get("PID-3.1") == "777"


# Step 7: refuse what we cannot read safely

@pytest.mark.parametrize("raw", ["", "   ", "hello", "PID|1||123", "MSH", "MSH|"])
def test_rejects_text_that_is_not_hl7(raw):
    with pytest.raises(ParseError):
        parse(raw)


def test_rejects_a_line_that_is_not_a_segment():
    raw = sample(2).replace("CT Head Plain", "CT Head\nPlain")
    with pytest.raises(ParseError):
        parse(raw)


@pytest.mark.parametrize("path", ["PID3", "PID-", "PID-x", "PID-0", "pid-3", ""])
def test_a_badly_written_path_is_an_error(path):
    with pytest.raises(ValueError):
        parse(sample(1)).get(path)


# Added in review: ways a message could be read wrongly without anyone noticing

def test_empty_fields_keep_their_place():
    msg = parse(sample(5))
    assert msg.get("PID-2") == ""
    assert msg.get("PID-3.1") == "SH-104611"
    assert msg.get("PID-7") == "12-03-1990"


def test_rejects_two_messages_sent_together():
    with pytest.raises(ParseError, match="second message"):
        parse(sample(1) + sample(2))


@pytest.mark.parametrize("msh", ["MSH|SUNRISE_HIS|SUNRISE", "MSH||SUNRISE_HIS", "MSH|^^\\&|A", "MSHX|^~\\&|A"])
def test_rejects_a_header_without_usable_separators(msh):
    with pytest.raises(ParseError):
        parse(msh)


@pytest.mark.parametrize("sent, shown", [
    (r"CT Abd \T\ Pelvis", "CT Abd & Pelvis"),
    (r"CT \F\ Head", "CT | Head"),
    (r"A\S\B", "A^B"),          # must not be split into two pieces
    (r"\E\T\E\ ", r"\T\ ".strip()),  # an escaped backslash is not decoded twice
    (r"line\.br\break", r"line\.br\break"),  # codes we don't know stay visible
])
def test_special_characters_are_decoded(sent, shown):
    assert parse(sample(2).replace("CT Head Plain", sent)).get("OBR-4.2") == shown


def test_counts_lines_of_a_kind():
    msg = parse(sample(2) + "OBR|2|ORD5521||XRCHPA^XR Chest PA")
    assert (msg.count("PID"), msg.count("OBR"), msg.count("ZZZ")) == (1, 2, 0)
