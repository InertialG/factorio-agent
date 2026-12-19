"""Wall-clock spans for a planning run (plan-phase14 §3.0): where the time of one
``plan`` goes. Nothing is recorded unless a caller opens :func:`collect`; the spans are
reporting only and never steer a search."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_open: list[list[dict[str, Any]]] = []


@contextmanager
def collect() -> Iterator[list[dict[str, Any]]]:
    """Record the spans closed inside the block, in order: ``{name, s, **fields}``."""
    rows: list[dict[str, Any]] = []
    _open.append(rows)
    try:
        yield rows
    finally:
        _open.remove(rows)


@contextmanager
def span(name: str, **fields: Any) -> Iterator[dict[str, Any]]:
    """Time the block under ``name``; the yielded dict takes more fields (an outcome
    known only at the end). A span that raises is recorded with ``error``."""
    row: dict[str, Any] = {"name": name, **fields}
    t0 = time.monotonic()
    try:
        yield row
    except BaseException as exc:
        row["error"] = type(exc).__name__
        raise
    finally:
        row["s"] = round(time.monotonic() - t0, 3)
        for rows in _open:
            rows.append(row)


def totals(rows: list[dict[str, Any]]) -> dict[str, float]:
    """Seconds per span name, summed (nested spans are counted under their own name
    and inside their parent's)."""
    out: dict[str, float] = {}
    for r in rows:
        out[r["name"]] = round(out.get(r["name"], 0.0) + r["s"], 3)
    return out
