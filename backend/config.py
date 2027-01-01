import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PrivateAttr, TypeAdapter, ValidationError

from dates import read_date
from hl7 import PATH, Message

HERE = Path(__file__).parent
HOSPITALS = HERE / "hospitals"
STANDARD_PROCEDURES = json.loads((HERE / "procedures.json").read_text())


def check_path(path: str) -> str:
    if not PATH.fullmatch(path):
        raise ValueError(f"'{path}' is not a field path. Write it like PID-3 or PID-3.1")
    return path


def check_date_format(date_format: str) -> str:
    # The format must hold a full date. 1930 also catches two-digit years, which lose the century.
    sample = datetime(1930, 3, 12)
    if read_date(sample.strftime(date_format), date_format) != sample:
        raise ValueError(f"'{date_format}' needs a day, a month and a four-digit year, like %d/%m/%Y")
    return date_format


def check_pattern(pattern: re.Pattern[str]) -> re.Pattern[str]:
    if not pattern.pattern:
        raise ValueError(r"write what a patient ID looks like, such as SH-\\d+")
    return pattern


def check_standard_code(code: str) -> str:
    if code not in STANDARD_PROCEDURES:
        raise ValueError(f"'{code}' is not in the standard procedure list")
    return code


FieldPath = Annotated[str, AfterValidator(check_path)]
DateFormat = Annotated[str, AfterValidator(check_date_format)]
Pattern = Annotated[re.Pattern[str], AfterValidator(check_pattern)]
StandardCode = Annotated[str, AfterValidator(check_standard_code)]
APPROVED = TypeAdapter(dict[str, StandardCode])


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelled setting is an error, not ignored


class Sender(Section):
    application: str = Field(min_length=1)  # MSH-3
    facility: str = Field(min_length=1)  # MSH-4


class Mrn(Section):
    field: FieldPath
    pattern: Pattern


class Dates(Section):
    birth_date: DateFormat
    date_time: DateFormat


class Fields(Section):
    """Where HL7 normally keeps each value. A hospital lists only the ones it keeps elsewhere."""

    last_name: FieldPath = "PID-5.1"
    first_name: FieldPath = "PID-5.2"
    middle_name: FieldPath = "PID-5.3"
    birth_date: FieldPath = "PID-7"
    sex: FieldPath = "PID-8"
    phone: FieldPath = "PID-13.1"
    order_number: FieldPath = "ORC-2.1"
    procedure_code: FieldPath = "OBR-4.1"
    procedure_name: FieldPath = "OBR-4.2"
    priority: FieldPath = "OBR-5.1"
    scheduled_at: FieldPath = "OBR-6"
    modality: FieldPath = "OBR-24"


class Hospital(Section):
    name: str = Field(min_length=1)
    senders: list[Sender] = Field(min_length=1)
    mrn: Mrn
    dates: Dates
    fields: Fields = Fields()
    procedures: dict[str, StandardCode] = {}
    priorities: dict[str, Literal["Urgent", "ASAP", "Routine"]] = {"S": "Urgent", "A": "ASAP", "R": "Routine"}
    sexes: dict[str, Literal["F", "M", "O", "U"]] = {"F": "F", "M": "M", "O": "O", "U": "U"}  # U is unknown
    message_ids_in_sequence: bool = False  # true if a skipped MSH-10 number may mean a lost message
    _approved: dict[str, str] = PrivateAttr(default_factory=dict)  # not a setting. load_hospitals fills it

    def add_approved(self, codes: dict[str, str]) -> None:
        """Use the codes approved on screen too. The file people edit wins if it has the same code."""
        self._approved = {code: standard for code, standard in codes.items() if code not in self.procedures}
        self.procedures = self._approved | self.procedures

    def approved_on_screen(self, local_code: str | None) -> str | None:
        """The standard code a person approved on screen, or None if the link is not from there."""
        return self._approved.get(local_code)


class ConfigError(Exception):
    """A hospital's config file cannot be used. The text says what to fix."""


class UnknownSender(Exception):
    """We cannot tell which hospital sent a message, so we must not read it."""


def load_hospital(path: Path) -> Hospital:
    try:
        return Hospital.model_validate(json.loads(path.read_text(), object_pairs_hook=no_repeats))
    except ValueError as error:  # a ValidationError is one too
        raise ConfigError(f"{path.name}: {readable(error)}") from error


def readable(error: ValueError) -> str:
    if not isinstance(error, ValidationError):
        return str(error)
    return "; ".join(
        f"{'.'.join(map(str, e['loc']))}: {e['msg'].removeprefix('Value error, ')}" for e in error.errors()
    )


def no_repeats(pairs: list[tuple]) -> dict:
    """Plain JSON quietly keeps only the last of two equal keys, such as a code mapped twice."""
    result = dict(pairs)
    if len(result) < len(pairs):
        names = [name for name, _ in pairs]
        raise ValueError(f"'{next(n for n in names if names.count(n) > 1)}' is listed twice")
    return result


def load_hospitals(folder: Path | None = None) -> tuple[dict[str, Hospital], list[str]]:
    """Every usable hospital by file name, plus the problems. One broken file never stops the others."""
    folder = folder or HOSPITALS
    hospitals, problems = {}, []
    for path in sorted(folder.glob("*.json")):
        try:
            hospitals[path.stem] = hospital = load_hospital(path)
            hospital.add_approved(load_approved(path.stem, folder))
        except ConfigError as error:
            problems.append(str(error))
    return hospitals, problems


def approved_path(hospital_id: str, folder: Path | None = None) -> Path:
    """Codes approved on screen have their own file, so the app never rewrites the one people edit."""
    return (folder or HOSPITALS) / "approved" / f"{hospital_id}.json"


def load_approved(hospital_id: str, folder: Path | None = None) -> dict[str, str]:
    path = approved_path(hospital_id, folder)
    if not path.exists():
        return {}
    try:
        return APPROVED.validate_python(json.loads(path.read_text(), object_pairs_hook=no_repeats))
    except ValueError as error:  # a ValidationError is one too
        raise ConfigError(f"approved/{path.name}: {readable(error)}") from error


def save_approved(hospital_id: str, local_code: str, standard_code: str) -> None:
    write_approved(hospital_id, load_approved(hospital_id) | {local_code: standard_code})


def remove_approved(hospital_id: str, local_code: str) -> None:
    codes = load_approved(hospital_id)
    codes.pop(local_code, None)
    write_approved(hospital_id, codes)


def write_approved(hospital_id: str, codes: dict[str, str]) -> None:
    path = approved_path(hospital_id)
    path.parent.mkdir(exist_ok=True)
    # Write a new file and swap it in, so a crash halfway cannot leave a broken one.
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(APPROVED.validate_python(codes), indent=2, ensure_ascii=False) + "\n")
    os.replace(draft, path)


def find_hospital(msg: Message, hospitals: dict[str, Hospital]) -> str:
    """The id of the hospital that sent this message."""
    sender = Sender.model_construct(application=msg.get("MSH-3"), facility=msg.get("MSH-4"))
    matches = [id for id, hospital in hospitals.items() if sender in hospital.senders]
    label = f"'{sender.application}' at '{sender.facility}' (MSH-3 and MSH-4)"
    if not matches:
        raise UnknownSender(f"We do not recognise the sender {label}.")
    if len(matches) > 1:
        raise UnknownSender(f"More than one hospital config claims the sender {label}: {', '.join(matches)}.")
    return matches[0]
