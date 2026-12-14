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
//   * A drag-to-resize grip (#chat-grip) sits in the panel's top-left
//     corner. Pointer events (mouse and touch) drag the panel up and
//     left to grow, down and right to shrink. Arrow keys do the same
//     when the grip is focused (16 px per press, 64 px with Shift).
//     The grip is optional — if the markup doesn't include one, the
//     rest of the widget still works.

(function () {
  "use strict";

  var SAFETY_TIMEOUT_MS = 30000;
  var ERROR_GENERIC = "Chat is unavailable right now. Please try again.";
  var ERROR_TIMEOUT = "Chat timed out. Please try again.";
  var PLACEHOLDER = "Ask about Nadia's projects, skills, or experience…";
  var GREETING =
    "Hi! I answer questions about Nadia using only her profile. " +
    "Try asking what she built in FitLab, or what she's learning now.";

  // Resize bounds. Min in rem so it scales with the document's root
  // font size; max in viewport units so it stays inside the window.
  var MIN_W_REM = 18;
  var MIN_H_REM = 20;
  var MAX_W_VW = 90;
  var MAX_H_VH = 85;
  var KEY_STEP_PX = 16;
  var KEY_STEP_SHIFT_PX = 64;

  function clamp(value, min, max) {
    if (value < min) return min;
    if (value > max) return max;
    return value;
  }

  function remToPx(rem) {
    var rootStyle = getComputedStyle(document.documentElement);
    var fontSize = parseFloat(rootStyle.fontSize) || 16;
    return rem * fontSize;
  }

  function minWidthPx() {
    return remToPx(MIN_W_REM);
  }

  function minHeightPx() {
    return remToPx(MIN_H_REM);
  }

  function maxWidthPx() {
    return window.innerWidth * (MAX_W_VW / 100);
  }

  function maxHeightPx() {
    return window.innerHeight * (MAX_H_VH / 100);
  }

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

    // Drag-to-resize grip (optional — like the toggle was).
    var grip = root.querySelector("#chat-grip");
    if (grip) {
      var dragging = false;
      var startX = 0;
      var startY = 0;
      var startW = 0;
      var startH = 0;

      // Set the panel to a clamped size, in pixels. Width and height
      // are written to inline style so the panel follows the cursor
      // exactly during drag (the CSS ``transition`` is disabled while
      // a drag is in flight and re-enabled on release).
      function applySize(width, height) {
        var w = clamp(width, minWidthPx(), maxWidthPx());
        var h = clamp(height, minHeightPx(), maxHeightPx());
        root.style.width = w + "px";
        root.style.height = h + "px";
      }

      function onPointerDown(e) {
        // Only primary button or touch / pen.
        if (e.pointerType === "mouse" && e.button !== 0) return;
        dragging = true;
        startX = e.clientX;
        startY = e.clientY;
        startW = root.offsetWidth;
        startH = root.offsetHeight;
        // Disable transitions while dragging so the panel tracks the
        // cursor in real time. Re-enabled on pointerup.
        root.style.transition = "none";
        try {
          grip.setPointerCapture(e.pointerId);
        } catch (_) {
          /* some browsers reject the capture; events still fire. */
        }
        e.preventDefault();
      }

      function onPointerMove(e) {
        if (!dragging) return;
        var dx = e.clientX - startX;
        var dy = e.clientY - startY;
        // Panel is anchored bottom-right, so a leftward / upward drag
        // of the grip makes it wider / taller.
        applySize(startW - dx, startH - dy);
      }

      function onPointerEnd(e) {
        if (!dragging) return;
        dragging = false;
        try {
          if (grip.hasPointerCapture && grip.hasPointerCapture(e.pointerId)) {
            grip.releasePointerCapture(e.pointerId);
          }
        } catch (_) {
          /* nothing to release. */
        }
        // Restore the CSS transition so keyboard arrow presses animate.
        root.style.transition = "";
      }

      function onKeyDown(e) {
        var step = e.shiftKey ? KEY_STEP_SHIFT_PX : KEY_STEP_PX;
        var dx = 0;
        var dy = 0;
        switch (e.key) {
          case "ArrowLeft":
            dx = -step;
            break;
          case "ArrowRight":
            dx = step;
            break;
          case "ArrowUp":
            dy = -step;
            break;
          case "ArrowDown":
            dy = step;
            break;
          default:
            return;
        }
        e.preventDefault();
        applySize(root.offsetWidth - dx, root.offsetHeight - dy);
      }

      grip.addEventListener("pointerdown", onPointerDown);
      grip.addEventListener("pointermove", onPointerMove);
      grip.addEventListener("pointerup", onPointerEnd);
      grip.addEventListener("pointercancel", onPointerEnd);
      grip.addEventListener("keydown", onKeyDown);

      // Re-clamp on viewport resize: a panel sized to 90vw of a wider
      // viewport would overflow a narrower one.
      window.addEventListener("resize", function () {
        applySize(root.offsetWidth, root.offsetHeight);
      });
    }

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
