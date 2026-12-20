"use strict";
(() => {
  const agency = document.querySelector("#agency-workspace");
  const name = document.querySelector("#agency-name");
  const offer = document.querySelector("#agency-offer");
  const applyAgency = (initial) => {
    if (!agency || !name || !offer) return;
    const option = agency.selectedOptions[0];
    if (!option.value) {
      if (!initial) name.value = "";
      return;
    }
    name.value = option.dataset.agencyName || "";
    if (!initial || !offer.value) offer.value = option.dataset.agencyOffer || "";
  };
  agency?.addEventListener("change", () => applyAgency(false));
  applyAgency(true);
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
        if (data.job_status === "running") progress.querySelector('[role="status"]').textContent = progress.dataset.creatorMode === "agency" ? "Preparing your editable target brief." : "Checking sources and preparing an editable draft.";
      } catch { /* Keep the saved draft and manual refresh available. */ }
      setTimeout(poll, 3000);
    }; setTimeout(poll, 1500);
  }
})();
