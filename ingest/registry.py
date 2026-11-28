"""Adapter registry: register, sniff-score, resolve. Synthesized adapters are
registered here permanently once they pass held-out validation.
"""
from __future__ import annotations

from contracts import Decision
from ingest.containers import RawGrid
from ingest.errors import AdapterError

from .adapters.base import Adapter


class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: list[Adapter] = []

    def register(self, adapter: Adapter) -> None:
        self._adapters = [a for a in self._adapters if a.id != adapter.id]
        self._adapters.append(adapter)

    def ids(self) -> list[str]:
        return [a.id for a in self._adapters]

    def get(self, adapter_id: str) -> Adapter | None:
        return next((a for a in self._adapters if a.id == adapter_id), None)

    def resolve(self, grid: RawGrid) -> tuple[Adapter, float, list[Decision]]:
        if not self._adapters:
            raise AdapterError("registry is empty")
        scored = sorted(((a.sniff(grid), a) for a in self._adapters), key=lambda x: -x[0])
        best_score, best = scored[0]
        if best_score <= 0.0:
            raise AdapterError(f"no adapter recognizes container {grid.container!r}")
        ranking = ", ".join(f"{a.id}={s:.2f}" for s, a in scored[:4])
        dec = [Decision("sniff", f"adapter={best.id}", f"sniff ranking: {ranking}", round(best_score, 4))]
        return best, best_score, dec


def default_registry() -> AdapterRegistry:
    """Typed adapters first, generic Tier-2 inference as the fallback."""
    from .adapters.generic import GenericAdapter
    from .adapters.plate_softmax import PlateSoftmaxAdapter
    from .adapters.qpcr_csv import QpcrCsvAdapter
    from .adapters.scope_csv import ScopeCsvAdapter

    reg = AdapterRegistry()
    reg.register(PlateSoftmaxAdapter())
    reg.register(QpcrCsvAdapter())
    reg.register(ScopeCsvAdapter())
    reg.register(GenericAdapter())
    return reg
