"""Keep ``docs/API.md`` in sync with the routes the app actually serves."""
from pathlib import Path

DOC_PATH = Path(__file__).resolve().parents[1] / "docs" / "API.md"

# Interactive documentation is generated from the app itself, so it needs no
# handwritten section in docs/API.md.
UNDOCUMENTED_BY_DESIGN = {
    "/api/v1/docs",
    "/api/v1/redoc",
    "/api/v1/openapi.json",
}


def _iter_routes(routes):
    """Yield leaf routes, expanding routers included in the app.

    FastAPI 0.142 keeps ``include_router`` lazy: ``app.routes`` holds
    ``_IncludedRouter`` wrappers whose paths only appear in
    ``effective_route_contexts()``.  Older versions and plain mounts expose
    ``path`` or ``routes`` directly, so handle all three shapes.
    """
    for route in routes:
        expand = getattr(route, "effective_route_contexts", None)
        if callable(expand):
            yield from expand()
        elif getattr(route, "path", None):
            yield route
        elif hasattr(route, "routes"):
            yield from _iter_routes(route.routes)


def _api_paths(app):
    """Every distinct ``/api/v1`` path served by ``app``, excluding docs."""
    paths = set()
    for route in _iter_routes(app.routes):
        path = getattr(route, "path", "")
        if path.startswith("/api/v1") and path not in UNDOCUMENTED_BY_DESIGN:
            paths.add(path)
    return sorted(paths)


def test_every_route_is_documented(app):
    documented = DOC_PATH.read_text(encoding="utf-8")
    paths = _api_paths(app)

    # Guard against a vacuous pass if FastAPI changes how routes are exposed.
    assert "/api/v1/health" in paths
    assert "/api/v1/schedule/{group_name}" in paths
    assert len(paths) >= 30

    missing = [path for path in paths if path not in documented]
    assert missing == []
