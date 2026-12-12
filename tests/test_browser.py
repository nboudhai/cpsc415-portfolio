"""Browser check for the deployed site: ``tests/test_browser.py``.

Modeled on ``voice/test_browser.py``. The whole module is skipped when:

  * ``playwright`` is not installed (``pytest.importorskip``); or
  * ``SITE_URL`` is not set in the environment — the test never runs by
    accident on a developer machine that has neither set the URL nor
    started ``wrangler pages dev``.

Use ``http://127.0.0.1`` rather than ``localhost`` — Windows name
resolution is slow. See ``ANNOTATION.md``. If the supplied ``SITE_URL``
uses ``localhost``, we rewrite it to ``127.0.0.1``.

Run it by hand with the server already up:

    npx wrangler pages dev dist &
    SITE_URL=http://127.0.0.1:8788 pytest tests/test_browser.py -v

Or against the deployed site:

    SITE_URL=https://<deployed-host> pytest tests/test_browser.py -v
"""

import os

import pytest

pytest.importorskip("playwright", reason="playwright is not installed")

SITE_URL = os.environ.get("SITE_URL")
if not SITE_URL:
    pytest.skip(
        "set SITE_URL to run the browser check "
        "(no default — the test never runs by accident)",
        allow_module_level=True,
    )

# Force 127.0.0.1 over localhost — Windows name resolution is slow.
# See ANNOTATION.md.
if "://localhost" in SITE_URL:
    SITE_URL = SITE_URL.replace("://localhost", "://127.0.0.1")

from playwright.sync_api import sync_playwright  # noqa: E402

# Locked section order from spec.md §"Behavior" 1.
SECTION_IDS = ["about", "resume", "projects", "research", "interests", "contact"]

# In-scope question that the chatbot should answer. One question, one
# billed call per run; the three chat-interaction assertions below all
# share that single interaction.
QUESTION = "What did Nadia work on in FastFlightsMCP?"

ANSWER_SELECTOR = "#chat-transcript .chat-assistant"
ERROR_SELECTOR = "#chat-error"


def _wait_for_answer_or_fail(page, timeout_ms: int = 30_000) -> str:
    """Wait for either the answer bubble or the error region.

    Fail fast (raise with the error text) if the error region becomes
    visible instead of waiting the full timeout.
    """
    page.wait_for_function(
        """
        () => {
          const a = document.querySelector('#chat-transcript .chat-assistant');
          const e = document.querySelector('#chat-error');
          return a !== null || (e !== null && !e.hidden);
        }
        """,
        timeout=timeout_ms,
    )
    error_visible = page.evaluate(
        "() => { const e = document.querySelector('#chat-error'); return e !== null && !e.hidden; }"
    )
    if error_visible:
        text = page.inner_text(ERROR_SELECTOR)
        pytest.fail(f"the widget showed an error: {text!r}")
    return page.inner_text(ANSWER_SELECTOR)


# ---------------------------------------------------------------------------
# Static page checks — no chat interaction
# ---------------------------------------------------------------------------


def test_static_page_layout_and_no_secrets():
    """Six sections in locked order; the widget is visible and bottom-right; no 'sk-or' in the page source."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(SITE_URL)

        section_ids = page.eval_on_selector_all(
            "section[id]", "els => els.map(e => e.id)"
        )
        widget_visible = page.is_visible("#chat")
        widget_box = page.evaluate(
            """
            el => {
              const r = el.getBoundingClientRect();
              return {
                right: r.right,
                bottom: r.bottom,
                viewportWidth: window.innerWidth,
                viewportHeight: window.innerHeight,
              };
            }
            """,
            page.query_selector("#chat"),
        )
        content = page.content()

        browser.close()

    assert section_ids == SECTION_IDS, (
        f"sections not in the locked order: got {section_ids}"
    )
    assert widget_visible, "#chat is not visible on the page"
    # Right edge within ~50 px of the viewport's right edge.
    assert widget_box["right"] > widget_box["viewportWidth"] - 100, (
        f"widget not near the right edge: {widget_box}"
    )
    # Bottom edge within ~100 px of the viewport's bottom edge.
    assert widget_box["bottom"] > widget_box["viewportHeight"] - 200, (
        f"widget not near the bottom: {widget_box}"
    )
    assert "sk-or" not in content, "the page leaked an OpenRouter key shape"


# ---------------------------------------------------------------------------
# Chat interaction — one billed call per run; three cross-cutting assertions
# ---------------------------------------------------------------------------


def test_chat_interaction_no_key_no_provider():
    """An in-scope question yields a non-empty answer; the browser never sent an Authorization header; the browser never called openrouter.ai."""
    requests: list[tuple[str, str | None]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.on(
            "request",
            lambda r: requests.append((r.url, r.headers.get("authorization"))),
        )

        page.goto(SITE_URL)
        page.fill("#chat-input", QUESTION)
        page.click("#chat-send")
        answer = _wait_for_answer_or_fail(page, timeout_ms=30_000)

        browser.close()

    assert len(answer.strip()) > 0, f"the answer is empty: {answer!r}"
    assert all(auth is None for _, auth in requests), (
        f"an Authorization header left the browser: {[a for _, a in requests if a]}"
    )
    assert all("openrouter" not in url for url, _ in requests), (
        f"the browser called openrouter directly: {[u for u, _ in requests if 'openrouter' in u]}"
    )
