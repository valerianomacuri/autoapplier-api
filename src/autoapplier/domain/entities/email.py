from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class EmailAttachment:
    filename: str
    mime_type: str
    content_base64: str


@dataclass(frozen=True, slots=True)
class OutgoingEmail:
    to: list[str]
    subject: str
    body: str
    cc: list[str] = field(default_factory=list)
    attachments: list[EmailAttachment] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class DraftResult:
    draft_id: str
    view_url: str


@dataclass(frozen=True, slots=True)
class SentResult:
    message_id: str
    thread_id: str | None


@dataclass(frozen=True, slots=True)
class EmailSummary:
    """Resumen de un correo del buzón (solo metadatos y snippet, nunca el cuerpo completo)."""

    id: str
    thread_id: str | None
    sender: str
    subject: str
    date: str
    snippet: str


@dataclass(frozen=True, slots=True)
class GatewayCapabilities:
    """Qué acciones de email ofrece el gateway (la Gmail API admite todas, incluidos adjuntos)."""

    can_create_draft: bool
    can_send: bool
    draft_supports_attachments: bool
    send_supports_attachments: bool


@dataclass(frozen=True, slots=True)
class EmailCapabilities:
    gmail_connected: bool
    can_create_draft: bool
    can_send: bool
    # Se deriva del esquema de `create_draft`: adjuntar es posible vía borrador. Si `send_message`
    # no acepta `attachments`, el envío con adjuntos se rechaza (400) sin enviar nada.
    supports_attachments: bool
    max_attachment_mb: int
    # el scope de lectura (`gmail.readonly`) está concedido: sin él no se pueden listar correos
    can_list_emails: bool = False
