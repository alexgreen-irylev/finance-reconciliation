"""JWT authentication and RBAC helpers for the Reconciliation Service API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import jwt
from fastapi import Request


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Authenticated principal extracted from a validated JWT."""

    username: str
    roles: frozenset[str]


class AuthError(Exception):
    """Raised for missing/invalid credentials (401) or missing role (403)."""

    def __init__(self, *, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def resolve_correlation_id(request: Request) -> UUID:
    """Read `X-Correlation-ID` header if valid UUID, otherwise generate a new one."""
    raw = request.headers.get("X-Correlation-ID")
    if raw:
        try:
            return UUID(raw)
        except ValueError:
            pass
    return uuid4()


def _extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization")
    if auth_header:
        parts = auth_header.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    cookie_token = request.cookies.get("frp_session")
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    return None


def authenticate_request(
    request: Request,
    *,
    jwt_secret: str,
    jwt_algorithm: str = "HS256",
) -> AuthenticatedUser:
    """Validate JWT from `Authorization: Bearer` header or `frp_session` cookie."""
    token = _extract_token(request)
    if not token:
        raise AuthError(
            status_code=401,
            code="UNAUTHENTICATED",
            message="Missing authentication credentials.",
        )

    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            jwt_secret,
            algorithms=[jwt_algorithm],
        )
    except jwt.PyJWTError as exc:
        raise AuthError(
            status_code=401,
            code="UNAUTHENTICATED",
            message="Invalid or expired authentication token.",
        ) from exc

    username = claims.get("sub")
    raw_roles = claims.get("roles", [])
    if not isinstance(username, str) or not username.strip():
        raise AuthError(
            status_code=401,
            code="UNAUTHENTICATED",
            message="Token is missing subject claim.",
        )
    if not isinstance(raw_roles, list):
        raw_roles = []
    roles = frozenset(str(r) for r in raw_roles)
    return AuthenticatedUser(username=username.strip(), roles=roles)


def require_role(user: AuthenticatedUser, role: str) -> None:
    """Raise 403 FORBIDDEN if the authenticated user lacks the required role."""
    if role not in user.roles:
        raise AuthError(
            status_code=403,
            code="FORBIDDEN",
            message=f"Role {role} is required to access this endpoint.",
        )
