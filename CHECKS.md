\# Site checks



\## Local run (2026-12-12)



\- `python -m pytest tests -q`: 38 passed (no key).

\- `node --test tests/`: 15 passed (no key; fetch faked).

\- `npx wrangler pages dev dist`, key passed with `--binding` (never written to a file).

\- Hand check: "What did Nadia work on in FastFlightsMCP?" answered in about 2 s with exactly my three parts from the profile (agent loop, search\_airports, billed eval in CI), nothing invented.

\- `tests/test\_browser.py` against http://127.0.0.1:8788: 2 passed. Six sections, widget visible, no "sk-or" in the page, no Authorization header from the browser, no request to openrouter.ai.

\- Cost: two billed chat calls on anthropic/claude-haiku-4.5.

## Review of PR #3

Verdict: fail on Pass 1 — spec/code mismatch on the templating engine; reconcile spec.md and the build before merging. After the jinja2 commit below, Pass 1 is clean.

- 1 (spec.md lists jinja2; build uses f-strings): fixed in 9787bce — spec and requirements.txt updated; spec says HTML assembly uses f-strings.
- 2 (chat.test.mjs stub masks real REFUSAL): declined — `tests/test_build_site.py::test_refusal_renders_name_email_and_linkedin` checks the real built REFUSAL end-to-end, so the union of the two files covers it.
- 3 (no 502-path tests): fixed in 426adf2 — three tests (fetch rejects, OpenRouter 500, unparseable body); each returns 502 and the error body never contains the key.
- 4 (OUT_OF_SCOPE substring matching is loose): declined — spec behavior 12 is "any reply containing OUT_OF_SCOPE anywhere is replaced whole by REFUSAL"; matching anywhere is the spec's deliberate choice and fails safe (a refusal, never an invention).
- 5 (index.html written before widget assets): recorded, not fixed before portfolio-final.
- 6 (node subprocess run three times per build): recorded, not fixed before portfolio-final.
- 7 (`.gitignore` "dist/" comment is misleading): recorded, not fixed before portfolio-final.
- 8 (silent empty-answer bubble): recorded, not fixed before portfolio-final.
- 9 (180-line f-string HTML assembly): recorded, not fixed before portfolio-final.
- 10 (no AbortController in fetch chain): recorded, not fixed before portfolio-final.

