# EQS Smart CSR Triage Accelerator

Shadow-first triage for alert emails and EQS customer service requests.
ServiceNow remains the system of record. Fraud handling, root-cause diagnosis,
code changes, and reporting in Power BI are out of scope.

```mermaid
flowchart LR
    Sources["Alert mailbox / EQS CSR replica"] --> Logic["Logic Apps Standard"]
    Logic --> Intake["Authenticated intake API"]
    Intake --> Raw["Blob: raw envelope"]
    Intake --> Bus["Service Bus: triage-items, sessions"]
    Bus --> Worker["Python worker / Container Apps"]
    SN["ServiceNow"] --> Sync["Read-only sync job"] --> Search["AI Search incident index"]
    Search --> Worker
    Worker --> Foundry["Versioned Foundry agents"]
    Worker --> Cosmos["Cosmos DB: decisions, groups, feedback"]
    Worker -->|"Live or approved assisted"| SN
    Worker -->|"Assisted/live only"| Mail["Shared review mailbox"]
    Cosmos --> Review["Entra-protected reviewer"]
    SN --> Reconcile["Nightly reconciliation"] --> Cosmos
```

## Run locally

Requires Docker with Compose. The stack starts in `shadow` with `LLM_MODE=fake`.
SQLite substitutes for Service Bus and Cosmos, an in-memory index substitutes
for Search, the mock ServiceNow serves its Table API, and local Graph mail is
an event sink. Posting a synthetic CSR envelope substitutes for the SQL trigger.
The only host ports are loopback: reviewer `8000` and intake `8001`. Do not
give the synthetic stack real customer data or expose it beyond loopback.

```console
docker compose up --wait --build
docker compose exec -T worker python scripts/seed_sample.py
```

Open `http://127.0.0.1:8000/review` for the reviewer queue or
`http://127.0.0.1:8000/console` for operations. Compose seeds both views with
synthetic shadow decisions. Stop with `docker compose down`; it preserves
the local volume. See the [console user guide](docs/console-user-guide.md).

On Linux or in Codespaces, run `bash scripts/verify-compose.sh` for the
same test as CI: an isolated Compose project, the HTTP smoke test, the
20-case replay, and checks for zero writes or email. The dev container
uses the Docker-in-Docker feature with Compose v2.

## Development checks

From the repository root on Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe tasks.py setup
.\.venv\Scripts\python.exe tasks.py lint
.\.venv\Scripts\python.exe tasks.py test
.\.venv\Scripts\python.exe tasks.py replay
.\.venv\Scripts\python.exe scripts\http_smoke.py  # With the local stack running
```

On Linux/macOS, use `python3.12 -m venv .venv` and `.venv/bin/python`. All
installation targets the verified project virtualenv. The test task and CI
measure line and branch coverage separately across all production Python,
including repository scripts and the replay tool. The branch floors are
100% for `policy.py`, 90% for `triage`, and 80% for each other package and the
repository overall. CI also rejects regressions below the committed coverage
baseline and prints the ten least-covered files with their missing lines.
Each baseline entry stores covered lines, total statements, covered branches,
and total branches, in that order. Raise it when an intentional test change
improves coverage.
Run the full suite without live settings by default.

The weekly and manually triggered **Decision mutation tests** workflow checks
policy and normalization with Cosmic Ray. After running `tasks.py setup`,
install the separate lock and run it locally:

```powershell
.\.venv\Scripts\python.exe -c "import sys,pathlib; assert sys.version_info[:2] == (3,12) and pathlib.Path(sys.prefix).resolve() == pathlib.Path('.venv').resolve()"
.\.venv\Scripts\python.exe -m pip --require-virtualenv install --require-hashes -r requirements-mutation.lock
.\.venv\Scripts\python.exe scripts\run_mutation.py
```

The runner mutates temporary copies, not the worktree. Per-mutant results are
written to `reports/mutation`. The score requires at least 85% actual test
failures; a timeout is not counted as a kill.

## Azure

Use the [deployment guide](docs/deployment-guide.md) to start with a dev
foundation and a customer-approved shadow environment. The production profile
is a starting point for customer-specific validation, not a fully validated
production deployment. Follow the [handoff summary](docs/handoff-summary.md)
before provisioning or turning on external effects.

- [Architecture](docs/architecture.md) and [security](docs/security.md)
- [Integration checklist](docs/integration-checklist.md) and [settings](config/app_settings.template.env)
- [Operations](docs/operations-runbook.md), [shadow mode](docs/shadow-mode-runbook.md), and [DR](docs/dr-failover-runbook.md)
- [Model selection](docs/model-selection.md), [rules](config/rules.yaml), and [success criteria](config/success_criteria.yaml)
- [Responsibilities](docs/responsibility-matrix.md) and [cost estimate](docs/cost-estimate.md)
