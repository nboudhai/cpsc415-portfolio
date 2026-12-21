// Cloudflare Pages Function: POST /api/chat
//
// Accepts a JSON body ``{messages: [{role, content}, ...]}`` from the
// browser, sends it to OpenRouter's OpenAI-compatible ``/chat/completions``
// endpoint with the chatbot's system prompt (imported from
// ``chat/generated.js``), and returns ``{answer: string}`` as JSON.
//
// Three caps (constants, not env vars):
//
//   * MAX_MESSAGE_LENGTH    — characters per message in the request body.
//   * MAX_TURNS_PER_REQUEST — entries in the ``messages`` array.
//   * MAX_TOKENS_PER_REPLY  — OpenRouter ``max_tokens`` per reply.
//
// Failure modes:
//
//   * Malformed body, missing or wrong-type `messages`, a role other
//     than user or assistant, a message over
//     the length cap, or a ``messages`` array over the turn cap → 400 with
//     a short JSON error, no model call.
//   * Missing ``OPENROUTER_API_KEY`` → 503 with a generic message, no model
//     call.
//   * A reply containing ``OUT_OF_SCOPE`` anywhere (including the bare
//     token, mid-sentence, or with a prefix) is replaced whole by
//     ``REFUSAL``. The model never sees the refusal template.

import { SYSTEM_PROMPT, REFUSAL } from "../../chat/generated.js";

export const MAX_MESSAGE_LENGTH = 1000;
export const MAX_TURNS_PER_REQUEST = 10;
export const MAX_TOKENS_PER_REPLY = 300;

const OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions";
const MODEL = "anthropic/claude-haiku-4.5";
const OUT_OF_SCOPE_TOKEN = "OUT_OF_SCOPE";

export async function onRequestPost({ request, env }) {
  // --- 1. Parse body ---
  let body;
  try {
    body = await request.json();
  } catch {
    return jsonError(400, "malformed JSON body");
  }

  // --- 2. Validate messages ---
  const messages = body && body.messages;
  if (!Array.isArray(messages)) {
    return jsonError(400, "`messages` must be an array");
  }
  if (messages.length > MAX_TURNS_PER_REQUEST) {
    return jsonError(
      400,
      `too many turns (max ${MAX_TURNS_PER_REQUEST})`,
    );
  }
  for (const m of messages) {
    // Only the server writes the system message. A visitor-supplied "system"
    // (or any other role) could override the grounding rules, so refuse it.
    if (m?.role !== "user" && m?.role !== "assistant") {
      return jsonError(400, 'each message needs role "user" or "assistant"');
    }
    if (typeof m?.content !== "string") {
      return jsonError(400, "each message needs a string `content`");
    }
    if (m.content.length > MAX_MESSAGE_LENGTH) {
      return jsonError(
        400,
        `message over ${MAX_MESSAGE_LENGTH} characters`,
      );
    }
  }

  // --- 3. Refuse fast if the key is missing — never call the model ---
  const apiKey = env && env.OPENROUTER_API_KEY;
  if (typeof apiKey !== "string" || apiKey.length === 0) {
    return jsonError(503, "chat unavailable");
  }

  // --- 4. Call OpenRouter ---
  let resp;
  try {
    resp = await fetch(OPENROUTER_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: MODEL,
        messages: [
          { role: "system", content: SYSTEM_PROMPT },
          ...messages,
        ],
        max_tokens: MAX_TOKENS_PER_REPLY,
      }),
    });
  } catch {
    return jsonError(502, "chat unavailable");
  }

  if (!resp.ok) {
    return jsonError(502, "chat unavailable");
  }

  // --- 5. Extract the model text and replace OUT_OF_SCOPE ---
  let data;
  try {
    data = await resp.json();
  } catch {
    return jsonError(502, "chat unavailable");
  }

  let answer = "";
  if (data && data.choices && data.choices[0] && data.choices[0].message) {
    answer = String(data.choices[0].message.content || "");
  }

  if (answer.includes(OUT_OF_SCOPE_TOKEN)) {
    answer = REFUSAL;
  }

  return new Response(JSON.stringify({ answer }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function jsonError(status, error) {
  return new Response(JSON.stringify({ error }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
