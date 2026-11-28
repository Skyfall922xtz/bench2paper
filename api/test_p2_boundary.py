"""Exercise the P4 seam using controlled P2 callables, without numerical substitutes."""

from dataclasses import replace
from types import ModuleType

import pytest

from contracts import Column, Decision, Design, Ingest, Replication, Stats
from pipeline import p2_boundary
from pipeline.p2_boundary import P2Error, P2Stages, P2Unavailable


def _ingest() -> Ingest:
    return Ingest("table.csv", "1" * 64, "csv", "test", 1.0, {}, [], [{"sample": "A", "signal": 1.2}])


def _design() -> Design:
    return Design(
        {"Arm": ["Control", "Treatment"]}, "signal", None, None, None, False, "sample", None,
        Replication("biological", "sample", None, 4, 0), "t2",
        [Decision("design", "Factor selected", "Supplied by test P2.", 0.9)],
    )


def _stats() -> Stats:
    return Stats(
        test="Welch t-test", statistic=1.25, df=(2.0,), p=0.25, p_adj=None, correction=None,
        effect_name="Cohen's d", effect_size=0.5, ci=(-1.0, 2.0), assumptions={"normality": True}, n_used=4,
    )


def test_dispatches_p2_sequentially_with_original_objects_and_config(monkeypatch) -> None:
    design_module = ModuleType("p2_test_design")
    stats_module = ModuleType("p2_test_stats")
    ingest, design, stats = _ingest(), _design(), _stats()
    config = {"target": "Ref", "BENCH2PAPER_P2_STATS": "client data, never an import reference"}
    calls = []

    def infer(data, options):
        assert data is ingest and options is config
        calls.append("design")
        return design

    def analyze(data, selected_design, options):
        assert data is ingest and selected_design is design and options is config
        calls.append("stats")
        return stats

    design_module.infer = infer
    stats_module.analyze = analyze
    modules = {design_module.__name__: design_module, stats_module.__name__: stats_module}
    imported = []

    def importer(name):
        imported.append(name)
        return modules[name]

    monkeypatch.setattr(p2_boundary, "import_module", importer)
    monkeypatch.setenv("BENCH2PAPER_P2_DESIGN", "p2_test_design:infer")
    monkeypatch.setenv("BENCH2PAPER_P2_STATS", "p2_test_stats:analyze")
    stages = P2Stages.from_env()
    assert imported == []
    assert stages.infer(ingest, config) is design
    assert imported == ["p2_test_design"]
    assert stages.analyze(ingest, design, config) is stats
    assert imported == ["p2_test_design", "p2_test_stats"]
    assert calls == ["design", "stats"]


def test_missing_stage_is_visible_and_does_not_fall_back(monkeypatch) -> None:
    imports = []

    def importer(name):
        imports.append(name)
        raise ModuleNotFoundError(name="p2_test_missing")

    monkeypatch.setattr(p2_boundary, "import_module", importer)
    stages = P2Stages(design_reference="p2_test_missing.infer:run")
    with pytest.raises(P2Unavailable, match="implementation is absent") as failure:
        stages.infer(_ingest(), {})
    assert failure.value.stage == "design"
    assert failure.value.reference == "p2_test_missing.infer:run"
    assert imports == ["p2_test_missing.infer"]


def test_broken_backend_dependency_is_distinct_from_absent_p2(monkeypatch) -> None:
    def importer(name):
        raise ModuleNotFoundError(name="missing_numeric_dependency")

    monkeypatch.setattr(p2_boundary, "import_module", importer)
    with pytest.raises(P2Error, match="dependency 'missing_numeric_dependency'") as failure:
        P2Stages().analyze(_ingest(), _design(), {})
    assert not isinstance(failure.value, P2Unavailable)
    assert failure.value.stage == "stats"


def test_bad_callable_signature_fails_before_execution(monkeypatch) -> None:
    module = ModuleType("p2_test")
    module.design = lambda: pytest.fail("An incompatible callable was executed")
    monkeypatch.setattr(p2_boundary, "import_module", lambda _: module)

    with pytest.raises(P2Error, match=r"accept \(ingest, config\)"):
        P2Stages(design_reference="p2_test:design").infer(_ingest(), {})


@pytest.mark.parametrize(
    ("output", "message"),
    [
        ({"p": 0.25}, "return canonical Stats"),
        (replace(_stats(), p=2.0), "probabilities must be between zero and one"),
        (replace(_stats(), effect_size=float("nan")), "non-finite numbers"),
        (replace(_stats(), groups=[{"label": "raw dictionary"}]), "canonical GroupSummary"),
    ],
)
def test_rejects_noncanonical_or_nonserializable_outputs(monkeypatch, output, message) -> None:
    module = ModuleType("p2_test")
    module.stats = lambda ingest, design, config: output
    monkeypatch.setattr(p2_boundary, "import_module", lambda _: module)
    with pytest.raises(P2Error, match=message):
        P2Stages(stats_reference="p2_test:stats").analyze(_ingest(), _design(), {})


def test_does_not_conceal_analysis_input_errors(monkeypatch) -> None:
    module = ModuleType("p2_test")

    def stats(ingest, design, config):
        raise ValueError("P2 requires complete paired IDs")

    module.stats = stats
    monkeypatch.setattr(p2_boundary, "import_module", lambda _: module)
    with pytest.raises(ValueError, match="requires complete paired IDs") as failure:
        P2Stages(stats_reference="p2_test:stats").analyze(_ingest(), _design(), {})
    assert not isinstance(failure.value, P2Error)


def test_native_p2_receives_records_as_its_declared_dataframe_interface(monkeypatch):
    from pandas import DataFrame

    design_module = ModuleType("design.infer")
    stats_module = ModuleType("stats.selector")
    ingested = replace(_ingest(), columns=[Column("signal", "signal", None, "float64", 1)])
    design = replace(_design(), test_family="mixedlm")
    stats = _stats()

    def infer(frame, columns, signal):
        assert isinstance(frame, DataFrame)
        assert frame.to_dict("records") == ingested.records
        assert columns == ingested.columns and signal == "signal"
        return design

    def pseudoreplication(frame, inferred, signal):
        assert frame.to_dict("records") == ingested.records
        assert inferred is design and signal == "signal"
        return stats

    design_module.infer_design = infer
    stats_module.pseudoreplication_comparison = pseudoreplication
    modules = {design_module.__name__: design_module, stats_module.__name__: stats_module}
    monkeypatch.setattr(p2_boundary, "import_module", modules.__getitem__)
    stages = P2Stages()
    assert stages.infer(ingested, {}) is design
    assert stages.analyze(ingested, design, {}) is stats


def test_published_combined_engine_receives_endpoint_and_returns_both_canonical_results(monkeypatch):
    module = ModuleType("stats.engine")
    source, expected_design, expected_stats = _ingest(), _design(), _stats()

    def analyze_ingest(ingested, endpoint=None):
        assert ingested is source and endpoint == 24
        return expected_design, expected_stats

    module.analyze_ingest = analyze_ingest
    monkeypatch.setattr(p2_boundary, "import_module", lambda name: module)
    stages = P2Stages()
    engine = stages.combined()
    assert engine is analyze_ingest
    assert stages.run_combined(engine, source, {"endpoint": 24}) == (expected_design, expected_stats)
    assert P2Stages(design_reference="external:design").combined() is None



def _multi_signal_ingest():
    return replace(
        _ingest(),
        columns=[Column(name, role, None, "float64", 1) for name, role in (
            ("sample", "sample"), ("signal", "signal"), ("reference", "signal"),
        )],
        records=[{"sample": "A", "signal": 1.2, "reference": 4.1}],
    )


def test_combined_engine_receives_the_selected_signal_and_endpoint():
    source = _multi_signal_ingest()
    expected = replace(_design(), response="reference"), _stats()

    def analyze_ingest(ingested, endpoint=None, signal=None):
        assert ingested is source
        assert (endpoint, signal) == (24, "reference")
        return expected

    assert P2Stages().run_combined(analyze_ingest, source, {"endpoint": 24, "signal": "reference"}) == expected


def test_legacy_combined_engine_gets_a_single_signal_without_mutating_ingest():
    source = _multi_signal_ingest()
    expected = replace(_design(), response="reference"), _stats()

    def analyze_ingest(ingested, endpoint=None):
        assert endpoint == 24
        assert [column.name for column in ingested.columns if column.role == "signal"] == ["reference"]
        assert ingested.records is source.records
        return expected

    assert P2Stages().run_combined(analyze_ingest, source, {"endpoint": 24, "signal": "reference"}) == expected
    assert [column.name for column in source.columns if column.role == "signal"] == ["signal", "reference"]


@pytest.mark.parametrize("signal", ["missing", "sample", 1])
def test_combined_engine_rejects_an_invalid_signal_before_running(signal):
    def analyze_ingest(*args, **kwargs):
        pytest.fail("The engine received an invalid signal")

    with pytest.raises(ValueError, match=r"configured signal must be one of"):
        P2Stages().run_combined(analyze_ingest, _multi_signal_ingest(), {"signal": signal})
