import logging
import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse

from autoapplier.application.dto.auth import UserView
from autoapplier.application.use_cases.auth.login_with_google import LoginWithGoogle
from autoapplier.application.use_cases.auth.logout import Logout
from autoapplier.application.use_cases.auth.refresh_session import RefreshSession
from autoapplier.domain.errors import DomainError
from autoapplier.infrastructure.auth.google_oauth import (
    STATE_COOKIE,
    STATE_TTL_S,
    make_pkce_pair,
    read_oauth_state,
    sign_oauth_state,
)
from autoapplier.infrastructure.config.settings import Settings
from autoapplier.infrastructure.http.dependencies import (
    get_current_user,
    get_login_with_google,
    get_logout,
    get_refresh_session,
    get_settings_dep,
)
from autoapplier.infrastructure.http.schemas.auth import SessionOut, UserOut

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "aa_refresh"
COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, settings: Settings, raw: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        raw,
        max_age=settings.jwt_refresh_ttl_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path=COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path=COOKIE_PATH,
    )


def _frontend_redirect(settings: Settings, error: str | None = None) -> RedirectResponse:
    url = f"{settings.frontend_url.rstrip('/')}/auth/callback"
    if error:
        url += "?" + urlencode({"error": error})
    return RedirectResponse(url, status_code=302)


@router.get("/google/login")
async def google_login(
    request: Request,
    reconnect: bool = False,
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> RedirectResponse:
    s = request.app.state
    state = secrets.token_urlsafe(32)
    verifier, challenge = make_pkce_pair()
    url = s.google.build_authorization_url(
        state=state, code_challenge=challenge, force_consent=reconnect
    )
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        sign_oauth_state(
            settings.jwt_secret,
            state=state,
            verifier=verifier,
            now_ts=int(s.clock.now().timestamp()),
        ),
        max_age=STATE_TTL_S,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path=COOKIE_PATH,
    )
    return response


@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
    login: LoginWithGoogle = Depends(get_login_with_google),  # noqa: B008
) -> RedirectResponse:
    def fail(code_: str) -> RedirectResponse:
        resp = _frontend_redirect(settings, code_)
        resp.delete_cookie(STATE_COOKIE, path=COOKIE_PATH)
        return resp

    if error or not code or not state:
        return fail("oauth_denied")
    try:
        expected_state, verifier = read_oauth_state(
            settings.jwt_secret, request.cookies.get(STATE_COOKIE)
        )
        if not secrets.compare_digest(expected_state, state):
            return fail("invalid_state")
        result = await login.execute(code=code, code_verifier=verifier)
    except DomainError as exc:
        logger.warning(
            "google callback failed",
            extra={
                "code": exc.code,
                "reason": exc.message,
                "cause": repr(exc.__cause__) if exc.__cause__ else None,
            },
        )
        return fail(exc.code.lower())

    response = _frontend_redirect(settings)
    response.delete_cookie(STATE_COOKIE, path=COOKIE_PATH)
    _set_refresh_cookie(response, settings, result.refresh_token)
    return response


@router.post("/refresh", response_model=SessionOut)
async def refresh(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
    use_case: RefreshSession = Depends(get_refresh_session),  # noqa: B008
) -> SessionOut:
    result = await use_case.execute(request.cookies.get(REFRESH_COOKIE))
    _set_refresh_cookie(response, settings, result.refresh_token)
    return SessionOut(
        access_token=result.access_token,
        expires_in=result.expires_in,
        user=UserOut.from_view(result.user_view),
    )


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
    use_case: Logout = Depends(get_logout),  # noqa: B008
) -> Response:
    await use_case.execute(request.cookies.get(REFRESH_COOKIE))
    response = Response(status_code=204)
    _clear_refresh_cookie(response, settings)
    return response


@router.get("/me", response_model=UserOut)
async def me(current: UserView = Depends(get_current_user)) -> UserOut:  # noqa: B008
    return UserOut.from_view(current)
