"""路由装配：清单唯一、顺序有据、没有重复注册。"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import FastAPI
from fastapi.routing import APIRoute

from devops_agent.app import create_app
from devops_agent.app.routes import ROUTES
from devops_agent.conversation.ports import EchoRuntime


def _included(app: FastAPI) -> Iterator[tuple[int, list[APIRoute]]]:
    """展开 FastAPI 的 `_IncludedRouter`，返回 (注册位置, 路由列表)。

    当前 FastAPI 把 `include_router` 记成一个包装对象，真正的 `APIRoute` 在
    `original_router.routes` 里；包装对象的列表位置就是注册顺序。
    """
    for index, route in enumerate(app.routes):
        router = getattr(route, "original_router", None)
        if router is None:
            continue
        yield index, [item for item in router.routes if isinstance(item, APIRoute)]


def _api_paths() -> list[APIRoute]:
    app = create_app(runtime=EchoRuntime())
    return [route for _index, routes in _included(app) for route in routes]


def _registration_index(needle: str) -> int:
    """`needle` 所在 router 在应用路由表中的注册位置。"""
    app = create_app(runtime=EchoRuntime())
    for index, routes in _included(app):
        if any(route.path == needle for route in routes):
            return index
    raise AssertionError(f"路由未注册：{needle}")


def test_routes_have_no_duplicate_registration() -> None:
    """同一 path + method 只允许注册一次；重复会让后注册的端点永远不可达。"""
    keys = [(route.path, tuple(sorted(route.methods))) for route in _api_paths()]
    assert len(keys) == len(set(keys))


def test_health_and_ready_precede_streaming_routes() -> None:
    """探针必须先于流式端点注册：流式路由带路径参数，先注册会吞掉 /health。"""
    stream = _registration_index("/run/stream")
    assert _registration_index("/health") < stream
    assert _registration_index("/ready") < stream


def test_route_table_is_unique() -> None:
    """`ROUTES` 是挂载的唯一事实源：同一 router 对象不能出现两次。"""
    assert len({id(router) for router in ROUTES}) == len(ROUTES)
