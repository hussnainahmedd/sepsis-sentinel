"""Security helpers for SEPSIS SENTINEL.

Scope: the public research-prototype demo. Reads stay open (it's a demo);
anything that wipes or mutates shared state requires the demo token once
DEMO_TOKEN is configured, and hot endpoints are rate-limited.

Rules:
- DEMO_TOKEN unset  -> guard is open (local development convenience).
- DEMO_TOKEN set    -> X-Demo-Token header (or Bearer token) must match,
                       compared in constant time. Mismatch -> 403.
"""
from __future__ import annotations

import logging
import secrets

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

log = logging.getLogger("sepsis.security")

HEADER_NAME = "X-Demo-Token"

_bearer = HTTPBearer(auto_error=False)

# Shared rate limiter: per-client-IP. Hot demo endpoints get explicit limits
# at the route level; everything else inherits the default.
limiter = Limiter(key_func=get_remote_address, default_limits=["120/minute"])


def _token_from_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> str | None:
    if credentials and credentials.credentials:
        return credentials.credentials
    return request.headers.get(HEADER_NAME)


async def require_demo_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> None:
    """Dependency for destructive/mutating demo endpoints."""
    expected = settings.demo_token
    if not expected:
        return
    provided = _token_from_request(request, credentials)
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Demo token required",
        )


def warn_if_unprotected() -> None:
    if not settings.demo_token:
        log.warning(
            "DEMO_TOKEN is not set: destructive demo endpoints "
            "(/simulation/reset, /simulation/demo/start, /alerts/*/acknowledge, "
            "/alerts/*/escalate) are OPEN. Set DEMO_TOKEN in production."
        )
