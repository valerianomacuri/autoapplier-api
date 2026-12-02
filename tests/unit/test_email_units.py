from uuid import uuid4

import pytest

from autoapplier.application.use_cases.email._prepare import call_with_token_retry
from autoapplier.domain.errors import GmailNotConnected, GoogleTokenRejected
from autoapplier.infrastructure.agent.guardrails.output import OutgoingEmailGuard
from autoapplier.infrastructure.mcp.gmail_gateway import (
    _parse_result,
    _pick,
    draft_fallback_url,
)

GUARD = OutgoingEmailGuard()


def test_guard_accepts_clean_email():
    assert GUARD.check(subject="Backend en Acme", body="Hola, gracias por leerme.") == []


@pytest.mark.parametrize(
    "body",
    [
        "Hola [Nombre], gracias",
        "Hola {{nombre}}",
        "Hola <nombre>",
        "clave sk-" + "a" * 30,
        "token ya29.a0AfH6SMBx-1234567890",
    ],
)
def test_guard_rejects_placeholders_and_secrets(body):
    assert GUARD.check(subject="Asunto", body=body)


def test_parse_result_handles_text_blocks_and_plain_json():
    assert _parse_result([{"type": "text", "text": '{"id": "d1"}'}]) == {"id": "d1"}
    assert _parse_result('{"id": "d2"}') == {"id": "d2"}
    assert _parse_result({"id": "d3"}) == {"id": "d3"}
    assert _parse_result("no es json") == {}
    assert _parse_result([]) == {}


def test_pick_looks_in_nested_draft_and_message():
    assert _pick({"draft": {"id": "d1"}}, "id") == "d1"
    assert _pick({"message": {"threadId": "t1"}}, "threadId") == "t1"
    assert _pick({"id": ""}, "id") is None


def test_draft_fallback_url():
    assert draft_fallback_url("m1") == "https://mail.google.com/mail/u/0/#drafts?compose=m1"


class _Creds:
    def __init__(self):
        self.invalidated = 0

    def invalidate_access_token(self, user_id) -> None:
        self.invalidated += 1


async def test_token_retry_renews_once_then_gives_up():
    creds, calls = _Creds(), []

    async def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise GoogleTokenRejected()
        return "ok"

    assert await call_with_token_retry(uuid4(), creds, flaky) == "ok"
    assert creds.invalidated == 1

    async def always_rejected():
        raise GoogleTokenRejected()

    with pytest.raises(GmailNotConnected):
        await call_with_token_retry(uuid4(), creds, always_rejected)
