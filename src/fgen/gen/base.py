"""Generator protocol and the ``Infeasible`` contract (plan §4.5)."""

from __future__ import annotations

from typing import Any, Protocol, TypeVar

from fgen.data.schema import GameData
from fgen.layout.model import Unit
from fgen.layout.validate import Violation

P = TypeVar("P", contravariant=True)


class Infeasible(Exception):
    """The parameters cannot produce a valid unit.

    ``suggestions`` are concrete parameter changes, e.g. ``"sides=2"``; ``changes``
    optionally holds the same changes as dicts (``{"sides": 2}``) for programmatic use.
    """

    def __init__(
        self,
        reason: str,
        suggestions: list[str] | None = None,
        changes: list[dict[str, Any]] | None = None,
    ) -> None:
        self.reason = reason
        self.suggestions = list(suggestions or [])
        self.changes = list(changes or [])
        msg = reason if not self.suggestions else f"{reason} (try: {'; '.join(self.suggestions)})"
        super().__init__(msg)


class Generator(Protocol[P]):
    family: str

    def generate(self, params: P, gd: GameData) -> Unit: ...

    def invariants(self, unit: Unit, gd: GameData) -> list[Violation]: ...


# plan-phase9 F2: markers a reason carries when a task-level constraint (a member field:
# an area budget, a machine cap, an allowed-entity list, an ore budget) rules a candidate
# out, so a comparison table can tell the kind (``fgen.compare.runner.classify``) without
# guessing from the wording. ``CONSTRAINT``: provably (decided before solving, or the
# minimum is proven); ``OVER_BUDGET``: every period the time box saw breaks the budget,
# but none smaller is proven not to exist.
CONSTRAINT = "task constraint:"
OVER_BUDGET = "over budget:"
