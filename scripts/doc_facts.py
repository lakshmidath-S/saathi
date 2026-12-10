"""Render documentation from shipped source text, without importing Saathi."""

import ast
import html
import json
import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import PurePosixPath
from urllib.parse import urlsplit


def _code(value: str) -> str:
    """Keep manifest values on one line and inside their Markdown table cells."""
    value = " ".join(value.split())
    return "<code>" + html.escape(value, quote=False).replace("|", "&#124;") + "</code>"


def _module(source: str) -> ast.Module | None:
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def _manifest(source: str):
    try:
        return json.loads(source)
    except ValueError:
        return None


def _portal_facts(source: str) -> str:
    module = _module(source)
    labels = {"PRACTICE_URL": "Hosted practice portal", "LOCAL_URL": "Local simulator path"}
    portals = {}
    for statement in module.body if module else []:
        if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Constant):
            for target in statement.targets:
                if isinstance(target, ast.Name) and target.id in labels and isinstance(statement.value.value, str):
                    portals[target.id] = statement.value.value
    rows = [f"- {label} · {_code(portals[name])}" for name, label in labels.items() if name in portals]
    return "\n".join(rows) or "Portal targets could not be read from literal declarations in `saathi/portals.py`."


def _origin(url: str) -> str:
    """Publish the shipped server origin without credentials, paths or query parameters."""
    try:
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname:
            host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
            port = f":{parts.port}" if parts.port is not None else ""
            return f"{parts.scheme}://{host}{port}"
    except ValueError:
        pass
    return "See workers.json"


def _setup_facts(workers: str, requirements: str, package: str) -> str:
    nodes = _manifest(workers)
    rows = []
    for node in nodes if isinstance(nodes, list) else []:
        if isinstance(node, dict) and all(isinstance(node.get(key), str) for key in ("role", "model", "host_url")):
            rows.append("| " + " | ".join(_code(value) for value in (
                node["role"], node["model"], _origin(node["host_url"]),
            )) + " |")
    worker_table = "\n".join(["| Worker role | Shipped model | Ollama origin |", "| --- | --- | --- |", *rows])
    if not rows:
        worker_table = "No shipped worker definitions were found in `workers.json`."

    # List dependency names. Private index settings and direct reference URLs do
    # not belong in setup documentation, even if a future manifest uses them.
    names = set()
    for line in requirements.splitlines():
        match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9._,-]+\])?)(?=[<>=!~;@\s]|$)", line.strip())
        if match:
            names.add(match.group(1))
    manifest = _manifest(package)
    scripts = manifest.get("scripts") if isinstance(manifest, dict) else None
    commands = sorted(scripts) if isinstance(scripts, dict) else []
    dependencies = ", ".join(_code(name) for name in sorted(names)) or "none declared by name"
    frontend = ", ".join(_code("npm run " + name) for name in commands) or "none declared"
    return f"{worker_table}\n\nPython packages in `requirements.txt` · {dependencies}.\n\nFrontend scripts · {frontend}."


def _route_facts(source: str) -> list[str]:
    module = _module(source)
    routes = defaultdict(set)
    methods = {"get", "post", "put", "patch", "delete", "head", "options", "websocket"}
    for endpoint in module.body if module else []:
        if not isinstance(endpoint, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in endpoint.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            call = decorator.func
            if not isinstance(call.value, ast.Name) or call.value.id != "app" or call.attr not in methods:
                continue
            path = next((kw.value for kw in decorator.keywords if kw.arg == "path"), None)
            if decorator.args:
                path = decorator.args[0]
            if isinstance(path, ast.Constant) and isinstance(path.value, str):
                routes[call.attr.upper()].add(path.value)
    return [f"- {method} · " + ", ".join(_code(path) for path in sorted(routes[method]))
            for method in sorted(routes)]


def render_facts(read: Callable[[str], str], paths: list[str]) -> dict[str, str]:
    """Read fixed source paths from one snapshot; inspect test filenames only."""
    available = set(paths)

    def source(path: str) -> str:
        return read(path) if path in available else ""

    endpoints = _route_facts(source("saathi/api/server.py"))
    tests = []
    for path in sorted(available):
        name = PurePosixPath(path).name
        if ((path.startswith("tests/") and name.startswith("test_") and name.endswith(".py")) or
                (path.startswith("frontend/tests/") and name.endswith(".test.js"))):
            tests.append(_code(path))
    route_list = "\n".join(endpoints) or "No top-level literal route declarations were found."
    inventory = ", ".join(tests) or "none found"
    return {
        "README.md": _portal_facts(source("saathi/portals.py")),
        "setup.md": _setup_facts(source("workers.json"), source("requirements.txt"), source("frontend/package.json")),
        "AGENTS.md": f"Routes declared on the app in `saathi/api/server.py`\n\n{route_list}\n\nRegression files · {inventory}.",
    }
