# Decisions

One line per decision: what was decided and why.

- Python is managed by `uv` (installs 3.11+ automatically); pip + venv documented as fallback. Why: the build machine has no system Python 3.11.
- Storage uses plain `sqlite3` (no ORM). Why: fewer dependencies, simpler for contributors, easy to type-check.
- The `mock` AI provider is the default when no API key is configured. Why: the demo and tests must run for free with zero setup.
- Final verification used the mock provider. Why: no AI API keys were present in the build environment and Ollama was not running.
