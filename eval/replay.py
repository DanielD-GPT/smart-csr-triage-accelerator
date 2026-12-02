import argparse
import asyncio
import csv
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, TypeAdapter

from integrations.bus import SQLiteInbox
from integrations.search_indexer import MemoryIncidentIndex
from integrations.servicenow import Incident
from integrations.sqlite_state import SQLiteState
from jobs.evaluation import Criteria, Observation, failures, measure
from triage.llm import FixtureClassifier
from triage.models import Action, CanonicalItem, RunMode, Source, TicketState, TriageResult
from triage.normalize import fingerprint
from triage.rules import RuleEngine
from triage.settings import Settings
from triage.worker import Worker, drive

ROOT = Path(__file__).resolve().parents[1]


class Case(BaseModel):
    id: str
    subject: str
    expected: Action
    source: Source = Source.ALERT_MAILBOX
    p1: bool = False
    ticket: str | None = None
    closed: bool = False


async def replay(cases: list[Case], db: Path) -> list[Observation]:
    sample = CanonicalItem.model_validate_json(
        (ROOT / "data/sample/canonical_alert.json").read_bytes()
    )
    fixture = TypeAdapter(dict[str, TriageResult]).validate_json(
        (ROOT / "data/sample/model_responses.json").read_bytes()
    )[str(sample.item_id)]
    state = SQLiteState(db)
    await state.initialize()
    inbox, search = SQLiteInbox(state), MemoryIncidentIndex()
    model_data = {}
    items = {}
    clock = {}
    for case in cases:
        identity = uuid5(NAMESPACE_URL, f"synthetic-eqs/{case.id}")
        values = {
            "source": case.source,
            "affected_job": case.id,
            "subject": case.subject,
            "item_id": identity,
            "raw_ref": f"raw/{identity}.json",
        }
        digest = fingerprint(
            oem_name=sample.oem_name,
            affected_job=case.id,
            error_signature=sample.error_signature,
            source=case.source,
        )
        item = sample.model_copy(update=values | {"fingerprint": digest, "session_id": digest})
        items[case.id] = item
        if case.ticket:
            await search.upsert(
                [
                    Incident(
                        sys_id=identity.hex,
                        number=case.ticket,
                        state=TicketState.CLOSED if case.closed else TicketState.OPEN,
                        subject="load failed",
                        body_text="nightly report load",
                        oem=sample.oem_name,
                        job=case.id,
                        updated_at=item.received_utc - timedelta(minutes=5),
                        closed_at=None,
                    )
                ]
            )
        model_data[identity] = fixture.model_copy(
            update={
                "duplicate_of": case.ticket,
                "work_note": "Additional synthetic occurrence" if case.ticket else None,
            }
        )
    worker = Worker(
        Settings(_env_file=None, run_mode=RunMode.SHADOW),
        state,
        search,
        FixtureClassifier(model_data),
        RuleEngine.load(ROOT / "config/rules.yaml"),
    )
    for case in cases:
        start = perf_counter()
        await inbox.publish(items[case.id])
        await drive(worker, inbox, once=True)
        clock[case.id] = perf_counter() - start
    result = []
    for case in cases:
        item = items[case.id]
        record = await state.get(item.item_id, item.received_utc.date().isoformat())
        if record is None:
            raise RuntimeError(f"No durable decision for replay case {case.id}")
        result.append(
            Observation(
                expected=case.expected,
                predicted=record.decision.policy_action,
                expected_p1=case.p1,
                predicted_p1=record.decision.forced_priority == 1,
                expected_ticket=case.ticket,
                predicted_ticket=record.decision.related_ticket,
                requires_review=record.decision.requires_review,
                latency_segment="p1"
                if case.p1
                else "csr"
                if case.source is Source.CSR
                else "alert",
                seconds=clock[case.id],
                predicted_fields=record.proposed_servicenow_payload or {},
                expected_fields={
                    "category": "application",
                    "priority": "3",
                    "assignment_group": "application_support",
                }
                if case.expected is Action.CREATE and not case.p1
                else {},
            )
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run offline synthetic regression replay.")
    parser.add_argument("--cases", type=Path, default=ROOT / "data/eval/labeled_set.sample.json")
    parser.add_argument("--criteria", type=Path, default=ROOT / "config/success_criteria.yaml")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/replay")
    args = parser.parse_args()
    cases = TypeAdapter(list[Case]).validate_json(args.cases.read_bytes())
    if not cases or len({case.id for case in cases}) != len(cases):
        parser.error("Replay requires unique, nonempty cases")
    with TemporaryDirectory() as temp:
        rows = asyncio.run(replay(cases, Path(temp) / "replay.sqlite3"))
    metrics = measure(rows)
    errors = failures(metrics, Criteria.load(args.criteria))
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "metrics.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["metric", "value", "count"])
        writer.writerows((key, metric.value, metric.count) for key, metric in metrics.items())
    counts = Counter((row.expected, row.predicted) for row in rows)
    matrix = [
        "| Expected / Predicted | " + " | ".join(Action) + " |",
        "|---|" + "---:|" * len(Action),
    ]
    matrix += [
        "| " + str(exp) + " | " + " | ".join(str(counts[exp, pred]) for pred in Action) + " |"
        for exp in Action
    ]
    report = [
        "# Synthetic replay",
        "",
        "Synthetic regression only; not production evidence.",
        "",
        "## Confusion matrix",
        "",
        *matrix,
        "",
        "## Metrics",
        "",
    ]
    report += [f"- {key}: {value.value} (n={value.count})" for key, value in metrics.items()]
    report += ["", "## Gate", "", *(errors or ["Passed"])]
    (args.out / "summary.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (args.out / "observations.json").write_text(
        json.dumps([row.model_dump(mode="json") for row in rows], indent=2), encoding="utf-8"
    )
    print("\n".join(errors) if errors else f"Synthetic replay passed ({len(rows)} items)")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
