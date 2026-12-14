// Vanilla JS chat widget. Posts {messages: [...]} to /api/chat and
// renders the JSON answer into the transcript region.
//
// Behaviour:
//   * Bottom-right position and styling come from assets/site.css; this
//     script only wires up behaviour and the DOM contract the tests and
//     the browser check rely on (#chat, #chat-form, #chat-input,
//     #chat-send, #chat-transcript, #chat-error).
//   * Loading indicator while waiting (the "..." bubble).
//   * Plain error message on any non-200 or network failure.
//   * Input and send button are disabled while a request is in flight.
//   * The <label for="chat-input"> is pre-rendered into the HTML (see
//     scripts/build_site.py), so the label is there even without JS.
//   * The transcript is an aria-live="polite" region so screen readers
//     announce each answer as it appears; errors use role="alert" so
//     they interrupt.
//   * The input carries a placeholder so visitors know what to ask.
//   * On init, a one-line greeting bubble appears at the top of the
//     transcript. It is display-only — not POSTed to /api/chat, not
//     added to the ``messages`` array. Its class is ``chat-greeting``
//     (not ``chat-assistant``) so it doesn't collide with the browser
//     test's answer selector.

(function () {
  "use strict";

  var SAFETY_TIMEOUT_MS = 30000;
  var ERROR_GENERIC = "Chat is unavailable right now. Please try again.";
  var ERROR_TIMEOUT = "Chat timed out. Please try again.";
  var PLACEHOLDER = "Ask about Nadia's projects, skills, or experience…";
  var GREETING =
    "Hi! I answer questions about Nadia using only her profile. " +
    "Try asking what she built in FitLab, or what she's learning now.";

  function init() {
    var root = document.getElementById("chat");
    if (!root) return;

    var form = root.querySelector("#chat-form");
    var input = root.querySelector("#chat-input");
    var sendButton = root.querySelector("#chat-send");
    var transcript = root.querySelector("#chat-transcript");
    var errorEl = root.querySelector("#chat-error");
    if (!form || !input || !sendButton || !transcript || !errorEl) return;

    if (input.placeholder !== PLACEHOLDER) {
      input.setAttribute("placeholder", PLACEHOLDER);
    }

    var greeting = document.createElement("div");
    greeting.className = "chat-greeting";
    greeting.textContent = GREETING;
    transcript.appendChild(greeting);

    var messages = [];
    var inFlight = false;
    var safetyTimer = null;

    function setBusy(busy) {
      inFlight = busy;
      input.disabled = busy;
      sendButton.disabled = busy;
    }

    function showError(text) {
      errorEl.textContent = text;
      errorEl.hidden = false;
    }

    function hideError() {
      errorEl.textContent = "";
      errorEl.hidden = true;
    }

    function appendBubble(role, text) {
      var div = document.createElement("div");
      div.className = "chat-" + role;
      div.textContent = text;
      transcript.appendChild(div);
      transcript.scrollTop = transcript.scrollHeight;
    }

    function clearSafetyTimer() {
      if (safetyTimer !== null) {
        clearTimeout(safetyTimer);
        safetyTimer = null;
      }
    }

    function send(rawQuestion) {
      var question = (rawQuestion || "").trim();
      if (!question || inFlight) return;

      hideError();
      appendBubble("user", question);
      messages.push({ role: "user", content: question });

      var loading = document.createElement("div");
      loading.className = "chat-loading";
      loading.setAttribute("aria-hidden", "true");
      loading.textContent = "...";
      transcript.appendChild(loading);

      setBusy(true);

      safetyTimer = setTimeout(function () {
        safetyTimer = null;
        if (loading.parentNode) loading.parentNode.removeChild(loading);
        showError(ERROR_TIMEOUT);
        setBusy(false);
      }, SAFETY_TIMEOUT_MS);

      fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: messages }),
      })
        .then(function (resp) {
          clearSafetyTimer();
          if (loading.parentNode) loading.parentNode.removeChild(loading);

          if (!resp.ok) {
            showError(ERROR_GENERIC);
            return null;
          }
          return resp.json();
        })
        .then(function (data) {
          if (data === null) return;
          var answer =
            data && typeof data.answer === "string" ? data.answer : "";
          appendBubble("assistant", answer);
          messages.push({ role: "assistant", content: answer });
        })
        .catch(function () {
          clearSafetyTimer();
          if (loading.parentNode) loading.parentNode.removeChild(loading);
          showError(ERROR_GENERIC);
        })
        .then(function () {
          setBusy(false);
        });
    }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var q = input.value;
      input.value = "";
      send(q);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
