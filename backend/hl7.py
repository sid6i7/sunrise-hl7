import re

# "PID-3[2].1" = PID line, field 3, second value, piece 1. "[2]" and ".1" are optional.
PATH = re.compile(r"([A-Z][A-Z0-9]{2})-([1-9]\d*)(?:\[([1-9]\d*)\])?(?:\.([1-9]\d*))?")
EMPTY = '""'  # how HL7 writes "this field is empty"
SEGMENT_NAME = re.compile(r"[A-Z][A-Z0-9]{2}")


class ParseError(Exception):
    """The text is not a readable HL7 message. The reason is shown to the hospital."""


class Message:
    def __init__(self, segments: list[list[str]], separators: dict[str, str]):
        self.segments = segments
        self.separators = separators

    def get(self, path: str) -> str:
        """Return one value, e.g. get("PID-3.1"). Missing values return ""."""
        match = PATH.fullmatch(path)
        if not match:
            raise ValueError(f"'{path}' is not a valid field path. Write it like PID-3 or PID-3.1.")
        name, field, repeat, piece = match.groups()

        value = item(self.find_segment(name), int(field))
        if path in ("MSH-1", "MSH-2"):
            return value  # these hold the separators themselves, so they are never split

        value = item(value.split(self.separators["R"]), int(repeat or 1) - 1)
        if piece:
            value = item(value.split(self.separators["S"]), int(piece) - 1)
        value = self.unescape(value).strip()
        return "" if value == EMPTY else value

    def count(self, name: str) -> int:
        """How many lines of this kind the message has. get() only reads the first one."""
        return sum(segment[0] == name for segment in self.segments)

    def unescape(self, value: str) -> str:
        """Turn codes such as \\T\\ back into the character they stand for, here &."""
        escape = re.escape(self.separators["E"])
        return re.sub(f"{escape}([FSRET]){escape}", lambda code: self.separators[code[1]], value)

    def find_segment(self, name: str) -> list[str]:
        for segment in self.segments:
            if segment[0] == name:
                return segment
        return []


def item(values: list[str], index: int) -> str:
    return values[index] if index < len(values) else ""


def split_lines(raw: str) -> list[str]:
    text = raw.replace("\r\n", "\r").replace("\n", "\r")
    return [line.strip() for line in text.split("\r") if line.strip()]


def parse_header(raw: str) -> Message:
    """Only the MSH line, so we can still say which message we mean when a later line is broken."""
    return parse("".join(split_lines(raw)[:1]))


def parse(raw: str) -> Message:
    lines = split_lines(raw)
    if not lines or not lines[0].startswith("MSH"):
        raise ParseError("The message does not start with an MSH line.")

    separators = read_separators(lines[0])
    field_sep = separators["F"]

    segments = []
    for number, line in enumerate(lines, start=1):
        # Keep empty fields. A value's position is the only thing that says what it means.
        fields = line.split(field_sep)
        if not SEGMENT_NAME.fullmatch(fields[0]):
            raise ParseError(f"Line {number} does not start with a segment name such as PID or OBR.")
        if fields[0] == "MSH":
            if number > 1:
                raise ParseError(f"Line {number} starts a second message. Send one message at a time.")
            fields.insert(1, field_sep)  # MSH-1 is the separator, so later fields move up by one
        segments.append(fields)
    return Message(segments, separators)


def read_separators(msh: str) -> dict[str, str]:
    """The characters right after MSH, usually |^~\\&, say how this sender splits its values.

    The keys are HL7's own letters for them: F field, S piece, R repeat, E escape, T sub-piece.
    """
    characters = msh[3:8]
    if len(set(characters)) < 5 or any(char.isalnum() or char.isspace() for char in characters):
        raise ParseError("The MSH line does not say which separators the message uses.")
    return dict(zip("FSRET", characters))
