# Smart CSR accelerator handoff

**Status:** Local implementation verified; Azure deployment readiness not yet
established. No customer data was used, no resources were deployed, and no
live ServiceNow writes or email were sent. The deployment templates start in
shadow mode. Do not promote the application until the checks below are complete.

## What shipped

| Phase | Deliverable |
|---|---|
| 1–3 | Python 3.12 project and lockfiles, intake/output schemas, normalization and fingerprints, deterministic policy, version-pinned Foundry agents, fake classifier |
| 4 | OAuth Table API read sync, Azure AI Search index and scoped keyword/hybrid retrieval, ServiceNow mock, opt-in live tests |
| 5 | Session consumer, grouping and per-item audit, Cosmos state with optimistic concurrency, SQLite queue/state substitutes, invalid message quarantine and retry |
| 6 | ServiceNow creates and work notes, mapping check, guarded side effects, grouped note flush, Graph mailbox sender and local substitute |
| 7 | Entra group-gated reviewer, corrections with reasons and revision checks, CSV fallback, feedback export and manual promotion guide |
| 8 | Shadow reconciliation and false suppression signals, 20-case replay, report and confusion matrix, human-verified consecutive-day gate |
| 9 | Bicep dev/prod profiles, `azd` foundation, workflow host and JSON, intake API and archive, managed identities, diagnostics, alerts and workbook, cost and DR guidance |
| 10 | Docker and Compose, devcontainer and local tasks, OIDC GitHub and Azure Pipelines release templates, operating docs |
| 11 | Final safety regressions, local and infrastructure validation, this handoff |

## Verification

| Check | Result |
|---|---|
| Ruff, strict mypy, schema freshness, full Python suite | Pass on isolated Python 3.12: 134 passed, 3 live skips, 92.41% statement and branch coverage on `triage` |
| Synthetic replay | All thresholds passed on 20 local fixture cases; not evidence of production model quality |
| Local HTTP smoke | Mock ServiceNow, intake, raw archive, SQLite inbox, worker and reviewer exercised together; shadow created no external effects |
| Docker Compose | YAML parsed and a Compose smoke job is defined in CI; container execution still to verify on a Docker host |
| Bicep | Foundation, Logic Apps host, and `azd` wrapper compiled; both parameter profiles compiled |
| PSRule for Azure 1.47.0 | Ran on expanded foundation profiles: 17 dev findings and 7 prod findings. Not a clean policy pass |
| Provider what-if / live Foundry, Search, ServiceNow / release pipelines | Not run against customer resources |

Remaining production foundation findings were registry/workspace geographic
replication, VNet NSG and explicit egress, Key Vault and Service Bus audit log
detection, and the Container Apps internal-ingress rule. The templates define
private endpoints and eligible diagnostics but policy detection does not prove
delivery or perimeter isolation. Review each finding and verify the actual
diagnostic categories and connectivity on the target resource group. Re-run
PSRule with populated parameters to cover optional workloads too.

## Customer items marked in source

| File | Line(s) | Supply or confirm |
|---|---|---|
| [app_settings.template.env](../config/app_settings.template.env) | 5 | Alert grouping window |
| [app_settings.template.env](../config/app_settings.template.env) | 24, 29, 34, 37, 42 | Deployment names and access, reasoning effort, project and vault endpoints, identity, data-residency SKU |
| [app_settings.template.env](../config/app_settings.template.env) | 45 | Search endpoint and incident index |
| [app_settings.template.env](../config/app_settings.template.env) | 52, 56 | ServiceNow OAuth settings, fields, states and visibility |
| [app_settings.template.env](../config/app_settings.template.env) | 70 | Service Bus and Cosmos endpoints |
| [app_settings.template.env](../config/app_settings.template.env) | 77, 81 | Dedicated sender and shared inbox, reviewer URL, tenant and reviewer group |
| [rules.yaml](../config/rules.yaml) | 3 | Approved severity, review and noise patterns |
| [servicenow_mapping.yaml](../config/servicenow_mapping.yaml) | 1 | Incident field and priority mapping |
| [success_criteria.yaml](../config/success_criteria.yaml) | 1, 14 | Thresholds, evidence sample sizes and alert p95 target |
| [triage_examples.md](../data/examples/triage_examples.md) | 3 | Approved de-identified examples and taxonomy |
| [main.bicep](../infra/main.bicep) | 18, 20, 22 | Secondary region (if required), permitted model versions, immutable image reference |
| [main.bicep](../infra/main.bicep) | 24, 28, 31 | Reviewer and intake app registrations, workflow principal, vault reference |
| [main.bicep](../infra/main.bicep) | 33, 36 | ServiceNow origin and client ID, operations action groups |
| [workflow-host.bicep](../infra/workflow-host.bicep) | 5, 7, 9, 11, 13 | Workflow Service Plan, runtime storage reference, file share, managed identity, private subnet |
| [sql-reader.sql](../infra/sql-reader.sql) | 1 | SQL identity and object names |
| [integration-checklist.md](integration-checklist.md) | 3, 6, 9, 13, 17, 19, 22 | Subscription/network, ServiceNow, SQL, mailbox, reviewer, historical labels, and external verification |
| [cost-estimate.md](cost-estimate.md) | 22 | Usage assumptions and budgets |
| [dr-failover-runbook.md](dr-failover-runbook.md) | 9 | Recovery objectives, secondary region and decision owners |

## Before deployment or promotion

1. Select the approved subscription, target regions, and private release
   runner. Execute the two `az deployment group what-if` commands in the
   [deployment guide](deployment-guide.md) with the actual parameters. Resolve
   the policy findings and check the exact SKUs, regional zones, Foundry model
   capacity and network requirements. No target was selected implicitly.
2. Set up Entra identities, private DNS/egress, runtime connectors and ServiceNow
   ACLs. Verify the Azure scaler sees queue depth, publish the Search index and
   Foundry versions, and exercise queue settlement, Cosmos partition queries,
   diagnostic categories, workbook queries, and alert delivery.
3. Run Compose on a Docker host and verify both CI templates in the customer's
   repo. In an approved Azure shadow environment, run `test_foundry_live`,
   `test_search_live`, and `test_servicenow_live` as documented in the
   [deployment guide](deployment-guide.md). Also test the two managed
   connectors, Easy Auth, Graph mailbox scope, ServiceNow write mappings against
   a test instance, restore and rollback. Record trigger-to-decision latency.
4. Collect held-out metrics and verified shadow results. The automated match
   can flag likely false suppressions but cannot prove work-note application;
   verify this with the ServiceNow journal. The 14-day gate is advisory and
   never switches modes. Keep audit-grade evidence and get approval to promote.

## Implementation limits

- Local SQL is exercised as a synthetic connector envelope, not by running an
  Azure SQL engine or the on-premises gateway. The connector signature and
  polling behavior need a live authorization and synthetic source trial.
  Mail archiving captures the selected envelope and body, not MIME or attachment bytes.
- Reviewer feedback is currently embedded in the decision record. The
  provisioned `review_feedback` container is not used by the app. Reviewer
  views scan a bounded recent slice, not a production-scale paginated index.
- Journal note and email APIs do not expose a common exactly-once transaction
  with Cosmos. Claimed and uncertain effects need manual reconciliation.
  Late group arrivals after the flush grace window remain separately audited;
  they do not generate a second consolidated note automatically.
- The replay uses fixtures and keyword retrieval, not historical customer data
  or a live model. App Insights integration has been verified only locally;
  validate ingestion and diagnostics coverage for each applicable resource.
- `azd` provisions the foundation; the protected release pipeline promotes a
  SHA-tagged image and bootstraps the index and agents. It does not create
  the customer's Entra registrations, connection authorizations, or approvals.
