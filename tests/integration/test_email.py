import base64
from uuid import uuid4

import httpx
from sqlalchemy import text
from tests.file_factories import make_docx, make_pdf
from tests.integration.conftest import bearer, identity, login
from tests.integration.test_chat import JD, _new_conversation, _send

from autoapplier.domain.entities.email import GatewayCapabilities
from autoapplier.domain.errors import GmailNotConnected, GoogleTokenRejected, UpstreamError
from autoapplier.infrastructure.auth.google_credentials_store import GoogleCredentialsStore

API = "/api/v1/email"
DOCS = "/api/v1/knowledge/documents"

BODY = {
    "to": ["jobs@acme.io"],
    "subject": "Backend Engineer en Acme",
    "body": "Hola, me interesa la posición y tengo experiencia relevante.",
}


async def _two_users(fake_google, new_client):
    a = await login(new_client(), fake_google, identity("sub-a", "a@example.com"))
    b = await login(new_client(), fake_google, identity("sub-b", "b@example.com"))
    return a, b


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


async def _upload(client, session, data: bytes, name="cv.pdf", mime="application/pdf") -> str:
    r = await client.post(
        DOCS, headers=bearer(session), files={"file": (name, data, mime)}, data={"kind": "cv"}
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_requires_auth(client):
    assert (await client.get(f"{API}/capabilities")).status_code == 401
    assert (await client.post(f"{API}/drafts", json=BODY)).status_code == 401
    assert (await client.post(f"{API}/send", json=BODY)).status_code == 401


# --- capabilities -----------------------------------------------------------------------------


async def test_capabilities_connected(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    r = await client.get(f"{API}/capabilities", headers=bearer(a))
    assert r.status_code == 200
    assert r.json() == {
        "gmailConnected": True,
        "canSend": True,
        "canCreateDraft": True,
        "supportsAttachments": True,
        "maxAttachmentMb": 25,
        "canListEmails": False,  # el login de pruebas no concede `gmail.readonly`
    }
    fake_email.caps = GatewayCapabilities(True, False, False, False)
    body = (await client.get(f"{API}/capabilities", headers=bearer(a))).json()
    assert (body["canSend"], body["canCreateDraft"], body["supportsAttachments"]) == (
        False,
        True,
        False,
    )


async def test_capabilities_without_gmail_connection(client, fake_google, new_client):
    a = await login(
        new_client(), fake_google, identity("sub-x", "x@example.com", refresh_token=None)
    )
    body = (await client.get(f"{API}/capabilities", headers=bearer(a))).json()
    assert body["gmailConnected"] is False
    assert not (body["canSend"])
    assert not (body["canCreateDraft"])
    assert not (body["supportsAttachments"])


async def test_capabilities_degrade_when_gateway_fails(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)

    async def down(user_id):
        raise UpstreamError(details={"retryable": True})

    fake_email.capabilities = down
    body = (await client.get(f"{API}/capabilities", headers=bearer(a))).json()
    assert body["gmailConnected"] is True
    assert body["canSend"] is False


# --- borradores -------------------------------------------------------------------------------


async def test_create_draft(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    r = await client.post(f"{API}/drafts", headers=bearer(a), json=BODY | {"cc": ["c@acme.io"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"draftId": "draft-1", "viewUrl": "https://mail.google.com/draft-1"}
    ((_, email),) = fake_email.drafts
    assert email.to == ["jobs@acme.io"]
    assert email.cc == ["c@acme.io"]
    assert email.attachments == []


async def test_request_validation(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    h = bearer(a)
    for bad in (
        BODY | {"to": []},
        BODY | {"to": ["no-es-un-correo"]},
        BODY | {"to": [f"u{i}@acme.io" for i in range(6)]},
        BODY | {"subject": ""},
        BODY | {"subject": "x" * 201},
        BODY | {"body": ""},
        BODY | {"body": "x" * 20_001},
    ):
        r = await client.post(f"{API}/drafts", headers=h, json=bad)
        assert r.status_code == 422, bad
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert fake_email.drafts == []


async def test_output_guardrail_blocks_placeholders_and_secrets(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    h = bearer(a)
    r = await client.post(
        f"{API}/drafts", headers=h, json=BODY | {"body": "Hola [Nombre del reclutador], gracias"}
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert r.json()["error"]["details"]["problems"]
    r = await client.post(
        f"{API}/send", headers=h | _key(), json=BODY | {"body": "mi clave sk-" + "a" * 30}
    )
    assert r.status_code == 400
    assert fake_email.drafts == []
    assert fake_email.sent == []


async def test_gmail_not_connected_is_409(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    fake_email.draft_failures = [GmailNotConnected()]
    r = await client.post(f"{API}/drafts", headers=bearer(a), json=BODY)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "GMAIL_NOT_CONNECTED"


async def test_upstream_error_is_502_with_retryable(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    fake_email.draft_failures = [UpstreamError(details={"retryable": True})]
    r = await client.post(f"{API}/drafts", headers=bearer(a), json=BODY)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "UPSTREAM_ERROR"
    assert r.json()["error"]["details"]["retryable"] is True


# --- envío + idempotencia ---------------------------------------------------------------------


async def test_send_requires_idempotency_key(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    r = await client.post(f"{API}/send", headers=bearer(a), json=BODY)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert fake_email.sent == []


async def test_send_is_idempotent(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    headers = bearer(a) | _key()
    first = await client.post(f"{API}/send", headers=headers, json=BODY)
    second = await client.post(f"{API}/send", headers=headers, json=BODY)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == {"messageId": "msg-1", "threadId": "thr-1"}
    assert len(fake_email.sent) == 1  # el gateway recibió una sola llamada

    other = await client.post(f"{API}/send", headers=bearer(a) | _key(), json=BODY)
    assert other.json()["messageId"] == "msg-2"  # otra clave = otro envío


async def test_idempotency_keys_are_per_user(client, fake_google, new_client, fake_email):
    a, b = await _two_users(fake_google, new_client)
    key = _key()
    assert (await client.post(f"{API}/send", headers=bearer(a) | key, json=BODY)).status_code == 200
    assert (await client.post(f"{API}/send", headers=bearer(b) | key, json=BODY)).status_code == 200
    assert len(fake_email.sent) == 2


async def test_definitive_failure_releases_the_key(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    headers = bearer(a) | _key()
    fake_email.send_failures = [UpstreamError(details={"retryable": True})]
    assert (await client.post(f"{API}/send", headers=headers, json=BODY)).status_code == 502
    r = await client.post(f"{API}/send", headers=headers, json=BODY)  # misma clave: reintento ok
    assert r.status_code == 200
    assert len(fake_email.sent) == 1


async def test_ambiguous_failure_keeps_the_key_reserved(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    headers = bearer(a) | _key()
    fake_email.send_failures = [UpstreamError(details={"retryable": False})]
    assert (await client.post(f"{API}/send", headers=headers, json=BODY)).status_code == 502
    r = await client.post(f"{API}/send", headers=headers, json=BODY)
    assert r.status_code == 409  # no se reenvía a ciegas con la misma clave
    assert fake_email.send_attempts == 1
    assert fake_email.sent == []


async def test_expired_keys_are_purged(client, app, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    headers = bearer(a) | _key()
    await client.post(f"{API}/send", headers=headers, json=BODY)
    async with app.state.sessionmaker() as s:
        await s.execute(
            text("UPDATE idempotency_keys SET created_at = now() - interval '25 hours'")
        )
        await s.commit()
    await client.post(f"{API}/send", headers=headers, json=BODY)  # >24 h: se envía de nuevo
    assert len(fake_email.sent) == 2


async def test_token_rejected_once_is_retried_then_succeeds(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    fake_email.send_failures = [GoogleTokenRejected()]
    r = await client.post(f"{API}/send", headers=bearer(a) | _key(), json=BODY)
    assert r.status_code == 200
    assert fake_email.send_attempts == 2
    assert len(fake_email.sent) == 1


async def test_token_rejected_twice_is_gmail_not_connected(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    fake_email.send_failures = [GoogleTokenRejected(), GoogleTokenRejected()]
    r = await client.post(f"{API}/send", headers=bearer(a) | _key(), json=BODY)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "GMAIL_NOT_CONNECTED"
    assert fake_email.sent == []


# --- adjuntos ---------------------------------------------------------------------------------


async def test_pdf_attachment_is_sent_as_base64(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    pdf = make_pdf(["Mi CV con Python y FastAPI"])
    doc_id = await _upload(client, a, pdf)
    body = BODY | {"attachmentDocumentIds": [doc_id]}
    r = await client.post(f"{API}/drafts", headers=bearer(a), json=body)
    assert r.status_code == 200, r.text
    ((_, email),) = fake_email.drafts
    (attachment,) = email.attachments
    assert attachment.filename == "cv.pdf"
    assert attachment.mime_type == "application/pdf"
    assert base64.b64decode(attachment.content_base64) == pdf

    r = await client.post(f"{API}/send", headers=bearer(a) | _key(), json=body)
    assert r.status_code == 200
    assert len(fake_email.sent[0][1].attachments) == 1


async def test_foreign_attachment_is_404(client, fake_google, new_client, fake_email):
    a, b = await _two_users(fake_google, new_client)
    doc_id = await _upload(client, a, make_pdf(["CV de A"]))
    body = BODY | {"attachmentDocumentIds": [doc_id]}
    for path, extra in (("drafts", {}), ("send", _key())):
        r = await client.post(f"{API}/{path}", headers=bearer(b) | extra, json=body)
        assert r.status_code == 404, path
    assert fake_email.drafts == []
    assert fake_email.sent == []
    r = await client.post(
        f"{API}/drafts", headers=bearer(b), json=BODY | {"attachmentDocumentIds": [str(uuid4())]}
    )
    assert r.status_code == 404


async def test_non_pdf_attachment_is_415(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    doc_id = await _upload(
        client,
        a,
        make_docx([("p", "Mi CV")]),
        name="cv.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    r = await client.post(
        f"{API}/drafts", headers=bearer(a), json=BODY | {"attachmentDocumentIds": [doc_id]}
    )
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"


async def test_attachments_over_25mb_are_413(client, app, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    ids = [await _upload(client, a, make_pdf([f"CV {i}"]), name=f"cv{i}.pdf") for i in range(2)]
    async with app.state.sessionmaker() as s:
        await s.execute(text("UPDATE knowledge_documents SET size_bytes = 14 * 1024 * 1024"))
        await s.commit()
    r = await client.post(
        f"{API}/drafts", headers=bearer(a), json=BODY | {"attachmentDocumentIds": ids}
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "FILE_TOO_LARGE"
    r = await client.post(
        f"{API}/drafts", headers=bearer(a), json=BODY | {"attachmentDocumentIds": ids[:1]}
    )
    assert r.status_code == 200  # 14 MB solos sí caben


async def test_attachment_not_ready_is_rejected(client, app, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    doc_id = await _upload(client, a, make_pdf(["CV"]))
    async with app.state.sessionmaker() as s:
        await s.execute(text("UPDATE knowledge_documents SET status = 'processing'"))
        await s.commit()
    r = await client.post(
        f"{API}/drafts", headers=bearer(a), json=BODY | {"attachmentDocumentIds": [doc_id]}
    )
    assert r.status_code == 400


# --- estado del thread ------------------------------------------------------------------------


CHAT = "/api/v1/chat/conversations"


async def _history(client, session, conv) -> dict:
    r = await client.get(f"{CHAT}/{conv}/messages", headers=bearer(session))
    assert r.status_code == 200, r.text
    return r.json()


async def _send_email(client, session, conv, message_id, body=BODY):
    return await client.post(
        f"{API}/send",
        headers=bearer(session) | _key(),
        json=body | {"conversationId": conv, "messageId": message_id},
    )


async def test_send_marks_email_sent_without_touching_the_pending_interrupt(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    before = (await _history(client, a, conv))["pendingInterrupt"]
    assert before is not None

    r = await _send_email(client, a, conv, message_id)
    assert r.status_code == 200, r.text

    history = await _history(client, a, conv)
    assistant = history["messages"][-1]
    assert assistant["id"] == message_id
    assert assistant["artifacts"]["emailSent"]["gmailMessageId"] == "msg-1"
    assert assistant["artifacts"]["emailSent"]["at"]
    assert assistant["artifacts"]["emailDraft"]  # el resto de artefactos se conserva
    # enviar el correo NO toca el thread: la confirmación pendiente conserva su id
    assert history["pendingInterrupt"]["id"] == before["id"]
    r = await client.post(
        f"{CHAT}/{conv}/resume",
        headers=bearer(a),
        json={"interruptId": before["id"], "decision": "approve"},
    )
    assert r.status_code == 200
    assert "job_saved" in r.text


async def test_save_job_first_then_send_email(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    pending = (await _history(client, a, conv))["pendingInterrupt"]

    r = await client.post(
        f"{CHAT}/{conv}/resume",
        headers=bearer(a),
        json={"interruptId": pending["id"], "decision": "approve"},
    )
    assert r.status_code == 200
    assert "job_saved" in r.text

    r = await _send_email(client, a, conv, message_id)
    assert r.status_code == 200, r.text
    history = await _history(client, a, conv)
    assert history["pendingInterrupt"] is None
    sent = next(m for m in history["messages"] if m["id"] == message_id)
    assert sent["artifacts"]["emailSent"]["gmailMessageId"] == "msg-1"


async def test_resending_a_message_updates_the_mark(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]

    assert (await _send_email(client, a, conv, message_id)).status_code == 200
    assert (await _send_email(client, a, conv, message_id)).status_code == 200

    assistant = (await _history(client, a, conv))["messages"][-1]
    assert assistant["artifacts"]["emailSent"]["gmailMessageId"] == "msg-2"


async def test_sent_email_persists_the_final_content(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    edited = BODY | {"subject": "Asunto editado", "body": "Cuerpo editado"}

    assert (await _send_email(client, a, conv, message_id, edited)).status_code == 200

    draft = (await _history(client, a, conv))["messages"][-1]["artifacts"]["emailDraft"]
    assert draft["subject"] == "Asunto editado"
    assert draft["body"] == "Cuerpo editado"
    assert draft["jobPreview"]  # el merge conserva el resto del borrador


def _draft_url(conv, message_id):
    return f"{CHAT}/{conv}/messages/{message_id}/artifacts/email-draft"


async def test_patch_email_draft_persists_edits(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    before = (await _history(client, a, conv))["pendingInterrupt"]

    r = await client.patch(
        _draft_url(conv, message_id),
        headers=bearer(a),
        json={"to": ["hr@example.com"], "subject": "Nuevo asunto", "body": "Nuevo cuerpo"},
    )
    assert r.status_code == 204, r.text

    history = await _history(client, a, conv)
    draft = history["messages"][-1]["artifacts"]["emailDraft"]
    assert draft["to"] == ["hr@example.com"]
    assert draft["subject"] == "Nuevo asunto"
    assert draft["body"] == "Nuevo cuerpo"
    assert draft["jobPreview"]
    assert "emailSent" not in history["messages"][-1]["artifacts"]
    assert history["pendingInterrupt"] == before  # mismo id y payload


async def test_repeated_edits_keep_the_pending_interrupt(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    original = (await _history(client, a, conv))["pendingInterrupt"]
    assert original is not None

    for i in range(3):
        r = await client.patch(
            _draft_url(conv, message_id),
            headers=bearer(a),
            json={"to": [], "subject": f"Asunto {i}", "body": "Cuerpo"},
        )
        assert r.status_code == 204, r.text
        pending = (await _history(client, a, conv))["pendingInterrupt"]
        assert pending == original, f"cambió la confirmación en la edición {i + 1}"

    assert (await _send_email(client, a, conv, message_id)).status_code == 200
    pending = (await _history(client, a, conv))["pendingInterrupt"]
    assert pending is not None
    r = await client.post(
        f"{CHAT}/{conv}/resume",
        headers=bearer(a),
        json={"interruptId": pending["id"], "decision": "approve"},
    )
    assert r.status_code == 200
    assert "job_saved" in r.text


async def test_many_edits_keep_the_pending_interrupt(client, fake_google, new_client, fake_email):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    original = (await _history(client, a, conv))["pendingInterrupt"]
    assert original is not None

    edits = 25
    for i in range(edits):
        r = await client.patch(
            _draft_url(conv, message_id),
            headers=bearer(a),
            json={"to": [], "subject": f"Asunto {i}", "body": "Cuerpo"},
        )
        assert r.status_code == 204, r.text
        history = await _history(client, a, conv)
        assert history["pendingInterrupt"] == original, f"cambió en la edición {i + 1}"
    assert history["messages"][-1]["artifacts"]["emailDraft"]["subject"] == f"Asunto {edits - 1}"

    assert (await _send_email(client, a, conv, message_id)).status_code == 200
    assert (await _history(client, a, conv))["pendingInterrupt"] == original
    r = await client.post(
        f"{CHAT}/{conv}/resume",
        headers=bearer(a),
        json={"interruptId": original["id"], "decision": "approve"},
    )
    assert r.status_code == 200
    assert "job_saved" in r.text


async def test_deleting_the_conversation_deletes_its_stored_artifacts(
    client, app, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    r = await client.patch(
        _draft_url(conv, message_id),
        headers=bearer(a),
        json={"to": [], "subject": "x", "body": "y"},
    )
    assert r.status_code == 204
    assert (await _send_email(client, a, conv, message_id)).status_code == 200
    async with app.state.sessionmaker() as s:
        count = text("SELECT count(*) FROM store WHERE prefix LIKE :p")
        params = {"p": f"%{conv}%"}
        assert (await s.execute(count, params)).scalar_one() == 2

    assert (await client.delete(f"{CHAT}/{conv}", headers=bearer(a))).status_code == 204
    async with app.state.sessionmaker() as s:
        assert (await s.execute(count, params)).scalar_one() == 0


async def test_patch_email_draft_rejected_after_sending(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    assert (await _send_email(client, a, conv, message_id)).status_code == 200

    r = await client.patch(
        _draft_url(conv, message_id),
        headers=bearer(a),
        json={"to": [], "subject": "x", "body": "y"},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_ALREADY_SENT"


async def test_patch_email_draft_unknown_message_or_foreign_conversation_is_404(
    client, fake_google, new_client, fake_email
):
    a, b = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    events = await _send(client, a, conv, JD)
    message_id = events[-1][1]["messageId"]
    body = {"to": [], "subject": "x", "body": "y"}

    r = await client.patch(_draft_url(conv, "no-existe"), headers=bearer(a), json=body)
    assert r.status_code == 404
    r = await client.patch(_draft_url(conv, message_id), headers=bearer(b), json=body)
    assert r.status_code == 404


async def test_foreign_conversation_is_404_and_nothing_is_sent(
    client, fake_google, new_client, fake_email
):
    a, b = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    r = await client.post(
        f"{API}/send",
        headers=bearer(b) | _key(),
        json=BODY | {"conversationId": conv, "messageId": "x"},
    )
    assert r.status_code == 404
    assert fake_email.sent == []


async def test_unknown_message_id_does_not_fail_the_send(
    client, fake_google, new_client, fake_email
):
    a, _ = await _two_users(fake_google, new_client)
    conv = await _new_conversation(client, a)
    r = await client.post(
        f"{API}/send",
        headers=bearer(a) | _key(),
        json=BODY | {"conversationId": conv, "messageId": "no-existe"},
    )
    assert r.status_code == 200


# --- GoogleCredentialsStore -------------------------------------------------------------------


def _store(app, handler, clock=None) -> GoogleCredentialsStore:
    return GoogleCredentialsStore(
        sessionmaker=app.state.sessionmaker,
        cipher=app.state.cipher,
        client_id="cid",
        client_secret="secret",
        clock=clock or app.state.clock,
        transport=httpx.MockTransport(handler),
    )


async def _user_id(client, session) -> str:
    return (await client.get("/api/v1/auth/me", headers=bearer(session))).json()["id"]


async def test_credentials_store_refreshes_and_caches(client, app, fake_google, new_client):
    from uuid import UUID

    a, _ = await _two_users(fake_google, new_client)
    user_id = UUID(await _user_id(client, a))
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(200, json={"access_token": f"ya29-{len(seen)}", "expires_in": 3600})

    store = _store(app, handler)
    assert await store.is_connected(user_id)
    assert await store.get_access_token(user_id) == "ya29-1"
    assert await store.get_access_token(user_id) == "ya29-1"  # en caché
    assert len(seen) == 1
    assert seen[0]["grant_type"] == "refresh_token"
    assert seen[0]["refresh_token"] == "g-refresh"  # descifrado desde la DB
    store.invalidate_access_token(user_id)
    assert await store.get_access_token(user_id) == "ya29-2"


async def test_credentials_store_invalid_grant_deletes_credential(
    client, app, fake_google, new_client
):
    from uuid import UUID

    a, _ = await _two_users(fake_google, new_client)
    user_id = UUID(await _user_id(client, a))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    store = _store(app, handler)
    try:
        await store.get_access_token(user_id)
    except GmailNotConnected:
        pass
    else:
        raise AssertionError("debía lanzar GmailNotConnected")
    assert not await store.is_connected(user_id)
    me = (await client.get("/api/v1/auth/me", headers=bearer(a))).json()
    assert me["gmailConnected"] is False
