// Usability helpers for every page except Home (owner, 12 Dec 2026). Loaded with ux.css, never on Home.
// 1. A pressed submit button shows it is working, and a second press does not send the form twice.
// 2. After a failed submit, the list of what to fix gets the focus, so it is seen and read out.
// 3. Required fields get a * next to their label.
// 4. Messages after an action get a close button.
(function () {
  "use strict";

  // 1. busy state and double-submit guard
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.dataset.busy === "1") { e.preventDefault(); return; }
    var btn = e.submitter || form.querySelector("button[type=submit], button:not([type])");
    // wait until every other listener has run: a form sent by script (the chat) cancels the submit itself
    setTimeout(function () {
      if (e.defaultPrevented || form.target === "_blank" || (btn && btn.formTarget === "_blank")) return;
      form.dataset.busy = "1";
      if (btn) { btn.classList.add("is-busy"); btn.setAttribute("aria-busy", "true"); }
      // a download or a slow answer leaves the page in place: let the form be used again
      setTimeout(function () { release(form); }, 12000);
    }, 0);
  });

  function release(form) {
    delete form.dataset.busy;
    form.querySelectorAll(".is-busy").forEach(function (b) { b.classList.remove("is-busy"); b.removeAttribute("aria-busy"); });
  }

  // coming back with the browser's Back button shows the page as it was left: clear any busy state
  window.addEventListener("pageshow", function () { document.querySelectorAll("form[data-busy]").forEach(release); });

  document.addEventListener("DOMContentLoaded", function () {
    // 2. focus the list of errors
    var errs = document.querySelector(".page .form-errors");
    if (errs) {
      var box = errs.closest("details");
      if (box) box.open = true;
      errs.setAttribute("tabindex", "-1");
      errs.focus({ preventScroll: true });
      errs.scrollIntoView({ block: "center" });
    }

    // 3. mark required fields on their visible label
    document.querySelectorAll(".page [required][id]").forEach(function (el) {
      var label = document.querySelector('label[for="' + el.id + '"]');
      if (!label || label.classList.contains("cs-sr") || label.classList.contains("sr-only")
          || label.classList.contains("chat-sr")) return;
      label.classList.add("is-required");
    });

    // 4. close buttons on messages
    document.querySelectorAll(".page .flash").forEach(function (f) {
      var text = document.createElement("div");
      text.className = "flash-text";
      while (f.firstChild) text.appendChild(f.firstChild);
      f.appendChild(text);
      var close = document.createElement("button");
      close.type = "button";
      close.className = "flash-close";
      close.setAttribute("aria-label", "Close this message");
      close.textContent = "×";
      close.addEventListener("click", function () { f.remove(); });
      f.appendChild(close);
    });
  });
})();
