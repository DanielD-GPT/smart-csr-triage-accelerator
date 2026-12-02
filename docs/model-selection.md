# Foundry models and agent versions

The primary agent handles routine classification. The optional escalation
agent uses a separate deployment and reasoning effort for low confidence,
possible P1, ambiguous duplicates, or explicit uncertainty. Both use the same
versioned instructions and contract. The model recommends actions; the local
policy controls actions. If the second model disagrees about a possible P1, send
the item to review.

The default deployment **names** are `gpt-6-luna` and `gpt-6.1-sol`, as requested.
They do not prove that the underlying models are available to the customer.
Choose compatible models that support strict structured outputs and the
configured reasoning efforts. Measure quality, latency, escalation rate, and
cost on the same approved labeled set before swapping deployments.

## Publishing

Run the following from the repository root in an authorized environment. The
worker identity is different from the identity that publishes agent versions.
Give the publisher agent-management and Key Vault secret-write rights. Give the
worker permission to invoke the agent and read the named pin secret only.

1. Use the [settings template](../config/app_settings.template.env) to configure
   the Foundry project endpoint, deployment names, expected SKU, and Key Vault.
2. `uv run --no-sync python scripts/create_agent.py` computes the release hashes
   locally. It does not connect to Azure or publish anything.
3. `uv run --no-sync python scripts/create_agent.py --preflight` verifies that
   the named deployments exist in the target project and use the expected SKU.
   Check customer quota and residency separately before provisioning deployments.
4. `uv run --no-sync python scripts/create_agent.py --apply` creates or reuses
   immutable agent versions and stores the exact names, IDs, and versions in
   one Key Vault secret. Serialize publishing runs for each environment.
5. Restart the worker when updating the pin secret; it only reads pins on
   startup. Start in shadow and verify with approved synthetic inputs before
   sending customer data. Live model invocation is not yet verified.

The adapter skips sender addresses, attachment references, and raw blob
locations. It bounds subject/body evidence and treats ticket excerpts as
untrusted as well. This does not make the evidence anonymous; get approval for
its processing and retention. The adapter requests no Responses storage and
records token counts, latency and agent IDs as span attributes, not prompts or
completions. App Insights export is separate infrastructure work; keep SDK
content tracing off when wiring it.
