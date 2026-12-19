"""The world directory (plan-phase11 §2): what is committed (the records) and what is
not (the live save, the running server).

``world/<name>/``
  ``world.json``     the world as created: seed, map-gen file, mods, version (committed)
  ``ledger.jsonl``   one line per act of god power, snapshot or reconciliation (committed)
  ``units/*.json``   deployed units in world coordinates: the hypotheses (committed)
  ``nature.json``    the last nature probe, so the next one can say what changed (committed)
  ``server.json``    pid, RCON and game ports, work directory of the running server
  ``save.zip``       the live save (``/server-save`` and ``/quit`` write it)
  ``snapshots/``     copies of the live save for tests and measurements to open
  ``work/``          the server's write directory (config, mods, log, autosaves)
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fgen.geom.vec import Direction, Tile, Vec2
from fgen.layout.model import Layout, Placement

DEFAULT_ROOT = Path(__file__).resolve().parents[3] / "world"


def world_root() -> Path:
    env = os.environ.get("FGEN_WORLD_DIR")
    return Path(env).expanduser() if env else DEFAULT_ROOT


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


# ---- records -----------------------------------------------------------------------------


@dataclass
class UnitRecord:
    """A deployed unit as recorded: its placements in **world** coordinates (what should
    be on the map), where it came from and anything the deployer wants to keep (ports,
    contracts, blueprint sha) in ``meta``."""

    name: str
    family: str
    placements: list[Placement]
    meta: dict[str, Any] = field(default_factory=dict)
    deployed: str = ""  # UTC time of deployment
    tick: int | None = None

    @property
    def layout(self) -> Layout:
        return Layout(self.placements)

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "family": self.family,
            "deployed": self.deployed,
            "tick": self.tick,
            "placements": [
                {
                    "name": p.name,
                    "position": [p.position.x, p.position.y],
                    "direction": int(p.direction),
                    **({"extra": p.extra} if p.extra else {}),
                }
                for p in self.placements
            ],
            "meta": self.meta,
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> UnitRecord:
        return cls(
            name=d["name"],
            family=d.get("family", ""),
            placements=[
                Placement(
                    p["name"],
                    Vec2(float(p["position"][0]), float(p["position"][1])),
                    Direction(int(p.get("direction", 0))),
                    dict(p.get("extra") or {}),
                )
                for p in d.get("placements", [])
            ],
            meta=dict(d.get("meta") or {}),
            deployed=d.get("deployed", ""),
            tick=d.get("tick"),
        )


def record_from_layout(
    name: str, family: str, layout: Layout, origin: Tile, **meta: Any
) -> UnitRecord:
    """A record of ``layout`` (unit coordinates) placed at ``origin``."""
    ps = [
        Placement(
            p.name,
            Vec2(p.position.x + origin.x, p.position.y + origin.y),
            p.direction,
            dict(p.extra),
        )
        for p in layout.placements
    ]
    return UnitRecord(name, family, ps, meta=dict(meta), deployed=utc_now())


# ---- the directory ---------------------------------------------------------------------------


class WorldError(RuntimeError):
    pass


class World:
    def __init__(self, name: str, root: Path | None = None) -> None:
        if not name or "/" in name or name.startswith("."):
            raise WorldError(f"bad world name {name!r}")
        self.name = name
        self.path = (root or world_root()) / name
        self.extra: dict[str, Any] = {}  # merged into every ledger line (e.g. the request id)
        # plan-phase17 §2: who is acting -- god lines written while a player's request runs
        # say ``by: player``, not the default ``outer``
        self.acting: str | None = None

    def __repr__(self) -> str:
        return f"World({self.name!r} at {self.path})"

    # paths
    @property
    def world_json(self) -> Path:
        return self.path / "world.json"

    @property
    def server_json(self) -> Path:
        return self.path / "server.json"

    @property
    def ledger_path(self) -> Path:
        return self.path / "ledger.jsonl"

    @property
    def units_dir(self) -> Path:
        return self.path / "units"

    @property
    def nature_json(self) -> Path:
        return self.path / "nature.json"

    @property
    def save(self) -> Path:
        return self.path / "save.zip"

    @property
    def snapshots(self) -> Path:
        return self.path / "snapshots"

    @property
    def workdir(self) -> Path:
        return self.path / "work"

    @property
    def map_gen_file(self) -> Path:
        return self.path / "map-gen-settings.json"

    def exists(self) -> bool:
        return self.world_json.exists()

    # world.json / server.json
    def read_world(self) -> dict[str, Any]:
        if not self.exists():
            raise WorldError(f"no world {self.name!r} at {self.path}")
        return json.loads(self.world_json.read_text())

    def write_world(self, d: dict[str, Any]) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        self.world_json.write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")

    def read_server(self) -> dict[str, Any] | None:
        if not self.server_json.exists():
            return None
        return json.loads(self.server_json.read_text())

    def write_server(self, d: dict[str, Any] | None) -> None:
        if d is None:
            self.server_json.unlink(missing_ok=True)
            return
        self.server_json.write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")
        os.chmod(self.server_json, 0o600)

    # ledger
    def ledger_append(self, act: str, *, by: str = "outer", **fields: Any) -> dict[str, Any]:
        """Append one line: ``{"utc", "act", "by", ...fields}``. ``by`` is who asked:
        the outer agent (god power) or a planner's request id; a default ``outer`` line
        written while :attr:`acting` is set (a player's request) says that instead."""
        if by == "outer" and self.acting:
            by = self.acting
        entry = {"utc": utc_now(), "act": act, "by": by, **self.extra, **fields}
        self.path.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a") as fh:
            fh.write(json.dumps(entry, sort_keys=True, default=str) + "\n")
        return entry

    def ledger(self) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        return [json.loads(ln) for ln in self.ledger_path.read_text().splitlines() if ln.strip()]

    # records
    def records(self) -> list[UnitRecord]:
        if not self.units_dir.exists():
            return []
        return [
            UnitRecord.from_json(json.loads(p.read_text()))
            for p in sorted(self.units_dir.glob("*.json"))
        ]

    def write_record(self, rec: UnitRecord) -> Path:
        self.units_dir.mkdir(parents=True, exist_ok=True)
        p = self.units_dir / f"{rec.name}.json"
        p.write_text(json.dumps(rec.to_json(), indent=1, sort_keys=True) + "\n")
        return p

    def remove_record(self, name: str) -> bool:
        p = self.units_dir / f"{name}.json"
        if p.exists():
            p.unlink()
            return True
        return False

    # nature
    def read_nature(self) -> dict[str, Any] | None:
        if not self.nature_json.exists():
            return None
        return json.loads(self.nature_json.read_text())

    def write_nature(self, d: dict[str, Any]) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        self.nature_json.write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")


def list_worlds(root: Path | None = None) -> list[World]:
    r = root or world_root()
    if not r.exists():
        return []
    return [World(p.name, r) for p in sorted(r.iterdir()) if (p / "world.json").exists()]
