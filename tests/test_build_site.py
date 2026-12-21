"""Tests for ``scripts/build_site.py``.

The build script is run in isolation: ``tmp_path`` is treated as a fresh repo
root with a fixture profile and a fixture prompt. The real
``data/profile.yaml`` and the real ``chat/system_prompt.txt`` are never read,
so the suite proves the build is repeatable from inputs alone.

Coverage:

  * Six ``<section>`` elements in the locked order
    About → Resume → Projects → Research → Interests → Contact.
  * Every project card on the page carries all four reflection fields
    (``what_is_this``, ``why_this_choice``, ``what_breaks``,
    ``what_did_i_learn``) by value.
  * The raw YAML is **not** in the rendered HTML — the chatbot's profile
    reaches the function via the generated module, never via the page. We
    assert by checking a YAML-comment marker that exists only in the fixture.
  * No ``sk-or-v1-…`` shape (an OpenRouter API key) appears anywhere in the
    build output.
  * ``chat/generated.js`` exists and exports ``SYSTEM_PROMPT`` and ``REFUSAL``
    with the expected shapes.
  * ``REFUSAL`` contains the rendered name, email, and LinkedIn URL — the
    template tokens are gone.
  * ``assets/chat.js`` and ``assets/site.css`` are copied to ``dist/assets/``.
  * The chat widget scaffolding (``<script src="assets/chat.js">`` and a
    ``<label>``) is rendered into ``dist/index.html`` when an assets dir
    is provided.
  * An invalid profile (schema error) makes ``build()`` raise; nothing is
    written.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

# Ensure repo root is on sys.path so the imports below resolve whether
# pytest is invoked from the repo root or from elsewhere.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.build_site import build  # noqa: E402

# Locked section order from spec.md §"Behavior" 1.
SECTION_IDS = ["about", "resume", "projects", "research", "interests", "contact"]

# A YAML comment that only lives in the raw profile fixture. If the build
# ever inlined the raw YAML into the HTML, this string would show up.
_YAML_COMMENT_MARKER = "yaml-only-marker-not-in-html"

# OpenRouter API key shape. Real keys look like ``sk-or-v1-`` followed by
# 32+ hex chars. We match the prefix plus 16+ hex chars so a future key
# shape change cannot silently bypass this gate.
_KEY_SHAPE = re.compile(r"sk-or-v1-[0-9a-f]{16,}")

# A minimal system prompt template that uses the {{PROFILE}} placeholder.
# The build script substitutes the validated profile for this placeholder.
_PROMPT_TEMPLATE = (
    "You are a chatbot answering only from this profile:\n\n"
    "{{PROFILE}}\n\n"
    "If nothing in the profile answers the question, reply OUT_OF_SCOPE.\n"
)

# A minimal passing profile with one project, one skill, and a not_yet entry.
# The marker comment is the first non-blank line so a stale cache cannot
# fool the "no raw YAML" check.
_MIN_PROFILE = f"""\
# {_YAML_COMMENT_MARKER}
profile:
  name: "Nadia Boudhaim Maguire"
  tagline: "Computer Science student at Trinity College"
  location: "Hartford, CT"
  pronouns: "she/her"

about:
  short_bio: "CS student who likes to make things."
  long_bio: "Longer bio for chatbot grounding."

projects:
  - id: "hello-world"
    title: "Hello World"
    role: "Solo developer"
    dates:
      start: "2025-09"
      end: "present"
    what_is_this: "A small project."
    why_this_choice: "Because."
    what_breaks: "Nothing really."
    what_did_i_learn: "How to ship."

research: []

resume:
  education: []
  experience: []

interests:
  - name: "Reading"
    description: "Fiction and non-fiction."

skills:
  - name: "Python"
    level: "shipped"
    context: "Used in three shipped projects."

not_yet:
  - topic: "Kubernetes in production"
    why: "I have not needed it for any of my shipped projects, and the learning curve looks steep for what I'd gain right now."

contact:
  email: "nadia@example.com"
  linkedin: "https://www.linkedin.com/in/nadia"
"""

# A profile with one project whose ``what_is_this`` field is missing.
# Must fail schema validation.
_BAD_PROFILE = """\
profile:
  name: "Test"
  tagline: "Tag"
  location: "Here"
about:
  short_bio: "S"
  long_bio: "L"
projects:
  - id: "broken"
    title: "T"
    role: "R"
    dates:
      start: "2025-09"
      end: "present"
    # what_is_this missing on purpose
    why_this_choice: "W"
    what_breaks: "B"
    what_did_i_learn: "L"
research: []
resume:
  education: []
  experience: []
interests: []
skills: []
not_yet:
  - topic: "K"
    why: "I have not needed it for any of my shipped projects, and the learning curve looks steep for what I'd gain right now."
contact:
  email: "nadia@example.com"
  linkedin: "https://www.linkedin.com/in/nadia"
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_profile(tmp_path: Path, body: str = _MIN_PROFILE) -> Path:
    p = tmp_path / "profile.yaml"
    p.write_text(body, encoding="utf-8")
    return p


def _write_prompt(tmp_path: Path, body: str = _PROMPT_TEMPLATE) -> Path:
    p = tmp_path / "system_prompt.txt"
    p.write_text(body, encoding="utf-8")
    return p


def _build_into(tmp_path: Path) -> tuple[Path, Path]:
    """Write the fixtures and run ``build`` into tmp dirs. Return (out_dir, chat_dir)."""
    profile = _write_profile(tmp_path)
    prompt = _write_prompt(tmp_path)
    out_dir = tmp_path / "dist"
    chat_dir = tmp_path / "chat"
    chat_dir.mkdir()
    build(profile, prompt, out_dir, chat_dir)
    return out_dir, chat_dir


# ---------------------------------------------------------------------------
# Section order
# ---------------------------------------------------------------------------


def test_six_sections_in_locked_order(tmp_path: Path) -> None:
    """Six <section> blocks in the order About → Resume → Projects → Research → Interests → Contact."""
    out_dir, _ = _build_into(tmp_path)
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    section_ids = re.findall(r'<section id="([^"]+)"', html)
    assert section_ids == SECTION_IDS, (
        f"want {SECTION_IDS}, got {section_ids}"
    )


# ---------------------------------------------------------------------------
# Project reflection fields
# ---------------------------------------------------------------------------


def test_every_project_card_shows_four_reflection_fields(tmp_path: Path) -> None:
    """Each project card on the page carries all four reflection fields by value."""
    out_dir, _ = _build_into(tmp_path)
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    for value in ("A small project.", "Because.", "Nothing really.", "How to ship."):
        assert value in html, f"project reflection value {value!r} missing from HTML"


def test_not_yet_inventory_is_on_the_page(tmp_path: Path) -> None:
    """Every not_yet entry is shown with its reason, in About next to Skills."""
    out_dir, _ = _build_into(tmp_path)
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "Not yet" in html, "no Not yet heading on the page"
    assert "Kubernetes in production" in html, "not_yet topic missing from HTML"
    assert "the learning curve looks steep" in html, "not_yet reason missing from HTML"
    about = html.index('<section id="about">')
    resume = html.index('<section id="resume">')
    assert about < html.index("Kubernetes in production") < resume, (
        "not_yet should sit in the About section, next to Skills"
    )


# ---------------------------------------------------------------------------
# No raw YAML in the HTML
# ---------------------------------------------------------------------------


def test_raw_yaml_marker_not_in_html(tmp_path: Path) -> None:
    """A YAML-comment marker that exists only in the fixture must not appear in the HTML."""
    out_dir, _ = _build_into(tmp_path)
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert _YAML_COMMENT_MARKER not in html, (
        f"raw YAML marker {_YAML_COMMENT_MARKER!r} found in HTML — profile was inlined into the page"
    )


# ---------------------------------------------------------------------------
# No API-key shape in the build output
# ---------------------------------------------------------------------------


def test_no_openrouter_key_shape_in_dist(tmp_path: Path) -> None:
    """No ``sk-or-v1-<hex>`` shape anywhere in the public build output."""
    out_dir, _ = _build_into(tmp_path)
    for f in out_dir.rglob("*"):
        if f.is_file():
            text = f.read_text(encoding="utf-8", errors="ignore")
            match = _KEY_SHAPE.search(text)
            assert match is None, (
                f"secret shape in {f}: {match.group(0)!r}"
            )


# ---------------------------------------------------------------------------
# chat/generated.js shape and exports
# ---------------------------------------------------------------------------


def test_generated_js_exists_and_exports_system_prompt_and_refusal(tmp_path: Path) -> None:
    """chat/generated.js is an ES module that exports SYSTEM_PROMPT and REFUSAL."""
    _, chat_dir = _build_into(tmp_path)
    gen = chat_dir / "generated.js"
    assert gen.exists(), f"chat/generated.js not written at {gen}"

    src = gen.read_text(encoding="utf-8")
    assert "export const SYSTEM_PROMPT" in src, "SYSTEM_PROMPT export missing"
    assert "export const REFUSAL" in src, "REFUSAL export missing"

    # Run the module so we know it parses and the exports are strings.
    result = subprocess.run(
        ["node", "--input-type=module", "-e", src],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"generated.js did not run as an ES module: stderr={result.stderr}"
    )


def test_system_prompt_substitutes_profile(tmp_path: Path) -> None:
    """The {{PROFILE}} placeholder is replaced by something the model can read."""
    _, chat_dir = _build_into(tmp_path)
    gen = chat_dir / "generated.js"

    # Capture the exports by importing them and re-exporting.
    src = (
        gen.read_text(encoding="utf-8")
        + "\nprocess.stdout.write(JSON.stringify({SYSTEM_PROMPT, REFUSAL}));\n"
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", src],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"node failed: stderr={result.stderr}"
    exports = json.loads(result.stdout)
    assert "{{PROFILE}}" not in exports["SYSTEM_PROMPT"], (
        "profile placeholder was not substituted"
    )
    assert "Nadia Boudhaim Maguire" in exports["SYSTEM_PROMPT"]
    assert isinstance(exports["SYSTEM_PROMPT"], str)
    assert isinstance(exports["REFUSAL"], str)


def test_refusal_renders_name_email_and_linkedin(tmp_path: Path) -> None:
    """REFUSAL contains the profile name, email, and LinkedIn URL — no template tokens left."""
    _, chat_dir = _build_into(tmp_path)
    gen = chat_dir / "generated.js"
    src = (
        gen.read_text(encoding="utf-8")
        + "\nprocess.stdout.write(JSON.stringify(REFUSAL));\n"
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", src],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"node failed: stderr={result.stderr}"
    refusal = json.loads(result.stdout)
    assert "Nadia" in refusal
    assert "nadia@example.com" in refusal
    assert "linkedin.com" in refusal
    for token in ("{{NAME}}", "{{EMAIL}}", "{{LINKEDIN}}", "{name}", "{email}", "{linkedin}"):
        assert token not in refusal, f"unrendered template token {token!r} in REFUSAL"


def test_refusal_is_one_template_one_rendering(tmp_path: Path) -> None:
    """The chat site's REFUSAL is voice/refusal.py's template, filled in the same way.

    voice/refusal.screen() uses the first name and writes "LinkedIn at <url>". The
    site must say exactly the same thing, so the two can never drift apart again.
    """
    import importlib.util

    import yaml

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("voice_refusal", root / "voice" / "refusal.py")
    voice = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(voice)

    _, chat_dir = _build_into(tmp_path)
    fixture = yaml.safe_load(_write_profile(tmp_path).read_text(encoding="utf-8"))
    expected = voice.REFUSAL.format(
        name=fixture["profile"]["name"].split()[0],
        email=fixture["contact"]["email"],
        linkedin=f"at {fixture['contact']['linkedin']}",
    )
    src = (
        (chat_dir / "generated.js").read_text(encoding="utf-8")
        + "\nprocess.stdout.write(JSON.stringify(REFUSAL));\n"
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", src],
        capture_output=True,
        encoding="utf-8",  # node prints UTF-8; the Windows default codepage garbles the em dash
        check=False,
    )
    assert result.returncode == 0, f"node failed: stderr={result.stderr}"
    assert json.loads(result.stdout) == expected

# ---------------------------------------------------------------------------
# Build fails on invalid input
# ---------------------------------------------------------------------------


def test_build_fails_on_invalid_profile(tmp_path: Path) -> None:
    """A profile that fails schema validation makes build() raise and write nothing."""
    profile = tmp_path / "profile.yaml"
    profile.write_text(_BAD_PROFILE, encoding="utf-8")
    prompt = _write_prompt(tmp_path)
    out_dir = tmp_path / "dist"
    chat_dir = tmp_path / "chat"
    chat_dir.mkdir()

    with pytest.raises(Exception):
        build(profile, prompt, out_dir, chat_dir)

    assert not (out_dir / "index.html").exists(), "index.html should not be written on validation failure"
    assert not (chat_dir / "generated.js").exists(), "generated.js should not be written on validation failure"


# ---------------------------------------------------------------------------
# Chat widget scaffolding — assets copied and referenced from index.html
# ---------------------------------------------------------------------------


def test_build_copies_widget_assets(tmp_path: Path) -> None:
    """``assets/chat.js`` and ``assets/site.css`` are copied to ``dist/assets/``."""
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "chat.js").write_text("// chat widget stub\n", encoding="utf-8")
    (assets_dir / "site.css").write_text("/* site css stub */\n", encoding="utf-8")

    profile = _write_profile(tmp_path)
    prompt = _write_prompt(tmp_path)
    out_dir = tmp_path / "dist"
    chat_dir = tmp_path / "chat"
    chat_dir.mkdir()
    build(profile, prompt, out_dir, chat_dir, assets_dir)

    assert (out_dir / "assets" / "chat.js").read_text(encoding="utf-8") == "// chat widget stub\n"
    assert (out_dir / "assets" / "site.css").read_text(encoding="utf-8") == "/* site css stub */\n"


def test_dist_index_html_includes_widget_script_and_label(tmp_path: Path) -> None:
    """``dist/index.html`` references the widget script and contains a ``<label>`` for the input."""
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "chat.js").write_text("// stub\n", encoding="utf-8")
    (assets_dir / "site.css").write_text("/* stub */\n", encoding="utf-8")

    profile = _write_profile(tmp_path)
    prompt = _write_prompt(tmp_path)
    out_dir = tmp_path / "dist"
    chat_dir = tmp_path / "chat"
    chat_dir.mkdir()
    build(profile, prompt, out_dir, chat_dir, assets_dir)

    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "assets/chat.js" in html, "widget script tag missing from index.html"
    assert "<label" in html, "label tag missing from index.html"
