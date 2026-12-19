import asyncio
import base64
import hashlib
import secrets
from urllib.parse import urlencode

import httpx
import jwt
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

from autoapplier.application.ports.auth import GoogleIdentity
from autoapplier.domain.errors import Unauthenticated, UpstreamError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SCOPES = f"openid email profile {GMAIL_COMPOSE_SCOPE} {GMAIL_READONLY_SCOPE}"

STATE_COOKIE = "aa_oauth"
STATE_TTL_S = 300


def make_pkce_pair() -> tuple[str, str]:
    """(code_verifier, code_challenge S256)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def sign_oauth_state(secret: str, *, state: str, verifier: str, now_ts: int) -> str:
    return jwt.encode(
        {"state": state, "cv": verifier, "iat": now_ts, "exp": now_ts + STATE_TTL_S},
        secret,
        algorithm="HS256",
    )


def read_oauth_state(secret: str, cookie: str | None) -> tuple[str, str]:
    """Devuelve (state, code_verifier) o lanza Unauthenticated."""
    if not cookie:
        raise Unauthenticated("Falta el estado de OAuth")
    try:
        data = jwt.decode(cookie, secret, algorithms=["HS256"])
    except jwt.InvalidTokenError as exc:
        raise Unauthenticated("Estado de OAuth inválido o expirado") from exc
    return data["state"], data["cv"]


class GoogleOAuthProvider:
    def __init__(self, *, client_id: str, client_secret: str, redirect_uri: str):
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri

    def build_authorization_url(
        self, *, state: str, code_challenge: str, force_consent: bool
    ) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "include_granted_scopes": "true",
        }
        if force_consent:
            params["prompt"] = "consent"
        return f"{AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, *, code: str, code_verifier: str) -> GoogleIdentity:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    TOKEN_URL,
                    data={
                        "code": code,
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                        "redirect_uri": self._redirect_uri,
                        "grant_type": "authorization_code",
                        "code_verifier": code_verifier,
                    },
                )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                "No se pudo contactar a Google", details={"retryable": True}
            ) from exc
        if resp.status_code != 200:
            raise Unauthenticated("Google rechazó el código de autorización")
        body = resp.json()

        raw_id_token = body.get("id_token")
        if not raw_id_token:
            raise Unauthenticated("Google no devolvió id_token")
        try:
            claims = await asyncio.to_thread(
                google_id_token.verify_oauth2_token,
                raw_id_token,
                google_requests.Request(),
                self._client_id,
                clock_skew_in_seconds=10,  # tolera relojes locales ligeramente desfasados
            )
        except ValueError as exc:
            raise Unauthenticated("id_token inválido") from exc
        if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
            raise Unauthenticated("Emisor de id_token inválido")
        if not claims.get("email_verified"):
            raise Unauthenticated("Email de Google no verificado")

        return GoogleIdentity(
            sub=claims["sub"],
            email=claims["email"],
            name=claims.get("name", ""),
            avatar_url=claims.get("picture"),
            refresh_token=body.get("refresh_token"),
            scopes=body.get("scope", ""),
        )
