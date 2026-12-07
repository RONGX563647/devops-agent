from __future__ import annotations

from collections.abc import Iterator

from fastapi import FastAPI
from fastapi.routing import APIRoute

from devops_agent.app import create_app
from devops_agent.app.routes import ROUTES
from devops_agent.conversation.ports import EchoRuntime


def _included(app: FastAPI) -> Iterator[tuple[int, list[APIRoute]]]:
    for index, route in enumerate(app.routes):
        router = getattr(route, "original_router", None)
        if router is None:
            continue
        yield index, [item for item in router.routes if isinstance(item, APIRoute)]


def _api_paths() -> list[APIRoute]:
    app = create_app(runtime=EchoRuntime())
    return [route for _index, routes in _included(app) for route in routes]


def _registration_index(needle: str) -> int:
    app = create_app(runtime=EchoRuntime())
    for index, routes in _included(app):
        if any(route.path == needle for route in routes):
            return index
    raise AssertionError(f"路由未注册：{needle}")


def test_routes_have_no_duplicate_registration() -> None:
    keys = [(route.path, tuple(sorted(route.methods))) for route in _api_paths()]
    assert len(keys) == len(set(keys))


def test_health_and_ready_precede_streaming_routes() -> None:
    stream = _registration_index("/run/stream")
    assert _registration_index("/health") < stream
    assert _registration_index("/ready") < stream


def test_route_table_is_unique() -> None:
    assert len({id(router) for router in ROUTES}) == len(ROUTES)
