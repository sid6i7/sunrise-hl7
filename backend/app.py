"""Every web address of the app.

The functions are plain `def`, not `async def`, because psycopg waits for the database. FastAPI runs each one in
its own thread, so a slow answer from the AI never holds up a message from a hospital.
"""

import time
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from config import STANDARD_PROCEDURES
from db import DATABASE_URL, connect, create_tables
from intake import CannotMark, CannotRetry, Result, mark_message, receive, retry
from logs import INFO, WARNING, log, log_event, set_up_logs
from mapping import CannotLink, approve, suggest_for, undo
from missed import NotMissing, mark_gap
from outgoing import build_ack
from reports import CannotFinalise, finalise
from views import list_messages, list_orders, messages_to_fix


async def raw_body(request: Request) -> bytes:
    return await request.body()


def refused(reason: Exception) -> JSONResponse:
    return JSONResponse({"error": str(reason)}, 409)


def create_app(database_url: str = DATABASE_URL) -> FastAPI:
    set_up_logs()
    app = FastAPI(title="Sunrise HL7 integration")
    with connect(database_url) as conn:
        create_tables(conn)

    @app.post("/hl7")
    def hl7(raw: Annotated[bytes, Depends(raw_body)]):
        """One address for every hospital. The body is one HL7 message, whatever its content type.

        Accepted and rejected both return 200, because the HL7 reply says which it was. A crash
        returns 500, which tells the hospital's system to send the message again.
        """
        started = time.perf_counter()
        with connect(database_url) as conn:
            result = receive(conn, raw)
            ack_id = f"ACK{result.row_id}"
            ack = build_ack(ack_id, result.msg, result.errors)
            conn.execute(
                "INSERT INTO messages (direction, status, raw, hospital, message_id, type, reply_to)"
                " SELECT 'out', 'sent', %s, hospital, %s, 'ACK', id FROM messages WHERE id = %s",
                [ack.encode(), ack_id, result.row_id],
            )
        log_result("message", result, ms=round((time.perf_counter() - started) * 1000))
        return PlainTextResponse(ack)

    @app.get("/api/orders")
    def orders():
        with connect(database_url) as conn:
            return list_orders(conn)

    @app.post("/api/orders/{order_id}/report")
    def report(order_id: int, body: Annotated[dict, Body()]):
        findings = body.get("findings")
        try:
            with connect(database_url) as conn:
                finalise(conn, order_id, findings if isinstance(findings, str) else "")
        except CannotFinalise as reason:
            return refused(reason)
        log_event("report_final", order_row=order_id)
        return {"ok": True}

    @app.get("/api/procedures")
    def procedures():
        return [{"code": code, **details} for code, details in STANDARD_PROCEDURES.items()]

    @app.get("/api/orders/{order_id}/suggestion")
    def suggestion(order_id: int):
        with connect(database_url) as conn:
            return suggest_for(conn, order_id)

    @app.post("/api/orders/{order_id}/mapping")
    def mapping(order_id: int, body: Annotated[dict, Body()]):
        code = body.get("standardCode")
        try:
            with connect(database_url) as conn:
                approve(conn, order_id, code)
        except CannotLink as reason:
            return refused(reason)
        log_event("code_linked", order_row=order_id, standard_code=code)
        return {"ok": True}

    @app.post("/api/orders/{order_id}/mapping/undo")
    def undo_mapping(order_id: int):
        try:
            with connect(database_url) as conn:
                reported = undo(conn, order_id)
        except CannotLink as reason:
            return refused(reason)
        log_event("code_link_undone", order_row=order_id, already_reported=reported)
        return {"reported": reported}

    @app.get("/api/messages")
    def messages(request: Request, limit: int = 50, open_id: Annotated[int | None, Query(alias="open")] = None):
        with connect(database_url) as conn:
            return list_messages(conn, limit, to_fix="toFix" in request.query_params, open_id=open_id)

    @app.post("/api/messages/{row_id}/retry")
    def retry_one(row_id: int):
        try:
            with connect(database_url) as conn:
                result = retry(conn, row_id)
        except CannotRetry as reason:
            return refused(reason)
        log_result("retry", result)
        return {"accepted": result.status == "accepted"}

    @app.post("/api/messages/retry")
    def retry_all():
        """Oldest first, so a patient is registered before their order, as the hospital sent them."""
        with connect(database_url) as conn:
            results = []
            for row_id in messages_to_fix(conn):
                try:
                    results.append(retry(conn, row_id))
                except CannotRetry:
                    pass  # somebody else fixed it a moment ago
        for result in results:
            log_result("retry", result)
        accepted = [result.status == "accepted" for result in results]
        return {"accepted": accepted.count(True), "rejected": accepted.count(False)}

    @app.post("/api/messages/{row_id}/checked")
    def check_message(row_id: int, body: Annotated[dict, Body()]):
        checked = body.get("checked") is True
        try:
            with connect(database_url) as conn:
                mark_message(conn, row_id, checked)
        except CannotMark as reason:
            return refused(reason)
        log_event("message_checked", row=row_id, checked=checked)
        return {"ok": True}

    @app.post("/api/messages/{row_id}/missed/checked")
    def check_missed(row_id: int, body: Annotated[dict, Body()]):
        """The messages missing just before this one."""
        checked = body.get("checked") is True
        try:
            with connect(database_url) as conn:
                gap = mark_gap(conn, row_id, checked)
        except NotMissing as reason:
            return refused(reason)
        log_event("missed_checked", first=gap["first"], last=gap["last"], hospital=gap["hospital"], checked=checked)
        return {"ok": True}

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception):
        """The one place for errors nobody planned for. Never reported as accepted. Uvicorn logs the details."""
        log.error("request_failed method=%s path=%s", request.method, request.url.path)
        if request.url.path == "/hl7":
            return PlainTextResponse("The message was not processed. Please send it again.", 500)
        return JSONResponse({"error": "Something went wrong on our side."}, 500)

    return app


def log_result(what: str, result: Result, **more) -> None:
    message_id = result.msg.get("MSH-10") if result.msg else None
    level = INFO if result.status == "accepted" else WARNING
    log_event(what, level, id=message_id, hospital=result.hospital, result=result.status, row=result.row_id, **more)
