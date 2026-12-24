from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi.routing import APIRoute
from starlette.routing import Mount, compile_path

from fixtures.resource_ownership import TEST_BINDING_PATH, ensure_within_controlled_temp
from framework.starter_web.context.http_observation import HttpObservation

_EXCLUDED_METHODS = frozenset({"HEAD", "OPTIONS"})
_SURFACE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("admin", "/admin-api/"),
    ("app", "/app-api/"),
)


def _join_route_path(prefix: str, path: str) -> str:
    if not prefix:
        return path
    return f"{prefix.rstrip('/')}/{path.lstrip('/')}"


def _iter_api_routes(routes, prefix: str = ""):
    for route in routes:
        if isinstance(route, APIRoute):
            yield route, _join_route_path(prefix, route.path)
        elif isinstance(route, Mount) and route.routes:
            yield from _iter_api_routes(route.routes, _join_route_path(prefix, route.path))


def _classify_surface(path: str) -> str | None:
    if path == TEST_BINDING_PATH:
        return None
    for surface, prefix in _SURFACE_PREFIXES:
        if path.startswith(prefix):
            return surface
    return None


class HttpRouteCoverage:
    routes: dict[tuple[str, str], set[tuple[int, int | None]]] = {}
    patterns: dict[tuple[str, str], re.Pattern[str]] = {}
    surfaces: dict[tuple[str, str], str] = {}

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            if scope["type"] == "http":
                observation = HttpObservation.find(scope)
                if observation is not None:
                    self._record(
                        scope["method"],
                        scope["path"],
                        observation.status,
                        observation.business_code,
                    )

    @classmethod
    def _record(cls, method: str, path: str, status: int, business_code: int | None) -> None:
        exact_key = (method, path)
        if exact_key in cls.routes:
            cls.routes[exact_key].add((status, business_code))
            return
        candidates = sorted(
            ((key, pattern) for key, pattern in cls.patterns.items() if key[0] == method),
            key=lambda item: (
                1 if "{" in item[0][1] else 0,
                -len(item[0][1]),
                item[0][1],
            ),
        )
        for key, pattern in candidates:
            if pattern.fullmatch(path):
                cls.routes[key].add((status, business_code))
                return

    @classmethod
    def reset(cls) -> None:
        cls.routes.clear()
        cls.patterns.clear()
        cls.surfaces.clear()

    @classmethod
    def register(cls, app) -> None:
        for route, path in _iter_api_routes(app.routes):
            surface = _classify_surface(path)
            if surface is None:
                continue
            for method in sorted(route.methods - _EXCLUDED_METHODS):
                key = (method, path)
                cls.routes.setdefault(key, set())
                cls.patterns[key] = compile_path(path)[0]
                cls.surfaces[key] = surface

    @classmethod
    def snapshot(cls) -> dict[str, Any]:
        grouped: dict[str, list[dict[str, Any]]] = {"admin": [], "app": []}
        all_records: list[dict[str, Any]] = []
        for (method, route), outcomes in sorted(cls.routes.items()):
            surface = cls.surfaces[(method, route)]
            record = {
                "surface": surface,
                "method": method,
                "path": route,
                "outcomes": [
                    {"http_status": status, "business_code": code}
                    for status, code in sorted(outcomes, key=str)
                ],
            }
            grouped[surface].append(record)
            all_records.append(record)

        def summarize(items: list[dict[str, Any]]) -> dict[str, int]:
            return {
                "total": len(items),
                "covered": sum(1 for item in items if len(item["outcomes"]) > 0),
            }

        return {
            "schemaVersion": 2,
            "summary": {
                "admin": summarize(grouped["admin"]),
                "app": summarize(grouped["app"]),
                "overall": summarize(all_records),
            },
            "surfaces": grouped,
            "routes": all_records,
        }

    @classmethod
    def save(cls, path: str | Path, *, repo_root: Path | None = None) -> Path:
        resolved = ensure_within_controlled_temp(
            Path(path),
            repo_root=repo_root,
            label="HTTP 路由覆盖率报告",
        )
        if resolved.exists() and resolved.is_dir():
            raise ValueError(f"HTTP 路由覆盖率报告路径不能指向目录：{resolved}")
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(
            json.dumps(cls.snapshot(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return resolved
