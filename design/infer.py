from __future__ import annotations

import re

import pandas as pd

from contracts import Column, Decision, Design, Replication

_WELL_ID = re.compile(r"^(?P<subject>.+)-W(?P<technical>\d+)$", re.IGNORECASE)


def _levels(frame: pd.DataFrame, name: str) -> list[str]:
    return list(dict.fromkeys(frame[name].dropna().astype(str).unique().tolist()))


def _technical_replication(
    frame: pd.DataFrame,
    columns: list[Column],
    subject_col: str | None,
    factors: dict[str, list[str]],
    time_col: str | None,
) -> tuple[str | None, str | None]:
    explicit = next((item.name for item in columns if item.role == "replicate"), None)
    if explicit and explicit in frame:
        return explicit, subject_col

    well_col = next((item.name for item in columns if item.role == "well"), None)
    if well_col and well_col in frame:
        matches = frame[well_col].astype(str).str.extract(_WELL_ID)
        if matches["subject"].notna().any():
            keys = [matches["subject"], *[frame[name] for name in factors]]
            if time_col:
                keys.append(frame[time_col])
            groups = pd.concat(keys, axis=1)
            groups.columns = [f"key_{index}" for index in range(len(keys))]
            counts = groups.groupby(groups.columns.tolist(), dropna=False).size()
            if (counts > 1).any():
                return well_col, subject_col or well_col
        if subject_col and subject_col in frame:
            keys = [frame[subject_col], *[frame[name] for name in factors]]
            if time_col:
                keys.append(frame[time_col])
            groups = pd.concat(keys, axis=1)
            groups.columns = [f"key_{index}" for index in range(len(keys))]
            counts = groups.groupby(groups.columns.tolist(), dropna=False).size()
            if (counts > 1).any():
                return well_col, subject_col
    return None, subject_col


def paired_factor(frame: pd.DataFrame, factors: dict[str, list[str]], subject_col: str | None) -> str | None:
    if subject_col is None or subject_col not in frame:
        return None
    candidates = []
    for name, levels in factors.items():
        if len(levels) != 2:
            continue
        counts = frame.groupby(subject_col, dropna=False)[name].nunique()
        if not counts.eq(2).all():
            continue
        normalized = name.casefold()
        score = 0
        if normalized in {"condition", "timepoint", "time", "treatment", "arm"}:
            score += 4
        elif normalized in {"group", "phase"}:
            score += 2
        elif normalized == "target":
            score -= 4
        if {level.casefold() for level in levels} == {"before", "after"}:
            score += 5
        candidates.append((score, name))
    return max(candidates)[1] if candidates else None


def infer_design(
    frame: pd.DataFrame, columns: list[Column], signal: str
) -> Design:
    if signal not in frame:
        raise ValueError(f"Signal column {signal!r} is absent from the table")
    usable = frame.dropna(subset=[signal])
    if usable.empty:
        raise ValueError("No non-missing signal values are available")

    by_name = {item.name: item for item in columns}
    time_col = next((item.name for item in columns if item.role == "time"), None)
    dose_col = next((item.name for item in columns if item.role == "dose"), None)
    blocking = next((item.name for item in columns if item.role == "block"), None)
    subject_col = next((item.name for item in columns if item.role == "sample"), None)
    factors = {
        item.name: _levels(usable, item.name)
        for item in columns
        if item.role == "factor" and item.name in usable
    }

    condition_factor = paired_factor(usable, factors, subject_col)
    pairing = condition_factor is not None
    if condition_factor:
        factors = {condition_factor: factors[condition_factor], **{name: levels for name, levels in factors.items() if name != condition_factor}}
    if subject_col and time_col and not pairing:
        counts = usable.groupby(subject_col, dropna=False)[time_col].nunique()
        pairing = bool((counts > 1).any())

    technical_col, replication_subject = _technical_replication(
        usable, columns, subject_col, factors, time_col
    )
    if technical_col:
        if technical_col == replication_subject:
            subjects = (
                usable[technical_col]
                .astype(str)
                .str.extract(_WELL_ID, expand=False)["subject"]
                .fillna(usable[technical_col].astype(str))
            )
        else:
            subjects = usable[replication_subject] if replication_subject else usable[technical_col]
        technical_counts = pd.DataFrame({"subject": subjects, "technical": usable[technical_col]}).groupby("subject")["technical"].nunique()
        replication = Replication(
            level="technical",
            subject_col=replication_subject,
            technical_col=technical_col,
            n_bio=int(subjects.nunique()),
            n_tech=int(technical_counts.max()),
            nesting=f"{replication_subject or 'subject'} > {technical_col}",
        )
    else:
        replication = Replication(
            level="biological",
            subject_col=subject_col,
            technical_col=None,
            n_bio=int(usable[subject_col].nunique()) if subject_col else len(usable),
            n_tech=1,
            nesting=subject_col or "observation",
        )

    if dose_col:
        family = "4pl"
    elif replication.level == "technical":
        family = "mixedlm"
    elif pairing and time_col:
        family = "rm_anova"
    elif pairing and len(factors) > 1:
        family = "mixedlm"
    elif pairing:
        family = "paired_t"
    elif len(factors) >= 2 or (time_col and factors):
        family = "anova2"
    elif sum(map(len, factors.values())) == 2:
        family = "t2"
    else:
        family = "anova"

    decisions = [
        Decision("design", "factors", f"Observed levels: {factors}", min(by_name[name].confidence for name in factors) if factors else 1.0),
        Decision("design", "endpoint", f"signal={signal}; time={time_col}; dose={dose_col}", by_name[signal].confidence),
        Decision("design", "pairing", f"Exact subject IDs repeated across {condition_factor or 'no complete two-level factor'}: {pairing}", 1.0 if subject_col else 0.5),
        Decision("design", "blocking", f"Block column: {blocking}", 1.0 if blocking else 0.5),
        Decision("design", "replication", f"{replication.level}: n_bio={replication.n_bio}, n_tech={replication.n_tech}", 1.0),
        Decision("design", "test_family", family, 1.0),
    ]
    return Design(
        factors=factors,
        response=signal,
        response_unit=by_name[signal].unit,
        time_col=time_col,
        dose_col=dose_col,
        pairing=pairing,
        subject_col=subject_col,
        blocking=blocking,
        replication=replication,
        test_family=family,
        decisions=decisions,
    )
