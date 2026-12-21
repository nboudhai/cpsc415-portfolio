#!/usr/bin/env python3
"""Build ``dist/index.html`` and ``chat/generated.js`` from ``data/profile.yaml``.

Two outputs:

  * ``dist/index.html`` — the six static sections in the locked order
    (About → Resume → Projects → Research → Interests → Contact). The raw
    YAML is **not** inlined into the page: the chatbot's profile reaches
    the function via ``chat/generated.js``, never via the HTML. A visitor
    who views the page source sees the page, not the chatbot's grounding.

  * ``chat/generated.js`` — a generated ES module exporting two string
    constants the function imports by relative path:

      - ``SYSTEM_PROMPT`` — ``chat/system_prompt.txt`` with the validated
        profile substituted for the ``{{PROFILE}}`` placeholder.
      - ``REFUSAL`` — the refusal text rendered with ``name``, ``email``,
        and ``linkedin`` filled in from the profile (one template, one
        rendering, same pattern as ``voice/refusal.py``).

    Wrangler's import resolver bundles this module into
    ``functions/api/chat.js`` at deploy time, so it never appears as a
    separate asset in ``dist/`` (``dist/`` is public).

If profile validation fails, ``build()`` raises — nothing is written.

CLI:

    python scripts/build_site.py                            # defaults
    python scripts/build_site.py --profile path/to/yaml \\
        --prompt path/to/prompt --out path/to/dist \\
        --chat path/to/chat-dir
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import shutil
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

# Ensure repo root is on sys.path so ``from profile_schema import Profile``
# resolves whether this file is run as a script or imported by tests.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from profile_schema import Profile  # noqa: E402


# Locked section order from spec.md §"Behavior" 1.
_SECTION_ORDER = ("about", "resume", "projects", "research", "interests", "contact")

# Display title per section id.
_SECTION_TITLES = {
    "about": "About",
    "resume": "Resume",
    "projects": "Projects",
    "research": "Research",
    "interests": "Interests",
    "contact": "Contact",
}

# The refusal text rendered into chat/generated.js.REFUSAL. Same shape as
# voice/refusal.py: one template, one rendering, no SDK. The model never
# sees this string; chat.js replaces any reply containing ``OUT_OF_SCOPE``
# anywhere with this exact rendering.
_REFUSAL_TEMPLATE = (
    "That's beyond what I have here, but it's exactly the kind of thing {name} "
    "likes answering in her own words. Email is the best way to reach her at "
    "{email} — she'd be happy to write back. You can also connect with her on "
    "LinkedIn {linkedin}."
)


def _esc(value: str) -> str:
    """HTML-escape a string for safe inclusion in the page."""
    return html_lib.escape(value, quote=True)


def _render_html(profile: Profile, include_widget: bool = False) -> str:
    """Render the single-page HTML. Six <section> blocks in the locked order.

    When ``include_widget`` is true, the chat widget scaffolding is added:
    a stylesheet link in the head, and a ``<div id="chat">`` (with a
    ``<label>``, an input, a transcript, and an error region) plus the
    ``<script>`` tag for ``assets/chat.js`` at the end of the body.
    """
    info = profile.profile
    name = _esc(info.name)
    tagline = _esc(info.tagline)
    location = _esc(info.location)
    pronouns_block = f" ({_esc(info.pronouns)})" if info.pronouns else ""

    # Header contact pills — email + LinkedIn + every extra link. Same
    # .contact-pill styling is reused by the Contact section below.
    pill_items = [
        f'<a class="contact-pill" href="mailto:{_esc(profile.contact.email)}">{_esc(profile.contact.email)}</a>',
        f'<a class="contact-pill" href="{_esc(str(profile.contact.linkedin))}">LinkedIn</a>',
    ]
    pill_items.extend(
        f'<a class="contact-pill" href="{_esc(str(link.url))}">{_esc(link.label)}</a>'
        for link in profile.contact.links
    )
    header_pills = (
        f'  <div class="contact-pills">\n    {"".join(pill_items)}\n  </div>\n'
    )

    # Skills chips — every entry in profile.skills, level-modulated by class.
    skill_items = "".join(
        f'    <li><span class="skill {_esc(s.level)}">{_esc(s.name)}</span></li>\n'
        for s in profile.skills
    )
    skills_block = (
        f"  <h3>Skills</h3>\n"
        f'  <ul class="skills-chips">\n{skill_items}  </ul>\n'
        f'  <p class="skills-legend">\n'
        f'    <span class="skill shipped">Shipped</span>\n'
        f'    <span class="skill learning">Learning</span>\n'
        f"    <span>— used in a shipped project vs. actively working on now</span>\n"
        f"  </p>\n"
    )

    # Not yet - skills deliberately not prioritized, each with its reason.
    # Shown under Skills so a visitor sees what was left out and why.
    not_yet_items = "".join(
        f"    <li><strong>{_esc(n.topic)}</strong> - {_esc(n.why)}</li>\n"
        for n in profile.not_yet
    )
    not_yet_block = (
        f"  <h3>Not yet</h3>\n"
        f'  <p class="not-yet-intro">Deliberately not prioritized, and why.</p>\n'
        f'  <ul class="not-yet">\n{not_yet_items}  </ul>\n'
    )

    sections: list[str] = []
    # ABOUT — long bio toggle sits directly under the short bio (above
    # Skills). The two <span>s inside <summary> are swapped by CSS based
    # on the <details open> state, so the same <details>/<summary>
    # element reads "Read more about me ›" closed and "Show less ›"
    # open without any JS.
    sections.append(
        f'<section id="about">\n'
        f"  <h2>About</h2>\n"
        f"  <p><strong>{name}</strong> — {tagline}</p>\n"
        f"  <p>{location}{pronouns_block}</p>\n"
        f"  <p>{_esc(profile.about.short_bio)}</p>\n"
        f'  <details>\n'
        f'    <summary><span class="details-closed">Read more about me</span><span class="details-open">Show less</span></summary>\n'
        f"    <p>{_esc(profile.about.long_bio)}</p>\n"
        f"  </details>\n"
        f"{skills_block}"
        f"{not_yet_block}"
        f"</section>"
    )

    # RESUME
    edu_items = "".join(
        "<li>"
        f"<strong>{_esc(e.institution)}</strong> — {_esc(e.degree)}, {_esc(e.field)} "
        f"({_esc(e.dates.start)} – {_esc(e.dates.end)})"
        + (f": {_esc(e.notes)}" if e.notes else "")
        + "</li>"
        for e in profile.resume.education
    ) or "<li>(none)</li>"
    exp_items = "".join(
        "<li>"
        f"<strong>{_esc(x.org)}</strong> — {_esc(x.role)} "
        f"({_esc(x.dates.start)} – {_esc(x.dates.end)})"
        f"<ul>{''.join(f'<li>{_esc(b)}</li>' for b in x.bullets)}</ul>"
        "</li>"
        for x in profile.resume.experience
    ) or "<li>(none)</li>"
    sections.append(
        f'<section id="resume">\n'
        f"  <h2>Resume</h2>\n"
        f"  <h3>Education</h3>\n"
        f"  <ul>{edu_items}</ul>\n"
        f"  <h3>Experience</h3>\n"
        f"  <ul>{exp_items}</ul>\n"
        f"</section>"
    )

    # PROJECTS — every project card carries all four reflection fields.
    proj_items = "".join(
        "<li>"
        f"<h3>{_esc(p.title)}</h3>"
        f"<p><strong>{_esc(p.role)}</strong> "
        f"({_esc(p.dates.start)} – {_esc(p.dates.end)})"
        + (f" — {', '.join(_esc(t) for t in p.technologies)}" if p.technologies else "")
        + "</p>"
        + (
            "<p>"
            + " ".join(
                f'<a href="{_esc(str(link.url))}">{_esc(link.label)}</a>'
                for link in p.links
            )
            + "</p>"
            if p.links
            else ""
        )
        + "<dl>"
        f"<dt>What is this</dt><dd>{_esc(p.what_is_this)}</dd>"
        f"<dt>Why this choice</dt><dd>{_esc(p.why_this_choice)}</dd>"
        f"<dt>What breaks</dt><dd>{_esc(p.what_breaks)}</dd>"
        f"<dt>What I learned</dt><dd>{_esc(p.what_did_i_learn)}</dd>"
        "</dl>"
        "</li>"
        for p in profile.projects
    ) or "<li>(none)</li>"
    sections.append(
        f'<section id="projects">\n'
        f"  <h2>Projects</h2>\n"
        f"  <ul>{proj_items}</ul>\n"
        f"</section>"
    )

    # RESEARCH
    res_items = "".join(
        "<li>"
        f"<h3>{_esc(r.title)}</h3>"
        f"<p><em>{_esc(r.venue)}</em>, {r.year}</p>"
        + (f"<p>{_esc(r.abstract)}</p>" if r.abstract else "")
        + (
            "<p>"
            + " ".join(
                f'<a href="{_esc(str(link.url))}">{_esc(link.label)}</a>'
                for link in r.links
            )
            + "</p>"
            if r.links
            else ""
        )
        + "</li>"
        for r in profile.research
    ) or "<li>(none)</li>"
    sections.append(
        f'<section id="research">\n'
        f"  <h2>Research</h2>\n"
        f"  <ul>{res_items}</ul>\n"
        f"</section>"
    )

    # INTERESTS — title and description are separate elements; no colon.
    interest_items = "".join(
        f"<li><h3>{_esc(i.name)}</h3><p>{_esc(i.description)}</p></li>"
        for i in profile.interests
    ) or "<li>(none)</li>"
    sections.append(
        f'<section id="interests">\n'
        f"  <h2>Interests</h2>\n"
        f"  <ul>{interest_items}</ul>\n"
        f"</section>"
    )

    # CONTACT
    extra_links = " ".join(
        f'<a class="contact-pill" href="{_esc(str(link.url))}">{_esc(link.label)}</a>'
        for link in profile.contact.links
    )
    sections.append(
        f'<section id="contact">\n'
        f"  <h2>Contact</h2>\n"
        f'  <p><a class="contact-pill" href="mailto:{_esc(profile.contact.email)}">{_esc(profile.contact.email)}</a></p>\n'
        f'  <p><a class="contact-pill" href="{_esc(str(profile.contact.linkedin))}">LinkedIn</a></p>\n'
        + (f"  <p>{extra_links}</p>\n" if extra_links else "")
        + f"</section>"
    )

    body = "\n".join(sections)

    extra_head = ""
    extra_body = ""
    if include_widget:
        extra_head = '  <link rel="stylesheet" href="assets/site.css">\n'
        # Chat panel — drag-to-resize grip in the top-left corner.
        # The grip is role="button" + tabindex="0" so keyboard users can
        # focus it and arrow-key resize; ``aria-label`` is the accessible
        # name. ``touch-action: none`` (in the CSS) keeps the browser
        # from scrolling the page on touch devices. The grip is the
        # first DOM child but ``position: absolute`` so it doesn't take
        # part in the panel's flex column.
        extra_body = (
            '  <div id="chat">\n'
            '    <div id="chat-grip" role="button" tabindex="0" '
            'aria-label="Resize chat">\n'
            '      <svg viewBox="0 0 16 16" fill="none" '
            'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
            'aria-hidden="true">'
            '<line x1="3" y1="13" x2="13" y2="3"/>'
            '<line x1="6" y1="13" x2="13" y2="6"/>'
            '<line x1="9" y1="13" x2="13" y2="9"/>'
            '</svg>\n'
            '    </div>\n'
            '    <form id="chat-form">\n'
            '      <label for="chat-input">Ask me about Nadia</label>\n'
            '      <input id="chat-input" type="text" autocomplete="off" '
            'aria-label="Your question">\n'
            '      <button id="chat-send" type="submit">Send</button>\n'
            '    </form>\n'
            '    <div id="chat-transcript" aria-live="polite" aria-atomic="false"></div>\n'
            '    <div id="chat-error" role="alert" hidden></div>\n'
            '  </div>\n'
            '  <script src="assets/chat.js" defer></script>'
        )

    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"  <title>{name}</title>\n"
        f"{extra_head}"
        "</head>\n"
        "<body>\n"
        "  <header>\n"
        f"    <h1>{name}</h1>\n"
        f"    <p>{tagline}</p>\n"
        f"{header_pills}"
        "  </header>\n"
        f"{body}\n"
        f"{extra_body}\n"
        "</body>\n"
        "</html>\n"
    )


def _copy_widget_assets(assets_dir: Path, out_dir: Path) -> None:
    """Copy ``chat.js`` and (if present) ``site.css`` from ``assets_dir`` to ``out_dir/assets/``.

    A missing ``site.css`` is fine — the widget works without styles, just
    not positioned bottom-right. A missing ``chat.js`` is a misconfiguration
    the caller should have caught; we let it raise so the failure is loud.
    """
    src_chat = assets_dir / "chat.js"
    if not src_chat.exists():
        raise FileNotFoundError(
            f"widget script not found: {src_chat} — assets_dir must contain chat.js"
        )

    dst = out_dir / "assets"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_chat, dst / "chat.js")

    src_css = assets_dir / "site.css"
    if src_css.exists():
        shutil.copy2(src_css, dst / "site.css")


def _make_generated_js(system_prompt: str, refusal: str) -> str:
    """Produce the ES module Wrangler bundles into ``functions/api/chat.js``.

    Both exports are string literals, so the module can be evaluated by
    ``node --input-type=module -e`` (used by the no-key tests).
    """
    return (
        "// GENERATED by scripts/build_site.py — do not edit by hand.\n"
        "// Re-run `python scripts/build_site.py` to regenerate.\n"
        "// Wrangler's import resolver bundles this module into functions/api/chat.js\n"
        "// at deploy time, so it never appears as a separate asset in dist/.\n"
        "\n"
        f"export const SYSTEM_PROMPT = {json.dumps(system_prompt)};\n"
        f"export const REFUSAL = {json.dumps(refusal)};\n"
    )


def build(
    profile_path: Path,
    prompt_path: Path,
    out_dir: Path,
    chat_dir: Path,
    assets_dir: Path | None = None,
) -> None:
    """Validate ``profile_path``, render ``out_dir/index.html``, copy widget assets, write ``chat_dir/generated.js``.

    When ``assets_dir`` is provided and points at a directory containing
    ``chat.js`` (and optionally ``site.css``), the rendered ``index.html``
    includes the chat widget scaffolding and the assets are copied to
    ``out_dir/assets/``. Without ``assets_dir``, the page has no widget —
    the schema, validator, and ``chat/generated.js`` all still work, so
    the build's no-widget mode is the unit-test mode.

    Raises on schema error or YAML parse error — nothing is written.
    """
    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    profile = Profile.model_validate(raw)

    include_widget = assets_dir is not None and assets_dir.exists()

    out_dir.mkdir(parents=True, exist_ok=True)
    chat_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "index.html").write_text(
        _render_html(profile, include_widget=include_widget),
        encoding="utf-8",
    )

    if include_widget:
        _copy_widget_assets(assets_dir, out_dir)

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

    (chat_dir / "generated.js").write_text(
        _make_generated_js(system_prompt, refusal),
        encoding="utf-8",
    )


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Build dist/index.html and chat/generated.js from data/profile.yaml. "
            "Refuses to write on schema or YAML errors."
        )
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
        default=str(_REPO_ROOT / "dist"),
        help="Output directory for index.html (default: dist).",
    )
    parser.add_argument(
        "--chat",
        default=str(_REPO_ROOT / "chat"),
        help="Directory chat/generated.js is written to (default: chat).",
    )
    parser.add_argument(
        "--assets-dir",
        default=str(_REPO_ROOT / "assets"),
        help=(
            "Directory holding assets/chat.js (and optional assets/site.css). "
            "When this directory exists, the widget scaffolding is rendered "
            "into index.html and the assets are copied to <out>/assets/. "
            "(default: assets)."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    profile_path = Path(args.profile)
    prompt_path = Path(args.prompt)
    out_dir = Path(args.out)
    chat_dir = Path(args.chat)
    assets_dir = Path(args.assets_dir)

    if not profile_path.exists():
        print(f"profile not found: {profile_path}", file=sys.stderr)
        return 2
    if not prompt_path.exists():
        print(f"prompt not found: {prompt_path}", file=sys.stderr)
        return 2

    try:
        build(profile_path, prompt_path, out_dir, chat_dir, assets_dir)
    except ValidationError as e:
        print(f"profile validation FAILED: {e}", file=sys.stderr)
        return 1
    except yaml.YAMLError as e:
        print(f"YAML parse error in {profile_path}: {e}", file=sys.stderr)
        return 1

    print(f"built {out_dir / 'index.html'}")
    print(f"built {chat_dir / 'generated.js'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
