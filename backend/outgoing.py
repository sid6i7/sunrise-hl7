"""Writes the HL7 messages we send to a hospital."""

from datetime import datetime

from hl7 import Message

STANDARD = dict(zip("FSRET", "|^~\\&"))  # field, piece, repeat, escape, sub-piece


def escape(text: str, separators: dict[str, str] = STANDARD) -> str:
    """Send a separator inside text as a code, such as \\T\\ for &, or the hospital would split there."""
    mark = separators["E"]
    codes = {char: f"{mark}{name}{mark}" for name, char in separators.items()}
    return " ".join(text.split()).translate(str.maketrans(codes))


def build_ack(message_id: str, original: Message | None, errors: list[str]) -> str:
    """Our answer to one message: AA for accepted, or AE with every reason it was rejected."""
    answer = ["MSA", "AE" if errors else "AA", escape(original.get("MSH-10")) if original else ""]
    if errors:
        answer.append(escape(" ".join(errors)))
    return join([header("ACK", message_id, original, STANDARD), answer], STANDARD)


def build_report(message_id: str, order: Message, findings: str, finalised_at: str) -> str:
    """The final report as an ORU^R01.

    The patient and order lines go back just as the hospital wrote them in the order, so its own
    system can match them. This works for every hospital, wherever it keeps its patient ID.
    """
    separators = order.separators
    order_line = with_values(order.find_segment("ORC"), {1: "RE"})  # RE: results follow
    scan_line = with_values(order.find_segment("OBR"), {22: finalised_at, 25: "F"})  # F: final
    # One line per line of text, blank ones too, so the report keeps its layout.
    label = f"REPORT{separators['S']}Radiology report"
    text_lines = [
        ["OBX", str(number), "TX", label, "", escape(line, separators), "", "", "", "", "", "F"]
        for number, line in enumerate(findings.strip().splitlines(), start=1)
    ]
    top = header(f"ORU{separators['S']}R01", message_id, order, separators)
    return join([top, order.find_segment("PID"), order_line, scan_line, *text_lines], separators)


def header(kind: str, message_id: str, original: Message | None, separators: dict[str, str]) -> list[str]:
    def echo(path: str, default: str = "") -> str:
        return escape(original.get(path) if original else "", separators) or default

    marks = "".join(separators[name] for name in "SRET")
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    # MSH-3 and MSH-4 are the sender. In what we send back they become the receiver.
    return ["MSH", marks, "SUPERPACS", "5C", echo("MSH-3"), echo("MSH-4"), now, "", kind, message_id,
            echo("MSH-11", "P"), echo("MSH-12", "2.3")]


def with_values(segment: list[str], values: dict[int, str]) -> list[str]:
    """A copy of a line with some fields changed, made longer if it is too short."""
    copy = segment + [""] * (max(values) + 1 - len(segment))
    for position, value in values.items():
        copy[position] = value
    return copy


def join(segments: list[list[str]], separators: dict[str, str]) -> str:
    return "".join(separators["F"].join(segment) + "\r" for segment in segments)
