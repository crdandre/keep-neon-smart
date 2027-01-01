from __future__ import annotations
from collections import deque
from typing import Iterable, Mapping


def schedule_parallel_waves(tasks: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Schedule `tasks` (`task -> prerequisites`) into earliest parallel execution waves.

    Each prerequisite must exist in `tasks` and the dependency graph must be acyclic
    (raising `ValueError` otherwise). Every task runs in the earliest wave after all its
    prerequisites complete, with each wave sorted lexicographically.
    """
    in_deg = {t: 0 for t in tasks}
    dependents: dict[str, list[str]] = {t: [] for t in tasks}
    for t, prereqs in tasks.items():
        for p in prereqs:
            if p not in tasks:
                raise ValueError(f"Unknown prerequisite {p}")
            in_deg[t] += 1
            dependents[p].append(t)

    ready = [t for t, d in in_deg.items() if d == 0]
    if not ready and tasks:
        raise ValueError("Cycle detected")

    waves: list[list[str]] = []
    q = deque(sorted(ready))
    while q:
        wave = []
        for _ in range(len(q)):
            cur = q.popleft()
            wave.append(cur)
            for nxt in dependents[cur]:
                in_deg[nxt] -= 1
                if in_deg[nxt] == 0:
                    q.append(nxt)
        waves.append(wave)
    return waves
