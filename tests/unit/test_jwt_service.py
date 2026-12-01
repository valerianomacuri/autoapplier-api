from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from autoapplier.domain.entities.user import User
from autoapplier.domain.errors import TokenExpired, Unauthenticated
from autoapplier.domain.value_objects.role import Role
from autoapplier.infrastructure.auth.jwt_service import ALGORITHM, ISSUER, JwtTokenService

SECRET = "unit-test-secret-unit-test-secret-0123456789"


class FixedClock:
    def __init__(self, now: datetime):
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 12, 1, 12, 0, tzinfo=UTC))


@pytest.fixture
def service(clock: FixedClock) -> JwtTokenService:
    return JwtTokenService(secret=SECRET, access_ttl_min=15, clock=clock)


@pytest.fixture
def user(clock: FixedClock) -> User:
    return User(
        id=uuid4(),
        email="a@example.com",
        name="A",
        avatar_url=None,
        google_sub="s",
        role=Role.USER,
        is_active=True,
        created_at=clock.now(),
    )


def test_roundtrip_has_spec_claims(service: JwtTokenService, user: User):
    token, expires_in = service.create_access_token(user)
    assert expires_in == 900
    raw = jwt.decode(token, SECRET, algorithms=[ALGORITHM], options={"verify_exp": False})
    assert raw["typ"] == "access"
    assert raw["iss"] == ISSUER
    assert raw["sub"] == str(user.id)
    assert {"role", "email", "iat", "exp", "jti"} <= set(raw)
    assert service.decode_access_token(token).user_id == user.id


def test_expired_token_raises_token_expired(
    service: JwtTokenService, user: User, clock: FixedClock
):
    token, _ = service.create_access_token(user)
    clock.advance(timedelta(minutes=16))
    with pytest.raises(TokenExpired):
        service.decode_access_token(token)


def test_invalid_signature_rejected(service: JwtTokenService, user: User):
    token, _ = service.create_access_token(user)
    other = JwtTokenService(
        secret="another-secret-another-secret-0123456789",
        access_ttl_min=15,
        clock=FixedClock(datetime(2026, 12, 1, tzinfo=UTC)),
    )
    with pytest.raises(Unauthenticated):
        other.decode_access_token(token)


def test_wrong_typ_rejected(service: JwtTokenService, user: User, clock: FixedClock):
    now = int(clock.now().timestamp())
    token = jwt.encode(
        {"sub": str(user.id), "typ": "refresh", "iss": ISSUER, "iat": now, "exp": now + 600},
        SECRET,
        algorithm=ALGORITHM,
    )
    with pytest.raises(Unauthenticated):
        service.decode_access_token(token)


def test_wrong_issuer_rejected(service: JwtTokenService, user: User, clock: FixedClock):
    now = int(clock.now().timestamp())
    token = jwt.encode(
        {"sub": str(user.id), "typ": "access", "iss": "evil", "iat": now, "exp": now + 600},
        SECRET,
        algorithm=ALGORITHM,
    )
    with pytest.raises(Unauthenticated):
        service.decode_access_token(token)


def test_garbage_rejected(service: JwtTokenService):
    with pytest.raises(Unauthenticated):
        service.decode_access_token("not-a-jwt")


def test_refresh_tokens_are_random_and_hash_is_sha256(service: JwtTokenService):
    a, b = service.new_refresh_token(), service.new_refresh_token()
    assert a != b
    assert len(service.hash_refresh_token(a)) == 64
    assert service.hash_refresh_token(a) == service.hash_refresh_token(a)
