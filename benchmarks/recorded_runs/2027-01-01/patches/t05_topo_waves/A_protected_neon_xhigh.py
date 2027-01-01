from __future__ import annotations
from typing import Iterable, Mapping


def schedule_parallel_waves(tasks: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Schedule `tasks` (`task -> prerequisites`) into earliest parallel execution waves.

    Each prerequisite must exist in `tasks` and the dependency graph must be acyclic
    (raising `ValueError` otherwise). Every task runs in the earliest wave after all its
    prerequisites complete, with each wave sorted lexicographically.
    """
    prereq_map: dict[str, set[str]] = {
        task: set(prereqs) for task, prereqs in tasks.items()
    }
    in_deg: dict[str, int] = {}
    dependents: dict[str, list[str]] = {task: [] for task in prereq_map}

    for task, prereqs in prereq_map.items():
        for prereq in prereqs:
            if prereq not in dependents:
                raise ValueError(f"Unknown prerequisite {prereq!r} for task {task!r}")
            dependents[prereq].append(task)
        in_deg[task] = len(prereqs)

    wave = sorted(task for task, deg in in_deg.items() if deg == 0)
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

    if scheduled != len(prereq_map):
        raise ValueError("Cycle detected")

    return waves
