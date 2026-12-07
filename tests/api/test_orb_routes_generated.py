"""Generated security matrix for every Orb route.

The routes are discovered from the app itself, so a route added later is covered without
anyone remembering to add a test. For each one, every unwelcome caller is tried with several
request bodies, and the rule is checked: it must never succeed.

- Another computer on the network: never.
- A web page on another site (a cross-origin request from the owner's browser): never, for
  anything that changes something.
- JARVIS himself (local, but without the owner token): never, for owner-only routes.
- And no Orb API route may forget its security check.
"""

import inspect
import re
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from tests.api.test_orb_routes import app_with_fake_brain, local_client

BODIES: list[Any] = [
    None,
    {},
    {"text": "hi"},
    {"plan_ids": ["p1"]},
    {"url": "https://x.io"},
]
CHANGING = {"POST", "PUT", "PATCH", "DELETE"}


def _all_routes(routes: list[Any]) -> list[Any]:
    """Every route, including those inside included routers (newer FastAPI wraps them)."""
    out = []
    for route in routes:
        inner = getattr(getattr(route, "original_router", None), "routes", None)
        out.extend(_all_routes(inner) if inner is not None else [route])
    return out


def _orb_routes() -> list[tuple[str, str, bool]]:
    """(method, path, owner_only) for every /orb/api route, read from the app."""
    app, _brain = app_with_fake_brain()
    out = []
    for route in _all_routes(app.routes):
        if not isinstance(route, APIRoute) or not route.path.startswith("/orb/api"):
            continue
        source = inspect.getsource(route.endpoint)
        owner_only = "require_owner(" in source
        path = re.sub(r"\{[^}]+\}", "x", route.path)
        out.extend((m, path, owner_only) for m in sorted(route.methods))
    return out


ROUTES = _orb_routes()


@pytest.fixture(scope="module")
def app() -> Any:
    built, _brain = app_with_fake_brain()
    return built


def _send(client: TestClient, method: str, path: str, body: Any) -> int:
    if body is None or method == "GET":
        return client.request(method, path).status_code
    return client.request(method, path, json=body).status_code


def _ids(cases: list[tuple[str, str, bool]]) -> list[str]:
    return [f"{m} {p}" for m, p, _ in cases]


def test_there_are_orb_routes_to_check() -> None:
    assert len(ROUTES) > 30  # the discovery itself works


@pytest.mark.parametrize("method,path,owner_only", ROUTES, ids=_ids(ROUTES))
def test_every_orb_route_checks_who_is_calling(
    method: str, path: str, owner_only: bool
) -> None:
    app, _brain = app_with_fake_brain()
    for route in _all_routes(app.routes):
        if (
            isinstance(route, APIRoute)
            and re.sub(r"\{[^}]+\}", "x", route.path) == path
        ):
            source = inspect.getsource(route.endpoint)
            assert "require_loopback_admin(" in source or "require_owner(" in source, (
                f"{method} {path} has no security check"
            )
            return
    pytest.fail(f"route {path} disappeared")


@pytest.mark.parametrize("body", BODIES, ids=lambda b: f"body={b!r}"[:30])
@pytest.mark.parametrize("method,path,owner_only", ROUTES, ids=_ids(ROUTES))
def test_another_computer_can_never_use_the_orb(
    app: Any, method: str, path: str, owner_only: bool, body: Any
) -> None:
    remote = TestClient(app, base_url="http://127.0.0.1", client=("10.0.0.9", 5000))
    assert _send(remote, method, path, body) in (403, 404, 405, 422)


CHANGING_ROUTES = [r for r in ROUTES if r[0] in CHANGING]


@pytest.mark.parametrize("body", BODIES, ids=lambda b: f"body={b!r}"[:30])
@pytest.mark.parametrize(
    "method,path,owner_only", CHANGING_ROUTES, ids=_ids(CHANGING_ROUTES)
)
def test_a_web_page_on_another_site_can_never_change_anything(
    app: Any, method: str, path: str, owner_only: bool, body: Any
) -> None:
    for origin in ("https://evil.example", "http://192.168.1.5:8080", "null"):
        evil = local_client(app, origin=origin)
        assert _send(evil, method, path, body) in (403, 404, 405, 422), origin


OWNER_ROUTES = [r for r in ROUTES if r[2]]


@pytest.mark.parametrize("body", BODIES, ids=lambda b: f"body={b!r}"[:30])
@pytest.mark.parametrize("method,path,owner_only", OWNER_ROUTES, ids=_ids(OWNER_ROUTES))
def test_jarvis_can_never_use_owner_only_routes(
    app: Any, method: str, path: str, owner_only: bool, body: Any
) -> None:
    jarvis = local_client(app, owner=False)
    assert _send(jarvis, method, path, body) in (403, 404, 405, 422)
    wrong = TestClient(
        app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        headers={"x-orb-owner": "guessed-token"},
    )
    assert _send(wrong, method, path, body) in (403, 404, 405, 422)
