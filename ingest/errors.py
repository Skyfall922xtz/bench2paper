"""Typed errors for the ingest layer. Fail loudly, never guess silently."""
from __future__ import annotations


class IngestError(Exception):
    """Base class for all ingest failures."""


class UnsupportedContainer(IngestError):
    """Container recognized by magic bytes but not supported in this build."""

    def __init__(self, container: str, detail: str = "") -> None:
        self.container = container
        super().__init__(f"container {container!r} recognized but unsupported. {detail}".strip())


class AdapterError(IngestError):
    """An adapter could not parse the file."""


class HeaderNotFound(AdapterError):
    """No confident header row could be located."""


class ValidationError(IngestError):
    """A synthesized adapter failed held-out validation."""


class SynthesisError(IngestError):
    """Adapter synthesis exhausted its retry budget."""
