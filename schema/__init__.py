"""Schema inference layer (P1). Public API used by ingest adapters."""
from __future__ import annotations

from .inference import QUESTION_THRESHOLD, SchemaResult, infer_schema, infer_schema_auto
from .metadata import find_header_row, harvest_metadata
from .roles import WELL_RE, disambiguate_sample_replicate, infer_role
from .typing import coerce_numeric, detect_decimal_comma, infer_dtype, parse_timestamps
from .units import convert, convertible, extract_unit, infer_unit_from_magnitude, normalize_unit

__all__ = [
    "SchemaResult", "infer_schema", "infer_schema_auto", "QUESTION_THRESHOLD",
    "find_header_row", "harvest_metadata",
    "WELL_RE", "infer_role", "disambiguate_sample_replicate",
    "coerce_numeric", "detect_decimal_comma", "infer_dtype", "parse_timestamps",
    "extract_unit", "normalize_unit", "infer_unit_from_magnitude", "convertible", "convert",
]
