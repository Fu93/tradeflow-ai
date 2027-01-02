"""Check static Python imports without executing the application or loading a model."""

from __future__ import annotations

import ast
from collections import deque
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
Graph = dict[str, set[str]]
STORAGE = {"src.pilot.confirmed", "src.pilot.journal", "src.pilot.__main__"}
NETWORK = {"socket", "smtplib", "imaplib", "http", "urllib", "ftplib", "subprocess"}
DESK_CORE = {"src.engine.decision", "src.engine.reserve", "src.engine.hazard_fit"}
BUYER_CORE = {"src.engine.policy", "src.engine.position", "src.engine.trace"}
# A replay can rebuild the public position without parsing a desk snapshot.
PILOT_IMPORTS = {
    "src.pilot.mandate": set(),
    "src.pilot.intake": {"src.pilot.mandate"},
    "src.pilot.report": set(),
    "src.pilot.verify": {"src.pilot.report"},
    "src.pilot.loop": {"src.pilot.intake", "src.pilot.report"},
    "src.pilot.review": {"src.pilot.intake", "src.pilot.report"},
}


def modules(root: Path) -> Graph:
    """Include local imports, relative imports, package initializers and imported submodules."""
    files = {}
    for path in (root / "src").rglob("*.py"):
        parts = path.relative_to(root).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        files[name] = path

    graph: Graph = {}
    for name, path in files.items():
        parent = name.rpartition(".")[0]
        package = name if path.name == "__init__.py" else parent
        deps = graph[name] = set()
        if parent in files:
            deps.add(parent)
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            if isinstance(node, ast.Import):
                deps.update(item.name for item in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name("." * node.level + (node.module or ""), package)
                if base != name:
                    deps.add(base)
                for item in node.names:
                    child = f"{base}.{item.name}"
                    if child in files:
                        deps.add(child)
    return graph


def group(name: str) -> str:
    return ".".join(name.split(".")[:2]) if name.startswith("src.") else name.split(".")[0]


def violations(graph: Graph) -> list[str]:
    errors = []
    for name, deps in sorted(graph.items()):
        layer = group(name)
        for dep in sorted(deps):
            target = group(dep)
            # Only the labelled demo and offline entry points can use simulated sellers.
            if target in {"research", "tests"} or (
                target == "src.sim" and layer not in {"src.sim", "src.cli"} and name != "src.app.demo_data"
            ):
                errors.append(f"Offline dependency: {name} -> {dep}")
            if not dep.startswith("src."):
                continue
            if layer == "src.config" and target != layer:
                errors.append(f"Configuration must be a leaf: {name} -> {dep}")
            if layer == "src.engine" and target not in {"src.engine", "src.config", "src.legacy"}:
                errors.append(f"Engine imports an adapter: {name} -> {dep}")
            if name in PILOT_IMPORTS and target == "src.pilot" and dep not in PILOT_IMPORTS[name] | {"src.pilot"}:
                errors.append(f"Unexpected pilot dependency: {name} -> {dep}")
            if target == "src.pilot" and layer not in {"src.pilot", "src.sim"}:
                errors.append(f"Pilot imported by another runtime: {name} -> {dep}")

    # Walk indirect imports as well. Report a concrete path for every forbidden edge.
    pilot_roots = {m for m in graph if group(m) == "src.pilot" or m in BUYER_CORE}
    reachable: Graph = {}
    for pilot, roots in ((True, pilot_roots), (False, DESK_CORE & graph.keys())):
        queue: deque[tuple[str, ...]] = deque((m,) for m in sorted(roots))
        seen = set()
        while queue:
            path = queue.popleft()
            name = path[-1]
            if name in seen:
                continue
            seen.add(name)
            reachable[name] = graph[name] & graph.keys()
            for dep in sorted(graph[name]):
                layer = group(dep)
                internal = layer in {"src", "src.config", "src.engine"} or (pilot and layer == "src.pilot")
                external = layer in sys.stdlib_module_names or (not pilot and layer == "numpy")
                crosses_core = dep in (DESK_CORE - {"src.engine.hazard_fit"} if pilot else BUYER_CORE)
                storage = dep in STORAGE or layer == "sqlite3"
                if (
                    crosses_core
                    or (not internal and not external)
                    or layer in NETWORK
                    or (storage and name not in STORAGE)
                ):
                    errors.append("Decision boundary: " + " -> ".join((*path, dep)))
                elif dep in graph:
                    queue.append((*path, dep))
    try:
        tuple(TopologicalSorter(reachable).static_order())
    except CycleError as exc:
        errors.append("Decision cycle: " + " -> ".join(exc.args[1]))
    return errors


def main() -> int:
    graph = modules(ROOT)
    errors = violations(graph)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Checked {len(graph)} source modules. Decision boundaries and import order passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
