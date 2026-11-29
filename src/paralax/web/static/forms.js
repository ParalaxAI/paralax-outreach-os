/* Paralax dashboard form helpers. Plain JS, no libraries. Every form still works without it. */
(function () {
  "use strict";

  /* Searchable multi-select for countries: a search box plus chips, backed by the real <select multiple>. */
  function countryPicker(select) {
    var wrap = document.createElement("div");
    wrap.className = "picker";
    var chips = document.createElement("div");
    chips.className = "chips";
    var search = document.createElement("input");
    search.type = "search";
    search.className = "picker-search";
    search.placeholder = "Search countries…";
    search.setAttribute("aria-label", "Search countries");
    search.setAttribute("autocomplete", "off");
    var list = document.createElement("ul");
    list.className = "picker-list";
    list.setAttribute("role", "listbox");
    list.hidden = true;
    wrap.appendChild(chips);
    wrap.appendChild(search);
    wrap.appendChild(list);
    select.parentNode.insertBefore(wrap, select);
    select.hidden = true;
    select.setAttribute("aria-hidden", "true");

    var tz = document.getElementById("f-timezone");
    var tzTouched = false;
    if (tz) tz.addEventListener("change", function () { tzTouched = true; });

    function selected() {
      return Array.prototype.filter.call(select.options, function (o) { return o.selected; });
    }
    function syncTz() {
      var first = selected()[0];
      if (tz && first && !tzTouched && first.dataset.tz) tz.value = first.dataset.tz;
    }
    function renderChips() {
      chips.innerHTML = "";
      selected().forEach(function (o) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "chip-btn";
        b.textContent = o.textContent + " ×";
        b.setAttribute("aria-label", "Remove " + o.textContent);
        b.addEventListener("click", function () { o.selected = false; renderChips(); syncTz(); });
        chips.appendChild(b);
      });
    }
    function renderList() {
      var q = search.value.trim().toLowerCase();
      list.innerHTML = "";
      var shown = 0;
      Array.prototype.forEach.call(select.options, function (o) {
        if (o.selected) return;
        if (q && o.textContent.toLowerCase().indexOf(q) === -1 && o.value.toLowerCase() !== q) return;
        if (shown >= 12) return;
        shown++;
        var li = document.createElement("li");
        li.setAttribute("role", "option");
        li.tabIndex = -1;
        li.textContent = o.textContent;
        li.addEventListener("mousedown", function (e) { e.preventDefault(); pick(o); });
        list.appendChild(li);
      });
      list.hidden = shown === 0;
    }
    function pick(o) {
      o.selected = true;
      search.value = "";
      renderChips();
      syncTz();
      renderList();
      search.focus();
    }
    search.addEventListener("focus", renderList);
    search.addEventListener("input", renderList);
    search.addEventListener("blur", function () { setTimeout(function () { list.hidden = true; }, 120); });
    search.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        var first = list.querySelector("li");
        if (first) first.dispatchEvent(new MouseEvent("mousedown"));
      } else if (e.key === "Backspace" && !search.value) {
        var sel = selected();
        if (sel.length) { sel[sel.length - 1].selected = false; renderChips(); syncTz(); }
      }
    });
    renderChips();
  }

  /* "Custom…" in a dropdown shows the matching text box. */
  function customToggle(select) {
    var input = document.getElementById(select.dataset.custom);
    if (!input) return;
    function sync() {
      var custom = select.value === "custom";
      input.hidden = !custom;
      if (custom) input.focus();
    }
    select.addEventListener("change", sync);
  }

  /* Signature defaults to "<name>, <company>" until the user edits it. */
  function signatureAutofill() {
    var name = document.getElementById("f-sender");
    var company = document.getElementById("f-company");
    var sig = document.getElementById("f-signature");
    if (!name || !sig) return;
    var auto = sig.dataset.autofill === "on";
    function fill() {
      if (!auto) return;
      var n = name.value.trim();
      var c = (company && company.value.trim()) || "Paralax AI";
      sig.value = n ? n + ", " + c : "";
    }
    sig.addEventListener("input", function () { auto = sig.value.trim() === ""; });
    name.addEventListener("input", fill);
    if (company) company.addEventListener("input", fill);
  }

  /* A field shown only while a channel is ticked (e.g. "Emails a week" with Email). */
  function shownWithChannel(field) {
    var box = document.querySelector('input[name="channels"][value="' + field.dataset.shownWith + '"]');
    if (!box) return;
    function sync() { field.hidden = !box.checked; }
    box.addEventListener("change", sync);
    sync();
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("select.country-select").forEach(countryPicker);
    document.querySelectorAll("select[data-custom]").forEach(customToggle);
    document.querySelectorAll("[data-shown-with]").forEach(shownWithChannel);
    signatureAutofill();
  });
})();
