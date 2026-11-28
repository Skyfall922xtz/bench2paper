"""Paths for the canonical synthesized adapter and its portable archive."""

from pathlib import Path

EXAMPLE = "unknown_a.txt"
COMPANION = Path("data") / "unknown_b.txt"
HOLDOUT = Path("data") / "unknown_holdout.txt"
ARCHIVED_RECIPE = Path("validated-adapter.yaml")
