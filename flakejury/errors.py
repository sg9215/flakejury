"""Shared error types.

InputError covers every rejected input (malformed, oversized, XXE-shaped,
symlinked, duplicated, ambiguous). The CLI turns InputError into a clear
one-line message and exit code 2, and never writes partial reports.
"""


class InputError(Exception):
    """Raised when an input file or CLI value is invalid or unsafe."""
