import csv
import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from html import escape
from typing import Annotated, Literal
from urllib.parse import parse_qs
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.middleware.base import RequestResponseEndpoint

from integrations.runtime import open_outputs, open_state
from reviewer_app.auth import reviewer_identity
from triage.models import Action, PolicyDecision, RunMode, Source, TicketState, TriageResult
from triage.records import DecisionRecord, Review
from triage.router import EffectRouter
from triage.settings import Settings
from triage.storage import StateConflict, StateStore
from triage.telemetry import start

type View = Literal["pending", "shadow", "mismatches", "p1", "suppressed"]
_VIEWS = ("pending", "shadow", "mismatches", "p1", "suppressed")
_PROPOSAL_FIELDS = (
    "short_description",
    "description",
    "category",
    "subcategory",
    "assignment_group",
    "priority",
    "urgency",
    "impact",
    "number",
    "work_notes",
)


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    verdict: Literal["agree", "correct", "reject"]
    action: Action | None = None
    reason: Annotated[str, Field(min_length=1, max_length=1000)]
    revision: Annotated[int, Field(ge=0)]
    short_description: Annotated[str, Field(max_length=160)] = ""
    description: Annotated[str, Field(max_length=4000)] = ""
    category: Annotated[str, Field(max_length=100)] = ""
    subcategory: Annotated[str, Field(max_length=100)] = ""
    assignment_group: Annotated[str, Field(max_length=100)] = ""
    priority: Literal["", "1", "2", "3", "4"] = ""
    urgency: Literal["", "1", "2", "3"] = ""
    impact: Literal["", "1", "2", "3"] = ""
    number: Annotated[str, Field(max_length=40)] = ""
    work_notes: Annotated[str, Field(max_length=2000)] = ""


def _filter(record: DecisionRecord, view: View) -> bool:
    match view:
        case "pending":
            return (
                record.review is None
                and (
                    record.decision.requires_review
                    or (
                        record.run_mode is RunMode.ASSISTED
                        and record.decision.policy_action in (Action.CREATE, Action.WORK_NOTE)
                    )
                )
                and not record.is_group_member
            )
        case "shadow":
            return record.run_mode is RunMode.SHADOW
        case "p1":
            return record.decision.forced_priority == 1
        case "suppressed":
            return record.decision.policy_action is Action.SUPPRESS and not record.is_group_member
        case "mismatches":
            return record.reconciliation not in (None, "matched")


def _page(title: str, content: str) -> HTMLResponse:
    navigation = " | ".join(f'<a href="/?view={key}">{key.title()}</a>' for key in _VIEWS)
    return HTMLResponse(
        f"<!doctype html><html lang='en'><meta charset='utf-8'>"
        f"<title>{title}</title><nav>{navigation}</nav><main><h1>{title}</h1>{content}</main>"
    )


def _safe_csv(value: str) -> str:
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def _path(record: DecisionRecord) -> str:
    return f"/items/{record.received_date}/{record.item.item_id}"


def apply_review(record: DecisionRecord, data: ReviewInput, reviewer: str) -> DecisionRecord:
    if record.revision != data.revision or record.review is not None:
        raise HTTPException(409, "Decision changed or was already reviewed; reload it")
    if record.is_group_member:
        raise HTTPException(409, "Review the leader rather than a coalesced item")
    decision, proposal = record.decision, record.proposed_servicenow_payload
    original_model = record.model.output
    if data.verdict == "correct":
        if record.write_state != "pending":
            raise HTTPException(409, "Already submitted; amend the incident in ServiceNow")
        action = data.action
        if action is None or action is Action.REVIEW:
            raise HTTPException(422, "Choose create, work note, or suppress for a correction")
        if record.item.source is Source.SERVICENOW and action is not Action.SUPPRESS:
            raise HTTPException(422, "Incoming ServiceNow incidents are read-only")
        proposal = None
        related = None
        if action is Action.CREATE:
            names = _PROPOSAL_FIELDS[:8]
            proposal = {key: getattr(data, key) for key in names if getattr(data, key)}
            if not all(key in proposal for key in names if key != "subcategory"):
                raise HTTPException(422, "Complete all create fields except optional subcategory")
        elif action is Action.WORK_NOTE:
            if not data.work_notes or not any(
                candidate.ticket == data.number and candidate.state is TicketState.OPEN
                for candidate in record.candidates
            ):
                raise HTTPException(422, "Choose a supplied open candidate and enter a work note")
            proposal, related = {"number": data.number, "work_notes": data.work_notes}, data.number
        decision = PolicyDecision(
            policy_action=action,
            requires_review=False,
            reason="reviewer_corrected",
            related_ticket=related,
            forced_priority=1 if data.priority == "1" and action is Action.CREATE else None,
        )
    labels = (
        original_model.model_dump(mode="json") if isinstance(original_model, TriageResult) else None
    )
    return record.revised(
        decision=decision,
        proposed_servicenow_payload=proposal,
        review=Review(
            reviewer=reviewer,
            reviewed_at=datetime.now(UTC),
            reason=data.reason,
            approved=data.verdict != "reject",
            verdict=data.verdict,
            prior_action=record.decision.policy_action,
            prior_model=labels,
        ),
    )


async def _form(request: Request, settings: Settings) -> ReviewInput:
    origin = request.headers.get("origin")
    expected = (
        str(settings.reviewer_url).rstrip("/")
        if settings.reviewer_url
        else (f"{request.url.scheme}://{request.url.netloc}")
    )
    if origin != expected:
        raise HTTPException(403, "Same-origin review required")
    if (
        request.headers.get("content-type", "").split(";", 1)[0]
        != "application/x-www-form-urlencoded"
    ):
        raise HTTPException(415, "Expected URL-encoded review form")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 24_000:
            raise HTTPException(413, "Review exceeds the request limit")
    try:
        fields = parse_qs(body.decode(), keep_blank_values=True, max_num_fields=16)
        if any(len(values) != 1 for values in fields.values()):
            raise ValueError("Duplicate review form fields")
        flattened = {key: values[0] for key, values in fields.items()}
        if not flattened.get("action"):
            flattened.pop("action", None)
        return ReviewInput.model_validate(flattened)
    except (ValidationError, ValueError):
        raise HTTPException(422, "Review form validation failed") from None


def create_app(
    settings: Settings | None = None,
    state: StateStore | None = None,
    effects: EffectRouter | None = None,
) -> FastAPI:
    configuration = settings or Settings()
    active_store = state
    active_effects = effects

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        nonlocal active_store, active_effects
        start("reviewer", configuration)
        if configuration.backend == "azure" and not (
            configuration.reviewer_group_id
            and configuration.reviewer_tenant_id
            and configuration.reviewer_url
        ):
            raise ValueError("Azure reviewer requires group, tenant, and reviewer URL")
        async with open_state(configuration) as store:
            async with open_outputs(configuration, store) as router:
                active_store, active_effects = store, router
                yield

    app = FastAPI(
        title="Smart CSR review", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )

    def store() -> StateStore:
        if active_store is None:
            raise HTTPException(503, "Reviewer is starting")
        return active_store

    async def get_record(day: date, identity: UUID) -> DecisionRecord:
        record = await store().get(identity, day.isoformat())
        if record is None:
            raise HTTPException(404, "Decision not found")
        return record

    async def queue(view: View) -> list[DecisionRecord]:
        return [r async for r in store().records(limit=1000) if _filter(r, view)][:100]

    @app.middleware("http")
    async def headers(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request, view: View = "pending") -> HTMLResponse:
        reviewer_identity(request, configuration)
        records = await queue(view)
        rows = "".join(
            f'<li><a href="{_path(r)}">{escape(r.item.subject or "(untitled)")}</a>'
            f" &mdash; {r.decision.policy_action}</li>"
            for r in records
        )
        return _page(
            view.title(),
            f'<a href="/export.csv?view={view}">Export CSV</a><ul>{rows}</ul>'
            "<p>Showing up to 100 matches from the latest 1,000 decisions.</p>",
        )

    @app.get("/export.csv")
    async def export(request: Request, view: View = "pending") -> Response:
        reviewer_identity(request, configuration)
        result = io.StringIO()
        writer = csv.writer(result)
        writer.writerow(["item_id", "received_date", "source", "action", "run_mode", "subject"])
        for r in await queue(view):
            writer.writerow(
                [
                    r.item.item_id,
                    r.received_date,
                    r.item.source,
                    r.decision.policy_action,
                    r.run_mode,
                    _safe_csv(r.item.subject),
                ]
            )
        return Response(
            result.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="triage.csv"'},
        )

    @app.get("/items/{day}/{identity}", response_class=HTMLResponse)
    async def detail(request: Request, day: date, identity: UUID) -> HTMLResponse:
        reviewer_identity(request, configuration)
        record = await get_record(day, identity)
        members = (
            [r async for r in store().records(group_id=record.group_id, limit=25)]
            if record.group_id
            else []
        )
        evidence = "".join(
            f"<li>{r.item.received_utc.isoformat()} {escape(r.item.subject)}</li>" for r in members
        )
        fields = record.proposed_servicenow_payload or {}
        inputs = "".join(
            f'<label>{name}<textarea name="{name}">'
            f"{escape(fields.get(name, ''))}</textarea></label><br>"
            for name in _PROPOSAL_FIELDS
        )
        form = (
            ""
            if record.review or record.is_group_member
            else (
                '<form method="post">'
                f'<input type="hidden" name="revision" value="{record.revision}">'
                '<label>Verdict <select name="verdict"><option>agree</option>'
                "<option>correct</option>"
                "<option>reject</option></select></label>"
                '<label>Corrected action <select name="action"><option value="">--</option>'
                "<option>create</option><option>work_note</option><option>suppress</option></select></label>"
                f'{inputs}<label>Reason <textarea name="reason" required></textarea></label>'
                '<button type="submit">Save review</button></form>'
            )
        )
        return _page(
            "Decision",
            f"<h2>Group evidence</h2><ul>{evidence}</ul>"
            f"<pre>{escape(record.model_dump_json(indent=2))}</pre>{form}",
        )

    @app.post("/items/{day}/{identity}")
    async def submit(request: Request, day: date, identity: UUID) -> RedirectResponse:
        reviewer = reviewer_identity(request, configuration)
        data = await _form(request, configuration)
        record = apply_review(await get_record(day, identity), data, reviewer)
        try:
            saved = await store().update(record)
            if active_effects is not None:
                await active_effects.execute(saved)
        except StateConflict:
            raise HTTPException(409, "Concurrent decision change; reload the item") from None
        return RedirectResponse(_path(record), status_code=303)

    return app


app = create_app()
