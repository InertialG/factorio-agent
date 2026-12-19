"""Site records (plan-phase14 §3.1): a planned station in the library's own form.

Two files per record under ``<library>/plan/``, named by the layout's content hash (the
``blueprint_sha`` of the entities the plan would build):

- ``<sha>.json`` -- for the planning agent: what it makes, the spec it came from, hard
  metrics, every unit's family, bounds and ports, the links, where it failed if it did.
- ``<sha>.site.json.gz`` -- for the algorithms: every placed unit with its interfaces,
  the links, the routes; enough to rebuild the ``Site`` and its ``Connection`` on a
  terrain without solving, placing or routing.

``<library>/plans.jsonl`` lists them, one line each, newest sources appended. A blueprint
string is an export of a record (:func:`blueprint`), never its stored form.
"""

from __future__ import annotations

import datetime
import gzip
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fgen.blueprint import objjson
from fgen.data.schema import GameData
from fgen.layout.model import Layout, PlacedUnit, Unit
from fgen.site.model import Link, Site

FORMAT = 1
PLAN_DIR = "plan"
INDEX = "plans.jsonl"
LEVEL = "structure"  # entities < ports < structure (plan-phase14 §3.1)


class RecordError(ValueError):
    pass


def root() -> Path:
    env = os.environ.get("FGEN_LIBRARY")
    return Path(env) if env else Path(__file__).resolve().parents[3] / "blueprints"


@dataclass
class SiteRecord:
    sha: str
    summary: dict[str, Any]
    units: list[PlacedUnit]
    links: list[Link]
    conn: Any  # route.connect.Connection
    log: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.summary.get("ok"))

    def site(self, terrain: Any) -> Site:
        return Site(terrain, list(self.units), list(self.links))


def layout_of(site: Site, conn: Any, skip: set[str] | frozenset[str] = frozenset()) -> Layout:
    """What the plan builds: every unit but ``skip`` (ends already on the map), then
    the routes -- the order the world's deploy has always used, so the hash is the
    ``blueprint_sha`` of its ledger."""
    ps = [p for u in site.units if u.name not in skip for p in site.world(u.name).layout.placements]
    return Layout(ps + conn.layout.placements)


def sha_of(layout: Layout, gd: GameData, icon: str | None) -> str:
    from fgen.gen.sweep import blueprint_sha

    return blueprint_sha(Unit(layout, meta={"icon": icon} if icon else {}), gd)


def blueprint(rec: SiteRecord, gd: GameData) -> str:
    """The record as a blueprint string (for the game, or to look at in it)."""
    from fgen.blueprint import library

    skip = set(rec.summary.get("external") or [])
    icon = rec.summary.get("product")
    return library.blueprint_string(
        Unit(layout_of(rec.site(None), rec.conn, skip), meta={"icon": icon}), gd
    )


def _plain(x: Any) -> Any:
    """Free-form values as plain JSON for the summary (what does not fit, as text)."""
    try:
        return None if x is None else json.loads(json.dumps(x, default=str))
    except (TypeError, ValueError):
        return None


def build(
    site: Site,
    conn: Any,
    gd: GameData,
    *,
    ok: bool,
    product: str,
    rate: float,
    log: list[dict[str, Any]] | None = None,
    external: set[str] | frozenset[str] = frozenset(),
    ports: dict[str, list[dict[str, Any]]] | None = None,
    **info: Any,
) -> SiteRecord:
    """The record of ``site`` + ``conn``. ``info`` goes into the summary as given
    (spec, world, snapshot, timing, error, failed link, ...)."""
    lay = layout_of(site, conn, external)
    counts: dict[str, int] = {}
    for p in lay.placements:
        counts[p.name] = counts.get(p.name, 0) + 1
    units = {}
    for u in site.units:
        lo, hi = site.world(u.name).layout.bounds(gd)
        units[u.name] = {
            "family": u.unit.meta.get("family"),
            "params": _plain(u.unit.meta.get("params")),
            "bounds": [[lo.x, lo.y], [hi.x, hi.y]],
            "origin": [u.origin.x, u.origin.y],
            "external": u.name in external or None,
            "ports": (ports or {}).get(u.name),
        }
        units[u.name] = {k: v for k, v in units[u.name].items() if v is not None}
    summary = {
        "format": FORMAT,
        "level": LEVEL,
        "ok": ok,
        "product": product,
        "rate": rate,
        "entities": len(lay.placements),
        "entity_counts": dict(sorted(counts.items())),
        "units": units,
        "links": [{"label": ln.label, "src": str(ln.src), "dst": str(ln.dst)} for ln in site.links],
        "routed": [r.link for r in conn.routes],
        "external": sorted(external),
        **{k: v for k, v in info.items() if v is not None},
    }
    sha = sha_of(lay, gd, product)
    summary["sha"] = sha
    clean = [
        PlacedUnit(
            u.name,
            Unit(u.unit.layout, u.unit.interfaces, objjson.scrub(u.unit.meta), u.unit.groups),
            u.origin,
            u.pose,
        )
        for u in site.units
    ]
    return SiteRecord(sha, summary, clean, list(site.links), conn, list(log or []))


def write(rec: SiteRecord, source: dict[str, Any] | None = None, lib: Path | None = None) -> Path:
    """Store the record (files written once per sha) and add ``source`` (who planned
    it, where, when) to its index line. Returns the summary's path."""
    lib = lib or root()
    d = lib / PLAN_DIR
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{rec.sha}.json"
    if not f.exists():
        body = {
            "format": FORMAT,
            "sha": rec.sha,
            "units": rec.units,
            "links": rec.links,
            "conn": rec.conn,
            "log": rec.log,
        }
        raw = json.dumps(objjson.encode(body), separators=(",", ":"), sort_keys=True).encode()
        gz_path = d / f"{rec.sha}.site.json.gz"
        with open(gz_path, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:
            gz.write(raw)
        f.write_text(json.dumps(rec.summary, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    index = lib / INDEX
    lines = (
        [json.loads(x) for x in index.read_text().splitlines() if x.strip()]
        if index.exists()
        else []
    )
    row = next((x for x in lines if x["sha"] == rec.sha), None)
    if row is None:
        s = rec.summary
        row = {
            "sha": rec.sha,
            "ok": s["ok"],
            "product": s["product"],
            "rate": s["rate"],
            "entities": s["entities"],
            "units": len(s["units"]),
            "date": datetime.date.today().isoformat(),
            "sources": [],
        }
        lines.append(row)
    if source and source not in row["sources"]:
        row["sources"].append(source)
    lines.sort(key=lambda x: x["sha"])
    index.write_text(
        "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in lines)
    )
    return f


def find(prefix: str, lib: Path | None = None) -> str:
    d = (lib or root()) / PLAN_DIR
    hits = sorted(p.stem for p in d.glob(f"{prefix}*.json") if not p.name.endswith(".site.json"))
    if len(hits) != 1:
        what = "no site record" if not hits else f"{len(hits)} site records"
        raise RecordError(f"{what} match {prefix!r} in {d}")
    return hits[0]


def summary(prefix: str, lib: Path | None = None) -> dict[str, Any]:
    lib = lib or root()
    return json.loads((lib / PLAN_DIR / f"{find(prefix, lib)}.json").read_text())


def load(prefix: str, lib: Path | None = None) -> SiteRecord:
    lib = lib or root()
    sha = find(prefix, lib)
    with gzip.open(lib / PLAN_DIR / f"{sha}.site.json.gz", "rb") as fh:
        body = objjson.decode(json.loads(fh.read()))
    if body.get("format") != FORMAT:
        raise RecordError(
            f"site record {sha}: format {body.get('format')}, this code reads {FORMAT}"
        )
    return SiteRecord(
        sha, summary(sha, lib), body["units"], body["links"], body["conn"], body["log"]
    )


def listing(lib: Path | None = None) -> list[dict[str, Any]]:
    index = (lib or root()) / INDEX
    if not index.exists():
        return []
    return [json.loads(x) for x in index.read_text().splitlines() if x.strip()]
