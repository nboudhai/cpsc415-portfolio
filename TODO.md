\# To do before November 30 (portfolio milestone: deployed)



\- \[ ] data/profile.yaml line 2: reword the header comment so it no longer

&#x20;     contains TODO\_FILL\_IN (otherwise --strict always fails).

\- \[ ] spec.md "Cost estimate": add the measured voice-turn total from

&#x20;     voice/CHECKS.md "One turn".

\- \[ ] spec.md: hosting decision, the rejected alternative, a site-only key with

&#x20;     a credit limit, route caps (weeks/07/hosting.md).

\- \[ ] Check whether Cloudflare Pages Functions run Python; the chatbot design

&#x20;     depends on it (plan.md Risk 1 and Risk 7).

\- \[ ] spec.md system prompt: switch to the OUT\_OF\_SCOPE token

&#x20;     (intent/voice.md constraint 15).

\- \[ ] spec.md contradictions: chat.ts vs Python; "Node" build script vs

&#x20;     build\_site.py; dist/ vs assets/ profile.json; Behavior 7 vs inlined profile.

\- \[ ] spec.md model comparison: reword or actually run it; the five-probe

&#x20;     results are described as if run, but plan step 7 has not happened.

\- \[ ] Adversarial test set: at least 10 questions covering the five required

&#x20;     categories (spec has 5).

\- \[ ] Fill in data/profile.yaml and swap it in for the voice stand-in.

\- \[ ] spec.md system prompt: a question the profile only half covers gets no

&#x20;     answer at all. The Week 7 stand-in refused own-01's whole question:

&#x20;     the receipt reader's breaks field is in the profile and the CPSC 415

&#x20;     skills are not, and the prompt's rule is whole-question. Decide the

&#x20;     rule for the real chatbot: answer the part the profile covers, say

&#x20;     plainly that the rest is not in there, and refuse only that.

\- \[ ] voice/test_browser.py: the billed test polls `#transcript` only,
&#x20;     so a refused recording (or any failure) sits there for 120 s
&#x20;     before the timeout fires. Also watch `#error` and fail fast
&#x20;     when it becomes visible — a 502 should cost seconds, not
&#x20;     minutes.


# To do before portfolio-final (December 14)

- [x] profile.yaml experience bullets reworked (Community Assistant, FYSM, Barista, Sutton Trust).
- [ ] profile.yaml research abstract: replace [what you did] with my FC work, remove the marker.
- [ ] profile.yaml skills: JavaScript (where shipped?) or move it to learning.
- [ ] profile.yaml interests: replace the placeholder interest.
- [ ] profile.yaml not_yet: 3-4 real items with reasons in my own words.
- [ ] Check "originally from Belfast" and FitLab's model-comparison sentence.
- [ ] validate_profile.py --strict passes before deploy.

