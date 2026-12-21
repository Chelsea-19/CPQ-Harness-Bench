# Adding a Domain

Implement `CPQDomainAdapter` (`env/domain_adapter.py`):
1. Define `categories()`, `validate(draft)`, `solve(req_dict)`, `price(draft)`, `approvals(draft, snap)`, `check_requirements(draft, req, net_total)`, and `solver_tool_parameters_schema()`.
2. Register the adapter in your evaluation runner and add deterministic unit tests in `tests/`.
