"""P0 security hardening regression tests.

Covers:
- F-01: Bearer-only authentication (no JWT in query strings).
- F-02 (headers): HTTP security headers and cache-control policy.
- F-09: mandatory ENVIRONMENT and secrets without insecure fallbacks.
- F-10: sslmode is preserved and mapped to asyncpg connect_args.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.core.database import build_connect_args
from app.main import (
    IMMUTABLE_ASSET_CACHE_CONTROL,
    NO_STORE_CACHE_CONTROL,
    app,
    build_security_headers,
    resolve_cache_control,
    resolve_cors_origins,
    resolve_docs_urls,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
STRONG_SECRET_A = "test-secret-jwt-" + "a" * 40
STRONG_SECRET_B = "test-secret-internal-" + "b" * 40


def _settings(**overrides) -> Settings:
    values = {
        "ENVIRONMENT": "test",
        "JWT_SECRET_KEY": STRONG_SECRET_A,
        "INTERNAL_API_SECRET": STRONG_SECRET_B,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


# ---------------------------------------------------------------------------
# F-01: Query-string tokens are rejected everywhere
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_matches_rejects_query_token_authentication():
    """?token=<JWT> must not authenticate /api/v1/matches/* (401)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/matches?token=some.valid.looking.jwt")

    assert response.status_code == 401
    assert response.headers.get("www-authenticate", "").startswith("Bearer")


@pytest.mark.asyncio
async def test_matches_accepts_bearer_header_only():
    """A malformed Bearer header is rejected as well; query token gains nothing."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/v1/matches?token=any",
            headers={"Authorization": "Bearer not-a-real-token"},
        )

    assert response.status_code == 401


# ---------------------------------------------------------------------------
# F-09: Environment and secrets must be explicit
# ---------------------------------------------------------------------------


def test_environment_is_mandatory(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    with pytest.raises(ValidationError, match="ENVIRONMENT"):
        Settings(_env_file=None, JWT_SECRET_KEY=STRONG_SECRET_A, INTERNAL_API_SECRET=STRONG_SECRET_B)


def test_secrets_have_no_defaults(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("INTERNAL_API_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="test", INTERNAL_API_SECRET=STRONG_SECRET_B)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="test", JWT_SECRET_KEY=STRONG_SECRET_A)


def test_unknown_environment_is_rejected():
    with pytest.raises(ValidationError, match="Unsupported ENVIRONMENT"):
        _settings(ENVIRONMENT="qa-unknown")


def test_no_personal_admin_identity_defaults():
    config = _settings()
    assert config.ADMIN_EMAIL is None
    assert config.ADMIN_NAME == "Administrator"


# ---------------------------------------------------------------------------
# F-10: sslmode is mapped to asyncpg connect_args
# ---------------------------------------------------------------------------


def test_sslmode_is_stripped_from_url_and_preserved_as_setting():
    config = _settings(
        DATABASE_URL=(
            "postgresql://user:pass@db.example.com:5432/app"
            "?sslmode=verify-full&application_name=jobhunter"
        )
    )

    assert "sslmode=" not in config.DATABASE_URL
    assert "application_name=jobhunter" in config.DATABASE_URL
    assert config.DATABASE_SSL_MODE == "verify-full"
    assert build_connect_args(config.DATABASE_URL, config.DATABASE_SSL_MODE) == {
        "ssl": "verify-full"
    }


def test_sslmode_require_keeps_tls():
    config = _settings(
        DATABASE_URL="postgresql://user:pass@db.example.com:5432/app?sslmode=require"
    )
    assert config.DATABASE_SSL_MODE == "require"
    assert build_connect_args(config.DATABASE_URL, config.DATABASE_SSL_MODE) == {
        "ssl": "require"
    }


def test_connect_args_fallback_and_invalid_modes():
    assert build_connect_args("postgresql+asyncpg://u:p@127.0.0.1:5432/db", None) == {}
    assert build_connect_args(
        "postgresql+asyncpg://u:p@aws-0.pooler.supabase.com:5432/postgres", None
    ) == {"ssl": "require"}
    assert build_connect_args("postgresql+asyncpg://u:p@h:5432/db", "disable") == {
        "ssl": "disable"
    }
    with pytest.raises(ValueError, match="Unsupported database sslmode"):
        build_connect_args("postgresql+asyncpg://u:p@h:5432/db", "bogus")


def test_invalid_sslmode_is_rejected_at_config_load():
    with pytest.raises(ValidationError, match="Unsupported sslmode"):
        _settings(DATABASE_URL="postgresql://u:p@h:5432/db?sslmode=bogus")


# ---------------------------------------------------------------------------
# F-02: Docs/CORS gating and response headers
# ---------------------------------------------------------------------------


def test_docs_are_enabled_only_in_development():
    assert resolve_docs_urls("development")["docs_url"] == "/docs"
    assert resolve_docs_urls("development")["openapi_url"] == "/openapi.json"
    for env in ("test", "staging", "production", "preview"):
        config = resolve_docs_urls(env)
        assert config == {"docs_url": None, "redoc_url": None, "openapi_url": None}


def test_cors_localhost_only_in_development():
    production = resolve_cors_origins(
        "production", "https://app.example.com,http://localhost:5173,http://127.0.0.1:8000"
    )
    assert production == ["https://app.example.com"]

    development = resolve_cors_origins("development", "https://app.example.com")
    assert "https://app.example.com" in development
    assert "http://localhost:5173" in development
    assert "http://127.0.0.1:8000" in development


def test_cache_control_policy():
    assert resolve_cache_control("/") == NO_STORE_CACHE_CONTROL
    assert resolve_cache_control("/index.html") == NO_STORE_CACHE_CONTROL
    assert resolve_cache_control("/env.js") == NO_STORE_CACHE_CONTROL
    assert resolve_cache_control("/dashboard") == NO_STORE_CACHE_CONTROL
    assert resolve_cache_control("/assets/index-abc123.js") == IMMUTABLE_ASSET_CACHE_CONTROL
    assert resolve_cache_control("/assets/index-abc123.css") == IMMUTABLE_ASSET_CACHE_CONTROL
    assert resolve_cache_control("/api/v1/jobs") is None


def test_security_headers_hsts_only_for_tls_environments():
    dev_headers = build_security_headers("development")
    assert dev_headers["X-Content-Type-Options"] == "nosniff"
    assert dev_headers["X-Frame-Options"] == "DENY"
    assert dev_headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "Content-Security-Policy" in dev_headers
    assert "frame-ancestors 'self'" in dev_headers["Content-Security-Policy"]
    assert "Strict-Transport-Security" not in dev_headers

    prod_headers = build_security_headers("production")
    assert prod_headers["Strict-Transport-Security"].startswith("max-age=31536000")


@pytest.mark.asyncio
async def test_security_headers_applied_to_responses():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "content-security-policy" in response.headers
    assert (
        "strict-transport-security" in response.headers
    ) == (settings.ENVIRONMENT in {"production", "staging"})


# ---------------------------------------------------------------------------
# Production app behavior (isolated subprocess with ENVIRONMENT=production)
# ---------------------------------------------------------------------------


PRODUCTION_APP_SCRIPT = textwrap.dedent(
    """
    import asyncio
    import json

    from httpx import ASGITransport, AsyncClient

    from app.main import app


    async def main():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            docs = await client.get("/docs")
            openapi = await client.get("/openapi.json")
            localhost_preflight = await client.options(
                "/api/v1/auth/me",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "GET",
                },
            )
            allowed_preflight = await client.options(
                "/api/v1/auth/me",
                headers={
                    "Origin": "https://app.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            health = await client.get("/health")

        print(json.dumps({
            "docs_status": docs.status_code,
            "openapi_status": openapi.status_code,
            "localhost_preflight_status": localhost_preflight.status_code,
            "localhost_allow_origin": localhost_preflight.headers.get("access-control-allow-origin"),
            "allowed_preflight_status": allowed_preflight.status_code,
            "allowed_allow_origin": allowed_preflight.headers.get("access-control-allow-origin"),
            "health_headers": dict(health.headers),
        }))


    asyncio.run(main())
    """
)


def test_production_hides_docs_and_localhost_cors():
    env = {
        **os.environ,
        "ENVIRONMENT": "production",
        "JWT_SECRET_KEY": "production-jwt-secret-" + "x" * 48,
        "INTERNAL_API_SECRET": "production-internal-secret-" + "y" * 48,
        "ALLOWED_CORS_ORIGINS": "https://app.example.com,http://localhost:5173",
    }
    result = subprocess.run(
        [sys.executable, "-c", PRODUCTION_APP_SCRIPT],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])

    assert payload["docs_status"] == 404
    assert payload["openapi_status"] == 404
    assert payload["localhost_preflight_status"] == 400
    assert payload["localhost_allow_origin"] is None
    assert payload["allowed_preflight_status"] == 200
    assert payload["allowed_allow_origin"] == "https://app.example.com"

    health_headers = {key.lower(): value for key, value in payload["health_headers"].items()}
    assert health_headers["x-content-type-options"] == "nosniff"
    assert health_headers["x-frame-options"] == "DENY"
    assert health_headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "content-security-policy" in health_headers
    assert health_headers["strict-transport-security"].startswith("max-age=31536000")
