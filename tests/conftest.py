"""Shared pytest configuration: force the Agg backend before any viz import."""

import matplotlib

matplotlib.use("Agg")