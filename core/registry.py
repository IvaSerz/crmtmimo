import re
from graphlib import CycleError, TopologicalSorter
from typing import Iterable

from packaging.specifiers import SpecifierSet

from .contracts import Manifest


def activation_order(installed: Iterable[Manifest], enabled: set[str]) -> tuple[str, ...]:
    """Validate a proposed tenant configuration without mutating state."""
    catalog = {}
    for item in installed:
        if item.key in catalog or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", item.key):
            raise ValueError("Invalid or duplicate module")
        if len(item.version) > 64 or not re.fullmatch(r"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", item.version):
            raise ValueError("Invalid release version")
        if any(not p.startswith(item.key + ".") for p in item.permissions):
            raise ValueError("Foreign permission")
        if len(set(item.object_types)) != len(item.object_types) or any(
            len(kind) > 80 or not re.fullmatch(item.key + r"\.[a-z][a-z0-9_]*", kind)
            for kind in item.object_types
        ):
            raise ValueError("Invalid object type")
        if any(p not in item.permissions for _, p in item.navigation):
            raise ValueError("Undeclared navigation permission")
        catalog[item.key] = item

    graph = TopologicalSorter()
    for key in sorted(enabled | {"core"}):
        if key not in catalog:
            raise ValueError(f"Unknown module {key}")
        graph.add(key)
        for dep, spec in catalog[key].requires:
            if dep not in catalog or (dep != "core" and dep not in enabled):
                raise ValueError(f"Missing dependency {dep}")
            if catalog[dep].version not in SpecifierSet(spec):
                raise ValueError(f"Incompatible dependency {dep}")
            graph.add(key, dep)
    try:
        return tuple(graph.static_order())
    except CycleError as exc:
        raise ValueError("Dependency cycle") from exc
