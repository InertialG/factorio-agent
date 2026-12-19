"""Our own objects as JSON and back (plan-phase14 §3.1): dataclasses, enums, tuples,
sets, fractions and dicts with non-string keys, tagged so that ``decode(encode(x)) ==
x``. Only classes of this package are named, and only those are rebuilt. Placements,
the bulk of a site, get a short form."""

from __future__ import annotations

import dataclasses
import enum
import importlib
from fractions import Fraction
from typing import Any

from fgen.geom.vec import Direction, Vec2
from fgen.layout.model import Placement

PACKAGE = "fgen."


class NotEncodable(TypeError):
    pass


def _ref(cls: type) -> str:
    if not cls.__module__.startswith(PACKAGE) or "<locals>" in cls.__qualname__:
        raise NotEncodable(f"{cls.__module__}.{cls.__qualname__}")
    return f"{cls.__module__}:{cls.__qualname__}"


def _cls(ref: str) -> Any:
    mod, _, qual = ref.partition(":")
    if not mod.startswith(PACKAGE):
        raise ValueError(f"not a class of this package: {ref}")
    obj: Any = importlib.import_module(mod)
    for part in qual.split("."):
        obj = getattr(obj, part)
    return obj


def encode(x: Any) -> Any:
    if x is None or isinstance(x, bool | str):
        return x
    if isinstance(x, enum.Enum):
        return {"$e": _ref(type(x)), "v": x.value}
    if isinstance(x, int | float):
        return x
    if isinstance(x, Placement):
        p = [x.name, x.position.x, x.position.y, int(x.direction)]
        return {"$p": [*p, encode(x.extra)] if x.extra else p}
    if isinstance(x, Fraction):
        return {"$f": [x.numerator, x.denominator]}
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        out: dict[str, Any] = {"$": _ref(type(x))}
        for f in dataclasses.fields(x):
            if f.init:
                out[f.name] = encode(getattr(x, f.name))
        return out
    if isinstance(x, tuple) and hasattr(x, "_fields"):
        return {"$n": _ref(type(x)), "v": [encode(v) for v in x]}
    if isinstance(x, tuple):
        return {"$t": [encode(v) for v in x]}
    if isinstance(x, list):
        return [encode(v) for v in x]
    if isinstance(x, set | frozenset):
        vs = [encode(v) for v in x]
        tag = "$fs" if isinstance(x, frozenset) else "$s"
        return {tag: sorted(vs, key=repr)}
    if isinstance(x, dict):
        if all(isinstance(k, str) and not k.startswith("$") for k in x):
            return {k: encode(v) for k, v in x.items()}
        return {"$d": [[encode(k), encode(v)] for k, v in x.items()]}
    raise NotEncodable(type(x).__name__)


def decode(x: Any) -> Any:
    if isinstance(x, list):
        return [decode(v) for v in x]
    if not isinstance(x, dict):
        return x
    if "$p" in x:
        p = x["$p"]
        extra = decode(p[4]) if len(p) > 4 else {}
        return Placement(p[0], Vec2(p[1], p[2]), Direction(p[3]), extra)
    if "$e" in x:
        return _cls(x["$e"])(x["v"])
    if "$f" in x:
        return Fraction(*x["$f"])
    if "$n" in x:
        return _cls(x["$n"])(*[decode(v) for v in x["v"]])
    if "$t" in x:
        return tuple(decode(v) for v in x["$t"])
    if "$s" in x:
        return {decode(v) for v in x["$s"]}
    if "$fs" in x:
        return frozenset(decode(v) for v in x["$fs"])
    if "$d" in x:
        return {_hashable(decode(k)): decode(v) for k, v in x["$d"]}
    if "$" in x:
        cls = _cls(x["$"])
        return cls(**{k: decode(v) for k, v in x.items() if k != "$"})
    return {k: decode(v) for k, v in x.items()}


def _hashable(k: Any) -> Any:
    return tuple(k) if isinstance(k, list) else k


def scrub(x: Any) -> Any:
    """``x`` with whatever cannot be encoded (callables, foreign objects) dropped from
    dicts and replaced by None elsewhere: for free-form ``meta``."""
    try:
        encode(x)
        return x
    except NotEncodable:
        pass
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            try:
                encode(k)
            except NotEncodable:
                continue
            w = scrub(v)
            if w is not None or v is None:
                out[k] = w
        return out
    if isinstance(x, list):
        return [scrub(v) for v in x]
    if isinstance(x, tuple) and not hasattr(x, "_fields"):
        return tuple(scrub(v) for v in x)
    return None
