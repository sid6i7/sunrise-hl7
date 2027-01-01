from datetime import datetime

from config import Fields, Hospital
from dates import read_date
from hl7 import Message

REGISTER, ORDER = "ADT^A04", "ORM^O01"
NEW, CANCEL = "NW", "CA"  # ORC-1
USUAL_ORDER_NUMBER = Fields().order_number


def is_order(msg: Message) -> bool:
    """True for a new order or a cancellation, false for a registration."""
    return msg.get("MSH-9.1") == "ORM"


def find_problems(msg: Message, hospital: Hospital) -> list[str]:
    """Every reason to reject this message, in words hospital IT can act on. Empty means accept."""
    kind = f"{msg.get('MSH-9.1')}^{msg.get('MSH-9.2')}"
    if kind not in (REGISTER, ORDER):
        return [f"We accept {REGISTER} and {ORDER} messages. This one is '{kind}' (MSH-9)."]

    problems = [] if msg.get("MSH-10") else ["The message has no message ID in MSH-10."]
    problems += repeated_lines(msg)
    problems += patient_id_problems(msg, hospital)
    if kind == ORDER:
        problems += order_problems(msg, hospital)
    # A cancellation must get through even when the patient's other details are incomplete.
    if not (kind == ORDER and msg.get("ORC-1") == CANCEL):
        problems += patient_detail_problems(msg, hospital)
    return problems


def subject(msg: Message, hospital: Hospital) -> str:
    """What the sentence is about, so IT can find the record: the order, else the patient."""
    if order := msg.get(hospital.fields.order_number):
        return f"Order {order}"
    if mrn := msg.get(hospital.mrn.field):
        return f"Patient {mrn}"
    return "The message"


def repeated_lines(msg: Message) -> list[str]:
    """We read one patient, one order and one scan per message. Extra ones must not vanish silently."""
    problems = []
    if (patients := msg.count("PID")) > 1:
        problems.append(f"The message has {patients} patients (PID lines). Please send one per message.")
    if (orders := msg.count("ORC")) > 1:
        problems.append(f"The message has {orders} orders (ORC lines). Please send one per message.")
    elif (scans := msg.count("OBR")) > 1:
        problems.append(f"The order has {scans} scans (OBR lines). Please send one order per scan.")
    return problems


def patient_id_problems(msg: Message, hospital: Hospital) -> list[str]:
    who, field = subject(msg, hospital), hospital.mrn.field
    mrn = msg.get(field)
    if not mrn:
        return [f"{who} has no patient ID in {field}."]
    if not hospital.mrn.pattern.fullmatch(mrn):
        return [f"{who} has patient ID '{mrn}' in {field}, which is not a valid ID for {hospital.name}."]
    return []


def patient_detail_problems(msg: Message, hospital: Hospital) -> list[str]:
    who, fields = subject(msg, hospital), hospital.fields
    problems = []
    if not msg.get(fields.last_name) and not msg.get(fields.first_name):
        problems.append(f"{who} has no patient name in {fields.last_name}.")

    if not msg.get(fields.birth_date):
        problems.append(f"{who} has no date of birth in {fields.birth_date}.")
    elif unreadable := date_problems(msg, who, "date of birth", fields.birth_date, hospital.dates.birth_date):
        problems += unreadable
    elif (born := read_date(msg.get(fields.birth_date), hospital.dates.birth_date)) > datetime.now():
        problems.append(f"{who} has date of birth {born:%d %B %Y} in {fields.birth_date}, which is in the future.")

    sex = msg.get(fields.sex)
    if not sex:
        problems.append(f"{who} has no patient sex in {fields.sex}.")
    elif sex not in hospital.sexes:
        problems.append(f"{who} has patient sex '{sex}' in {fields.sex}. Use one of: {', '.join(hospital.sexes)}.")
    return problems


def order_problems(msg: Message, hospital: Hospital) -> list[str]:
    who, fields = subject(msg, hospital), hospital.fields
    problems = []
    if msg.get("ORC-1") not in (NEW, CANCEL):
        problems.append(f"{who} has action '{msg.get('ORC-1')}' in ORC-1. Use {NEW} for new or {CANCEL} for cancel.")

    number, repeated = msg.get(fields.order_number), msg.get("OBR-2.1")
    if not number:
        problems.append(f"The message has no order number in {fields.order_number}.")
    # OBR-2 repeats ORC-2. A hospital that keeps its order number elsewhere may use OBR-2 for something else.
    elif fields.order_number == USUAL_ORDER_NUMBER and repeated and repeated != number:
        problems.append(f"{who} has a different order number, {repeated}, in OBR-2.")

    if msg.get("ORC-1") != CANCEL:
        if not msg.get(fields.procedure_code):
            problems.append(f"{who} has no procedure code in {fields.procedure_code}.")
        if msg.get(fields.scheduled_at):
            problems += date_problems(msg, who, "scan time", fields.scheduled_at, hospital.dates.date_time)
    return problems


def date_problems(msg: Message, who: str, label: str, field: str, date_format: str) -> list[str]:
    value = msg.get(field)
    if read_date(value, date_format):
        return []
    example = datetime(1978, 4, 12, 9, 30)
    return [
        f"{who} has {label} '{value}' in {field}, which we cannot read safely. "
        f"Please send it like {example.strftime(date_format)} for {example.day} {example:%B %Y}."
    ]
