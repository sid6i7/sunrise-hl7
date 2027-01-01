"""One line in the server log for everything that happens, so it can be searched.

    2027-01-01 15:40:12 INFO message id="SUN000106" hospital="sunrise" result="rejected" row=9 ms=12

Never log patient details. The row number leads to the full message in the message log.
"""

import json
import logging
from logging import INFO, WARNING

log = logging.getLogger("superpacs")


def set_up_logs() -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    log.setLevel(INFO)
    # Uvicorn adds its own line for every request. The screens ask for news every 3 seconds, which would bury
    # everything else, and a message to /hl7 already has a line from us.
    logging.getLogger("uvicorn.access").addFilter(
        lambda record: not any(request in record.getMessage() for request in ('"GET /api/', '"POST /hl7')))


def log_event(what: str, level: int = INFO, **details) -> None:
    """json.dumps keeps each value on one line, whatever a hospital puts in it."""
    log.log(level, " ".join([what, *(f"{name}={json.dumps(value)}" for name, value in details.items())]))
