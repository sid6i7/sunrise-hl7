import io
import json
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Barrier, Thread

import pytest

import ai
from ai import Suggestion, suggest_procedure
from config import load_approved, load_hospitals
from conftest import TEST_URL, web_client
from db import connect
from intake import receive
from mapping import CannotLink, approve, suggest_for, undo
from reports import finalise
from test_hl7 import sample
from views import list_messages, list_orders


@pytest.fixture
def gemini(monkeypatch):
    """Stands in for Gemini. Set .answer to a dict, raw text or an exception."""
    class Fake:
        answer = {
            "contrast": "NOT_SAID", "view": "NOT_SAID", "reason": "USG means ultrasound.", "code": "US-ABDOMEN-WHOLE",
        }
        requests = []

    fake = Fake()
    fake.requests = []

    def urlopen(request, timeout):
        fake.requests.append(request)
        if isinstance(fake.answer, Exception):
            raise fake.answer
        text = fake.answer if isinstance(fake.answer, str) else json.dumps(fake.answer)
        steps = [{"type": "thought"}, {"type": "model_output", "content": [{"type": "text", "text": text}]}]
        return io.BytesIO(json.dumps({"steps": steps}).encode())

    monkeypatch.setattr(ai, "urlopen", urlopen)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    return fake


def send(conn, *messages):
    for raw in messages:
        assert receive(conn, raw.encode()).status == "accepted"


# The AI only suggests

def test_a_suggestion_changes_nothing(conn, gemini):
    send(conn, sample(4))
    assert suggest_for(conn, 1) == Suggestion("found", "US-ABDOMEN-WHOLE", "USG means ultrasound.")
    assert list_orders(conn)[0]["needsMapping"]
    assert load_approved("sunrise") == {}


@pytest.mark.parametrize("key", [None, ""])
def test_without_a_key_the_ai_is_off_and_never_called(gemini, monkeypatch, key):
    monkeypatch.delenv("GEMINI_API_KEY")
    if key is not None:
        monkeypatch.setenv("GEMINI_API_KEY", key)
    assert suggest_procedure("USGWA", "USG Whole Abd", "US") == Suggestion("off")
    assert gemini.requests == []


def test_the_ai_never_sees_the_patient(conn, gemini):
    send(conn, sample(4))
    suggest_for(conn, 1)
    sent = gemini.requests[0].data.decode()
    assert "USG Whole Abd" in sent
    for private in ("Shaikh", "Imran", "SH-104590", "19850921", "ORD5523", "Menon"):
        assert private not in sent


def test_the_ai_may_say_nothing_fits(gemini):
    gemini.answer = {"code": "NONE", "reason": "No breast scan on the list."}
    assert suggest_procedure("MAMMO", "Mammogram", "MG") == Suggestion("none", None, "No breast scan on the list.")


@pytest.mark.parametrize("code, modality, contrast, view", [
    ("CT-ABD-PELVIS-CON", "CT", "WITHOUT", "NOT_SAID"),  # the AI really did this for an NCCT
    ("CT-ABD-PELVIS-CON", "CT", "BOTH", "NOT_SAID"),
    ("CT-ABD-PELVIS-CON", "CT", "NOT_SAID", "NOT_SAID"),
    ("CT-BRAIN-PLAIN", "CT", "WITH", "NOT_SAID"),
    ("CT-BRAIN-PLAIN", "CT", "BOTH", "NOT_SAID"),
    ("XR-CHEST-PA", "DX", "NOT_SAID", "OTHER"),
    ("US-ABDOMEN-WHOLE", "CT", "NOT_SAID", "NOT_SAID"),  # the message says it is another type of scan
])
def test_a_suggestion_that_contradicts_the_message_is_hidden(gemini, code, modality, contrast, view):
    gemini.answer = {"contrast": contrast, "view": view, "reason": "R.", "code": code}
    suggestion = suggest_procedure("X", "Some scan", modality)
    assert suggestion.status == "none" and suggestion.code is None
    assert suggestion.reason.startswith("The closest one is ")


NO_CONTRAST, NO_VIEW = " The name does not mention contrast.", " The name does not say which view."


@pytest.mark.parametrize("name, code, modality, warning", [
    ("MRI LS Spine", "MR-LSPINE-PLAIN", "MR", NO_CONTRAST),
    ("CT Brain", "CT-BRAIN-PLAIN", "CT", NO_CONTRAST),
    ("CT Head Plain", "CT-BRAIN-PLAIN", "CT", ""),
    ("NCCT Brain", "CT-BRAIN-PLAIN", "CT", ""),
    ("MRI LS Spine w/o contrast", "MR-LSPINE-PLAIN", "MR", ""),
    ("CT Brain Non-Contrast", "CT-BRAIN-PLAIN", "CT", ""),
    ("CECT Abd + Pelvis", "CT-ABD-PELVIS-CON", "CT", ""),
    ("Chest X Ray", "XR-CHEST-PA", "CR", NO_VIEW),
    ("XR Chest PA", "XR-CHEST-PA", "DX", ""),
    ("X-Ray Chest P.A.", "XR-CHEST-PA", "", ""),
    ("USG Whole Abd", "US-ABDOMEN-WHOLE", "US", ""),
])
def test_staff_are_told_what_was_assumed_whatever_the_ai_claims(gemini, name, code, modality, warning):
    contrast = "WITH" if "CON" in code else "WITHOUT"
    gemini.answer = {"contrast": contrast, "view": "PA", "reason": "R.", "code": code}
    assert suggest_procedure("X", name, modality) == Suggestion("found", code, "R." + warning)


# The app works without it

@pytest.mark.parametrize("answer", [
    TimeoutError(), OSError("no network"), "not json", {"code": "MADE-UP", "reason": "x"}, {"reason": "no code"}, "[]",
])
def test_any_ai_problem_only_means_no_suggestion(gemini, answer):
    gemini.answer = answer
    assert suggest_procedure("USGWA", "USG Whole Abd", "US") == Suggestion("unavailable")


def test_a_failure_is_tried_again_and_an_answer_is_remembered(gemini):
    good, gemini.answer = gemini.answer, TimeoutError()
    assert suggest_procedure("USGWA", "USG Whole Abd", "US").status == "unavailable"
    gemini.answer = good
    assert suggest_procedure("USGWA", "USG Whole Abd", "US").status == "found"
    assert suggest_procedure("USGWA", "USG Whole Abd", "US").status == "found"
    assert len(gemini.requests) == 2


def test_a_slow_ai_is_given_up_on_and_holds_up_nothing_else(conn, monkeypatch):
    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(1.5)
        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Slow)
    Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(ai, "URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(ai, "TIMEOUT_SECONDS", 0.5)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    send(conn, sample(4))
    client = web_client()
    answers = []
    waiting = Thread(target=lambda: answers.append(client.get("/api/orders/1/suggestion").json()))
    waiting.start()
    start = time.monotonic()
    send(conn, sample(1))
    assert time.monotonic() - start < 0.4
    waiting.join()
    assert answers == [{"status": "unavailable", "code": None, "reason": None}]
    server.shutdown()


# A person decides

def test_an_approved_code_fixes_every_waiting_order_and_new_ones(conn):
    second = sample(4).replace("ORD5523", "ORD6000").replace("SUN000105", "SUN000200")
    third = sample(4).replace("ORD5523", "ORD6001").replace("SUN000105", "SUN000201")
    send(conn, sample(4), second)
    approve(conn, 1, "US-ABDOMEN-WHOLE")
    assert load_approved("sunrise") == {"USGWA": "US-ABDOMEN-WHOLE"}
    send(conn, third)
    orders = list_orders(conn)
    assert [(o["needsMapping"], o["procedure"], o["modality"]) for o in orders] == [(False, "Ultrasound, whole abdomen", "US")] * 3
    assert list_messages(conn)["messages"][0]["notes"] == []
    finalise(conn, 1, "Normal.")


def test_editing_the_config_by_hand_works_the_same_way(conn, safe):
    send(conn, sample(4))
    path = safe / "sunrise.json"
    config = json.loads(path.read_text())
    config["procedures"]["USGWA"] = "US-ABDOMEN-WHOLE"
    path.write_text(json.dumps(config))
    assert not list_orders(conn)[0]["needsMapping"]


def test_a_final_report_keeps_its_procedure_if_the_config_changes_later(conn, safe):
    send(conn, sample(2))
    finalise(conn, 1, "Normal.")
    path = safe / "sunrise.json"
    path.write_text(path.read_text().replace('"CTHEAD": "CT-BRAIN-PLAIN"', '"CTHEAD": "XR-CHEST-PA"'))
    assert list_orders(conn)[0]["standardCode"] == "CT-BRAIN-PLAIN"


@pytest.mark.parametrize("code", ["MADE-UP", "", None, 5, ["CT"]])
def test_only_codes_on_the_standard_list_can_be_approved(conn, code):
    send(conn, sample(4))
    client = web_client()
    response = client.post("/api/orders/1/mapping", json={"standardCode": code})
    assert (response.status_code, response.json()) == (409, {"error": "Choose a procedure from the list."})
    assert load_approved("sunrise") == {}


def test_a_second_person_cannot_change_the_link_without_knowing(conn):
    send(conn, sample(4))
    approve(conn, 1, "US-ABDOMEN-WHOLE")
    approve(conn, 1, "US-ABDOMEN-WHOLE")
    with pytest.raises(CannotLink, match="Someone already linked USGWA to Ultrasound, whole abdomen"):
        approve(conn, 1, "XR-CHEST-PA")


def test_two_codes_approved_at_the_same_moment_are_both_saved(conn):
    send(conn, *[sample(4).replace("USGWA", f"CODE{n}").replace("ORD5523", f"ORD{n}").replace("SUN000105", f"SUN{n}")
                 for n in range(8)])
    start = Barrier(8)

    def worker(order_id):
        with connect(TEST_URL) as own:
            start.wait()
            approve(own, order_id, "XR-CHEST-PA")

    threads = [Thread(target=worker, args=[n + 1]) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert set(load_approved("sunrise")) == {f"CODE{n}" for n in range(8)}


def test_the_file_people_edit_wins_and_a_broken_approved_file_is_reported(safe):
    (safe / "approved").mkdir()
    approved = safe / "approved" / "sunrise.json"
    approved.write_text('{"CTHEAD": "XR-CHEST-PA", "NEW": "XR-CHEST-PA"}')
    procedures = load_hospitals()[0]["sunrise"].procedures
    assert (procedures["CTHEAD"], procedures["NEW"]) == ("CT-BRAIN-PLAIN", "XR-CHEST-PA")
    approved.write_text("{ broken")
    hospitals, problems = load_hospitals()
    assert "sunrise" in hospitals and "NEW" not in hospitals["sunrise"].procedures
    assert "approved/sunrise.json" in problems[0]


# Undoing an approval

def test_undo_puts_every_open_order_back_and_names_the_reported_ones(conn):
    second = sample(4).replace("ORD5523", "ORD6000").replace("SUN000105", "SUN000200")
    send(conn, sample(4), second)
    approve(conn, 1, "XR-CHEST-PA")
    assert [o["approvedOnScreen"] for o in list_orders(conn)] == [True, True]
    finalise(conn, 1, "Normal.")

    assert undo(conn, 2) == ["ORD5523"]
    assert load_approved("sunrise") == {}
    orders = {o["number"]: o for o in list_orders(conn)}
    assert orders["ORD6000"]["needsMapping"]
    assert (orders["ORD5523"]["needsMapping"], orders["ORD5523"]["standardCode"]) == (False, "XR-CHEST-PA")
    assert not orders["ORD5523"]["approvedOnScreen"]

    approve(conn, 2, "US-ABDOMEN-WHOLE")
    assert undo(conn, 2) == []  # the report used the earlier link, not this one


def test_undo_keeps_the_other_approved_codes(conn):
    send(conn, sample(4), sample(4).replace("USGWA", "OTHER").replace("ORD5523", "ORD6000").replace("SUN000105", "SUN000200"))
    approve(conn, 1, "US-ABDOMEN-WHOLE")
    approve(conn, 2, "XR-CHEST-PA")
    undo(conn, 1)
    assert load_approved("sunrise") == {"OTHER": "XR-CHEST-PA"}


def test_a_link_from_the_file_people_edit_cannot_be_undone_on_screen(conn, safe):
    send(conn, sample(2))
    assert not list_orders(conn)[0]["approvedOnScreen"]
    with pytest.raises(CannotLink, match="nothing to undo"):
        undo(conn, 1)


def test_undo_over_http(conn):
    send(conn, sample(4))
    client = web_client()
    client.post("/api/orders/1/mapping", json={"standardCode": "US-ABDOMEN-WHOLE"})
    first, again, missing = [client.post(f"/api/orders/{n}/mapping/undo", json={}) for n in (1, 1, 99)]
    assert (first.status_code, first.json()) == (200, {"reported": []})
    assert again.status_code == 409 and "nothing to undo" in again.json()["error"]
    assert (missing.status_code, missing.json()) == (409, {"error": "This order does not exist."})
