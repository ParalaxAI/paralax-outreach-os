"use strict";
(() => {
  const panel = document.querySelector("[data-strategy-poll]");
  if (!panel) return;
  const poll = async () => {
    if (document.hidden) { setTimeout(poll, 5000); return; }
    try {
      const response = await fetch(panel.dataset.strategyPoll);
      if (!response.ok) return;
      const result = await response.json();
      if (result.status !== "queued") { location.reload(); return; }
      if (["dead", "failed", "missing"].includes(result.job_status)) {
        panel.querySelector('[role="status"]').textContent = "Research needs attention. Your inputs are saved; review System health before starting another run.";
        return;
      }
    } catch { /* Saved state and manual refresh remain available. */ }
    setTimeout(poll, 3000);
  };
  setTimeout(poll, 1500);
})();
