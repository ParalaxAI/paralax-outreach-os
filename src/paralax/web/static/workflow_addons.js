"use strict";
(() => {
  const root = document.querySelector("[data-operation-status]");
  if (!root) return;
  const terminal = new Set(["ready", "approved", "completed", "failed", "reconciliation", "cancelled"]);
  if (terminal.has(root.dataset.status)) return;
  let failures = 0;
  const poll = async () => {
    if (document.hidden) { setTimeout(poll, 5000); return; }
    try {
      const response = await fetch(root.dataset.operationStatus);
      if (!response.ok) throw new Error("Status unavailable");
      const data = await response.json();
      if (Number(data.revision) !== Number(root.dataset.revision)) { location.reload(); return; }
      failures = 0;
      if (terminal.has(data.status)) return;
    } catch { if (++failures >= 3) return; }
    setTimeout(poll, 3000);
  };
  setTimeout(poll, 2000);
})();
