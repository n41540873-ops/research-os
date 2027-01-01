# ResearchOS 2.0

Initialized project:

- **Project:** Legendre conjecture
- **Field:** Analytic and elementary number theory
- **Objective:** For every positive integer n, prove that there is at least one prime p with n^2 < p < (n+1)^2.

API calls are disabled until `allow_api_calls` is set to `true` and provider keys are exported as environment variables:

- `OPENAI_API_KEY`
- `ANTHROPIC_API_KEY`
- `GEMINI_API_KEY`

Run `python3 research.py --dry-run` to verify configuration without calling APIs. Run `python3 research.py --round` only after enabling API calls.

All rounds and provider outputs are stored in `history/`.
