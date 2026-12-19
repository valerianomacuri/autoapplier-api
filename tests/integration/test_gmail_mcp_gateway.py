"""GmailMcpGateway contra un transporte HTTP simulado (sin red externa)."""

import json
from uuid import uuid4

import httpx
import pytest
from tests.integration.test_gmail_api_gateway import Recorder, StubCredentials

from autoapplier.domain.entities.email import OutgoingEmail
from autoapplier.domain.errors import GoogleTokenRejected, UpstreamError
from autoapplier.infrastructure.gmail.gmail_mcp_gateway import GmailMcpGateway

USER = uuid4()
URL = "https://gmailmcp.test/mcp/v1"
EMAIL = OutgoingEmail(to=["jobs@acme.io"], subject="Hola", body="Cuerpo del correo")


def _result(payload) -> httpx.Response:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
    }
    return httpx.Response(200, json=body)


def _gateway(recorder: Recorder, **kw) -> GmailMcpGateway:
    async def no_sleep(_: float) -> None:
        return None

    return GmailMcpGateway(
        credentials=StubCredentials(), url=URL, transport=recorder.transport, sleep=no_sleep, **kw
    )


async def test_list_emails_calls_the_search_tool_and_maps_the_threads():
    recorder = Recorder(
        _result(
            {
                "threads": [
                    {
                        "id": "t1",
                        "messages": [
                            {
                                "id": "m1",
                                "threadId": "t1",
                                "snippet": "Hola",
                                "payload": {
                                    "headers": [
                                        {"name": "From", "value": "Acme <jobs@acme.io>"},
                                        {"name": "Subject", "value": "Entrevista"},
                                        {"name": "Date", "value": "Mon, 07 Dec 2026"},
                                    ]
                                },
                            }
                        ],
                    }
                ]
            }
        )
    )

    emails = await _gateway(recorder).list_emails(USER, query="from:acme", max_results=5)

    request = recorder.body()
    assert request["method"] == "tools/call"
    assert request["params"] == {
        "name": "search_threads",
        "arguments": {"pageSize": 5, "query": "from:acme"},
    }
    assert recorder.requests[0].headers["authorization"] == "Bearer tok-1"
    assert [(e.id, e.sender, e.subject, e.snippet) for e in emails] == [
        ("m1", "Acme <jobs@acme.io>", "Entrevista", "Hola")
    ]


async def test_sse_responses_are_understood():
    rpc = {"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"id": "x1"}}}
    sse = f"event: message\ndata: {json.dumps(rpc)}\n\n"
    recorder = Recorder(
        httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    )

    result = await _gateway(recorder).send_email(USER, EMAIL)

    assert result.message_id == "x1"


async def test_send_email_passes_recipients_subject_and_body():
    recorder = Recorder(_result({"id": "sent-1", "threadId": "thr-1"}))

    result = await _gateway(recorder).send_email(USER, EMAIL)

    assert recorder.body()["params"] == {
        "name": "send_message",
        "arguments": {"to": ["jobs@acme.io"], "subject": "Hola", "body": "Cuerpo del correo"},
    }
    assert (result.message_id, result.thread_id) == ("sent-1", "thr-1")


async def test_send_without_a_message_id_is_not_reported_as_sent():
    recorder = Recorder(_result({}))

    with pytest.raises(UpstreamError) as exc:
        await _gateway(recorder).send_email(USER, EMAIL)

    assert exc.value.details["retryable"] is False


async def test_401_raises_token_rejected_for_the_use_case_to_refresh():
    recorder = Recorder(httpx.Response(401, json={"error": "unauthenticated"}))

    with pytest.raises(GoogleTokenRejected):
        await _gateway(recorder).list_emails(USER, query="", max_results=3)


async def test_list_is_retried_on_server_errors_but_send_is_not():
    listing = Recorder(httpx.Response(503), _result({"threads": []}))
    assert await _gateway(listing).list_emails(USER, query="", max_results=3) == []
    assert len(listing.requests) == 2

    sending = Recorder(httpx.Response(503), _result({"id": "never"}))
    with pytest.raises(UpstreamError) as exc:
        await _gateway(sending).send_email(USER, EMAIL)
    assert exc.value.details["retryable"] is False
    assert len(sending.requests) == 1  # podría haber llegado: no se reintenta


async def test_send_is_retried_only_when_the_request_never_reached_the_server():
    recorder = Recorder(httpx.ConnectError("boom"), _result({"id": "sent-2"}))

    result = await _gateway(recorder).send_email(USER, EMAIL)

    assert result.message_id == "sent-2"
    assert len(recorder.requests) == 2


async def test_timeout_while_sending_is_ambiguous_and_not_retried():
    recorder = Recorder(httpx.ReadTimeout("slow"), _result({"id": "dup"}))

    with pytest.raises(UpstreamError) as exc:
        await _gateway(recorder).send_email(USER, EMAIL)

    assert exc.value.details["retryable"] is False
    assert len(recorder.requests) == 1


async def test_tool_errors_and_input_required_are_not_retryable_failures():
    errors = [
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "bad args"}},
        {"jsonrpc": "2.0", "id": 1, "result": {"isError": True, "content": []}},
        {"jsonrpc": "2.0", "id": 1, "result": {"resultType": "input_required"}},
    ]
    for body in errors:
        recorder = Recorder(httpx.Response(200, json=body))
        with pytest.raises(UpstreamError) as exc:
            await _gateway(recorder).send_email(USER, EMAIL)
        assert exc.value.details["retryable"] is False
        assert len(recorder.requests) == 1


async def test_tool_names_are_configurable():
    recorder = Recorder(_result({"threads": []}))

    await _gateway(recorder, list_tool="list_threads").list_emails(USER, query="", max_results=1)

    assert recorder.body()["params"]["name"] == "list_threads"
