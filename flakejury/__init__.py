"""flakejury - the statistical jury for flaky tests.

Zero-dependency, offline verdict engine for test rerun matrices.
See SKILL.md for the agent-facing workflow.
"""

__version__ = "1.0.0"

VERDICT_STABLE = "STABLE"
VERDICT_FLAKY = "FLAKY"
VERDICT_FAILING = "FAILING"
VERDICT_SKIPPED = "SKIPPED"
VERDICT_HUNG_JURY = "HUNG JURY"

__all__ = [
    "__version__",
    "VERDICT_STABLE",
    "VERDICT_FLAKY",
    "VERDICT_FAILING",
    "VERDICT_SKIPPED",
    "VERDICT_HUNG_JURY",
]
