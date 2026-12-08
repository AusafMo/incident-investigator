"""Optional access control for the console: off unless a token or a username and password are set.

The whole app is covered (pages, static files, the API and its event streams) except `/api/status`, which stays
open for health checks, and `/api/alertmanager`, which has its own token (ALERTMANAGER_TOKEN).
A request passes with `Authorization: Bearer <CONSOLE_AUTH_TOKEN>`, or with HTTP basic
auth whose password is the token (any username) or which matches CONSOLE_AUTH_USERNAME/CONSOLE_AUTH_PASSWORD.
Browsers get a basic-auth challenge and then send the credentials on every request, event streams included, so
the page needs no changes.
"""

import secrets

from fastapi import HTTPException
from fastapi.security import HTTPBasic, HTTPBearer
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from incident_investigator.config import Settings

# The Alertmanager webhook checks its own token (ALERTMANAGER_TOKEN), not the console one.
OPEN_PATHS = frozenset({"/api/status", "/api/alertmanager"})
_basic = HTTPBasic(auto_error=False)
_bearer = HTTPBearer(auto_error=False)


def auth_configured(settings: Settings) -> bool:
    return bool(_secret(settings.console_auth_token)
                or (settings.console_auth_username and _secret(settings.console_auth_password)))


def _secret(value) -> str:
    return value.get_secret_value() if value is not None else ""


def _same(given: str, expected: str) -> bool:
    return bool(expected) and secrets.compare_digest(given.encode(), expected.encode())


class ConsoleAuth:
    """Pure ASGI middleware, so streamed responses (server-sent events) pass through unbuffered."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.token = _secret(settings.console_auth_token)
        self.username = settings.console_auth_username or ""
        self.password = _secret(settings.console_auth_password) if self.username else ""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or scope["path"] in OPEN_PATHS:
            await self.app(scope, receive, send)
            return
        if await self._allowed(HTTPConnection(scope)):
            await self.app(scope, receive, send)
            return
        response = JSONResponse({"detail": "Not authenticated"}, status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="Incident Investigator", charset="UTF-8"'})
        await response(scope, receive, send)

    async def _allowed(self, conn: HTTPConnection) -> bool:
        bearer = await _bearer(conn)
        if bearer is not None:
            return _same(bearer.credentials, self.token)
        try:
            basic = await _basic(conn)
        except HTTPException:  # malformed basic credentials
            return False
        if basic is None:
            return False
        if _same(basic.password, self.token):
            return True
        return _same(basic.username, self.username) and _same(basic.password, self.password)


def install(app, settings: Settings) -> None:
    """Add the middleware when access control is configured; otherwise leave the app open."""
    if auth_configured(settings):
        app.add_middleware(ConsoleAuth, settings=settings)
