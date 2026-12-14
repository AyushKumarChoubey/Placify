import os
import tempfile
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from jose import jwt
from pydantic import ValidationError


def setup_module(module):
    """Import security settings from an isolated cwd without reading project .env."""
    global security, Settings

    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-jwt-tests-")
    previous_cwd = os.getcwd()
    setting_names = ("SECRET_KEY", "DATABASE_URL")
    previous_settings = {name: os.environ.get(name) for name in setting_names}
    os.environ["SECRET_KEY"] = "synthetic-jwt-test-secret-not-for-use"
    os.environ["DATABASE_URL"] = "sqlite://"

    try:
        os.chdir(temp_cwd.name)
        from backend.config import Settings as settings_model
        from backend.services import security as security_service

        Settings = settings_model
        security = security_service
    finally:
        os.chdir(previous_cwd)
        for name, value in previous_settings.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        temp_cwd.cleanup()


def _valid_claims(**overrides):
    now = int(datetime.now(timezone.utc).timestamp())
    claims = {
        "sub": "17",
        "role": "seeker",
        "iat": now,
        "exp": now + 60,
        "jti": uuid4().hex,
    }
    claims.update(overrides)
    return claims


def _signed_token(claims, *, algorithm="HS256"):
    return jwt.encode(
        claims,
        security.settings.secret_key.get_secret_value(),
        algorithm=algorithm,
    )


def test_issued_token_has_required_claims_and_hs256_header():
    token = security.create_access_token(user_id=17, role="seeker")
    second_token = security.create_access_token(user_id=17, role="seeker")

    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    claims = jwt.get_unverified_claims(token)
    assert claims["sub"] == "17"
    assert claims["role"] == "seeker"
    assert isinstance(claims["iat"], int)
    assert claims["exp"] > claims["iat"]
    assert len(claims["jti"]) == 32
    assert claims["jti"] != jwt.get_unverified_claims(second_token)["jti"]
    assert security.decode_access_token(token) == claims


@pytest.mark.parametrize("missing_claim", ["sub", "role", "iat", "exp", "jti"])
def test_decode_rejects_missing_required_claim(missing_claim):
    claims = _valid_claims()
    del claims[missing_claim]

    assert security.decode_access_token(_signed_token(claims)) is None


@pytest.mark.parametrize(
    "override",
    [
        {"sub": "0"},
        {"sub": "017"},
        {"role": "admin"},
        {"iat": "not-a-number"},
        {"iat": None},
        {"exp": None},
        {"jti": "not-a-uuid"},
    ],
)
def test_decode_rejects_malformed_or_unsupported_claim_values(override):
    assert security.decode_access_token(_signed_token(_valid_claims(**override))) is None


def test_decode_rejects_expired_token():
    now = int(datetime.now(timezone.utc).timestamp())
    token = _signed_token(
        _valid_claims(iat=now - 120, exp=now - 60)
    )

    assert security.decode_access_token(token) is None


def test_decode_rejects_future_issued_token():
    now = int(datetime.now(timezone.utc).timestamp())
    token = _signed_token(
        _valid_claims(iat=now + 120, exp=now + 300)
    )

    assert security.decode_access_token(token) is None


def test_decode_rejects_token_with_invalid_signature():
    token = security.create_access_token(user_id=17, role="seeker")
    header, payload, signature = token.split(".")
    replacement = "A" if signature[0] != "A" else "B"

    assert security.decode_access_token(
        f"{header}.{payload}.{replacement}{signature[1:]}"
    ) is None


def test_decode_rejects_non_hs256_algorithm():
    token = _signed_token(_valid_claims(), algorithm="HS512")

    assert security.decode_access_token(token) is None


def test_password_hash_enforces_utf8_bcrypt_byte_limit():
    ascii_password = "a" * 72
    multibyte_password = "€" * 24

    assert len(ascii_password.encode("utf-8")) == 72
    assert len(multibyte_password.encode("utf-8")) == 72
    assert security.verify_password(
        ascii_password, security.hash_password(ascii_password)
    )
    assert security.verify_password(
        multibyte_password, security.hash_password(multibyte_password)
    )

    with pytest.raises(ValueError, match="72 UTF-8 bytes"):
        security.hash_password("€" * 25)


def test_registration_requires_twelve_characters_and_uses_utf8_byte_limit():
    from backend.schemas.auth import UserCreate

    with pytest.raises(ValidationError):
        UserCreate(email="seeker@example.com", password="short-pass")

    accepted = UserCreate(
        email="seeker@example.com",
        password="€" * 24,
    )
    assert len(accepted.password.encode("utf-8")) == 72

    with pytest.raises(ValidationError):
        UserCreate(email="seeker@example.com", password="€" * 25)

    with pytest.raises(ValidationError):
        UserCreate(email="seeker@example.com", password=("a" * 11) + "\ud800")


@pytest.mark.parametrize(
    "secret",
    [
        "short",
        "your-secret-key-that-is-long-but-obviously-a-placeholder",
        "x" * 48,
    ],
)
def test_settings_reject_weak_or_placeholder_secrets_without_echoing(secret):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url="sqlite://", secret_key=secret)

    assert secret not in str(error.value)


def test_secret_settings_are_masked_and_algorithm_cannot_be_changed():
    safe_secret = "synthetic-config-validation-key-for-tests-only"
    configured = Settings(
        _env_file=None,
        database_url="sqlite://",
        secret_key=safe_secret,
    )
    assert safe_secret not in str(configured.secret_key)
    assert safe_secret not in configured.model_dump_json()

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite://",
            secret_key=safe_secret,
            algorithm="HS512",
        )
