"""Gmail por MCP en el chat: listar correos y enviar el último draft con confirmación humana."""

from tests.fake_llm import extracted_job, make_email, route
from tests.integration.conftest import bearer, identity, login
from tests.integration.test_chat import (
    API,
    _history,
    _interrupt,
    _new_conversation,
    _send,
    kinds,
    parse_sse,
)

from autoapplier.domain.errors import UpstreamError

READONLY = "https://www.googleapis.com/auth/gmail.readonly"
SEND_IT = "envía el email"


async def _session(client, fake_google, *, scopes: str = f"openid email {READONLY}"):
    return await login(client, fake_google, identity("sub-a", "a@example.com", scopes=scopes))


async def _draft(client, session, conversation_id, fake_llm, subject="Backend Engineer en Acme"):
    """Genera un borrador de email y devuelve el id del mensaje que lo contiene."""
    fake_llm.routes = [route("apply_email")]
    fake_llm.emails = [make_email(subject=subject)]
    events = await _send(client, session, conversation_id)
    assert "email_draft" in kinds(events)
    history = await _history(client, session, conversation_id)
    return next(
        m["id"] for m in reversed(history["messages"]) if "emailDraft" in m.get("artifacts", {})
    )


async def _ask_to_send(client, session, conversation_id, fake_llm):
    fake_llm.routes = [route("send_email", message_contains_job=False)]
    events = await _send(client, session, conversation_id, SEND_IT)
    return events, _interrupt(events)


async def _ask_to_send_unchecked(client, session, conversation_id, fake_llm):
    """Pide enviar sin esperar una tarjeta (para los casos en que no debe abrirse)."""
    fake_llm.routes = [route("send_email", message_contains_job=False)]
    events = await _send(client, session, conversation_id, SEND_IT)
    return events, None


async def _approve(client, session, conversation_id, interrupt, **kw):
    r = await client.post(
        f"{API}/{conversation_id}/resume",
        headers=bearer(session),
        json={
            "interruptId": interrupt["id"],
            "decision": kw.get("decision", "approve"),
            **(
                {"contentHash": interrupt["payload"]["contentHash"]} if kw.get("hash", True) else {}
            ),
        },
    )
    assert r.status_code == 200, r.text
    return parse_sse(r.text)


# --- listar -----------------------------------------------------------------------------------


async def test_list_emails_streams_the_emails_and_keeps_them_in_history(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    fake_llm.routes = [route("list_emails", mail_query="from:acme", message_contains_job=False)]

    events = await _send(client, session, conversation_id, "muéstrame mis correos de Acme")

    assert "emails" in kinds(events)
    assert len(dict(events)["emails"]["emails"]) == 2
    assert fake_mailbox.queries == ["from:acme"]
    history = await _history(client, session, conversation_id)
    assert history["messages"][-1]["artifacts"]["emails"][0]["subject"] == "Entrevista 1"


async def test_list_emails_without_the_read_scope_asks_to_reconnect(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google, scopes="openid email")
    conversation_id = await _new_conversation(client, session)
    fake_llm.routes = [route("list_emails", message_contains_job=False)]

    await _send(client, session, conversation_id, "muéstrame mis correos")

    last = (await _history(client, session, conversation_id))["messages"][-1]
    assert last["artifacts"]["gmailConnect"] == {"reason": "missing_scope"}
    assert fake_mailbox.queries == []


async def test_list_emails_failure_is_reported_in_the_chat(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    fake_llm.routes = [route("list_emails", message_contains_job=False)]
    fake_mailbox.list_failures = [UpstreamError("Gmail no está disponible")]

    events = await _send(client, session, conversation_id, "muéstrame mis correos")

    assert "emails" not in kinds(events)
    assert (await _history(client, session, conversation_id))["messages"][-1]["content"] == (
        "Gmail no está disponible"
    )


# --- enviar el último draft -------------------------------------------------------------------


async def test_send_asks_for_confirmation_and_sends_only_after_approval(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    message_id = await _draft(client, session, conversation_id, fake_llm)

    _, interrupt = await _ask_to_send(client, session, conversation_id, fake_llm)

    assert interrupt["type"] == "confirm_send_email"
    assert interrupt["payload"]["messageId"] == message_id
    assert interrupt["payload"]["to"] == ["jobs@acme.io"]
    assert interrupt["payload"]["subject"] == "Backend Engineer en Acme"
    assert interrupt["payload"]["gmailConnected"] is True
    assert fake_mailbox.sent == []  # nada sale antes de la confirmación

    resumed = await _approve(client, session, conversation_id, interrupt)

    assert "email_sent" in kinds(resumed)
    assert len(fake_mailbox.sent) == 1
    _, email = fake_mailbox.sent[0]
    assert email.to == ["jobs@acme.io"]
    assert email.subject == "Backend Engineer en Acme"
    last_draft = next(
        m
        for m in (await _history(client, session, conversation_id))["messages"]
        if m["id"] == message_id
    )
    assert "emailSent" in last_draft["artifacts"]


async def test_deny_sends_nothing(client, fake_google, fake_llm, fake_mailbox):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    await _draft(client, session, conversation_id, fake_llm)
    _, interrupt = await _ask_to_send(client, session, conversation_id, fake_llm)

    await _approve(client, session, conversation_id, interrupt, decision="reject")

    assert fake_mailbox.sent == []
    history = await _history(client, session, conversation_id)
    assert history["messages"][-1]["content"] == "Entendido, no envié el correo."
    assert history["pendingInterrupt"] is None


async def test_approving_without_the_content_hash_does_not_send(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    await _draft(client, session, conversation_id, fake_llm)
    _, interrupt = await _ask_to_send(client, session, conversation_id, fake_llm)

    resumed = await _approve(client, session, conversation_id, interrupt, hash=False)

    assert fake_mailbox.sent == []
    assert _interrupt(resumed)["type"] == "confirm_send_email"  # vuelve a pedir confirmación


async def test_the_latest_draft_is_the_one_sent(client, fake_google, fake_llm, fake_mailbox):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    await _draft(client, session, conversation_id, fake_llm, subject="Primero")
    await _draft(client, session, conversation_id, fake_llm, subject="Segundo")
    await _draft(client, session, conversation_id, fake_llm, subject="Tercero")

    _, interrupt = await _ask_to_send(client, session, conversation_id, fake_llm)
    await _approve(client, session, conversation_id, interrupt)

    assert [e.subject for _, e in fake_mailbox.sent] == ["Tercero"]


async def test_an_edit_made_while_confirming_reopens_the_confirmation(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    message_id = await _draft(client, session, conversation_id, fake_llm)
    _, first = await _ask_to_send(client, session, conversation_id, fake_llm)

    patched = await client.patch(
        f"{API}/{conversation_id}/messages/{message_id}/artifacts/email-draft",
        headers=bearer(session),
        json={"to": ["otro@acme.io"], "subject": "Asunto editado", "body": "Cuerpo editado"},
    )
    assert patched.status_code == 204

    resumed = await _approve(client, session, conversation_id, first)  # aprueba lo que vio antes

    assert fake_mailbox.sent == []  # lo aprobado ya no es lo que saldría
    second = _interrupt(resumed)
    assert second["id"] != first["id"]
    assert second["payload"]["subject"] == "Asunto editado"
    assert second["payload"]["to"] == ["otro@acme.io"]

    await _approve(client, session, conversation_id, second)

    assert [(e.subject, e.to) for _, e in fake_mailbox.sent] == [
        ("Asunto editado", ["otro@acme.io"])
    ]


async def test_send_without_a_draft_says_there_is_none(client, fake_google, fake_llm, fake_mailbox):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    fake_llm.routes = [route("send_email", message_contains_job=False)]

    events = await _send(client, session, conversation_id, SEND_IT)

    assert "interrupt" not in kinds(events)
    assert fake_mailbox.sent == []
    last = (await _history(client, session, conversation_id))["messages"][-1]
    assert "No hay ningún borrador" in last["content"]


async def test_a_draft_already_sent_is_not_sent_twice(client, fake_google, fake_llm, fake_mailbox):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    await _draft(client, session, conversation_id, fake_llm)
    _, interrupt = await _ask_to_send(client, session, conversation_id, fake_llm)
    await _approve(client, session, conversation_id, interrupt)

    events = await _send(client, session, conversation_id, SEND_IT)

    assert "interrupt" not in kinds(events)  # ya no queda ningún draft por enviar
    assert len(fake_mailbox.sent) == 1


async def test_send_failure_is_reported_and_can_be_retried(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    await _draft(client, session, conversation_id, fake_llm)
    _, interrupt = await _ask_to_send(client, session, conversation_id, fake_llm)
    fake_mailbox.send_failures = [
        UpstreamError("Gmail no está disponible", details={"retryable": True})
    ]

    resumed = await _approve(client, session, conversation_id, interrupt)

    assert "email_sent" not in kinds(resumed)
    assert fake_mailbox.sent == []
    assert (
        "No pude enviar el correo"
        in (await _history(client, session, conversation_id))["messages"][-1]["content"]
    )

    _, again = await _ask_to_send(client, session, conversation_id, fake_llm)  # la clave se liberó
    await _approve(client, session, conversation_id, again)
    assert len(fake_mailbox.sent) == 1


async def test_mailbox_gateway_is_never_used_for_another_users_draft(
    client, fake_google, fake_llm, fake_mailbox, new_client
):
    a = await _session(client, fake_google)
    b = await login(new_client(), fake_google, identity("sub-b", "b@example.com"))
    conversation_a = await _new_conversation(client, a)
    await _draft(client, a, conversation_a, fake_llm)

    other = new_client()
    r = await other.post(
        f"{API}/{conversation_a}/messages", headers=bearer(b), json={"content": SEND_IT}
    )

    assert r.status_code == 404
    assert fake_mailbox.sent == []


async def test_a_draft_without_recipient_does_not_open_the_permission_card(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    fake_llm.jobs = [extracted_job(contact_email=None)]  # la oferta no trae email de contacto
    await _draft(client, session, conversation_id, fake_llm)

    events, _ = await _ask_to_send_unchecked(client, session, conversation_id, fake_llm)

    assert "interrupt" not in kinds(events)
    assert fake_mailbox.sent == []
    history = await _history(client, session, conversation_id)
    assert history["pendingInterrupt"] is None
    assert "no tiene destinatario" in history["messages"][-1]["content"]


async def test_adding_the_recipient_then_allows_the_confirmation(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    fake_llm.jobs = [extracted_job(contact_email=None)]
    message_id = await _draft(client, session, conversation_id, fake_llm)
    await _ask_to_send_unchecked(client, session, conversation_id, fake_llm)

    patched = await client.patch(
        f"{API}/{conversation_id}/messages/{message_id}/artifacts/email-draft",
        headers=bearer(session),
        json={"to": ["jobs@acme.io"], "subject": "Backend Engineer", "body": "Hola, me interesa."},
    )
    assert patched.status_code == 204
    _, interrupt = await _ask_to_send(client, session, conversation_id, fake_llm)

    assert interrupt["payload"]["to"] == ["jobs@acme.io"]
    assert fake_mailbox.sent == []


async def test_an_invalid_edited_draft_explains_why_and_asks_no_permission(
    client, fake_google, fake_llm, fake_mailbox
):
    session = await _session(client, fake_google)
    conversation_id = await _new_conversation(client, session)
    message_id = await _draft(client, session, conversation_id, fake_llm)
    patched = await client.patch(
        f"{API}/{conversation_id}/messages/{message_id}/artifacts/email-draft",
        headers=bearer(session),
        json={"to": ["jobs@acme.io"], "subject": "", "body": "Hola"},
    )
    assert patched.status_code == 204

    events, _ = await _ask_to_send_unchecked(client, session, conversation_id, fake_llm)

    assert "interrupt" not in kinds(events)
    content = (await _history(client, session, conversation_id))["messages"][-1]["content"]
    assert "asunto" in content.lower()
    assert fake_mailbox.sent == []
