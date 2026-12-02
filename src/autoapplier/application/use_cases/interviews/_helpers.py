from datetime import datetime

from autoapplier.domain.errors import ValidationError


def require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("scheduledAt debe incluir zona horaria")
    return value
