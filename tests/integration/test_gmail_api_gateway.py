"""GmailApiGateway contra un transporte HTTP simulado (sin red externa)."""

import base64
import email
import email.policy
import json
from uuid import uuid4

import httpx
import pytest

from autoapplier.domain.entities.email import EmailAttachment, OutgoingEmail
from autoapplier.domain.errors import GoogleTokenRejected, UpstreamError, ValidationError
from autoapplier.infrastructure.gmail.gmail_api_gateway import GmailApiGateway

USER = uuid4()
PDF_BYTES = b"%PDF-1.4 contenido de prueba \x00\xff"


class StubCredentials:
    def __init__(self, token: str = "tok-1"):
        self.token = token
        self.token_calls = 0

    async def is_connected(self, user_id) -> bool:
        return True

    async def get_access_token(self, user_id) -> str:
        self.token_calls += 1
        return self.token

    def invalidate_access_token(self, user_id) -> None:
        pass


class Recorder:
    """Transporte simulado: responde en orden (respuestas o excepciones) y guarda las peticiones."""

    def __init__(self, *responses: httpx.Response | Exception):
        self._queue = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def body(self, index: int = 0) -> dict:
        return json.loads(self.requests[index].content)


def _ok(**data) -> httpx.Response:
    return httpx.Response(200, json=data)


def _error(status: int, reason: str = "x") -> httpx.Response:
    body = {"error": {"code": status, "message": "detalle", "errors": [{"reason": reason}]}}
    return httpx.Response(status, json=body)


def _email(*, attachment: bool = False, **overrides) -> OutgoingEmail:
    fields = {
        "to": ["jobs@acme.io"],
        "cc": ["cc@acme.io"],
        "subject": "Hola",
        "body": "Cuerpo del mensaje",
        "attachments": (
            [EmailAttachment("cv.pdf", "application/pdf", base64.b64encode(PDF_BYTES).decode())]
            if attachment
            else []
        ),
    }
    return OutgoingEmail(**{**fields, **overrides})


def _gateway(recorder: Recorder, creds: StubCredentials | None = None, sleeps=None):
    async def sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    return GmailApiGateway(
        credentials=creds or StubCredentials(), transport=recorder.transport, sleep=sleep
    )


def _decode(raw: str):
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


# --- envío ---------------------------------------------------------------------------------


async def test_send_posts_one_request_with_valid_mime():
    rec = Recorder(_ok(id="msg-1", threadId="thr-1"))
    creds = StubCredentials()
    result = await _gateway(rec, creds).send(USER, _email(attachment=True))

    assert (result.message_id, result.thread_id) == ("msg-1", "thr-1")
    assert len(rec.requests) == 1
    request = rec.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
    assert request.headers["authorization"] == "Bearer tok-1"
    assert creds.token_calls == 1

    message = _decode(rec.body()["raw"])
    assert message["To"] == "jobs@acme.io"
    assert message["Cc"] == "cc@acme.io"
    assert message["Subject"] == "Hola"
    assert message.get_body(preferencelist=("plain",)).get_content().strip() == "Cuerpo del mensaje"
    (attachment,) = list(message.iter_attachments())
    assert attachment.get_filename() == "cv.pdf"
    assert attachment.get_content_type() == "application/pdf"
    assert attachment.get_content() == PDF_BYTES


async def test_send_preserves_accents_and_non_ascii_attachment_name():
    rec = Recorder(_ok(id="m"))
    subject = "Candidatura: Ingeniería de Software ñandú ✓"
    body = "Hola, ¿qué tal? Adjunto mi CV — saludos."
    email_ = _email(
        subject=subject,
        body=body,
        attachments=[EmailAttachment("CV Año ñ.pdf", "application/pdf", "QUJD")],
    )
    await _gateway(rec).send(USER, email_)

    message = _decode(rec.body()["raw"])
    assert message["Subject"] == subject
    assert message.get_body(preferencelist=("plain",)).get_content().strip() == body
    assert next(message.iter_attachments()).get_filename() == "CV Año ñ.pdf"


async def test_send_without_cc_omits_header():
    rec = Recorder(_ok(id="m"))
    await _gateway(rec).send(USER, _email(cc=[]))
    assert _decode(rec.body()["raw"])["Cc"] is None


async def test_send_without_id_in_response_is_an_error():
    rec = Recorder(_ok())
    with pytest.raises(UpstreamError) as exc:
        await _gateway(rec).send(USER, _email())
    assert exc.value.details["retryable"] is False


@pytest.mark.parametrize("subject", ["a\nBcc: otro@x.io", "a\rb"])
async def test_header_injection_is_rejected_before_any_request(subject):
    rec = Recorder()
    with pytest.raises(ValidationError):
        await _gateway(rec).send(USER, _email(subject=subject))
    assert rec.requests == []


# --- borrador ------------------------------------------------------------------------------


async def test_create_draft_returns_compose_url():
    rec = Recorder(_ok(id="d1", message={"id": "m1", "threadId": "t1"}))
    result = await _gateway(rec).create_draft(USER, _email(attachment=True))

    assert result.draft_id == "d1"
    assert result.view_url == "https://mail.google.com/mail/u/0/#drafts?compose=m1"
    assert str(rec.requests[0].url) == "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
    message = _decode(rec.body()["message"]["raw"])
    assert next(message.iter_attachments()).get_content() == PDF_BYTES


async def test_create_draft_falls_back_to_draft_id_for_url():
    rec = Recorder(_ok(id="d9"))
    result = await _gateway(rec).create_draft(USER, _email())
    assert result.view_url == "https://mail.google.com/mail/u/0/#drafts?compose=d9"


# --- errores -------------------------------------------------------------------------------


async def test_401_becomes_token_rejected_without_retry():
    rec = Recorder(_error(401))
    with pytest.raises(GoogleTokenRejected):
        await _gateway(rec).send(USER, _email())
    assert len(rec.requests) == 1


@pytest.mark.parametrize(("status", "text"), [(403, "permiso"), (400, "rechazó"), (404, "rechazó")])
async def test_client_errors_are_definitive_and_not_retried(status, text):
    rec = Recorder(_error(status, "insufficientPermissions"))
    sleeps: list[float] = []
    with pytest.raises(UpstreamError) as exc:
        await _gateway(rec, sleeps=sleeps).send(USER, _email())
    assert text in exc.value.message
    assert exc.value.details["retryable"] is False
    assert len(rec.requests) == 1
    assert sleeps == []


async def test_draft_is_retried_on_5xx_with_backoff():
    rec = Recorder(_error(503), _error(500), _ok(id="d1"))
    sleeps: list[float] = []
    result = await _gateway(rec, sleeps=sleeps).create_draft(USER, _email())
    assert result.draft_id == "d1"
    assert len(rec.requests) == 3
    assert sleeps == [0.5, 1.0]


async def test_draft_gives_up_after_max_retries():
    rec = Recorder(_error(503), _error(503), _error(503))
    with pytest.raises(UpstreamError) as exc:
        await _gateway(rec).create_draft(USER, _email())
    assert exc.value.details["retryable"] is True
    assert len(rec.requests) == 3


async def test_send_5xx_is_ambiguous_and_never_retried():
    rec = Recorder(_error(500), _ok(id="no-deberia-llegar"))
    sleeps: list[float] = []
    with pytest.raises(UpstreamError) as exc:
        await _gateway(rec, sleeps=sleeps).send(USER, _email())
    assert exc.value.details["retryable"] is False
    assert "revisa tu carpeta de enviados" in exc.value.message
    assert len(rec.requests) == 1
    assert sleeps == []


async def test_send_timeout_after_request_is_ambiguous_and_never_retried():
    rec = Recorder(httpx.ReadTimeout("lento"), _ok(id="no-deberia-llegar"))
    sleeps: list[float] = []
    with pytest.raises(UpstreamError) as exc:
        await _gateway(rec, sleeps=sleeps).send(USER, _email())
    assert exc.value.details["retryable"] is False
    assert "revisa tu carpeta de enviados" in exc.value.message
    assert len(rec.requests) == 1
    assert sleeps == []


async def test_send_connection_error_is_retried_because_nothing_was_sent():
    rec = Recorder(httpx.ConnectError("caído"), httpx.ConnectError("caído"), _ok(id="m1"))
    sleeps: list[float] = []
    result = await _gateway(rec, sleeps=sleeps).send(USER, _email())
    assert result.message_id == "m1"
    assert sleeps == [0.5, 1.0]


async def test_send_connection_error_exhausts_retries_as_retryable():
    rec = Recorder(*[httpx.ConnectError("caído")] * 3)
    with pytest.raises(UpstreamError) as exc:
        await _gateway(rec).send(USER, _email())
    assert exc.value.details["retryable"] is True
    assert len(rec.requests) == 3


async def test_send_429_is_retried_because_it_was_not_processed():
    rec = Recorder(_error(429, "rateLimitExceeded"), _ok(id="m2"))
    result = await _gateway(rec).send(USER, _email())
    assert result.message_id == "m2"
    assert len(rec.requests) == 2


# --- capacidades ---------------------------------------------------------------------------


async def test_capabilities_are_static_and_make_no_request():
    rec = Recorder()
    caps = await _gateway(rec).capabilities(USER)
    assert caps.can_create_draft
    assert caps.can_send
    assert caps.draft_supports_attachments
    assert caps.send_supports_attachments
    assert rec.requests == []
