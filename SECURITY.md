# Security Policy

## Reporting a Vulnerability
Please report security vulnerabilities or accidental credential exposures via GitHub Security Advisories or private maintainer contact. Do not open public issues containing API keys or private traces.

## Credential Handling
- Never commit `.env` files, API keys, or `results/private/` to version control.
- Live runners (`eval/run_live_v2.py`) prompt for keys via masked input and keep them in process memory only.
