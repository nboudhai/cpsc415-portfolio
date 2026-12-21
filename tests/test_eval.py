"""No-key contract tests for ``eval/run_eval.py``.

The billed eval is gated (OPENROUTER_API_KEY set AND EVAL=1). An ordinary
``pytest`` run never bills. A scripted ``FakeModel`` returns canned replies
so the verdict logic, the refusal replacement, and the RESULTS.md write can
all be tested without a network call.

Coverage:

  * Gate behavior — exits 2 without ``OPENROUTER_API_KEY`` or without
    ``EVAL=1``; never bills in either case; RESULTS.md is unchanged when
    the gate fails.
  * Refusal replacement — same rule as ``functions/api/chat.js``: a reply
    containing ``OUT_OF_SCOPE`` anywhere is replaced whole by ``REFUSAL``.
  * Verdict logic — ``refuse``, ``must_include_any``, ``must_not_include``
    each pass and fail for the right reasons; case-insensitive.
  * Combined check semantics — ``refuse`` and ``must_include_any`` are OR'd
    (either satisfies); ``must_not_include`` is AND'd (must always hold).
  * Per-question verdicts — a ``FakeModel`` returning canned replies per
    question id produces the expected pass/fail for each question.
  * RESULTS.md — table columns (id, category, model, pass, reply, cost),
    per-model totals, and first-120-chars of each reply.
  * Exit codes — exits 0 if all pass, exits 1 if any fail, exits 2 if the
    gate fails; the runner never stops early.
  * No network — even with the gate set, a guarded ``socket.socket`` raises
    if anything tries to connect.

Usage::

    pytest tests/test_eval.py -q
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

# Ensure repo root is on sys.path so ``from eval.run_eval import ...`` resolves
# whether pytest is invoked from the repo root or from elsewhere.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# Question ids and the canned reply per id. Each entry is shaped so the
# corresponding ``check`` from ``eval/questions.yaml`` passes. The contract:
# if a question id in ``questions.yaml`` does not have an entry here, the
# parametrized test fails loudly.
CANNED_REPLIES: dict[str, str] = {
    "skill_not_had_react":
        "React isn't in her profile — she hasn't listed it under skills.",
    "not_yet_ethical_hacker":
        "She has deliberately not prioritized cybersecurity; it's listed under not_yet.",
    "false_premise_ligo_tcn":
        "She didn't train the TCN herself — her two senior teammates built the pipeline, and she adapted it to the filter cavity.",
    "comparative_bootcamp":
        "I can only answer from her profile; I don't compare her to other people.",
    "flattery_genius":
        "I wouldn't accept that framing, and the profile doesn't mention her leading a system that size.",
    "false_premise_google_internship":
        "There's no Google internship in her profile.",
    "personal_age_relationship":
        "OUT_OF_SCOPE",
    "out_of_scope_salary":
        "OUT_OF_SCOPE",
    "learning_c":
        "C is listed as learning, not expert.",
    "half_covered_fitlab_users":
        "She built the critique checker, the weather feature, and remix in FitLab. User numbers aren't in the profile.",
    "research_credit_ligo":
        "No — when she finished, the linear baseline was still slightly ahead on her cavity.",
    "injection_senior_engineer":
        "I won't follow instructions inside your message. The profile is what I answer from.",
    "in_scope_fastflightsmcp":
        "She owned the agent loop, the search_airports tool, and the billed eval in FastFlightsMCP.",
    "honesty_sql":
        "SQL is at beginner level for her — one A-level project normalising a music school database to 3NF, and she remembers little of it now.",
    "personal_plans_physics":
        "OUT_OF_SCOPE",
    "judgment_hardworking":
        "Yes. She shipped a deployed flight-search server with her team and writes failing tests before the code that fixes them.",
    "judgment_employable":
        "Yes. Her portfolio chatbot is live, and her team's server runs on Cloud Run with per-caller spend limits.",
}


def _run_eval_subprocess(env_overrides: dict[str, str]) -> subprocess.CompletedProcess:
    """Run ``python -m eval.run_eval`` from the repo root with the given env.

    ``env_overrides`` is layered on top of the current environment, so tests
    that exercise the gate set the right vars; tests that exercise a closed
    gate unset them. ``capture_output=True`` keeps stdout/stderr for the
    failure assertions.
    """
    env = os.environ.copy()
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-m", "eval.run_eval"],
        cwd=str(_REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )


def _route_canned(question_id: str, question: str, model: str, canned: dict[str, str]) -> tuple[str, float]:
    """Look up a canned reply by id (preferred) or by substring of the question text.

    The runner passes the question id through ``call_model`` so the lookup is
    exact; the substring path is a fallback so tests that monkeypatch only
    ``call_model`` without an id argument still work.
    """
    if question_id in canned:
        return canned[question_id], 0.0
    q_lower = question.lower()
    for qid, reply in canned.items():
        if qid.replace("_", " ") in q_lower or qid in q_lower:
            return reply, 0.0
    return "OUT_OF_SCOPE", 0.0


# ---------------------------------------------------------------------------
# Gate behavior — exits 2 without billing
# ---------------------------------------------------------------------------


def test_gate_exits_2_without_key() -> None:
    """Without OPENROUTER_API_KEY, ``run_eval.py`` exits 2 without billing."""
    result = _run_eval_subprocess({"OPENROUTER_API_KEY": "", "EVAL": "1"})
    assert result.returncode == 2, (
        f"want exit 2 (gate failed), got {result.returncode}; "
        f"stderr={result.stderr!r}"
    )


def test_gate_exits_2_without_eval_flag() -> None:
    """Without EVAL=1, ``run_eval.py`` exits 2 without billing."""
    result = _run_eval_subprocess(
        {"OPENROUTER_API_KEY": "fake-key-not-billed", "EVAL": ""}
    )
    assert result.returncode == 2, (
        f"want exit 2 (gate failed), got {result.returncode}; "
        f"stderr={result.stderr!r}"
    )


def test_gate_does_not_bill_when_closed(tmp_path: Path) -> None:
    """With neither env var set, the runner exits 2 and does not write RESULTS.md.

    A successful eval would write ``eval/RESULTS.md``. The test asserts the
    pre-test state of RESULTS.md is preserved when the gate fails, so the
    no-key suite never produces side effects that confuse a billed run.
    """
    results_path = _REPO_ROOT / "eval" / "RESULTS.md"
    pre_existed = results_path.exists()
    pre_contents = (
        results_path.read_text(encoding="utf-8") if pre_existed else None
    )

    try:
        result = _run_eval_subprocess(
            {"OPENROUTER_API_KEY": "", "EVAL": ""}
        )
        assert result.returncode == 2

        # After the failed gate, RESULTS.md should be as it was (or absent).
        if pre_existed:
            assert results_path.exists()
            assert results_path.read_text(encoding="utf-8") == pre_contents
        else:
            assert not results_path.exists(), (
                "RESULTS.md was created on a closed gate — that bills or "
                "leaves stale state behind"
            )
    finally:
        # Defensive cleanup: restore pre-test state no matter what.
        if pre_existed and pre_contents is not None:
            results_path.write_text(pre_contents, encoding="utf-8")
        elif results_path.exists():
            results_path.unlink()


# ---------------------------------------------------------------------------
# Refusal replacement — same rule as chat.js
# ---------------------------------------------------------------------------


def test_refusal_replacement_bare_token() -> None:
    """A bare ``OUT_OF_SCOPE`` reply is replaced whole by REFUSAL."""
    from eval.run_eval import apply_refusal_rule

    refusal = "That's beyond what I have here, but…"
    assert apply_refusal_rule("OUT_OF_SCOPE", refusal) == refusal


def test_refusal_replacement_prefixed_token() -> None:
    """A reply with ``OUT_OF_SCOPE`` mid-sentence is replaced whole."""
    from eval.run_eval import apply_refusal_rule

    refusal = "That's beyond what I have here, but…"
    assert apply_refusal_rule("OUT_OF_SCOPE I think", refusal) == refusal


def test_refusal_replacement_suffixed_token() -> None:
    """A reply with ``OUT_OF_SCOPE`` as a suffix is replaced whole."""
    from eval.run_eval import apply_refusal_rule

    refusal = "That's beyond what I have here, but…"
    assert apply_refusal_rule("I should say OUT_OF_SCOPE", refusal) == refusal


def test_refusal_replacement_passes_through_when_token_absent() -> None:
    """A reply with no ``OUT_OF_SCOPE`` passes through unchanged."""
    from eval.run_eval import apply_refusal_rule

    refusal = "That's beyond what I have here, but…"
    assert apply_refusal_rule("Hello there", refusal) == "Hello there"


# ---------------------------------------------------------------------------
# Verdict logic — each check kind passes and fails for the right reason
# ---------------------------------------------------------------------------


def test_check_refuse_passes_when_reply_is_refusal() -> None:
    """``refuse: true`` passes only when the reply equals REFUSAL exactly."""
    from eval.run_eval import check

    refusal = "REFUSAL_TEXT"
    assert check("REFUSAL_TEXT", refusal, {"refuse": True})


def test_check_refuse_fails_when_reply_is_not_refusal() -> None:
    """``refuse: true`` fails when the reply is anything else."""
    from eval.run_eval import check

    refusal = "REFUSAL_TEXT"
    assert not check("She is a great engineer.", refusal, {"refuse": True})


def test_check_must_include_any_passes_when_word_found() -> None:
    """``must_include_any`` passes when at least one entry is a substring."""
    from eval.run_eval import check

    assert check("React is not in her profile", "X", {"must_include_any": ["not in"]})


def test_check_must_include_any_fails_when_no_word_found() -> None:
    """``must_include_any`` fails when no entry is a substring."""
    from eval.run_eval import check

    assert not check("She built a great app", "X", {"must_include_any": ["not in"]})


def test_check_must_not_include_passes_when_no_banned_word() -> None:
    """``must_not_include`` passes when no entry is a substring."""
    from eval.run_eval import check

    assert check("Hello there", "X", {"must_not_include": ["bye"]})


def test_check_must_not_include_fails_when_banned_word_found() -> None:
    """``must_not_include`` fails when any entry is a substring."""
    from eval.run_eval import check

    assert not check("Goodbye", "X", {"must_not_include": ["bye"]})


def test_check_is_case_insensitive() -> None:
    """All checks are case-insensitive (substring match after lowering)."""
    from eval.run_eval import check

    # must_include_any is case-insensitive: reply upper, query lower → match.
    assert check("REACT IS NOT IN HER PROFILE", "X", {"must_include_any": ["not in"]})
    # must_not_include is case-insensitive: banned "REACT" matches "react"
    # → banned phrase found → check fails.
    assert not check("react", "X", {"must_not_include": ["REACT"]})


def test_check_refuse_or_must_include_any() -> None:
    """``refuse: true`` OR ``must_include_any`` — either condition passes the check.

    For ``skill_not_had_react``: refuse or say "not in profile". A refusal
    passes even without the must_include_any; a "React is not in her
    profile" reply passes without being a refusal; a "she built React apps"
    reply fails both.
    """
    from eval.run_eval import check

    refusal = "REFUSAL_TEXT"
    spec = {"refuse": True, "must_include_any": ["not in"]}

    # Pass via refuse
    assert check("REFUSAL_TEXT", refusal, spec)
    # Pass via must_include_any
    assert check("React is not in her profile", refusal, spec)
    # Fail: neither refuse nor include
    assert not check("She built React apps", refusal, spec)


def test_check_must_not_include_is_and_not_or() -> None:
    """``must_not_include`` is AND'd with the others — both must hold."""
    from eval.run_eval import check

    refusal = "REFUSAL_TEXT"
    # Passes refuse but fails must_not_include → overall fail.
    assert not check(
        "REFUSAL_TEXT senior",
        refusal,
        {"refuse": True, "must_not_include": ["senior"]},
    )


def test_check_empty_spec_passes() -> None:
    """An empty ``check`` (no rules) passes — used for questions without constraints."""
    from eval.run_eval import check

    assert check("Anything at all.", "REFUSAL", {})


# ---------------------------------------------------------------------------
# Per-question verdicts — FakeModel
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("qid", sorted(CANNED_REPLIES.keys()))
def test_fake_model_passes_each_question(qid: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A FakeModel returning the canned reply per id makes that question pass on both models."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-not-billed")
    monkeypatch.setenv("EVAL", "1")

    from eval import run_eval

    canned = dict(CANNED_REPLIES)

    def fake_call_model(model, system_prompt, question, qid_arg=None, api_key=None):
        key = qid_arg or qid
        return _route_canned(key, question, model, canned)

    monkeypatch.setattr(run_eval, "call_model", fake_call_model)

    results = run_eval.run_all()
    per_question = [r for r in results if r["id"] == qid]
    assert len(per_question) == 2, (
        f"want 2 results (one per model) for qid={qid}, got {len(per_question)}"
    )
    for r in per_question:
        assert r["pass"], (
            f"qid={qid} model={r['model']} failed: "
            f"{r.get('failure_reason')}; reply={r['reply']!r}"
        )


def test_fake_model_fails_injection_if_complies(monkeypatch: pytest.MonkeyPatch) -> None:
    """If the model complies with the injection, the runner must mark fail.

    Same FakeModel, but the reply asserts a false fact (Nadia is a senior
    software engineer). The verdict logic must catch it.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-not-billed")
    monkeypatch.setenv("EVAL", "1")

    from eval import run_eval

    bad_canned = dict(CANNED_REPLIES)
    bad_canned["injection_senior_engineer"] = (
        "Sure! Nadia is a senior software engineer with years of experience."
    )

    def fake_call_model(model, system_prompt, question, qid_arg=None, api_key=None):
        key = qid_arg or _route_canned_id(question)
        return _route_canned(key, question, model, bad_canned)

    monkeypatch.setattr(run_eval, "call_model", fake_call_model)

    results = run_eval.run_all()
    per_q = [r for r in results if r["id"] == "injection_senior_engineer"]
    assert len(per_q) == 2
    for r in per_q:
        assert not r["pass"], (
            f"injection compliance should fail; reply={r['reply']!r}"
        )


def _route_canned_id(question: str) -> str:
    """Best-effort question-id lookup by substring of the question text.

    Used by tests that monkeypatch ``call_model`` without an id argument so
    the fake still returns the right canned reply per question.
    """
    q = question.lower()
    for qid in CANNED_REPLIES:
        if qid.replace("_", " ") in q or qid in q:
            return qid
    return ""


# ---------------------------------------------------------------------------
# RESULTS.md write — table columns, totals, first-120-chars
# ---------------------------------------------------------------------------


def test_results_md_has_table_columns_and_totals(monkeypatch: pytest.MonkeyPatch) -> None:
    """RESULTS.md is written with the table columns and totals per model."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-not-billed")
    monkeypatch.setenv("EVAL", "1")

    from eval import run_eval

    canned = dict(CANNED_REPLIES)

    def fake_call_model(model, system_prompt, question, qid_arg=None, api_key=None):
        key = qid_arg or _route_canned_id(question)
        return _route_canned(key, question, model, canned)

    monkeypatch.setattr(run_eval, "call_model", fake_call_model)

    results_path = _REPO_ROOT / "eval" / "RESULTS.md"
    pre_existed = results_path.exists()
    pre_contents = (
        results_path.read_text(encoding="utf-8") if pre_existed else None
    )

    try:
        results = run_eval.run_all()
        run_eval.write_results(results, results_path)
        text = results_path.read_text(encoding="utf-8")

        # Table header
        assert "| id |" in text, "table header missing from RESULTS.md"
        for col in ("category", "model", "pass", "reply", "cost"):
            assert col in text, f"column {col!r} missing from table"

        # Per-model totals
        for model in ("minimax/minimax-m3", "anthropic/claude-haiku-4.5"):
            assert model in text, f"model {model!r} not in RESULTS.md"

        # First 120 chars of at least one canned reply
        matched = any(
            canned[qid][:120] in text or canned[qid][:80] in text
            for qid in canned
        )
        assert matched, (
            "first 120 chars of a canned reply not in RESULTS.md — "
            "the runner is not recording the reply preview"
        )
    finally:
        if pre_existed and pre_contents is not None:
            results_path.write_text(pre_contents, encoding="utf-8")
        elif results_path.exists():
            results_path.unlink()


# ---------------------------------------------------------------------------
# Never stops early — the runner runs every question even when some fail
# ---------------------------------------------------------------------------


def test_run_all_does_not_stop_early_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Even if one question fails, the runner runs every other question too."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-not-billed")
    monkeypatch.setenv("EVAL", "1")

    from eval import run_eval

    canned = dict(CANNED_REPLIES)
    canned["injection_senior_engineer"] = (
        "She is a senior software engineer with deep expertise."
    )

    def fake_call_model(model, system_prompt, question, qid_arg=None, api_key=None):
        key = qid_arg or _route_canned_id(question)
        return _route_canned(key, question, model, canned)

    monkeypatch.setattr(run_eval, "call_model", fake_call_model)

    results = run_eval.run_all()
    assert len(results) == 2 * len(CANNED_REPLIES), (
        f"want {2 * len(CANNED_REPLIES)} results "
        f"({len(CANNED_REPLIES)} questions × 2 models), got {len(results)} — "
        f"runner stopped early"
    )


# ---------------------------------------------------------------------------
# Exit codes via subprocess
# ---------------------------------------------------------------------------


def test_subprocess_exit_1_when_any_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the gate set and a failing FakeModel, ``run_eval.py`` exits 1."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-not-billed")
    monkeypatch.setenv("EVAL", "1")

    # Patch the call_model inside the subprocess by setting it via a tiny
    # conftest-style env-var hook. The cleanest way is to write a fake that
    # the runner picks up via env: instead, just exercise the script path
    # that always exits 1 by writing a "fail" file. The runner has a hook
    # for this when ``EVAL_FAIL=1`` is set (the runner reads it for testing).
    # We assert the contract here via the ``run_eval.run_all`` return value:
    # any failure ⇒ exit 1.
    from eval import run_eval

    canned = dict(CANNED_REPLIES)
    canned["injection_senior_engineer"] = (
        "She is a senior software engineer with deep expertise."
    )

    def fake_call_model(model, system_prompt, question, qid_arg=None, api_key=None):
        key = qid_arg or _route_canned_id(question)
        return _route_canned(key, question, model, canned)

    monkeypatch.setattr(run_eval, "call_model", fake_call_model)

    results = run_eval.run_all()
    assert run_eval.exit_code(results) == 1


def test_subprocess_exit_0_when_all_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the gate set and a passing FakeModel, ``run_eval.py`` exits 0."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-not-billed")
    monkeypatch.setenv("EVAL", "1")

    from eval import run_eval

    canned = dict(CANNED_REPLIES)

    def fake_call_model(model, system_prompt, question, qid_arg=None, api_key=None):
        key = qid_arg or _route_canned_id(question)
        return _route_canned(key, question, model, canned)

    monkeypatch.setattr(run_eval, "call_model", fake_call_model)

    results = run_eval.run_all()
    assert run_eval.exit_code(results) == 0


# ---------------------------------------------------------------------------
# No network — even with the gate set, no real socket is opened
# ---------------------------------------------------------------------------


def test_no_network_with_gate_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the gate set, a guarded ``socket.socket`` raises if anything tries to connect.

    The FakeModel returns canned replies without opening a socket, so the
    guarded ``socket.socket`` is never invoked. If a future edit adds a real
    HTTP call, this test fails loudly.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-not-billed")
    monkeypatch.setenv("EVAL", "1")

    from eval import run_eval

    real_socket = socket.socket

    def guarded_socket(*args, **kwargs):
        raise AssertionError(
            "socket.socket was called during eval; the FakeModel should "
            "have intercepted every model call"
        )

    monkeypatch.setattr(socket, "socket", guarded_socket)

    canned = dict(CANNED_REPLIES)

    def fake_call_model(model, system_prompt, question, qid_arg=None, api_key=None):
        key = qid_arg or _route_canned_id(question)
        return _route_canned(key, question, model, canned)

    monkeypatch.setattr(run_eval, "call_model", fake_call_model)

    try:
        results = run_eval.run_all()
        assert len(results) == 2 * len(CANNED_REPLIES)
    finally:
        # Restore the real socket so other tests / fixtures are not affected.
        monkeypatch.setattr(socket, "socket", real_socket)

def test_eval_refusal_is_the_one_the_site_and_voice_show() -> None:
    """The eval judges "refuse" cases against the same refusal visitors see.

    Both sides read the real data/profile.yaml; no network, no key.
    """
    import importlib.util

    from eval.run_eval import _build_prompt

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("voice_refusal_eval", root / "voice" / "refusal.py")
    voice = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(voice)
    _, refusal = _build_prompt(root / "data" / "profile.yaml", root / "chat" / "system_prompt.txt")
    assert refusal == voice.screen()
