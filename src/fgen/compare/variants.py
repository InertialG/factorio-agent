"""Variant files: which generator, which base parameters, which members to compare.

A variant file is JSON::

    {
      "name": "green-chain",                 // table name: compare/<name>.{jsonl,md}
      "family": "direct-chain",              // a key of fgen.compare.families.registry()
      "base": {"recipe": "logistic-science-pack", "target_rate": 0.5, "time_limit": 60},
      "variants": [                          // explicit members: overrides on base
        {"name": "pinned-4b", "params": {"palette": "given", ...}, "note": "why"}
      ],
      "grid": {"palette": ["full", "given"], "intermediates": ["lane", "auto"]},
      "rank": "compact",                     // compact | cheap | simple | fewest | first | rate
      "library_rerank": false,               // F2: .md compares the library's old solutions
      "asked_by": {"who": "...", "date": "...", "question": "what this set decides"},
      "chosen": {...}                        // written by `fgen compare FILE --choose NAME`
    }

``variants`` and ``grid`` may both be given; the grid's members are named by their
values (``palette=full;intermediates=lane``); a grid value may be ``{"name": n, "value":
v}`` to give a long value (a dict of chain parameters, an answer file) a short name.
Every member is ``family.params(**base, **overrides)`` minus the family's **inputs**
(``terrain``, ``patch``, ``decisions``: files and ids that are not parameters): unknown
fields are an error (a typo would otherwise be a silent default), lists become tuples
where the dataclass field holds a tuple. Nothing here is a coordinate, and nothing here
solves anything.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, fields, is_dataclass
from itertools import product
from pathlib import Path
from typing import Any

from fgen.compare.families import Family, registry

# fewest: a unit preset (E1); rate: the largest predicted product rate (F2)
RANKS = ("compact", "cheap", "simple", "fewest", "first", "rate")


def families() -> dict[str, Family]:
    return registry()


def finite(obj: Any) -> Any:
    """``obj`` with every non-finite float (a key's missing term ranks ``inf``) as
    ``None``: what the variant file and the table write is standard JSON (plan-phase10
    10E). Ranks are always recomputed from the rows, never read from a written key."""
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, dict):
        return {k: finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [finite(v) for v in obj]
    return obj


def dumps(obj: Any, **kw: Any) -> str:
    """:func:`json.dumps` of :func:`finite` ``obj`` (strict: no ``Infinity`` / ``NaN``)."""
    return json.dumps(finite(obj), allow_nan=False, **kw)


@dataclass(frozen=True)
class Variant:
    name: str
    params: dict[str, Any]  # overrides on the set's base
    note: str = ""


@dataclass
class VariantSet:
    name: str
    family: str
    base: dict[str, Any] = field(default_factory=dict)
    variants: list[Variant] = field(default_factory=list)
    grid: dict[str, list[Any]] = field(default_factory=dict)
    rank: str = "compact"
    asked_by: dict[str, Any] = field(default_factory=dict)
    chosen: dict[str, Any] = field(default_factory=dict)
    source: str = ""  # the file it came from (for the table header)
    # plan-phase9 F2: the table's .md compares, per member, the library's earlier
    # solutions of the same question (re-ranked under the member's constraints and the
    # set's rank) with the member's re-solved row
    library_rerank: bool = False

    @classmethod
    def load(cls, path: str | Path) -> VariantSet:
        p = Path(path)
        d = json.loads(p.read_text())
        fam = d.get("family")
        if fam not in families():
            raise ValueError(f"{p}: family must be one of {sorted(families())}, got {fam!r}")
        rank = d.get("rank", "compact")
        lr = d.get("library_rerank", False)
        if not isinstance(lr, bool):
            raise ValueError(f"{p}: library_rerank must be true or false, got {lr!r}")
        if rank not in RANKS:
            raise ValueError(f"{p}: rank must be one of {RANKS}, got {rank!r}")
        variants = []
        for v in d.get("variants") or []:
            if not isinstance(v, dict) or "name" not in v:
                raise ValueError(f"{p}: every variant needs a name, got {v!r}")
            variants.append(Variant(str(v["name"]), dict(v.get("params") or {}), v.get("note", "")))
        grid = {k: list(vs) for k, vs in (d.get("grid") or {}).items()}
        for k, vs in grid.items():
            if not vs:
                raise ValueError(f"{p}: grid axis {k!r} is empty")
        vs = cls(
            name=str(d.get("name") or p.stem),
            family=str(fam),
            base=dict(d.get("base") or {}),
            variants=variants,
            grid=grid,
            rank=rank,
            asked_by=dict(d.get("asked_by") or {}),
            chosen=dict(d.get("chosen") or {}),
            source=str(p),
            library_rerank=lr,
        )
        vs.members()  # validate field names and uniqueness now
        return vs

    def to_json(self) -> dict[str, Any]:
        out = {
            "name": self.name,
            "family": self.family,
            "base": dict(self.base),
            "variants": [
                {"name": v.name, "params": dict(v.params), **({"note": v.note} if v.note else {})}
                for v in self.variants
            ],
            "grid": {k: list(v) for k, v in self.grid.items()},
            "rank": self.rank,
            "asked_by": dict(self.asked_by),
        }
        if self.library_rerank:
            out["library_rerank"] = True
        if self.chosen:
            out["chosen"] = dict(self.chosen)
        return out

    def save(self, path: str | Path | None = None) -> Path:
        """Write the file back (``--choose`` adds ``chosen``)."""
        p = Path(path or self.source)
        p.write_text(dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n")
        return p

    # -- expansion ----------------------------------------------------------------------
    def members(self) -> list[Member]:
        """Every member with its typed parameters: the explicit variants, then the grid."""
        fam = families()[self.family]
        out: list[Member] = []
        for v in self.variants:
            out.append(_member(fam, v.name, self.base, v.params, v.note))
        if self.grid:
            keys = sorted(self.grid)
            for combo in product(*(self.grid[k] for k in keys)):
                over = {k: _value(c) for k, c in zip(keys, combo, strict=True)}
                name = ";".join(f"{k}={_label(c)}" for k, c in zip(keys, combo, strict=True))
                out.append(_member(fam, name, self.base, over, ""))
        names = [m.name for m in out]
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            raise ValueError(f"{self.name}: duplicate variant names {dup}")
        if not out:
            raise ValueError(f"{self.name}: no variants (give `variants` and/or `grid`)")
        return out


@dataclass(frozen=True)
class Member:
    name: str
    params: Any  # the family's parameter dataclass
    overrides: dict[str, Any]
    note: str = ""
    inputs: dict[str, Any] = field(default_factory=dict)  # the family's non-parameters


def _member(fam: Family, name: str, base: dict, over: dict, note: str) -> Member:
    values = {**base, **over}
    inputs = {k: values.pop(k) for k in fam.inputs if k in values}
    return Member(name, _typed(fam, values), over, note, inputs)


def _value(v: Any) -> Any:
    return v["value"] if _named(v) else v


def _named(v: Any) -> bool:
    return isinstance(v, dict) and set(v) == {"name", "value"}


def _label(v: Any) -> str:
    if _named(v):
        return str(v["name"])
    return _short(v)


def _typed(fam: Family, values: dict[str, Any]) -> Any:
    cls = fam.params
    assert is_dataclass(cls)
    known = {f.name: f for f in fields(cls)}
    bad = sorted(set(values) - set(known))
    if bad:
        extra = f"; inputs: {list(fam.inputs)}" if fam.inputs else ""
        raise ValueError(f"{fam.name}: unknown parameter(s) {bad}; known: {sorted(known)}{extra}")
    typed: dict[str, Any] = {}
    for k, v in values.items():
        f = known[k]
        default = f.default
        if isinstance(v, list) and (isinstance(default, tuple) or "tuple" in str(f.type)):
            v = tuple(v)
        typed[k] = v
    try:
        obj = cls(**typed)
    except TypeError as exc:  # a required field left out
        raise ValueError(f"{fam.name}: {exc}") from None
    fam.check(obj)  # F2: the constraint fields' values (a wrong type is a file error)
    return obj


def _short(v: Any) -> str:
    if isinstance(v, list | tuple):
        return "+".join(str(x) for x in v) or "none"
    if isinstance(v, dict):
        return json.dumps(v, sort_keys=True, separators=(",", ":"))
    return str(v)


__all__ = ["RANKS", "Family", "Member", "Variant", "VariantSet", "dumps", "families", "finite"]
