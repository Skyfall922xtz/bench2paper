from __future__ import annotations

import numpy as np
import pandas as pd


def synthetic_pseudoreplication_fixture(seed: int = 21) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    subject_effect = {f"M{index + 1}": float(rng.normal(0, 0.30)) for index in range(6)}
    rows = []
    for index, subject in enumerate(subject_effect):
        for replicate in range(4):
            rows.append(
                {
                    "Sample": subject,
                    "Well": f"{subject}-W{replicate + 1}",
                    "Arm": "Vehicle" if index < 3 else "Drug",
                    "Abs 450": 0.72
                    + subject_effect[subject]
                    + (0.42 if index >= 3 else 0.0)
                    + float(rng.normal(0, 0.04)),
                }
            )
    return pd.DataFrame(rows)
