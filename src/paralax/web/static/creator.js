"use strict";
(() => {
  const dialog = document.querySelector("#manual-business");
  document.querySelector("[data-open-manual]")?.addEventListener("click", () => dialog.showModal());
  document.querySelector("[data-close-manual]")?.addEventListener("click", () => dialog.close());
  const form = document.querySelector("#manual-form");
  const generate = document.querySelector("#generate-campaigns");
  if (form && generate) {
    const validate = () => { generate.disabled = ![...form.querySelectorAll("[required]")].every(el => el.value.trim()); };
    form.addEventListener("input", validate); validate();
  }
  const field = document.querySelector("#website");
  const suggestions = document.querySelector("#company-suggestions");
  let timer; let generation = 0;
  field?.addEventListener("input", () => {
    clearTimeout(timer); const request = ++generation;
    suggestions.replaceChildren();
    if (field.value.trim().length < 2) return;
    timer = setTimeout(async () => {
      suggestions.textContent = "Looking for matching companies…";
      try {
        const response = await fetch("/creator/suggestions?q=" + encodeURIComponent(field.value.trim()));
        if (!response.ok) throw new Error("Suggestions unavailable");
        const data = await response.json();
        if (request !== generation) return;
        suggestions.replaceChildren();
        for (const item of data.items) {
          const button = document.createElement("button"); button.type = "button";
          const title = document.createElement("strong"); title.textContent = item.name;
          const detail = document.createElement("span"); detail.textContent = `${item.description || ""} · ${item.domain}`;
          button.append(title, detail); button.addEventListener("click", () => { field.value = item.domain; suggestions.replaceChildren(); field.focus(); });
          suggestions.append(button);
        }
      } catch { if (request === generation) suggestions.textContent = "Enter the full website to continue."; }
    }, 300);
  });
  const progress = document.querySelector("[data-creation-status]");
  if (progress) {
    const poll = async () => {
      if (document.hidden) { setTimeout(poll, 5000); return; }
      try {
        const response = await fetch(progress.dataset.creationStatus);
        if (!response.ok) return;
        const data = await response.json();
        if (data.status !== "queued") { location.reload(); return; }
        if (["failed", "dead"].includes(data.job_status)) {
          progress.querySelector('[role="status"]').textContent = "Analysis needs attention. Your input is saved; check System health.";
          return;
        }
        if (data.job_status === "running") progress.querySelector('[role="status"]').textContent = "Checking sources and preparing an editable draft.";
      } catch { /* Keep the saved draft and manual refresh available. */ }
      setTimeout(poll, 3000);
    }; setTimeout(poll, 1500);
  }
})();
