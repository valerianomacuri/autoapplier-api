from autoapplier.application.use_cases.chat.conversations import merge_stored_artifacts

DRAFT = {"to": ["a@x.com"], "subject": "Original", "body": "Cuerpo", "jobPreview": {"company": "X"}}


def _message(artifacts=None, id_="m1"):
    message = {"id": id_, "role": "assistant", "content": "hola"}
    if artifacts is not None:
        message["artifacts"] = artifacts
    return message


def test_messages_without_stored_artifacts_are_untouched():
    messages = [_message({"emailDraft": DRAFT}), _message(id_="m2")]
    assert merge_stored_artifacts(messages, {"otro": {"emailDraft": {}}}) == messages


def test_edited_draft_overrides_fields_and_keeps_the_rest():
    edited = {"to": ["b@x.com"], "subject": "Editado", "body": "Nuevo"}
    [merged] = merge_stored_artifacts(
        [_message({"emailDraft": DRAFT})], {"m1": {"emailDraft": edited}}
    )
    assert merged["artifacts"]["emailDraft"] == {**DRAFT, **edited}
    assert "emailSent" not in merged["artifacts"]


def test_sent_snapshot_wins_over_a_later_draft_edit():
    sent = {
        "at": "2026-12-09T10:00:00+00:00",
        "gmailMessageId": "g1",
        "draft": {"to": ["a@x.com"], "subject": "Enviado", "body": "Texto enviado"},
    }
    late_edit = {"to": [], "subject": "Tarde", "body": "No debe verse"}
    [merged] = merge_stored_artifacts(
        [_message({"emailDraft": DRAFT, "savedJobId": "j1"})],
        {"m1": {"emailDraft": late_edit, "emailSent": sent}},
    )
    artifacts = merged["artifacts"]
    assert artifacts["emailDraft"]["subject"] == "Enviado"
    assert artifacts["emailDraft"]["jobPreview"] == DRAFT["jobPreview"]
    assert artifacts["emailSent"] == {"at": sent["at"], "gmailMessageId": "g1"}
    assert artifacts["savedJobId"] == "j1"  # el resto de artifacts se conserva
