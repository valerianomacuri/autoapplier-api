"""GmailMcpGateway contra un servidor MCP falso local (sin red externa)."""

from uuid import uuid4

import pytest
from tests.fake_mcp_server import free_port, run_fake_gmail

from autoapplier.domain.entities.email import EmailAttachment, OutgoingEmail
from autoapplier.domain.errors import GoogleTokenRejected, UpstreamError, ValidationError
from autoapplier.infrastructure.mcp.gmail_gateway import GmailMcpGateway

USER = uuid4()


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


def _email(*, attachment: bool = False) -> OutgoingEmail:
    return OutgoingEmail(
        to=["jobs@acme.io"],
        cc=["cc@acme.io"],
        subject="Hola",
        body="Cuerpo del mensaje",
        attachments=[EmailAttachment("cv.pdf", "application/pdf", "QUJD")] if attachment else [],
    )


def _gateway(url: str, creds: StubCredentials | None = None, **kwargs) -> GmailMcpGateway:
    async def no_sleep(_: float) -> None:
        return None

    kwargs.setdefault("sleep", no_sleep)
    return GmailMcpGateway(url=url, credentials=creds or StubCredentials(), **kwargs)


async def test_capabilities_with_attachments():
    async with run_fake_gmail(attachments=True) as server:
        caps = await _gateway(server.url).capabilities(USER)
    assert caps.can_create_draft
    assert caps.can_send
    assert caps.draft_supports_attachments
    assert caps.send_supports_attachments


async def test_capabilities_without_attachments():
    async with run_fake_gmail(attachments=False) as server:
        caps = await _gateway(server.url).capabilities(USER)
    assert caps.can_create_draft
    assert caps.can_send
    assert not caps.draft_supports_attachments
    assert not caps.send_supports_attachments


async def test_send_without_attachment_support_but_draft_with():
    async with run_fake_gmail(attachments=True, send_attachments=False) as server:
        gateway = _gateway(server.url)
        caps = await gateway.capabilities(USER)
        assert caps.draft_supports_attachments
        assert not caps.send_supports_attachments
        with pytest.raises(ValidationError):
            await gateway.send(USER, _email(attachment=True))
        assert server.calls_to("send_message") == []  # nada se envió
        await gateway.create_draft(USER, _email(attachment=True))  # por borrador sí
        assert server.calls_to("create_draft")[0]["attachments"] == [
            {"content": "QUJD", "filename": "cv.pdf", "mimeType": "application/pdf"}
        ]


async def test_capabilities_are_cached():
    creds = StubCredentials()
    async with run_fake_gmail() as server:
        gateway = _gateway(server.url, creds)
        await gateway.capabilities(USER)
        await gateway.capabilities(USER)
    assert creds.token_calls == 1


async def test_create_draft_returns_view_url_and_sends_bearer():
    async with run_fake_gmail() as server:
        result = await _gateway(server.url).create_draft(USER, _email())
        assert result.draft_id == "draft-1"
        assert result.view_url == "https://view/d1"
        assert server.calls_to("create_draft") == [
            {"to": ["jobs@acme.io"], "subject": "Hola", "body": "Cuerpo del mensaje",
             "cc": ["cc@acme.io"], "attachments": None}
        ]  # fmt: skip
        assert set(server.auth_headers) == {"Bearer tok-1"}


async def test_create_draft_falls_back_to_compose_url():
    async with run_fake_gmail() as server:
        server.draft_response = {"id": "d9", "message": {"id": "m9"}}
        result = await _gateway(server.url).create_draft(USER, _email())
    assert result.view_url == "https://mail.google.com/mail/u/0/#drafts?compose=m9"


async def test_send_returns_ids_and_exposes_only_used_tools():
    async with run_fake_gmail() as server:
        result = await _gateway(server.url).send(USER, _email())
        assert (result.message_id, result.thread_id) == ("msg-1", "thr-1")
        assert len(server.calls_to("send_message")) == 1


async def test_unauthorized_becomes_token_rejected():
    async with run_fake_gmail() as server:
        server.expected_token = "otro"
        with pytest.raises(GoogleTokenRejected):
            await _gateway(server.url).send(USER, _email())
        assert server.calls_to("send_message") == []


async def test_tool_error_is_not_retried():
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async with run_fake_gmail() as server:
        server.fail_tools = {"create_draft"}
        with pytest.raises(UpstreamError) as exc:
            await _gateway(server.url, sleep=sleep).create_draft(USER, _email())
        assert exc.value.details["retryable"] is False
        assert len(server.calls_to("create_draft")) == 1
    assert sleeps == []


async def test_connection_errors_are_retried_with_backoff_for_draft_and_send():
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    dead_url = f"http://127.0.0.1:{free_port()}/mcp"
    gateway = _gateway(dead_url, sleep=sleep)
    with pytest.raises(UpstreamError) as exc:
        await gateway.create_draft(USER, _email())
    assert exc.value.details["retryable"] is True
    assert sleeps == [0.5, 1.0]  # máx. 2 reintentos, backoff exponencial

    sleeps.clear()
    with pytest.raises(UpstreamError):
        await gateway.send(USER, _email())  # la petición nunca llegó al servidor: reintento seguro
    assert sleeps == [0.5, 1.0]


async def test_ambiguous_send_failure_is_never_retried(monkeypatch):
    """Un fallo después de lanzar la petición (¿llegó?) no se reintenta ni se marca retryable."""
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async with run_fake_gmail() as server:
        gateway = _gateway(server.url, sleep=sleep)
        tools = await gateway._load_tools(USER)
        calls = 0

        async def exploding(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            raise TimeoutError

        monkeypatch.setattr(type(tools["send_message"]), "ainvoke", exploding)
        with pytest.raises(UpstreamError) as exc:
            await gateway.send(USER, _email())
    assert exc.value.details["retryable"] is False
    assert calls == 1
    assert sleeps == []
