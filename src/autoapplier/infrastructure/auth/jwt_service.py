import hashlib
import secrets
from datetime import timedelta
from uuid import UUID, uuid4

import jwt

from autoapplier.application.ports.auth import AccessClaims, Clock
from autoapplier.domain.entities.user import User
from autoapplier.domain.errors import TokenExpired, Unauthenticated

ISSUER = "autoapplier-api"
ALGORITHM = "HS256"


class JwtTokenService:
    def __init__(self, *, secret: str, access_ttl_min: int, clock: Clock):
        self._secret = secret
        self._ttl = timedelta(minutes=access_ttl_min)
        self._clock = clock

    def create_access_token(self, user: User) -> tuple[str, int]:
        now = self._clock.now()
        payload = {
            "sub": str(user.id),
            "role": user.role.value,
            "email": user.email,
            "iat": int(now.timestamp()),
            "exp": int((now + self._ttl).timestamp()),
            "jti": uuid4().hex,
            "typ": "access",
            "iss": ISSUER,
        }
        token = jwt.encode(payload, self._secret, algorithm=ALGORITHM)
        return token, int(self._ttl.total_seconds())

    def decode_access_token(self, token: str) -> AccessClaims:
        try:
            # La verificación de `exp` usa el reloj inyectado, no el del sistema.
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=[ALGORITHM],
                issuer=ISSUER,
                options={"require": ["exp", "iat", "sub", "iss"], "verify_exp": False},
            )
        except jwt.InvalidTokenError as exc:
            raise Unauthenticated() from exc
        if claims.get("typ") != "access":
            raise Unauthenticated()
        if claims["exp"] <= int(self._clock.now().timestamp()):
            raise TokenExpired()
        try:
            user_id = UUID(claims["sub"])
        except ValueError as exc:
            raise Unauthenticated() from exc
        return AccessClaims(
            user_id=user_id,
            email=claims.get("email", ""),
            role=claims.get("role", ""),
            jti=claims.get("jti", ""),
        )

    def new_refresh_token(self) -> str:
        return secrets.token_urlsafe(32)

    def hash_refresh_token(self, raw: str) -> str:
        return hashlib.sha256(raw.encode()).hexdigest()
