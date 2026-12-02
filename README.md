# EQS Smart CSR Triage Accelerator

Shadow-first triage for alert emails and EQS customer service requests. ServiceNow
remains the system of record. Fraud handling, root-cause diagnosis, code changes,
and Power BI reporting are outside this accelerator's scope.

## Status

The local Python contracts, normalization, deterministic rules, decision policy,
Foundry adapter, ServiceNow read sync, duplicate retrieval, and verification pipeline are implemented. The diagram shows
the **target** architecture, not a deployed system. The repository does not yet
support `azd up` or connect to live sources. Never put real payloads or
credentials in the repository.

```mermaid
flowchart LR
    Sources["Alert mailbox / EQS CSR replica"] --> Logic["Logic Apps Standard"]
    Logic --> Raw["Blob: raw intake"]
    Logic --> Bus["Service Bus: triage-items, sessions"]
    Bus --> Worker["Python triage worker / Container Apps"]
    SN["ServiceNow"] --> Sync["Incident sync job"] --> Search["AI Search incident index"]
    Search --> Worker
    Worker --> Foundry["Foundry agents"]
    Worker --> Cosmos["Cosmos DB: decisions, groups, feedback"]
    Worker -->|"Policy in live; approved in assisted"| SN
    Worker -->|"Assisted/live only"| Mail["Shared service-center inbox"]
    Cosmos --> Review["Entra-protected reviewer"]
    SN --> Reconcile["Nightly reconciliation"] --> Cosmos
```

## Local checks

Install the [uv executable](https://docs.astral.sh/uv/getting-started/installation/).
Use `uv` directly, not `python -m uv`, so the commands target the repository's
virtual environment. The repository requests Python 3.12 and uv can install it
if needed.

```console
uv venv
uv pip sync --require-hashes requirements-dev.lock
uv pip install --no-deps --no-build-isolation -e .
uv run --no-sync ruff check
uv run --no-sync ruff format --check
uv run --no-sync mypy
uv run --no-sync python scripts/export_schemas.py --check
uv run --no-sync python scripts/create_agent.py
uv run --no-sync python scripts/smoke_triage.py
uv run --no-sync pytest
```

The smoke test classifies a synthetic alert and proposes `create`, but confirms
the effect plan contains no ServiceNow write or review email. It does not need
an Azure login, even if a different mode is configured in your environment.

To exercise the durable local queue and decision store (single worker):

```powershell
.\.venv\Scripts\python.exe scripts\seed_sample.py
.\.venv\Scripts\python.exe -m jobs.run_worker --once
```

Decisions are stored in the ignored `triage-local.sqlite3` database. Messages
with invalid metadata go to the local dead-letter state; transient errors get
up to five attempts. No output integrations are active in this checkpoint.

`pytest` enforces at least 80% statement and branch coverage on `triage`.
JSON Schema and Pydantic are kept in sync by `scripts/export_schemas.py`.
Pydantic also validates invariants JSON Schema can't express, such as a matching
session and fingerprint. Use `CanonicalItem.model_validate_json` at the intake
boundary. `raw_ref` is an opaque path under the `raw` blob container, not a URL
or a bearer credential.

After changing dependencies, regenerate the development lock with
`uv pip compile pyproject.toml --group dev --universal --python-version 3.12 --generate-hashes --no-header -o requirements-dev.lock`.

## Docs

- [Architecture](docs/architecture.md): target data flow, isolation and storage.
- [Deployment guide](docs/deployment-guide.md): index bootstrap and opt-in live verification.
- [Handoff status](docs/handoff-summary.md): verified scope, customer inputs, and remaining work.
- [Model selection](docs/model-selection.md): agent versions, preflight, and model safety.
- [Settings template](config/app_settings.template.env): supported settings and defaults.
- [Rules](config/rules.yaml): synthetic, versioned starter rules.
- [Success criteria](config/success_criteria.yaml): provisional shadow-mode targets.
