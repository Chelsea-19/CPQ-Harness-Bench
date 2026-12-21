# Architecture

CPQ-Harness-Bench separates LLM reasoning from host-authoritative state, constraint solving, commercial pricing, and completion verification:

1. **LLM Agent (`agents/variants.py`)**: Proposes tool calls and customer-facing text.
2. **Tool Dispatcher (`agents/tools.py`)**: Enforces variant-scoped tool access and post-output redaction (`redact_customer_text`).
3. **Domain Adapter (`env/domain_adapter.py`, `env/industrial_rules.py`)**: Executes deterministic CSP solving, engineering validation, exact `Decimal` pricing, and approval routing.
4. **Host-Managed Workflow Session (`DomainWorkflowSession`)**: Tracks `revision_seq`, `request_revision_id`, `draft_bound_request_revision_id`, and `approval_revision_id`, invalidating prior validation/approvals on any mutation.
5. **Independent Completion Verifier**: Re-validates configuration, floor gate, and approvals before `CONFIRMED` can be recorded.
