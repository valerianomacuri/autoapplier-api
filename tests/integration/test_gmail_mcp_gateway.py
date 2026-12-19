"""GmailMcpGateway contra un transporte HTTP simulado (sin red externa)."""

import json
from uuid import uuid4

import httpx
import pytest
from tests.integration.test_gmail_api_gateway import Recorder, StubCredentials

from autoapplier.domain.entities.email import EmailAttachment, OutgoingEmail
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
    assert request["params"]["name"] == "search_threads"
    assert request["params"]["arguments"] == {"pageSize": 5, "query": "from:acme"}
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

    params = recorder.body()["params"]
    assert params["name"] == "send_message"
    assert params["arguments"] == {
        "to": ["jobs@acme.io"],
        "subject": "Hola",
        "body": "Cuerpo del correo",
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


async def test_tool_errors_are_not_retryable_failures():
    errors = [
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "bad args"}},
        {"jsonrpc": "2.0", "id": 1, "result": {"isError": True, "content": []}},
    ]
    for body in errors:
        recorder = Recorder(httpx.Response(200, json=body))
        with pytest.raises(UpstreamError) as exc:
            await _gateway(recorder).send_email(USER, EMAIL)
        assert exc.value.details["retryable"] is False
        assert len(recorder.requests) == 1


async def test_a_400_shows_the_reason_without_email_addresses(caplog):
    body = {
        "error": {
            "code": 400,
            "status": "INVALID_ARGUMENT",
            "message": "Invalid recipient usuario@ejemplo.com in field to",
        }
    }
    recorder = Recorder(httpx.Response(400, json=body))

    with caplog.at_level("WARNING"), pytest.raises(UpstreamError) as exc:
        await _gateway(recorder).send_email(USER, EMAIL)

    assert exc.value.message == "Gmail rechazó la solicitud: Invalid recipient [email] in field to"
    assert exc.value.details["retryable"] is False
    assert len(recorder.requests) == 1
    logged = " ".join(str(getattr(r, "reason", "")) for r in caplog.records)
    assert "[email]" in logged
    assert "usuario@ejemplo.com" not in logged


async def test_a_tool_error_text_is_shown_masked():
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "isError": True,
            "content": [{"type": "text", "text": "No se pudo enviar a a@b.co"}],
        },
    }
    recorder = Recorder(httpx.Response(200, json=body))

    with pytest.raises(UpstreamError) as exc:
        await _gateway(recorder).send_email(USER, EMAIL)

    assert exc.value.message == "Gmail rechazó la solicitud: No se pudo enviar a [email]"


async def test_a_400_without_a_body_keeps_the_generic_message():
    recorder = Recorder(httpx.Response(400, text=""))

    with pytest.raises(UpstreamError) as exc:
        await _gateway(recorder).send_email(USER, EMAIL)

    assert exc.value.message == "Gmail rechazó la solicitud"


async def test_the_protocol_version_goes_in_the_header_and_in_meta_and_they_match():
    recorder = Recorder(_result({"id": "x"}))

    await _gateway(recorder, protocol_version="2026-07-28").send_email(USER, EMAIL)

    meta = recorder.body()["params"]["_meta"]
    assert recorder.requests[0].headers["mcp-protocol-version"] == "2026-07-28"
    assert meta["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"


async def test_standard_headers_mirror_the_body():
    recorder = Recorder(_result({"id": "x"}))

    await _gateway(recorder, protocol_version="2026-07-28").send_email(USER, EMAIL)

    body = recorder.body()
    headers = recorder.requests[0].headers
    assert headers["mcp-method"] == body["method"] == "tools/call"
    assert headers["mcp-name"] == body["params"]["name"] == "send_message"


async def test_the_second_call_after_input_required_keeps_the_headers():
    recorder = Recorder(_input_required(), _result({"id": "x"}))

    await _gateway(recorder, protocol_version="2026-07-28").send_email(USER, EMAIL)

    assert [r.headers["mcp-name"] for r in recorder.requests] == ["send_message"] * 2
    assert [r.headers["mcp-method"] for r in recorder.requests] == ["tools/call"] * 2


async def test_a_tool_name_that_is_not_plain_ascii_is_base64_encoded():
    recorder = Recorder(_result({"threads": []}))

    await _gateway(recorder, list_tool="búsqueda").list_emails(USER, query="", max_results=1)

    assert recorder.requests[0].headers["mcp-name"] == "=?base64?YsO6c3F1ZWRh?="
    assert recorder.body()["params"]["name"] == "búsqueda"


async def test_every_request_declares_the_elicitation_capability():
    recorder = Recorder(_result({"id": "x"}))

    await _gateway(recorder, protocol_version="2026-07-28").send_email(USER, EMAIL)

    meta = recorder.body()["params"]["_meta"]
    assert meta["io.modelcontextprotocol/clientCapabilities"] == {"elicitation": {"form": {}}}


async def test_the_protocol_version_is_omitted_everywhere_when_empty():
    recorder = Recorder(_result({"id": "x"}))

    await _gateway(recorder).send_email(USER, EMAIL)

    assert "mcp-protocol-version" not in recorder.requests[0].headers
    assert "io.modelcontextprotocol/protocolVersion" not in recorder.body()["params"]["_meta"]


async def test_an_unsupported_version_error_lists_the_supported_ones():
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {
            "code": -32600,
            "message": "Unsupported protocol version",
            "data": {"supported": ["2026-07-28"], "requested": "2025-06-18"},
        },
    }
    recorder = Recorder(httpx.Response(400, json=body))

    with pytest.raises(UpstreamError) as exc:
        await _gateway(recorder, protocol_version="2025-06-18").send_email(USER, EMAIL)

    assert exc.value.message == (
        "Gmail rechazó la solicitud: Unsupported protocol version "
        "(versiones soportadas: 2026-07-28)"
    )


def _input_required() -> httpx.Response:
    result = {
        "resultType": "input_required",
        "requestState": "state-123",
        "inputRequests": {"approval_choice": {"method": "elicitation/create"}},
    }
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})


async def test_input_required_is_answered_once_with_allow_once():
    recorder = Recorder(_input_required(), _result({"id": "sent-9", "threadId": "t9"}))

    result = await _gateway(recorder).send_email(USER, EMAIL)

    assert result.message_id == "sent-9"
    assert len(recorder.requests) == 2
    first, second = recorder.body(0)["params"], recorder.body(1)["params"]
    assert "inputResponses" not in first
    assert recorder.body(1)["params"]["_meta"] == recorder.body(0)["params"]["_meta"]
    assert second["requestState"] == "state-123"
    assert second["name"] == "send_message"
    assert second["arguments"] == first["arguments"]
    assert second["inputResponses"] == {
        "approval_choice": {"action": "accept", "content": {"approval_choice": "ALLOW_ONCE"}}
    }


async def test_a_second_input_required_is_an_error_not_a_loop():
    recorder = Recorder(_input_required(), _input_required(), _result({"id": "never"}))

    with pytest.raises(UpstreamError) as exc:
        await _gateway(recorder).send_email(USER, EMAIL)

    assert exc.value.details["retryable"] is False
    assert len(recorder.requests) == 2


async def test_missing_client_capability_has_a_specific_message():
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -32021, "message": "MissingRequiredClientCapability"},
    }
    recorder = Recorder(httpx.Response(400, json=body))

    with pytest.raises(UpstreamError) as exc:
        await _gateway(recorder).send_email(USER, EMAIL)

    assert "confirmación propia" in exc.value.message
    assert exc.value.details["retryable"] is False


async def test_attachments_use_the_documented_content_field():
    email = OutgoingEmail(
        to=["jobs@acme.io"],
        subject="Hola",
        body="Cuerpo",
        attachments=[EmailAttachment("cv.pdf", "application/pdf", "QUJD")],
    )
    recorder = Recorder(_result({"id": "x"}))

    await _gateway(recorder).send_email(USER, email)

    assert recorder.body()["params"]["arguments"]["attachments"] == [
        {"filename": "cv.pdf", "mimeType": "application/pdf", "content": "QUJD"}
    ]


async def test_tool_names_are_configurable():
    recorder = Recorder(_result({"threads": []}))

    await _gateway(recorder, list_tool="list_threads").list_emails(USER, query="", max_results=1)

    assert recorder.body()["params"]["name"] == "list_threads"
