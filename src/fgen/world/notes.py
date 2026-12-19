"""The planner's notebook: three stores of small entries, one file each, searchable.

- ``world``: ``world/<name>/notes/`` — what was done in this save and how, what this map
  is like, what went wrong here. Written by the planning agent, true only for that world.
- ``general``: ``config/planner-notes/`` — lessons that hold on any save. The planner
  proposes (``status: proposed``); the outer agent accepts or rejects. A search shows
  accepted entries unless asked otherwise.
- ``scaffold``: ``docs/scaffold-requests/`` — what the planner would change in the
  scaffold it works through (a misleading error, a missing knob, a capability). Not a
  request item: nothing is judged in the round, the outer agent and the owner pick
  them up between rounds and write the outcome back (``status``, ``resolution``).

An entry is a text file ``NNN[-slug].md``: a header of ``key: value`` lines between two
``---`` lines, then free text. ``kind``, ``title`` and ``status`` are required; ``topics``
and ``requests`` are comma separated; any other key is kept as written. No game, no
server, no ledger line: a note changes nothing in the world.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from fgen.world.state import World, WorldError, utc_now

REPO = Path(__file__).resolve().parents[3]
LISTS = ("topics", "requests")
ORDER = ("kind", "title", "status", "topics", "requests", "by", "utc")


@dataclass(frozen=True)
class Store:
    name: str
    path: Path
    kinds: tuple[str, ...]
    statuses: tuple[str, ...]  # the first is what a new entry gets
    shown: tuple[str, ...]  # statuses a search lists by default


@dataclass
class Note:
    store: str
    id: str
    path: Path
    head: dict[str, str] = field(default_factory=dict)
    body: str = ""

    def items(self, key: str) -> list[str]:
        return [x.strip() for x in self.head.get(key, "").split(",") if x.strip()]

    def text(self) -> str:
        keys = [k for k in ORDER if k in self.head] + sorted(set(self.head) - set(ORDER))
        lines = [f"{k}: {self.head[k]}" for k in keys]
        return "---\n" + "\n".join(lines) + "\n---\n\n" + self.body.strip() + "\n"

    def line(self) -> str:
        h = self.head
        tags = f"  [{h['topics']}]" if h.get("topics") else ""
        return f"{self.store}/{self.id}\t{h['kind']}\t{h['status']}\t{h['title']}{tags}"


def world_store(w: World) -> Store:
    return Store(
        "world",
        w.path / "notes",
        kinds=("fact", "action", "lesson"),
        statuses=("current", "superseded"),
        shown=("current",),
    )


def general_store() -> Store:
    env = os.environ.get("FGEN_PLANNER_NOTES")
    return Store(
        "general",
        Path(env) if env else REPO / "config" / "planner-notes",
        kinds=("lesson", "method"),
        statuses=("proposed", "accepted", "rejected"),
        shown=("accepted",),
    )


def scaffold_store() -> Store:
    env = os.environ.get("FGEN_SCAFFOLD_REQUESTS")
    return Store(
        "scaffold",
        Path(env) if env else REPO / "docs" / "scaffold-requests",
        kinds=("bug", "capability", "ergonomics"),
        statuses=("open", "done", "declined", "deferred"),
        shown=("open", "deferred"),
    )


def parse(store: Store, path: Path) -> Note:
    text = path.read_text()
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if not m:
        raise WorldError(f"{path}: a note starts with a '---' header block")
    head: dict[str, str] = {}
    for ln in m.group(1).splitlines():
        if not ln.strip():
            continue
        key, sep, val = ln.partition(":")
        if not sep:
            raise WorldError(f"{path}: header line without 'key: value': {ln!r}")
        head[key.strip()] = val.strip()
    note = Note(store.name, path.stem, path, head, m.group(2).strip())
    check(store, note)
    return note


def check(store: Store, note: Note) -> None:
    for key in ("kind", "title", "status"):
        if not note.head.get(key):
            raise WorldError(f"{note.path}: missing '{key}'")
    if note.head["kind"] not in store.kinds:
        raise WorldError(f"{note.path}: kind is one of {', '.join(store.kinds)}")
    if note.head["status"] not in store.statuses:
        raise WorldError(f"{note.path}: status is one of {', '.join(store.statuses)}")
    for r in note.items("requests"):
        if not r.isdigit():
            raise WorldError(f"{note.path}: requests are numbers, got {r!r}")


def load(store: Store) -> list[Note]:
    if not store.path.is_dir():
        return []
    return [parse(store, p) for p in sorted(store.path.glob("[0-9]*.md"))]


def find(stores: list[Store], ref: str) -> tuple[Store, Note]:
    """``ref`` is ``store/id``, ``id`` or the number alone (when one store is given)."""
    name, _, key = ref.rpartition("/")
    hits = [
        (s, n)
        for s in stores
        if not name or s.name == name
        for n in load(s)
        if n.id == key or n.id.split("-")[0] == key.zfill(3)
    ]
    if len(hits) != 1:
        what = "no note" if not hits else f"{len(hits)} notes"
        raise WorldError(f"{what} match {ref!r} (give store/id)")
    return hits[0]


def search(
    stores: list[Store],
    words: list[str] | None = None,
    *,
    kind: str | None = None,
    topic: str | None = None,
    request: int | None = None,
    status: str | None = None,
) -> list[Note]:
    """Entries holding every word (case-insensitive, anywhere in header or text) and
    matching the field filters. ``status`` ``all`` lifts the store's default filter."""
    out = []
    for s in stores:
        for n in load(s):
            st = n.head["status"]
            if status not in (None, "all") and st != status:
                continue
            if status is None and st not in s.shown:
                continue
            if kind and n.head["kind"] != kind:
                continue
            if topic and topic not in n.items("topics"):
                continue
            if request is not None and str(request) not in {
                r.lstrip("0") for r in n.items("requests")
            }:
                continue
            hay = n.text().lower()
            if all(w.lower() in hay for w in words or []):
                out.append(n)
    return out


def add(
    store: Store,
    *,
    kind: str,
    title: str,
    body: str,
    topics: list[str] | None = None,
    requests: list[int] | None = None,
    by: str = "planner",
    slug: str | None = None,
    extra: dict[str, str] | None = None,
) -> Note:
    store.path.mkdir(parents=True, exist_ok=True)
    nums = [int(p.name[:3]) for p in store.path.glob("[0-9][0-9][0-9]*.md")]
    num = max(nums, default=0) + 1
    if slug and not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise WorldError("slug: lower-case letters, digits and dashes")
    nid = f"{num:03d}-{slug}" if slug else f"{num:03d}"
    head = {"kind": kind, "title": " ".join(title.split()), "status": store.statuses[0]}
    if topics:
        head["topics"] = ", ".join(topics)
    if requests:
        head["requests"] = ", ".join(f"{r:03d}" for r in requests)
    head |= {"by": by, "utc": utc_now(), **(extra or {})}
    note = Note(store.name, nid, store.path / f"{nid}.md", head, body)
    if not body.strip():
        raise WorldError("a note needs a body")
    check(store, note)
    note.path.write_text(note.text())
    return note


def update(store: Store, note: Note, **head: str) -> Note:
    """Change header fields (``status``, ``resolution``, ...); the text stays."""
    note.head |= {k: v for k, v in head.items() if v is not None}
    check(store, note)
    note.path.write_text(note.text())
    return note
