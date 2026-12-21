# To do

## Before portfolio-final

* [x] Profile complete; validate_profile.py --strict passes.
* [x] Site, chat function, widget; deployed with the four checks.
* [x] Adversarial eval: 15 questions, two models, hand review in CHECKS.md.
* [x] Styling pass (assets/site.css).
* [x] ANNOTATION.md: four answers in my own words, from the raw notes.
* [x] Tag portfolio-final; Moodle: repo URL, tag, https://nadia-bmaguire.pages.dev

## After

* [ ] Rotate the site key (portfolio-site) when the one-month expiry reminder arrives.
* [ ] A better eval checker (or a model judge) instead of word lists.
* [ ] Voice and tool paths still use the Sam Rivera stand-in profile (out of scope for portfolio-final).
* [ ] voice/test_browser.py: fail fast on #error instead of waiting 120 s.
* [ ] tests/test_browser.py may read the greeting bubble as the answer; make it wait for the bot bubble after the visitor's message.
* [x] voice/tests: test_refusal.py fails 2 tests on main (found 2026-12-19): the refusal constant no longer matches spec.md word for word. Pre-existing, not caused by the chat-judgment-questions branch.
* [ ] Chat: judgment replies run ~70-90 words against a 60-word cap, and one said "shipped production code" (profile says coursework and research, not industry). Watch; tune only if a visitor notices.
* [x] Cause of the test_refusal.py failures: spec.md no longer contains the marker '=== OUT-OF-SCOPE MESSAGE (use verbatim) ===' that spec_message() splits on (likely lost in the Dec 14 spec rewrite). Fix: restore the block from git history.

* [ ] The refusal's wording ("exactly the kind of thing Nadia likes answering in her own words") fits personal questions but reads oddly for off-topic ones (e.g. a cookie recipe). Reword to fit both; it is one constant checked word for word against spec.md and voice/refusal.py, so change all three together.
