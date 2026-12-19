class DomainError(Exception):
    """Base de errores de dominio. `code` se expone en el formato de error HTTP."""

    code = "DOMAIN_ERROR"
    default_message = "Error de dominio"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict | None = None,
    ):
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        self.details = details or {}
        super().__init__(self.message)


class ValidationError(DomainError):
    code = "VALIDATION_ERROR"
    default_message = "Datos inválidos"


class Unauthenticated(DomainError):
    code = "UNAUTHENTICATED"
    default_message = "No autenticado"


class TokenExpired(Unauthenticated):
    code = "TOKEN_EXPIRED"
    default_message = "El token ha expirado"


class Forbidden(DomainError):
    code = "FORBIDDEN"
    default_message = "No tienes permiso para esta acción"


class NotFound(DomainError):
    code = "NOT_FOUND"
    default_message = "Recurso no encontrado"


class Conflict(DomainError):
    code = "CONFLICT"
    default_message = "Conflicto con el estado actual"


class LastAdmin(Conflict):
    code = "LAST_ADMIN"
    default_message = "No puedes dejar el sistema sin administradores"


class ConversationBusy(Conflict):
    code = "CONVERSATION_BUSY"
    default_message = "La conversación ya tiene un run activo"


class GmailNotConnected(Conflict):
    code = "GMAIL_NOT_CONNECTED"
    default_message = "Gmail no está conectado: vuelve a conectar tu cuenta de Google"


class NoEmailDraft(NotFound):
    code = "EMAIL_DRAFT_NOT_FOUND"
    default_message = "No hay ningún borrador de email pendiente de enviar en esta conversación"


class EmailAlreadySent(Conflict):
    code = "EMAIL_ALREADY_SENT"
    default_message = "El correo ya se envió: no se puede editar"


class NoPendingInterrupt(Conflict):
    code = "NO_PENDING_INTERRUPT"
    default_message = "No hay ninguna confirmación pendiente con ese id"


class FileTooLarge(DomainError):
    code = "FILE_TOO_LARGE"
    default_message = "Archivo demasiado grande"


class UnsupportedFileType(DomainError):
    code = "UNSUPPORTED_FILE_TYPE"
    default_message = "Tipo de archivo no soportado"


class RateLimited(DomainError):
    code = "RATE_LIMITED"
    default_message = "Demasiadas solicitudes"


class UpstreamError(DomainError):
    code = "UPSTREAM_ERROR"
    default_message = "Error en un servicio externo"


class GoogleTokenRejected(DomainError):
    """Google respondió 401 al access token (interno: se renueva el token y se reintenta)."""

    code = "GOOGLE_TOKEN_REJECTED"
    default_message = "Google rechazó el token de acceso"
