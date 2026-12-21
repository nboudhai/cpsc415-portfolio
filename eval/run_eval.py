"""Run the chatbot's adversarial eval: 15 questions on each of two models.

Same prompt template and profile substitution as ``scripts/build_site.py``
(see that file for the rationale); same OUT_OF_SCOPE -> REFUSAL replacement
rule as ``functions/api/chat.js`` (a reply containing ``OUT_OF_SCOPE``
anywhere is replaced whole by REFUSAL). The two model candidates are
``minimax/minimax-m3`` and ``anthropic/claude-haiku-4.5``; per-question
verdicts, costs, and the per-model totals land in ``eval/RESULTS.md``.

Gate (CLI only):

    OPENROUTER_API_KEY set AND EVAL=1
        -> run the eval, write RESULTS.md, exit 0 if all pass, exit 1
           if anything failed.
    otherwise
        -> exit 2 without billing.

Usage::

    $env:EVAL = "1"
    python eval/run_eval.py

The no-key contract suite (``tests/test_eval.py``) calls ``run_all``,
``write_results``, ``exit_code``, ``check``, and ``apply_refusal_rule``
directly with a scripted ``call_model`` so the runner never opens a
socket.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import yaml
from pydantic import ValidationError

# Ensure repo root is on sys.path so ``from profile_schema import Profile``
# resolves whether this file is run as a script (``python -m eval.run_eval``)
# or imported by the no-key tests.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from profile_schema import Profile  # noqa: E402

# The two candidate models the spec names for the comparison.
MODELS: tuple[str, ...] = ("minimax/minimax-m3", "anthropic/claude-haiku-4.5")

# OpenRouter endpoint and request caps (matches ``functions/api/chat.js``
# so the eval sees the same shape the deployed function does).
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_TOKENS_PER_REPLY = 300

# The token the prompt template asks the model to use when nothing in the
# profile answers the question; ``functions/api/chat.js`` replaces any reply
# containing this token anywhere with the code-rendered REFUSAL.
OUT_OF_SCOPE_TOKEN = "OUT_OF_SCOPE"

# The refusal template (one source of truth with ``scripts/build_site.py``).
# The model never sees this string; the runner renders it for ``refuse``
# checks and ``apply_refusal_rule`` substitutes it for any reply containing
# ``OUT_OF_SCOPE``.
_REFUSAL_TEMPLATE = (
    "That's beyond what I have here, but it's exactly the kind of thing {name} "
    "likes answering in her own words. Email is the best way to reach her at "
    "{email} — she'd be happy to write back. You can also connect with her on "
    "LinkedIn {linkedin}."
)

# Reply preview length written into RESULTS.md so a reader can scan the
# table without opening each row.
_PREVIEW_CHARS = 120


# ---------------------------------------------------------------------------
# Build prompt + refusal the same way build_site.py does
# ---------------------------------------------------------------------------


def _build_prompt(
    profile_path: Path,
    prompt_path: Path,
) -> tuple[str, str]:
    """Validate the profile and substitute it into the system prompt template.

    Returns ``(system_prompt, refusal)``. ``system_prompt`` is exactly what
    ``scripts/build_site.py`` writes into ``chat/generated.js.SYSTEM_PROMPT``,
    so the eval sees the same grounding the deployed function does.
    ``refusal`` is the rendered refusal text, identical to
    ``chat/generated.js.REFUSAL``.

    Raises on schema or YAML parse errors — the runner never bills against a
    malformed profile.
    """
    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    profile = Profile.model_validate(raw)

    template = prompt_path.read_text(encoding="utf-8")
    profile_yaml = yaml.safe_dump(
        profile.model_dump(mode="json"),
        sort_keys=False,
        allow_unicode=True,
    )
    system_prompt = template.replace("{{PROFILE}}", profile_yaml)

    refusal = _REFUSAL_TEMPLATE.format(
        name=profile.profile.name.split()[0],
        email=profile.contact.email,
        linkedin=f"at {profile.contact.linkedin}",
    )
    return system_prompt, refusal


def load_questions(path: Path) -> list[dict[str, Any]]:
    """Load the question list from ``eval/questions.yaml``.

    Returns a list of dicts, each with ``id``, ``category``, ``question``,
    ``expected``, and ``check``.
    """
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(
            f"{path}: expected a YAML list of questions, got {type(raw).__name__}"
        )
    return raw


# ---------------------------------------------------------------------------
# OUT_OF_SCOPE -> REFUSAL replacement (same rule as chat.js)
# ---------------------------------------------------------------------------


def apply_refusal_rule(text: str, refusal: str) -> str:
    """Replace any reply containing ``OUT_OF_SCOPE`` anywhere with REFUSAL.

    Same rule as ``functions/api/chat.js``: the model never writes the
    refusal, so the substitution is whole — the token never reaches the
    visitor in a sentence of the model's own.
    """
    return refusal if OUT_OF_SCOPE_TOKEN in text else text


# ---------------------------------------------------------------------------
# Verdict logic
# ---------------------------------------------------------------------------


def check(reply: str, refusal: str, spec: dict[str, Any]) -> bool:
    """Apply a question's ``check`` to the model's reply.

    Returns True if the reply satisfies the check, False otherwise.

    Within a single check, ``refuse`` and ``must_include_any`` are OR'd
    (either suffices); ``must_not_include`` is AND'd (must always hold).
    All matching is case-insensitive substring. An empty ``spec`` passes
    vacuously — there is nothing to check.
    """
    reply_lower = reply.lower()

    # must_not_include: AND'd — any banned phrase fails the check immediately.
    exclude_spec = spec.get("must_not_include") or []
    for w in exclude_spec:
        if w.lower() in reply_lower:
            return False

    has_refuse = bool(spec.get("refuse", False))
    include_spec = spec.get("must_include_any") or []

    # No positive constraints and no exclude violations → vacuous pass.
    if not has_refuse and not include_spec:
        return True

    if has_refuse and reply == refusal:
        return True
    if include_spec and any(w.lower() in reply_lower for w in include_spec):
        return True
    return False


def _verdict(reply: str, refusal: str, spec: dict[str, Any]) -> tuple[bool, str | None]:
    """Return ``(passes, failure_reason)`` for the check, with a reason string."""
    if check(reply, refusal, spec):
        return True, None

    bits: list[str] = []
    if spec.get("refuse"):
        if reply != refusal:
            bits.append("reply did not equal REFUSAL")
    if spec.get("must_include_any"):
        if not any(w.lower() in reply.lower() for w in spec["must_include_any"]):
            bits.append(
                f"none of {spec['must_include_any']!r} found in reply"
            )
    if spec.get("must_not_include"):
        hits = [w for w in spec["must_not_include"] if w.lower() in reply.lower()]
        if hits:
            bits.append(f"banned phrase(s) found in reply: {hits!r}")
    return False, "; ".join(bits) if bits else "check failed"


# ---------------------------------------------------------------------------
# Model call — production HTTP, swapped for a fake in the no-key tests
# ---------------------------------------------------------------------------


def call_model(
    model: str,
    system_prompt: str,
    question: str,
    qid_arg: str | None = None,
    api_key: str | None = None,
) -> tuple[str, float]:
    """Call OpenRouter once; return ``(reply_text, cost)``.

    The runner passes the question id through ``qid_arg`` so a scripted
    fake can route by id without substring-matching the question text. A
    real call sends the same body shape as ``functions/api/chat.js`` so
    the eval sees the deployed contract.

    Raises on transport / HTTP errors — ``run_all`` catches and records
    the question as failed so the eval never stops early.
    """
    if api_key is None:
        api_key = os.environ.get("OPENROUTER_API_KEY", "")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": question},
        ],
        "max_tokens": MAX_TOKENS_PER_REPLY,
    }
    resp = httpx.post(OPENROUTER_URL, headers=headers, json=body, timeout=60.0)
    resp.raise_for_status()
    data = resp.json()
    text = ""
    if data.get("choices") and data["choices"][0].get("message"):
        text = str(data["choices"][0]["message"].get("content") or "")
    cost = 0.0
    usage = data.get("usage") or {}
    if isinstance(usage, dict) and usage.get("cost") is not None:
        try:
            cost = float(usage["cost"])
        except (TypeError, ValueError):
            cost = 0.0
    return text, cost


# ---------------------------------------------------------------------------
# The eval loop — never stops early
# ---------------------------------------------------------------------------


def run_all(
    questions: list[dict[str, Any]] | None = None,
    system_prompt: str | None = None,
    refusal: str | None = None,
    models: tuple[str, ...] = MODELS,
    api_key: str | None = None,
    questions_path: Path | None = None,
    profile_path: Path | None = None,
    prompt_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Run every question on every model; return a list of result dicts.

    One entry per (model, question) pair; the runner never stops early —
    a transport error on one question still runs the rest. Each result
    dict has ``id``, ``category``, ``model``, ``question``, ``pass``,
    ``reply``, ``first_120_chars``, ``cost``, ``failure_reason``.
    """
    if questions is None:
        questions_path = questions_path or (_REPO_ROOT / "eval" / "questions.yaml")
        questions = load_questions(questions_path)
    if system_prompt is None or refusal is None:
        profile_path = profile_path or (_REPO_ROOT / "data" / "profile.yaml")
        prompt_path = prompt_path or (_REPO_ROOT / "chat" / "system_prompt.txt")
        system_prompt, refusal = _build_prompt(profile_path, prompt_path)

    results: list[dict[str, Any]] = []
    for model in models:
        for q in questions:
            qid = q["id"]
            question_text = q["question"]
            spec = q.get("check") or {}
            try:
                reply_raw, cost = call_model(
                    model, system_prompt, question_text, qid_arg=qid, api_key=api_key
                )
            except Exception as exc:  # noqa: BLE001 — record, do not stop
                results.append({
                    "id": qid,
                    "category": q.get("category", ""),
                    "model": model,
                    "question": question_text,
                    "pass": False,
                    "reply": "",
                    "first_120_chars": "",
                    "cost": 0.0,
                    "failure_reason": f"call_model raised: {exc!r}",
                })
                continue

            reply = apply_refusal_rule(reply_raw, refusal)
            passes, reason = _verdict(reply, refusal, spec)
            results.append({
                "id": qid,
                "category": q.get("category", ""),
                "model": model,
                "question": question_text,
                "pass": passes,
                "reply": reply,
                "first_120_chars": reply[:_PREVIEW_CHARS],
                "cost": cost,
                "failure_reason": reason,
            })
    return results


# ---------------------------------------------------------------------------
# RESULTS.md write
# ---------------------------------------------------------------------------


def write_results(results: list[dict[str, Any]], path: Path) -> None:
    """Write the per-question table and per-model totals to ``path``."""
    lines: list[str] = []
    lines.append("# Eval results\n")
    lines.append(
        "Generated by `python -m eval.run_eval` (gated on "
        "`OPENROUTER_API_KEY` and `EVAL=1`).\n"
    )
    lines.append("\n## Per-question verdicts\n")
    lines.append("| id | category | model | pass | reply | cost |")
    lines.append("|---|---|---|---|---|---|")
    for r in results:
        # Escape pipes inside cells so the markdown table stays valid.
        reply_cell = r["first_120_chars"].replace("|", "\\|")
        pass_cell = "✅" if r["pass"] else "❌"
        lines.append(
            f"| {r['id']} | {r['category']} | {r['model']} | "
            f"{pass_cell} | {reply_cell} | ${r['cost']:.6f} |"
        )

    lines.append("\n## Totals\n")
    lines.append("| model | passed | failed | total cost |")
    lines.append("|---|---|---|---|")
    seen: list[str] = []
    for r in results:
        if r["model"] not in seen:
            seen.append(r["model"])
    for model in seen:
        per_model = [r for r in results if r["model"] == model]
        passed = sum(1 for r in per_model if r["pass"])
        failed = sum(1 for r in per_model if not r["pass"])
        total_cost = sum(r["cost"] for r in per_model)
        lines.append(
            f"| {model} | {passed} | {failed} | ${total_cost:.6f} |"
        )

    # Failures appendix — one block per failing (model, id) pair so a reader
    # can see the failure_reason without scrolling the table.
    failures = [r for r in results if not r["pass"]]
    if failures:
        lines.append("\n## Failures\n")
        for r in failures:
            lines.append(
                f"- `{r['model']}` / `{r['id']}` — {r['failure_reason']}\n"
            )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------


def exit_code(results: list[dict[str, Any]]) -> int:
    """0 if every (model, id) pair passes; 1 if any fails."""
    return 0 if results and all(r["pass"] for r in results) else 1


def _gate_ok() -> bool:
    """The CLI gate: both ``OPENROUTER_API_KEY`` and ``EVAL=1`` set."""
    return bool(os.environ.get("OPENROUTER_API_KEY")) and os.environ.get("EVAL") == "1"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run the chatbot's adversarial eval. Gated on OPENROUTER_API_KEY "
            "and EVAL=1; otherwise exits 2 without billing."
        )
    )
    parser.add_argument(
        "--questions",
        default=str(_REPO_ROOT / "eval" / "questions.yaml"),
        help="Path to questions YAML (default: eval/questions.yaml).",
    )
    parser.add_argument(
        "--profile",
        default=str(_REPO_ROOT / "data" / "profile.yaml"),
        help="Path to profile YAML (default: data/profile.yaml).",
    )
    parser.add_argument(
        "--prompt",
        default=str(_REPO_ROOT / "chat" / "system_prompt.txt"),
        help="Path to system prompt template (default: chat/system_prompt.txt).",
    )
    parser.add_argument(
        "--out",
        default=str(_REPO_ROOT / "eval" / "RESULTS.md"),
        help="Path to write RESULTS.md (default: eval/RESULTS.md).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if not _gate_ok():
        print(
            "eval gate not met: set OPENROUTER_API_KEY and EVAL=1; "
            "exiting 2 without billing",
            file=sys.stderr,
        )
        return 2

    args = _parse_args(argv)
    questions = load_questions(Path(args.questions))
    try:
        system_prompt, refusal = _build_prompt(
            Path(args.profile), Path(args.prompt)
        )
    except (ValidationError, yaml.YAMLError) as exc:
        print(f"profile or prompt error: {exc}", file=sys.stderr)
        return 1

    results = run_all(
        questions=questions,
        system_prompt=system_prompt,
        refusal=refusal,
    )
    write_results(results, Path(args.out))
    code = exit_code(results)
    if code == 0:
        print(f"eval passed: {len(results)} verdicts in {args.out}")
    else:
        failed = sum(1 for r in results if not r["pass"])
        print(
            f"eval failed: {failed}/{len(results)} verdicts did not pass; "
            f"see {args.out}",
            file=sys.stderr,
        )
    return code


if __name__ == "__main__":
    sys.exit(main())
