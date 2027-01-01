import check_hospital
from check_hospital import check
from config import load_hospitals
from test_hl7 import sample


def test_shows_how_an_order_is_read():
    assert check(sample(2), load_hospitals()[0]) == [
        "  Patient  SH-104233, Lakshmi K Rao, born 12 April 1978, sex F, phone not given",
        "  Order    new ORD5521, CTHEAD (CT Head Plain) is: CT brain without contrast",
        "  Scan     28 December 2026, 09:45, Urgent (S)",
        "  ACCEPT",
    ]


def test_shows_an_unknown_code_and_every_reason_to_reject():
    hospitals = load_hospitals()[0]
    assert "needs mapping" in check(sample(4), hospitals)[1]
    assert sum(line.startswith("  REJECT") for line in check(sample(5), hospitals)) == 2


def test_says_when_no_config_has_the_sender():
    [line] = check(sample(1).replace("SUNRISE_HIS", "OTHER"), load_hospitals()[0])
    assert "do not recognise the sender" in line


def test_saves_nothing(conn, monkeypatch, tmp_path, capsys):
    file = tmp_path / "messages.txt"
    file.write_text(sample(1))
    monkeypatch.setattr("sys.argv", ["check_hospital.py", str(file)])
    check_hospital.main()
    assert "ACCEPT" in capsys.readouterr().out
    assert conn.execute("SELECT count(*) FROM messages").fetchone()["count"] == 0
