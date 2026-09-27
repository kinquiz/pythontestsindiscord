"""Middleware that rejects dashboard requests (including /login and static) from IPs outside the allowlist."""
import ipaddress
import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

logger = logging.getLogger("bot.dashboard.ip_allowlist")


class IPAllowlistMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, allowed_networks: list):
        super().__init__(app)
        """An empty list rejects every request (fail closed)."""
        self.allowed_networks = allowed_networks

    async def dispatch(self, request: Request, call_next):
        """Returns 403 JSON for disallowed clients, otherwise passes the request on."""
        client_ip = request.client.host if request.client else None

        if not self._is_allowed(client_ip):
            logger.warning("Rejected dashboard request from %s -> %s", client_ip, request.url.path)
            return JSONResponse({"detail": "Forbidden"}, status_code=403)

        return await call_next(request)

    def _is_allowed(self, client_ip: str | None) -> bool:
        """True if the address parses and falls within an allowed network."""
        if not client_ip:
            return False

        try:
            address = ipaddress.ip_address(client_ip)
        except ValueError:
            return False

        return any(address in network for network in self.allowed_networks)
