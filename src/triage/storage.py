from collections.abc import AsyncIterator
from typing import Protocol
from uuid import UUID

from triage.records import DecisionRecord, Group


class StateConflict(RuntimeError):
    """A competing worker committed state; retry from a new read."""


class StateStore(Protocol):
    async def save_reconciliation(self, day: str, counts: dict[str, int]) -> None: ...

    async def get(self, identity: UUID, day: str) -> DecisionRecord | None: ...

    async def insert(self, record: DecisionRecord) -> DecisionRecord: ...

    async def update(self, record: DecisionRecord) -> DecisionRecord: ...

    def records(
        self, day: str | None = None, *, group_id: UUID | None = None, limit: int | None = None
    ) -> AsyncIterator[DecisionRecord]: ...

    async def group(self, fingerprint: str) -> Group | None: ...

    async def open_group(self, group: Group, prior: Group | None) -> None: ...
