"""
fetch_issues.py - failed downloads that a client recovered from.

Clients keep going when one request fails, so one bad month or series does not
lose the rest. That used to leave a WARN line in the log and nothing else, so a
source could fail every day and still be reported as clean. Clients now also
record() the failure here, and the orchestrator reports it as that source's
error in the same run.
"""

from __future__ import annotations

_ISSUES = []


def record(what, detail):
    """Note one failed download. ``what`` names it, ``detail`` is the error."""
    _ISSUES.append((str(what), str(detail)))


def reset():
    _ISSUES.clear()


def summary():
    """One line covering everything recorded since reset(), or None if clean."""
    if not _ISSUES:
        return None
    what, detail = _ISSUES[0]
    more = f" (+{len(_ISSUES) - 1} more)" if len(_ISSUES) > 1 else ""
    return f"download failed: {what}: {detail}{more}"
