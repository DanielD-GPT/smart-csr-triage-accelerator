# Deployment guide

This checkpoint does not yet provision Azure. The following steps apply to an
approved test environment with the dependent resources already provisioned.

## Set up the duplicate incident index

1. Configure [settings](../config/app_settings.template.env). Use a read-only
   ServiceNow application/OAuth principal for sync, with Table API access to the
   selected columns. Confirm timestamps are returned in UTC and OEM/job values
   are the same labels produced by intake, not display values or reference IDs.
2. With the Search Service Contributor identity, run
   `uv run --no-sync python scripts/create_search_index.py --apply`. The same
   command without `--apply` previews the schema locally.
3. Use a Search Index Data Contributor identity and run
   `uv run --no-sync python -m jobs.servicenow_sync`. Confirm open, closed and
   unknown state mapping. A failed page or batch makes the job exit nonzero.
4. Give the worker Search Index Data Reader. Keep vector search disabled until
   the `text-embedding-3-large` deployment, data handling, and cost are approved.
   The job scans an overlapping configured time window and upserts whole
   records. Serialize sync jobs. Use a new index name when changing the schema.

## Opt-in verification

Run on an authorized workstation or runner with network access to the endpoints,
Azure CLI credentials or the appropriate managed identity, and only approved
test data. Normal CI skips these tests. Set environment variables in the
process, not only in `.env`, for the opt-in below.

| Test | Required process variables in addition to `RUN_LIVE_TESTS=1` | Verifies |
|---|---|---|
| `test_foundry_live` | `FOUNDRY_PROJECT_ENDPOINT`, `KEY_VAULT_URL`; configure pins and model settings per [model selection](model-selection.md) | Version-pinned invocation and schema validation with a synthetic alert; may incur inference charges |
| `test_search_live` | `SEARCH_ENDPOINT`, `SEARCH_INDEX` | Index exists; Search data-plane permission and filter contract; no documents are written |
| `test_servicenow_live` | `SERVICENOW_MODE=live`, `SERVICENOW_URL`, `SERVICENOW_CLIENT_ID`, `KEY_VAULT_URL` | OAuth and a bounded Table API incident list read; no tickets are written |

```powershell
$env:RUN_LIVE_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest -m live --no-cov -rs
Remove-Item Env:\RUN_LIVE_TESTS
```

`--no-cov` applies to this isolated opt-in subset only. The full offline suite
enforces the coverage gate. Do not use the test to authorize switching modes.

## Write and email integrations

Set the ServiceNow mapping and validate it with `python scripts/validate_mapping.py`.
Add `--live` only from an approved runner with access to the customer's
`sys_choice` table. Confirm assignment group IDs, dependent choice values,
the urgency/impact matrix and the expected incident ACLs with the instance
owner. Use a unique ServiceNow correlation field and configure an instance-side
rule to reject journal inserts on closed tickets; the worker's precheck cannot
close the race between the read and PATCH.

For review email, grant the application Microsoft Graph `Mail.Send` scoped to
one dedicated sender mailbox via Exchange Online RBAC for Applications (or the
organization's approved legacy application access policy). Independently
confirm it cannot send mail from any other mailbox. Set the shared review
inbox and the Entra-protected app origin. Emails link to the evidence instead
of transmitting intake text.

Never automatically retry a claimed or uncertain write/mail. Inspect the
record, the ServiceNow correlation field or journal, and mailbox sent items
before an operator resolves the state. Run `python -m jobs.flush_groups`
periodically to flush mature groups after a late-arrival grace period.

## Reviewer identity

Register a single-tenant Entra web app with the Container Apps callback
`https://<reviewer-host>/.auth/login/aad/callback` and require platform Easy
Auth on the reviewer. Configure the tenant-specific issuer and expected client
audience. Enable the reviewer security group claim and restrict application
assignment to that group. The reviewer denies missing or overage group claims;
for large memberships use the groups assigned to the app. Never expose the
reviewer container port directly or forward untrusted identity headers via
another ingress. Validate that only Azure's authentication layer can inject
the principal header. The local mock identity is not for deployment.
