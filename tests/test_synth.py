"""Tier-3 synthesis: propose -> held-out validate -> register -> cache."""
from __future__ import annotations

import os

import pytest

from ingest import ingest_file
from ingest.registry import default_registry
from ingest.synthesizer import synthesize_adapter
from ingest.validator import validate_spec
from ingest.yaml_adapter import YamlAdapter, spec_from_yaml, dump_yaml
from ingest.containers import load_grid
from tests.conftest import DATA

EXAMPLES = [str(DATA / "unknown_a.txt"), str(DATA / "unknown_b.txt")]
HOLDOUT = str(DATA / "unknown_holdout.txt")


def test_synthesize_validates_and_registers():
    reg = default_registry()
    res = synthesize_adapter(EXAMPLES, HOLDOUT, registry=reg)
    assert res.report.passed, res.report.checks
    assert res.source in {"structural", "llm", "cache"}
    assert res.attempts >= 1
    assert os.path.exists(res.yaml_path)
    assert reg.get(res.adapter_id) is not None
    # The synthesized adapter now owns the format and parses it correctly.
    ing = ingest_file(DATA / "unknown_a.txt", registry=reg)
    assert ing.adapter_id == res.adapter_id
    assert ing.row_count == 36
    assert {c.name: c.role for c in ing.columns} == {"well": "well", "conc_uM": "dose", "signal_au": "signal"}


def test_synthesis_cache_hit_on_rerun():
    reg = default_registry()
    first = synthesize_adapter(EXAMPLES, HOLDOUT, registry=reg)
    second = synthesize_adapter(EXAMPLES, HOLDOUT, registry=reg)
    assert second.source == "cache"
    assert second.adapter_id == first.adapter_id


def test_validator_rejects_bad_header_row():
    bad = {
        "adapter": "bad_v1", "container": "csv", "skip_rows": 5, "header_row": 99,
        "decimal": ".", "columns": {"well": {"role": "well", "unit": None},
                                     "signal_au": {"role": "signal", "unit": "dimensionless"}},
    }
    report = validate_spec(bad, EXAMPLES, HOLDOUT)
    assert report.passed is False


def test_yaml_roundtrip():
    spec = {"adapter": "rt_v1", "container": "csv", "skip_rows": 5, "header_row": 5,
            "decimal": ".", "columns": {"well": {"role": "well", "unit": None}}}
    text = dump_yaml(spec)
    assert spec_from_yaml(text) == spec


def test_holdout_parses_with_synthesized_spec():
    reg = default_registry()
    res = synthesize_adapter(EXAMPLES, HOLDOUT, registry=reg)
    adapter = YamlAdapter(res.spec)
    ing = adapter.parse(load_grid(HOLDOUT), HOLDOUT, "deadbeef")
    assert ing.row_count == 36


def test_holdout_isolation_rejects_non_distinct_inputs():
    from ingest.errors import SynthesisError

    # fewer than two distinct examples
    with pytest.raises(SynthesisError):
        synthesize_adapter([str(DATA / "unknown_a.txt"), str(DATA / "unknown_a.txt")], HOLDOUT)
    # holdout identical (by path/content) to an example
    with pytest.raises(SynthesisError):
        synthesize_adapter(EXAMPLES, str(DATA / "unknown_a.txt"))
