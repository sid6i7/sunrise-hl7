import sys

import pytest

import send_samples
from hl7 import parse
from send_samples import SAMPLES, describe, read_messages
from test_hl7 import sample


def test_messages_copied_from_a_document_are_split_and_joined():
    messages = [parse(raw) for raw in read_messages((SAMPLES / "practice" / "riverbend.txt").read_text())]
    assert len(messages) == 7
    assert messages[1].get("MSH-12") == "2.3"
    assert messages[1].get("OBR-4.2") == "Chest Radiograph PA"


def test_says_what_each_sample_is():
    assert [describe(parse(sample(n))) for n in range(1, 7)] == [
        "register Lakshmi Rao, SH-104233",
        "new order ORD5521 for Lakshmi Rao, CT Head Plain",
        "register Laxmi Rao, SH-109871",
        "new order ORD5523 for Imran Shaikh, USG Whole Abd",
        "new order ORD5524 for Ramesh Gowda, XR Chest PA",
        "cancel order ORD5521 for Lakshmi Rao",
    ]


@pytest.mark.parametrize("arguments, at_keyboard, waits", [
    ([], True, 6), (["--all"], True, 0), ([], False, 0), (["riverbend"], True, 0),
])
def test_waits_for_enter_only_in_the_demo(monkeypatch, capsys, arguments, at_keyboard, waits):
    asked, sent = [], []
    files = [str(SAMPLES / "practice" / f"{name}.txt") if name == "riverbend" else name for name in arguments]
    monkeypatch.setattr(sys, "argv", ["send_samples.py", *files])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: at_keyboard, raising=False)
    monkeypatch.setattr("builtins.input", asked.append)
    monkeypatch.setattr(send_samples, "send", lambda message: sent.append(message) or "AA, accepted")
    send_samples.main()
    assert (len(asked), len(sent)) == (waits, 7 if "riverbend" in arguments else 6)


def test_says_so_when_there_are_no_messages(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["send_samples.py", "--all"])
    monkeypatch.setattr(send_samples, "SAMPLES", tmp_path)
    with pytest.raises(SystemExit, match="Found no messages"):
        send_samples.main()
