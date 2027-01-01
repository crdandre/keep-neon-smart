from __future__ import annotations
from typing import Iterable, Mapping


def schedule_parallel_waves(tasks: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Schedule `tasks` (`task -> prerequisites`) into earliest parallel execution waves.

    Each prerequisite must exist in `tasks` and the dependency graph must be acyclic
    (raising `ValueError` otherwise). Every task runs in the earliest wave after all its
    prerequisites complete, with each wave sorted lexicographically.
    """
    in_deg: dict[str, int] = {}
    dependents: dict[str, list[str]] = {}
    for t in tasks:
        in_deg[t] = 0
        dependents[t] = []

    for t, prereqs in tasks.items():
        seen: set[str] = set()
        for p in prereqs:
            if p in seen:
                continue
            if p not in in_deg:
                raise ValueError(f"Unknown prerequisite {p}")
            seen.add(p)
            in_deg[t] += 1
            dependents[p].append(t)

    wave = sorted(t for t, d in in_deg.items() if d == 0)
    waves: list[list[str]] = []
    scheduled = 0

    while wave:
        waves.append(wave)
        scheduled += len(wave)
        next_wave: list[str] = []
        for cur in wave:
            for nxt in dependents[cur]:
                in_deg[nxt] -= 1
                if in_deg[nxt] == 0:
                    next_wave.append(nxt)
        wave = sorted(next_wave)

    if scheduled != len(in_deg):
        raise ValueError("Cycle detected")

    return waves
