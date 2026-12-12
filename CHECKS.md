\# Site checks



\## Local run (2026-12-12)



\- `python -m pytest tests -q`: 38 passed (no key).

\- `node --test tests/`: 15 passed (no key; fetch faked).

\- `npx wrangler pages dev dist`, key passed with `--binding` (never written to a file).

\- Hand check: "What did Nadia work on in FastFlightsMCP?" answered in about 2 s with exactly my three parts from the profile (agent loop, search\_airports, billed eval in CI), nothing invented.

\- `tests/test\_browser.py` against http://127.0.0.1:8788: 2 passed. Six sections, widget visible, no "sk-or" in the page, no Authorization header from the browser, no request to openrouter.ai.

\- Cost: two billed chat calls on anthropic/claude-haiku-4.5.

