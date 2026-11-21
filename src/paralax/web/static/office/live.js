// Agent chats and the live activity feed on Home (owner, 21 Nov 2026).
//
// Every chat on the page ([data-chat]: the team chat, and the agent panel's Chat tab once it is open) polls its
// thread every few seconds (faster while a reply is being written); the live activity feed ([data-activity])
// polls its lines. Posts (send, action buttons, withdraw a note, approve or reject) go through fetch and get the
// new thread back; without this script the same forms still work as plain posts. Nothing runs while the tab is
// hidden. CSP is 'self' only: no inline script or style.

const THREAD_MS = 4000;
const FAST_MS = 1500;
const FEED_MS = 5000;

const busy = new WeakSet();

function threadUrl(box) {
  const q = new URLSearchParams({ agent: box.dataset.agent || "", campaign: box.dataset.campaign || "" });
  return (box.dataset.threadUrl || "/chat") + "?" + q.toString();
}

function nearBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 48;
}

function paint(box, html, { stick = false } = {}) {
  const el = box.querySelector("[data-chat-thread]");
  if (!el) return;
  const atBottom = nearBottom(el);
  el.innerHTML = html; // our own server-rendered, autoescaped fragment
  if (stick || atBottom) el.scrollTop = el.scrollHeight;
}

async function refreshChat(box, opts = {}) {
  if (busy.has(box)) return;
  busy.add(box);
  try {
    const res = await fetch(threadUrl(box), { credentials: "same-origin", headers: { Accept: "text/html" } });
    if (res.ok && !res.redirected) paint(box, await res.text(), opts);
  } catch (_err) {
    /* offline or restarting: next tick */
  } finally {
    busy.delete(box);
  }
}

function waiting() {
  return !!document.querySelector('[data-chat] [data-waiting="1"]');
}

let chatTimer = null;
function chatTick() {
  clearTimeout(chatTimer);
  if (!document.hidden) document.querySelectorAll("[data-chat]").forEach((box) => refreshChat(box));
  chatTimer = setTimeout(chatTick, waiting() ? FAST_MS : THREAD_MS);
}

function initBoxes(root = document) {
  root.querySelectorAll("[data-chat]").forEach((box) => {
    if (box.dataset.ready) return;
    box.dataset.ready = "1";
    const el = box.querySelector("[data-chat-thread]");
    if (el) el.scrollTop = el.scrollHeight;
  });
}

async function post(form, submitter) {
  const box = form.closest("[data-chat]");
  const body = new FormData(form, submitter || undefined);
  const button = submitter || form.querySelector("button[type=submit]");
  if (button) button.disabled = true;
  try {
    const res = await fetch(form.action, {
      method: "POST",
      body,
      credentials: "same-origin",
      headers: { "X-Requested-With": "fetch", Accept: "text/html" },
    });
    if (res.redirected) {
      location.href = res.url;
      return;
    }
    if (box) paint(box, await res.text(), { stick: true });
    if (form.matches("[data-chat-form]") && res.ok) form.reset();
  } catch (_err) {
    form.submit(); // let the plain post do it
  } finally {
    if (button) button.disabled = false;
    chatTick();
  }
}

document.addEventListener("submit", (e) => {
  const form = e.target;
  if (!(form instanceof HTMLFormElement)) return;
  if (!form.matches("[data-chat-form], [data-chat-post]") || !form.closest("[data-chat]")) return;
  e.preventDefault();
  const box = form.closest("[data-chat]");
  if (form.matches("[data-chat-form]")) {
    const field = form.querySelector("[data-chat-campaign-field]");
    if (field) field.value = box.dataset.campaign || "";
  }
  post(form, e.submitter);
});

document.addEventListener("keydown", (e) => {
  const ta = e.target;
  if (!(ta instanceof HTMLTextAreaElement) || !ta.closest("[data-chat-form]")) return;
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (ta.value.trim()) ta.form.requestSubmit();
  }
});

document.addEventListener("change", (e) => {
  const sel = e.target;
  if (!(sel instanceof HTMLSelectElement)) return;
  if (sel.matches("[data-chat-campaign]")) {
    const box = sel.closest("[data-chat]");
    if (!box) return;
    box.dataset.campaign = sel.value;
    const field = box.querySelector("[data-chat-campaign-field]");
    if (field) field.value = sel.value;
    refreshChat(box, { stick: true });
    // the panel's own live lines follow the chat's campaign
    const live = box.closest(".op-chat")?.querySelector("[data-activity]");
    if (live) {
      live.dataset.campaign = sel.value;
      refreshFeed(live);
    }
  } else if (sel.matches("[data-activity-agent], [data-activity-campaign]")) {
    const feed = sel.closest("[data-activity]");
    if (!feed) return;
    if (sel.matches("[data-activity-agent]")) feed.dataset.agent = sel.value;
    else feed.dataset.campaign = sel.value;
    refreshFeed(feed);
  }
});

// ------------------------------------------------------------------------------------------- the feed

async function refreshFeed(feed) {
  if (busy.has(feed)) return;
  busy.add(feed);
  try {
    const q = new URLSearchParams({ agent: feed.dataset.agent || "", campaign: feed.dataset.campaign || "" });
    const res = await fetch((feed.dataset.url || "/activity") + "?" + q.toString(), {
      credentials: "same-origin",
      headers: { Accept: "text/html" },
    });
    const lines = feed.querySelector("[data-activity-lines]");
    if (res.ok && !res.redirected && lines) lines.innerHTML = await res.text();
  } catch (_err) {
    /* next tick */
  } finally {
    busy.delete(feed);
  }
}

let feedTimer = null;
function feedTick() {
  clearTimeout(feedTimer);
  if (!document.hidden) document.querySelectorAll("[data-activity]").forEach((f) => refreshFeed(f));
  feedTimer = setTimeout(feedTick, FEED_MS);
}

// the agent panel is swapped in by office.js: pick up its chat as soon as it lands
new MutationObserver(() => initBoxes()).observe(document.body, { childList: true, subtree: true });
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    chatTick();
    feedTick();
  }
});

initBoxes();
chatTimer = setTimeout(chatTick, THREAD_MS);
feedTimer = setTimeout(feedTick, FEED_MS);
