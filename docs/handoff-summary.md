# Handoff status: tested local core, not deployable yet

This checkpoint covers execution phases 1–3. No customer data was used, no
Azure resources were provisioned, and no ServiceNow writes or emails were sent.

| Phase | Delivered and verified locally |
|---|---|
| 1 | Python 3.12 project, portable hash lock, validated settings, canonical and model-output schemas, synthetic fixture, GitHub CI |
| 2 | HTML-to-text conversion, stable fingerprints, versioned rules, grouping eligibility, open/closed duplicate policy, P1 create-and-review, shadow/assisted/live effect planning |
| 3 | Deterministic fixture classifier, Foundry SDK adapter with exact version pinning, validation retry, bounded escalation, Key Vault pin script, versioned instructions and examples |

Ruff lint and format checks, strict mypy, and schema freshness checks passed.
All **115 tests** passed with **95.50% statement and branch coverage** on
`triage`. The offline smoke test proposed a new incident and asserted zero
external effects. Foundry agent definitions passed their local dry run; live
preflight, publication, and inference require a customer-approved project and
have not been run.

## Customer inputs already marked in the repository

| File and line | Input to confirm or provide |
|---|---|
| [rules.yaml](../config/rules.yaml), line 3 | Verify source-specific P1, review and noise patterns; replace synthetic rules |
| [app_settings.template.env](../config/app_settings.template.env), line 5 | Confirm the alert grouping window |
| [app_settings.template.env](../config/app_settings.template.env), line 24 | Confirm deployments, supported models, quota and region |
| [app_settings.template.env](../config/app_settings.template.env), line 29 | Confirm both models' supported reasoning efforts |
| [app_settings.template.env](../config/app_settings.template.env), line 34 | Supply the Foundry project endpoint and Key Vault URL |
| [app_settings.template.env](../config/app_settings.template.env), line 37 | Supply the user-assigned managed identity client ID |
| [app_settings.template.env](../config/app_settings.template.env), line 42 | Confirm deployment SKU and data residency |
| [triage_examples.md](../data/examples/triage_examples.md), line 3 | Supply approved, de-identified examples and routing labels |
| [success_criteria.yaml](../config/success_criteria.yaml), line 1 | Approve evaluation targets and minimum sample size per outcome |
| [success_criteria.yaml](../config/success_criteria.yaml), line 14 | Set the non-P1 alert p95 target |

## Remaining work in order

- **Phase 4:** Search incident index, filtered retrieval, ServiceNow sync and
  local ServiceNow mock. The policy currently accepts candidate objects only.
- **Phase 5:** Session worker, persistent groups and decisions, consolidation,
  idempotent output execution and DLQ handling. Group eligibility is implemented;
  no queue consumer or persistence layer is running.
- **Phases 6–8:** ServiceNow write client and mapping validator, Graph email,
  Entra reviewer app, corrections, reconciliation, replay and go-live gate.
- **Phases 9–11:** Bicep, Logic Apps, role assignments, Azure Monitor/App
  Insights export, workbook, cost estimates, `azd`, deployment CI, local
  container stack, complete integration runbooks, and final handoff.
