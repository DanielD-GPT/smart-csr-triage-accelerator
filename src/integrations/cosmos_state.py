from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from azure.core import MatchConditions
from azure.cosmos.aio import ContainerProxy, DatabaseProxy
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from triage.records import DecisionRecord, Group
from triage.storage import StateConflict


async def _read(store: ContainerProxy, identity: str, partition: str) -> dict[str, Any] | None:
    try:
        return await store.read_item(identity, partition_key=partition)
    except CosmosResourceNotFoundError:
        return None


def _record(body: dict[str, Any]) -> DecisionRecord:
    return DecisionRecord.model_validate_json(body["payload"])


def _decision_body(record: DecisionRecord) -> dict[str, Any]:
    return {
        "id": str(record.item.item_id),
        "received_date": record.received_date,
        "group_id": str(record.group_id) if record.group_id else None,
        "revision": record.revision,
        "received_at": record.item.received_utc.isoformat(),
        "payload": record.model_dump_json(),
    }


class CosmosState:
    def __init__(self, database: DatabaseProxy) -> None:
        self.decisions = database.get_container_client("decisions")
        self.groups = database.get_container_client("groups")
        self.reconciliation = database.get_container_client("reconciliation")

    async def save_reconciliation(self, day: str, counts: dict[str, int]) -> None:
        await self.reconciliation.upsert_item(
            {
                "id": day,
                "received_date": day,
                "outcomes": counts,
                "human_verified": False,
            }
        )

    async def get(self, identity: UUID, day: str) -> DecisionRecord | None:
        result = await _read(self.decisions, str(identity), day)
        return _record(result) if result else None

    async def insert(self, record: DecisionRecord) -> DecisionRecord:
        try:
            return _record(await self.decisions.create_item(_decision_body(record)))
        except CosmosResourceExistsError:
            existing = await self.get(record.item.item_id, record.received_date)
            if existing is None:
                raise StateConflict("Existing decision could not be read") from None
            return existing

    async def update(self, record: DecisionRecord) -> DecisionRecord:
        body = _decision_body(record)
        old = await _read(self.decisions, body["id"], body["received_date"])
        if old is None or old["revision"] != record.revision - 1:
            raise StateConflict("Decision revision changed")
        try:
            return _record(
                await self.decisions.replace_item(
                    old,
                    body,
                    etag=old["_etag"],
                    match_condition=MatchConditions.IfNotModified,
                )
            )
        except CosmosAccessConditionFailedError:
            raise StateConflict("Decision changed") from None

    async def records(
        self, day: str | None = None, *, group_id: UUID | None = None, limit: int | None = None
    ) -> AsyncIterator[DecisionRecord]:
        parameters: list[dict[str, Any]] = [
            {"name": "@day", "value": day},
            {"name": "@group", "value": str(group_id) if group_id else None},
        ]
        query = (
            "SELECT c.payload FROM c WHERE (IS_NULL(@day) OR c.received_date=@day) "
            "AND (IS_NULL(@group) OR c.group_id=@group) ORDER BY c.received_at DESC"
        )
        count = 0
        # VERIFY: Exercise partitioned and cross-partition reads in the deployed Cosmos account.
        async for result in self.decisions.query_items(
            query=query, parameters=parameters, partition_key=day
        ):
            if limit is not None and count >= limit:
                break
            yield _record(result)
            count += 1

    async def group(self, fingerprint: str) -> Group | None:
        body = await _read(self.groups, fingerprint, fingerprint)
        return Group.model_validate_json(body["payload"]) if body else None

    async def open_group(self, group: Group, prior: Group | None) -> None:
        body = {
            "id": group.fingerprint,
            "fingerprint": group.fingerprint,
            "leader": str(group.leader),
            "ttl": group.ttl,
            "payload": group.model_dump_json(),
        }
        try:
            if prior is None:
                await self.groups.create_item(body)
            else:
                old = await _read(self.groups, group.fingerprint, group.fingerprint)
                if old is None or old["leader"] != str(prior.leader):
                    raise StateConflict("Group changed")
                await self.groups.replace_item(
                    old,
                    body,
                    etag=old["_etag"],
                    match_condition=MatchConditions.IfNotModified,
                )
        except (CosmosAccessConditionFailedError, CosmosResourceExistsError):
            raise StateConflict("Group changed") from None
