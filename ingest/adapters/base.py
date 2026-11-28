"""Adapter base class + Ingest construction helper."""
from __future__ import annotations

from abc import ABC, abstractmethod

from contracts import Decision, Ingest
from ingest.containers import RawGrid
from schema.inference import SchemaResult, frame_to_records


class Adapter(ABC):
    """A parser for one instrument/format family.

    ``sniff`` returns a 0..1 confidence that this adapter owns the file; the
    registry picks the highest scorer. ``parse`` must fail loudly (AdapterError)
    rather than guess when the format does not match.
    """

    id: str = "base"

    @abstractmethod
    def sniff(self, grid: RawGrid) -> float:
        ...

    @abstractmethod
    def parse(self, grid: RawGrid, path: str, sha256: str) -> Ingest:
        ...


def build_ingest(
    path: str,
    sha256: str,
    container: str,
    adapter_id: str,
    sr: SchemaResult,
    extra_decisions: list[Decision] | None = None,
    extra_metadata: dict[str, str] | None = None,
    confidence: float | None = None,
) -> Ingest:
    meta = dict(sr.metadata)
    if extra_metadata:
        meta.update(extra_metadata)
    decisions = list(extra_decisions or []) + list(sr.decisions)
    conf = confidence if confidence is not None else sr.confidence
    return Ingest(
        path=path,
        sha256=sha256,
        container=container,  # type: ignore[arg-type]
        adapter_id=adapter_id,
        confidence=conf,
        raw_metadata=meta,
        columns=sr.columns,
        records=frame_to_records(sr.table),
        decisions=decisions,
    )
