import ipaddress

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from web.ip_allowlist import IPAllowlistMiddleware

NETWORKS = [ipaddress.ip_network("192.168.1.0/24"), ipaddress.ip_network("::1/128")]


def make_client(networks, client_ip):
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(IPAllowlistMiddleware, allowed_networks=networks)
    return TestClient(app, client=(client_ip, 50000))


@pytest.mark.parametrize(
    "client_ip, allowed",
    [
        ("192.168.1.10", True),
        ("::1", True),
        ("192.168.2.10", False),
        ("8.8.8.8", False),
        ("not-an-ip", False),
        ("", False),
        (None, False),
    ],
)
def test_is_allowed(client_ip, allowed):
    middleware = IPAllowlistMiddleware(app=None, allowed_networks=NETWORKS)
    assert middleware._is_allowed(client_ip) is allowed


def test_allowed_client_reaches_the_app():
    response = make_client(NETWORKS, "192.168.1.10").get("/")
    assert response.status_code == 200
    assert response.text == "ok"


def test_blocked_client_gets_403():
    response = make_client(NETWORKS, "8.8.8.8").get("/")
    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}


def test_empty_allowlist_blocks_everyone():
    assert make_client([], "127.0.0.1").get("/").status_code == 403
