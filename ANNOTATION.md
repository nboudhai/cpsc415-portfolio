## What is this?

It is a one-page portfolio built from a single `data/profile.yaml` file with six sections: about, résumé, projects, research, interests, and contact. Every project entry lays out four specific fields: what it is, why I built it, what breaks, and what I learned.

To help recruiters and prepare for Prof. Kousen's live demo, the site includes a chatbot that answers questions strictly from that profile data. If someone asks about something not covered, the model outputs `OUT_OF_SCOPE` and the server code swaps in a clean refusal with my email and LinkedIn. The site is live at `nadia-bmaguire.pages.dev` with the API key kept safely inside the server function rather than the browser. I tested it against 15 adversarial questions across two models (`CHECKS.md`), and intentionally left out extras like conversation memory, streaming, a contact form, or the voice and tool features from the Week 7 and 8 local labs.

## Why this choice?

I used YAML paired with Pydantic so the profile is easy to edit by hand while code catches mistakes, including a `--strict` flag that blocks deployment if any placeholders are left behind. Everything runs on plain HTML and JavaScript without a framework, hosted on Cloudflare Pages because it is free and includes a built-in secret store. Because Pages Functions run JavaScript and Workers have no file system, a Python build step bakes the prompt and profile into a `generated.js` file outside of the public `dist/` folder, while Python still handles the tests and evals.

For safety and reliability, the server writes the refusal text directly in code so the model cannot hallucinate a broken link, and any appearance of the `OUT_OF_SCOPE` token rejects the whole message rather than risking a half-invented answer. I also chose Haiku over minimax: even though minimax is about seven times cheaper, it returned a blank chat bubble on a React question, and reliability matters most during a live demo. Finally, I locked the site to a dedicated API key with a $2 spending cap and a one-month expiration so any potential leak is tightly contained.

## What breaks?

* **Rigid eval checks:** In the first eval run, 8 out of 11 flagged "failures" were actually accurate answers phrased differently, like "not an expert in C" tripping a substring check for "expert in C."
* **Unverified in-scope claims:** The server does not fact-check allowed answers on the fly, meaning a subtle fabrication inside an in-scope response would only get caught during offline evals.
* **All-or-nothing refusals:** Because `OUT_OF_SCOPE` anywhere in the response triggers a full block, the bot drops useful partial answers when a user asks a multi-part question.
* **Manual updates and key expiration:** The live profile goes stale until I rebuild and redeploy it by hand, and the chatbot will return an error once the $2 key runs dry or hits its one-month limit.
* **Local lab quirks:** In the earlier labs, the Week 5 guard relied on a substring match against `spec.md` (allowing `pip install openrouter` because the spec mentions OpenRouter), the 30-second recording cap is enforced only on the client page and can be skipped by a crafted request, and a misheard in-scope voice question gets an accurate answer about the wrong thing because nothing checks the transcript against the profile.

## What did I learn?

* **Never trust an agent blindly:** The coding agent confidently wrote a spec putting `generated.js` inside `dist/`, which would have exposed the system prompt publicly, and later, in its tests commit, dropped a key check it called "over-aggressive." Catching both taught me to review diffs closely and verify that real security checks remain intact.
* **Fix the prompt, not the test:** Haiku answered "No" when asked if I'm dropping physics, inferring my future from my present; a single prompt rule fixed the behavior in run two. Rather than loosening the eval assertions to make the numbers look better, I recorded manual verdicts by hand.
* **Keep the profile honest:** While writing my own data, I realized listing TensorFlow and ML was an overclaim since I had only adapted a template, so I cut TensorFlow and moved ML to a `not_yet` list. I also made sure my research section honestly states that the linear baseline beat the TCN on my cavity, rather than taking credit for the team's later wins.
* **Keep prompts small and watch Windows quirks:** Asking the agent to do one massive spec rewrite burned over 70k tokens, proving that small, targeted prompts are much cheaper and easier to verify. On the tooling side, working on Windows meant dealing with Notepad doubling YAML indentation, untracked `.wrangler/` folders, and remembering to pass `-Encoding UTF8` when reading files.