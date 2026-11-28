// Home office (12 Nov 2026): agents as employees in a 3D office, plus the half-page employee panel.
//
// Lightweight by design (owner, 12 Nov): three.js core only, loaded after WebGL is confirmed; every repeated
// object (desks, chairs, people, monitors) is one InstancedMesh, so the scene is ~30 draw calls; no shadow maps
// or post-processing. The office does not move (no pan, zoom or camera glide) and nothing animates: one frame
// is drawn when the state changes or a desk is selected, never in a loop. Hover only toggles CSS on the name
// tag. Live state is fetched every 20 s, and nothing runs while the tab is hidden.
// Without WebGL the server-rendered flat office stays (same data, same links). CSP is 'self' only: no inline
// script or style; positions are set through the CSSOM.

const page = document.getElementById("office-page");

const POLL_MS = 20000;
const PANEL_REFRESH_MS = 60000;

async function init() {
  const stage = document.getElementById("office-stage");
  const panel = document.getElementById("office-panel");
  let state = readInitialState();
  let view = null;

  const panelCtl = makePanel(panel, (name) => view && view.select(name));
  wireControlDesk();

  // phones get the flat office: a 3D room at 390 px is too small to tap, and the flat view costs nothing
  const narrow = matchMedia("(max-width: 700px)").matches;
  if (state && !narrow && webglAvailable()) {
    stage.classList.add("is-loading");
    try {
      const THREE = await import("../vendor/three-0.170.0/three.module.min.js");
      view = new OfficeView(THREE, stage, state, {
        onPick: (name) => panelCtl.open(name, true),
        reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
      });
      stage.classList.add("is-3d");
      view.select(panelCtl.current());
    } catch (err) {
      console.warn("office: 3D view unavailable, showing the flat office", err);
      view = null;
    } finally {
      stage.classList.remove("is-loading");
    }
  }

  // live state: one small JSON request every 10 s while the tab is visible
  let timer = null;
  const poll = async () => {
    clearTimeout(timer);
    if (!document.hidden) {
      try {
        const res = await fetch(page.dataset.stateUrl, { credentials: "same-origin", headers: { Accept: "application/json" } });
        if (res.ok && !res.redirected) {
          state = await res.json();
          updateSummary(state);
          updateFlat(state);
          if (view) view.update(state);
        }
      } catch (_err) {
        /* offline or restarting: try again next tick */
      }
    }
    timer = setTimeout(poll, POLL_MS);
  };
  timer = setTimeout(poll, POLL_MS);
  document.addEventListener("visibilitychange", () => {
    if (view) view.setVisible(!document.hidden);
    if (!document.hidden) poll();
  });
}

function readInitialState() {
  const el = document.getElementById("office-data");
  if (!el) return null;
  try {
    return JSON.parse(el.textContent);
  } catch (_err) {
    return null;
  }
}

function tabOf(value) {
  return value === "technical" || value === "chat" || value === "trail" ? value : "overview";
}

function webglAvailable() {
  try {
    const c = document.createElement("canvas");
    return !!(window.WebGL2RenderingContext && c.getContext("webgl2")) || !!c.getContext("webgl");
  } catch (_err) {
    return false;
  }
}

// ------------------------------------------------------------------------------------------- page bits

function updateSummary(state) {
  for (const key of ["working", "waiting", "problem", "idle"]) {
    const el = document.querySelector(`[data-sum="${key}"]`);
    if (el) el.textContent = String(state.summary[key]);
  }
}

function updateFlat(state) {
  for (const d of state.desks) {
    const li = document.querySelector(`.office-flat .desk[data-agent="${d.name}"]`);
    if (!li) continue;
    li.className = `desk status-${d.status}`;
    const dot = li.querySelector(".dot");
    if (dot) dot.className = `dot dot-${d.status}`;
    const now = li.querySelector(".desk-now");
    if (now) now.textContent = d.now;
  }
}

function wireControlDesk() {
  const desk = document.getElementById("control-desk");
  if (!desk) return;
  const openFor = () => {
    const id = location.hash.slice(1);
    if (!id) return;
    const target = document.getElementById(id);
    if (target && desk.contains(target)) {
      desk.open = true;
      target.scrollIntoView({ block: "start" });
    }
  };
  openFor();
  window.addEventListener("hashchange", openFor);
}

// ------------------------------------------------------------------------------------------- the panel

function makePanel(panel, onSelect) {
  const base = page.dataset.panelUrl;
  let currentName = new URLSearchParams(location.search).get("agent") || null;
  let currentTab = tabOf(new URLSearchParams(location.search).get("tab"));
  const urlFor = (name, tab) =>
    "/?agent=" + encodeURIComponent(name) + (tab !== "overview" ? "&tab=" + tab : "");
  let refresh = null;
  let seq = 0;

  async function load(name, tab = currentTab) {
    const mine = ++seq;
    panel.classList.add("is-loading");
    try {
      const url = base + encodeURIComponent(name) + (tab !== "overview" ? "?tab=" + tab : "");
      const res = await fetch(url, { credentials: "same-origin", headers: { Accept: "text/html" } });
      if (res.redirected) {
        location.href = urlFor(name, tab); // signed out: let the server handle it
        return false;
      }
      if (!res.ok || mine !== seq) return false;
      panel.innerHTML = await res.text(); // our own server-rendered, autoescaped fragment
      return true;
    } catch (_err) {
      return false;
    } finally {
      if (mine === seq) panel.classList.remove("is-loading");
    }
  }

  function scheduleRefresh() {
    clearInterval(refresh);
    refresh = setInterval(() => {
      // the Chat tab refreshes its own thread (live.js); reloading the panel would wipe what you are typing.
      // "Work & why" keeps its filters and open companies, so it is not reloaded either.
      if (currentName && !document.hidden && currentTab !== "chat" && currentTab !== "trail") load(currentName);
    }, PANEL_REFRESH_MS);
  }

  // clicking an employee opens their chat first (owner, 21 Nov 2026)
  async function open(name, push, tab = "chat") {
    const changed = name !== currentName || panel.hidden || tab !== currentTab;
    currentName = name;
    currentTab = tab;
    panel.hidden = false;
    page.classList.add("has-panel");
    onSelect(name);
    if (push && changed) history.pushState({ agent: name, tab }, "", urlFor(name, tab));
    if (await load(name)) {
      const h = panel.querySelector("#op-title");
      if (h) {
        h.tabIndex = -1;
        h.focus({ preventScroll: true });
      }
    }
    scheduleRefresh();
  }

  function close(push) {
    currentName = null;
    seq++;
    clearInterval(refresh);
    panel.hidden = true;
    panel.innerHTML = "";
    page.classList.remove("has-panel");
    onSelect(null);
    if (push) history.pushState({}, "", "/");
  }

  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const closer = e.target.closest("[data-close-panel]");
    if (closer && panel.contains(closer)) {
      e.preventDefault();
      close(true);
      return;
    }
    const tabLink = e.target.closest("[data-panel-tab]");
    if (tabLink && panel.contains(tabLink) && currentName) {
      e.preventDefault();
      open(currentName, true, tabLink.dataset.panelTab);
      return;
    }
    const link = e.target.closest("[data-agent-link]");
    if (link) {
      e.preventDefault();
      open(link.dataset.agentLink, true);
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && currentName && !e.target.closest("input, textarea, select")) close(true);
  });
  window.addEventListener("popstate", () => {
    const q = new URLSearchParams(location.search);
    const name = q.get("agent");
    if (name) open(name, false, tabOf(q.get("tab")));
    else if (currentName) close(false);
  });
  if (currentName) scheduleRefresh();

  return { open, close, current: () => currentName };
}

// ------------------------------------------------------------------------------------------- the 3D office

const TEAM_COLOR = { leadgen: 0x3a5bd9, outreach: 0xee7d33, manager: 0x7b52e0 };
const ZONE_TINT = { leadgen: 0xdfe4fa, outreach: 0xfbe5d6, manager: 0xe7defa };
const SCREEN = { working: 0x86b6ff, waiting: 0xffd166, problem: 0xff7b72, idle: 0x4b5263 };
const SKIN = [0xc68a5e, 0x8d5a3b, 0xe0ac84, 0xa86f4c, 0xf1c7a3];
const HAIR = [0x2e2019, 0x14110f, 0x5a3b26, 0x3b2b20, 0x1e1a18];
const FLOOR = { x0: -15, x1: 15, z0: -11, z1: 11 };

// Desk slots per team, in team order. Lead generation: 3 x 3 grid on the left; manager: the "command" corner at
// the back right; outreach: 2 x 2 at the front right.
const SLOTS = {
  leadgen: [[-11.5, -4], [-7.25, -4], [-3, -4], [-11.5, 1.2], [-7.25, 1.2], [-3, 1.2], [-11.5, 6.4], [-7.25, 6.4], [-3, 6.4]],
  manager: [[7.5, -6.9], [11.5, -6.9]],
  outreach: [[4.6, 1.6], [10.6, 1.6], [4.6, 6.8], [10.6, 6.8], [7.6, 9.4]],
};
const ZONES = {
  leadgen: { x0: -14.2, x1: -0.6, z0: -6.6, z1: 9.6, label: "Lead generation" },
  manager: { x0: 0.8, x1: 14.2, z0: -10.2, z1: -3.6, label: "Manager · command" },
  outreach: { x0: 0.8, x1: 14.2, z0: -1.6, z1: 9.6, label: "Outreach" },
};

class OfficeView {
  constructor(THREE, stage, state, opts) {
    this.T = THREE;
    this.stage = stage;
    this.opts = opts;
    this.canvas = stage.querySelector("#office-canvas");
    this.overlay = stage.querySelector("#office-overlay");
    this.visible = !document.hidden;
    this.selected = null;
    this.hoverName = null;
    this.frameQueued = false;

    // Transparent canvas: the stage's CSS background shows behind the room. (An opaque clear colour rendered
    // black in Safari, 13 Nov 2026.)
    this.renderer = new THREE.WebGLRenderer({
      canvas: this.canvas,
      antialias: true,
      alpha: true,
      powerPreference: "low-power",
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.25));
    this.renderer.setClearColor(0x000000, 0);
    this.scene = new THREE.Scene();
    this.camera = new THREE.OrthographicCamera(-10, 10, 10, -10, 0.1, 200);
    this.target = new THREE.Vector3(0, 0, 0);
    this.viewDir = new THREE.Vector3(1, 1.05, 1).normalize();
    this.dummy = new THREE.Object3D();
    this.raycaster = new THREE.Raycaster();
    this.pointer = new THREE.Vector2();
    this.tmp = new THREE.Vector3();

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0xcfcde2, 1.25));
    const sun = new THREE.DirectionalLight(0xffffff, 1.5);
    sun.position.set(9, 16, 7);
    this.scene.add(sun);

    this.layout(state);
    this.buildRoom();
    this.buildDesks();
    this.buildWallThings(state);
    this.buildOverlay(state);
    this.update(state, true);
    this.bindInput();

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(stage);
    this.resize();

    // The browser may drop the WebGL context (Safari: background tab, sleep, memory pressure). three.js gets it
    // back on its own but draws nothing until asked, which left only the HTML name tags on an empty floor
    // (13 Nov 2026). While it is lost, show the flat office; once restored, go back to 3D and draw again.
    this.canvas.addEventListener("webglcontextlost", () => stage.classList.remove("is-3d"));
    this.canvas.addEventListener("webglcontextrestored", () => {
      stage.classList.add("is-3d");
      this.resize();
    });
    // a page restored from the back/forward cache shows a stale (often blank) canvas: draw it again
    window.addEventListener("pageshow", (e) => {
      if (e.persisted) this.resize();
    });
  }

  // ---- layout

  layout(state) {
    this.desks = [];
    for (const team of state.teams) {
      const slots = SLOTS[team.key] || [];
      team.agents.forEach((name, i) => {
        const slot = slots[i] || [0, 0];
        this.desks.push({ name, team: team.key, x: slot[0], z: slot[1], i: this.desks.length });
      });
    }
    this.byName = Object.fromEntries(this.desks.map((d) => [d.name, d]));
    // the Lead Vault takes the last free lead-generation slot (front right, clear of the zone label)
    const free = SLOTS.leadgen.slice(this.desks.filter((d) => d.team === "leadgen").length);
    this.vaultPos = free.length ? free[free.length - 1] : [-1.8, 9];
  }

  // ---- static room

  mat(color, extra = {}) {
    return new this.T.MeshLambertMaterial({ color, ...extra });
  }

  box(w, h, d, color, x, y, z) {
    const m = new this.T.Mesh(new this.T.BoxGeometry(w, h, d), this.mat(color));
    m.position.set(x, y, z);
    this.scene.add(m);
    return m;
  }

  buildRoom() {
    const { x0, x1, z0, z1 } = FLOOR;
    const w = x1 - x0;
    const d = z1 - z0;
    this.box(w, 0.3, d, 0xf4f3fa, (x0 + x1) / 2, -0.15, (z0 + z1) / 2); // floor slab
    this.box(w + 0.4, 5.2, 0.4, 0xf9f9fd, (x0 + x1) / 2, 2.6, z0 - 0.2); // back wall
    this.box(0.4, 5.2, d, 0xf1f0f8, x0 - 0.2, 2.6, (z0 + z1) / 2); // left wall
    this.box(w + 0.4, 0.25, 0.08, 0xd9d7e8, (x0 + x1) / 2, 0.12, z0 + 0.04); // skirting
    this.box(0.08, 0.25, d, 0xd9d7e8, x0 + 0.04, 0.12, (z0 + z1) / 2);
    // windows on the left wall
    for (const zc of [-6.5, -1.5, 3.5]) this.box(0.05, 2.6, 3.6, 0xcfe0f7, x0 + 0.03, 2.7, zc);
    // zone rugs
    for (const [key, z] of Object.entries(ZONES)) {
      const rug = new this.T.Mesh(new this.T.BoxGeometry(z.x1 - z.x0, 0.04, z.z1 - z.z0), this.mat(ZONE_TINT[key]));
      rug.position.set((z.x0 + z.x1) / 2, 0.02, (z.z0 + z.z1) / 2);
      this.scene.add(rug);
    }
    // plants (pots + leaves, instanced)
    const spots = [[-14, -10], [-0.2, -10], [14, -10], [-14, 10.4], [0.2, -2.6], [14, 10.4], [0.2, 10.4]];
    const pots = new this.T.InstancedMesh(new this.T.CylinderGeometry(0.35, 0.28, 0.6, 8), this.mat(0xf2f2f6), spots.length);
    const leaves = new this.T.InstancedMesh(new this.T.ConeGeometry(0.12, 1.3, 5), this.mat(0x4f9a5c), spots.length * 4);
    spots.forEach(([x, z], i) => {
      this.place(pots, i, x, 0.3, z);
      for (let k = 0; k < 4; k++) {
        const a = (k / 4) * Math.PI * 2;
        this.place(leaves, i * 4 + k, x + Math.cos(a) * 0.12, 1.1, z + Math.sin(a) * 0.12, Math.sin(a) * 0.35, 0, -Math.cos(a) * 0.35);
      }
    });
    this.scene.add(pots, leaves);
    // a strip of coloured wall cards (wall art) above the lead generation zone
    const art = new this.T.InstancedMesh(new this.T.BoxGeometry(0.42, 0.42, 0.05), this.mat(0xffffff), 24);
    const palette = [0x3a5bd9, 0xee7d33, 0x4f9a5c, 0xe5b93a, 0x7b52e0, 0xd9534f];
    for (let i = 0; i < 24; i++) {
      this.place(art, i, -3.2 + (i % 12) * 0.5, 3.6 + Math.floor(i / 12) * 0.5, FLOOR.z0 + 0.05);
      art.setColorAt(i, new this.T.Color(palette[(i * 5) % palette.length]));
    }
    this.scene.add(art);
  }

  place(mesh, i, x, y, z, rx = 0, ry = 0, rz = 0, sx = 1, sy = 1, sz = 1) {
    const o = this.dummy;
    o.position.set(x, y, z);
    o.rotation.set(rx, ry, rz);
    o.scale.set(sx, sy, sz);
    o.updateMatrix();
    mesh.setMatrixAt(i, o.matrix);
  }

  // ---- desks and people (one InstancedMesh per part)

  buildDesks() {
    const T = this.T;
    const n = this.desks.length;
    const inst = (geo, color, count = n) => {
      const m = new T.InstancedMesh(geo, this.mat(color), count);
      m.frustumCulled = false; // the whole office is always in view; skip per-instance bounds bookkeeping
      this.scene.add(m);
      return m;
    };
    this.parts = {
      shadow: inst(new T.CircleGeometry(1.7, 16), 0x000000),
      top: inst(new T.BoxGeometry(2.6, 0.12, 1.3), 0xe6c697),
      legs: inst(new T.BoxGeometry(0.09, 0.74, 0.09), 0xc9ccd8, n * 4),
      monitor: inst(new T.BoxGeometry(0.95, 0.58, 0.07), 0x262a36, n * 2),
      stand: inst(new T.BoxGeometry(0.08, 0.26, 0.08), 0x262a36, n * 2),
      screen: inst(new T.PlaneGeometry(0.86, 0.5), 0xffffff, n * 2),
      keyboard: inst(new T.BoxGeometry(0.7, 0.03, 0.22), 0xe9eaf0),
      seat: inst(new T.BoxGeometry(0.66, 0.1, 0.62), 0xffffff),
      back: inst(new T.BoxGeometry(0.66, 0.72, 0.1), 0xffffff),
      post: inst(new T.CylinderGeometry(0.05, 0.05, 0.42, 6), 0x3a3d48),
      body: inst(new T.CapsuleGeometry(0.3, 0.42, 3, 8), 0xffffff),
      head: inst(new T.SphereGeometry(0.23, 10, 8), 0xffffff),
      hair: inst(new T.SphereGeometry(0.245, 10, 6, 0, Math.PI * 2, 0, Math.PI * 0.55), 0xffffff),
      arms: inst(new T.BoxGeometry(0.13, 0.13, 0.52), 0xffffff, n * 2),
      ring: new T.Mesh(new T.RingGeometry(1.75, 1.95, 32), new T.MeshBasicMaterial({ color: 0x1d232b, transparent: true, opacity: 0.55 })),
    };
    const sh = this.parts.shadow.material;
    sh.transparent = true;
    sh.opacity = 0.07;
    sh.depthWrite = false;
    this.parts.ring.rotation.x = -Math.PI / 2;
    this.parts.ring.visible = false;
    this.scene.add(this.parts.ring);

    const C = (hex) => new T.Color(hex);
    for (const d of this.desks) {
      const { x, z, i } = d;
      const p = this.parts;
      this.place(p.shadow, i, x, 0.05, z + 0.35, -Math.PI / 2, 0, 0, 1.15, 0.85, 1);
      this.place(p.top, i, x, 0.8, z);
      [[-1.18, -0.55], [1.18, -0.55], [-1.18, 0.55], [1.18, 0.55]].forEach(([lx, lz], k) => this.place(p.legs, i * 4 + k, x + lx, 0.37, z + lz));
      [-0.5, 0.5].forEach((mx, k) => {
        this.place(p.monitor, i * 2 + k, x + mx, 1.27, z - 0.38, 0, -mx * 0.25, 0);
        this.place(p.stand, i * 2 + k, x + mx, 0.99, z - 0.4);
        this.place(p.screen, i * 2 + k, x + mx + Math.sin(-mx * 0.25) * 0.04, 1.27, z - 0.34 + 0.0, 0, -mx * 0.25, 0);
      });
      this.place(p.keyboard, i, x, 0.88, z + 0.12);
      this.place(p.seat, i, x, 0.5, z + 1.15);
      this.place(p.back, i, x, 0.92, z + 1.47);
      this.place(p.post, i, x, 0.24, z + 1.15);
      this.place(p.body, i, x, 1.08, z + 1.05);
      this.place(p.head, i, x, 1.66, z + 1.02);
      this.place(p.hair, i, x, 1.7, z + 1.05, -0.25, 0, 0);
      const team = C(TEAM_COLOR[d.team]);
      p.seat.setColorAt(i, team.clone().multiplyScalar(0.85));
      p.back.setColorAt(i, team.clone().multiplyScalar(0.85));
      p.body.setColorAt(i, team);
      p.head.setColorAt(i, C(SKIN[i % SKIN.length]));
      p.hair.setColorAt(i, C(HAIR[(i * 3) % HAIR.length]));
      p.arms.setColorAt(i * 2, team);
      p.arms.setColorAt(i * 2 + 1, team);
    }
    this.placeArms();
    for (const m of Object.values(this.parts)) if (m.isInstancedMesh) m.instanceMatrix.needsUpdate = true;
    this.pickables = [this.parts.top, this.parts.body, this.parts.head, this.parts.back, this.parts.seat, this.parts.monitor];
  }

  placeArms() {
    const p = this.parts;
    for (const d of this.desks) {
      [-1, 1].forEach((side, k) => this.place(p.arms, d.i * 2 + k, d.x + side * 0.3, 1.06, d.z + 0.68, -0.25, 0, 0));
    }
    p.arms.instanceMatrix.needsUpdate = true;
  }

  // ---- wall screen (funnel), board, Lead Vault

  buildWallThings(state) {
    const T = this.T;
    const mkScreen = (w, h, px, py, x, y, z, ry = 0) => {
      const canvas = document.createElement("canvas");
      canvas.width = px;
      canvas.height = py;
      const tex = new T.CanvasTexture(canvas);
      tex.colorSpace = T.SRGBColorSpace;
      tex.anisotropy = 4;
      const frame = new T.Mesh(new T.BoxGeometry(w + 0.25, h + 0.25, 0.12), this.mat(0x22263a));
      frame.position.set(x, y, z);
      frame.rotation.y = ry;
      const face = new T.Mesh(new T.PlaneGeometry(w, h), new T.MeshBasicMaterial({ map: tex }));
      face.position.set(x + Math.sin(ry) * 0.07, y, z + Math.cos(ry) * 0.07);
      face.rotation.y = ry;
      this.scene.add(frame, face);
      return { canvas, tex };
    };
    this.funnelScreen = mkScreen(9, 2.7, 1024, 308, -8.2, 3.05, FLOOR.z0 + 0.08);
    this.board = mkScreen(7.4, 2.4, 1024, 332, 7.6, 3.05, FLOOR.z0 + 0.08);

    // Lead Vault: a stack of storage drums
    const [vx, vz] = this.vaultPos;
    const drum = new T.InstancedMesh(new T.CylinderGeometry(0.85, 0.85, 0.55, 20), this.mat(0x2f45a8), 3);
    const band = new T.InstancedMesh(new T.CylinderGeometry(0.87, 0.87, 0.06, 20), this.mat(0x8fb0ff), 3);
    for (let k = 0; k < 3; k++) {
      this.place(drum, k, vx, 0.3 + k * 0.6, vz);
      this.place(band, k, vx, 0.55 + k * 0.6, vz);
    }
    this.scene.add(drum, band);
    this.drawWall(state);
  }

  drawWall(state) {
    const o = state.office;
    const key = JSON.stringify([o.funnel, o.approvals_waiting, o.replies_to_take_over, state.summary]);
    if (key === this.wallKey) return;
    this.wallKey = key;

    // funnel
    {
      const { canvas, tex } = this.funnelScreen;
      const g = canvas.getContext("2d");
      g.fillStyle = "#151a2e";
      g.fillRect(0, 0, canvas.width, canvas.height);
      g.fillStyle = "#8f9bd6";
      g.font = "700 26px system-ui, sans-serif";
      g.fillText("FUNNEL", 28, 42);
      const rows = o.funnel;
      const rowH = (canvas.height - 64) / rows.length;
      rows.forEach((r, i) => {
        const y = 60 + i * rowH;
        g.fillStyle = "#c9cfee";
        g.font = "500 20px system-ui, sans-serif";
        g.fillText(r.label, 28, y + rowH * 0.68);
        const bx = 270;
        const bw = canvas.width - bx - 120;
        g.fillStyle = "#262c48";
        g.fillRect(bx, y + rowH * 0.22, bw, rowH * 0.56);
        const grad = g.createLinearGradient(bx, 0, bx + bw, 0);
        grad.addColorStop(0, "#3a5bd9");
        grad.addColorStop(1, i >= 4 ? "#ee7d33" : "#6c8cff");
        g.fillStyle = grad;
        g.fillRect(bx, y + rowH * 0.22, Math.max(r.n ? 6 : 0, bw * r.share), rowH * 0.56);
        g.fillStyle = "#ffffff";
        g.font = "700 22px system-ui, sans-serif";
        g.fillText(String(r.n), canvas.width - 100, y + rowH * 0.7);
      });
      tex.needsUpdate = true;
    }
    // board
    {
      const { canvas, tex } = this.board;
      const g = canvas.getContext("2d");
      g.fillStyle = "#ffffff";
      g.fillRect(0, 0, canvas.width, canvas.height);
      const cols = [
        ["APPROVALS", o.approvals_waiting, "#e0a100"],
        ["REPLIES", o.replies_to_take_over, "#ee7d33"],
        ["WORKING", state.summary.working, "#22a35a"],
        ["NEED A LOOK", state.summary.problem, "#d93a2f"],
      ];
      const cw = canvas.width / cols.length;
      cols.forEach(([label, n, color], i) => {
        const x = i * cw + 24;
        g.fillStyle = color;
        g.fillRect(x, 28, cw - 48, 10);
        g.fillStyle = "#5b6075";
        g.font = "700 22px system-ui, sans-serif";
        g.fillText(label, x, 82);
        g.fillStyle = "#1d232b";
        g.font = "800 92px system-ui, sans-serif";
        g.fillText(String(n), x, 200);
        g.fillStyle = "#e9e9f2";
        for (let k = 0; k < 3; k++) g.fillRect(x, 232 + k * 26, (cw - 60) * (0.9 - k * 0.22), 12);
      });
      tex.needsUpdate = true;
    }
  }

  // ---- HTML overlay: name tags, bubbles, zone labels, the vault card

  buildOverlay(state) {
    const ov = this.overlay;
    ov.textContent = "";
    this.anchors = [];
    for (const [key, z] of Object.entries(ZONES)) {
      if (!this.desks.some((d) => d.team === key)) continue;
      const el = document.createElement("div");
      el.className = "o-label";
      el.textContent = z.label;
      ov.appendChild(el);
      this.anchors.push({ el, x: z.x0 + 0.6, y: 0.05, z: z.z1 - 0.4, center: false });
    }
    const vault = document.createElement("a");
    vault.className = "o-card";
    vault.href = "/leads";
    ov.appendChild(vault);
    this.vaultCard = vault;
    this.vaultAnchor = { el: vault, x: this.vaultPos[0], y: 2.0, z: this.vaultPos[1], center: true };
    this.anchors.push(this.vaultAnchor);
    const funnel = document.createElement("a");
    funnel.className = "o-card";
    funnel.href = "/results";
    ov.appendChild(funnel);
    this.funnelCard = funnel;
    this.anchors.push({ el: funnel, x: -8.2, y: 1.45, z: FLOOR.z0 + 0.3, center: true });

    for (const d of this.desks) {
      const tag = document.createElement("a");
      tag.className = "o-tag";
      tag.href = "/?agent=" + encodeURIComponent(d.name);
      tag.dataset.agentLink = d.name;
      tag.addEventListener("mouseenter", () => this.setHover(d.name));
      tag.addEventListener("mouseleave", () => this.setHover(null));
      const dot = document.createElement("span");
      dot.className = "dot";
      const name = document.createElement("span");
      const role = document.createElement("span");
      role.className = "o-role";
      tag.append(dot, name, role);
      ov.appendChild(tag);
      d.tag = tag;
      d.tagDot = dot;
      d.tagName = name;
      d.tagRole = role;
      const tagAnchor = { el: tag, x: d.x, y: 2.25, z: d.z + 1.0, center: true, desk: d };
      this.anchors.push(tagAnchor);

      // A waiting desk shows a small action pill beside the person's name tag; the full request opens
      // above it on hover or keyboard focus, so the office underneath stays visible (21 Nov).
      const bubble = document.createElement("div");
      bubble.className = "o-bubble";
      bubble.hidden = true;
      bubble.addEventListener("mouseenter", () => this.setHover(d.name));
      bubble.addEventListener("mouseleave", () => this.setHover(null));
      const words = document.createElement("div");
      words.className = "o-more";
      const who = document.createElement("b");
      const text = document.createElement("span");
      text.className = "o-text";
      words.append(who, text);
      const go = document.createElement("a");
      go.className = "o-pill";
      bubble.append(words, go);
      ov.appendChild(bubble);
      d.bubble = { el: bubble, who, text, go };
      this.anchors.push({ el: bubble, x: d.x, y: 2.25, z: d.z + 1.0, desk: d, isBubble: true, tagAnchor });
    }
  }

  // ---- state

  update(state, first = false) {
    const T = this.T;
    for (const s of state.desks) {
      const d = this.byName[s.name];
      if (!d) continue;
      const changed = first || d.status !== s.status;
      d.status = s.status;
      if (changed) {
        const c = new T.Color(SCREEN[s.status] || SCREEN.idle);
        this.parts.screen.setColorAt(d.i * 2, c);
        this.parts.screen.setColorAt(d.i * 2 + 1, c);
      }
      d.tagDot.className = `dot dot-${s.status}`;
      // several workers can run this role's jobs at once: "Karim +2" = Karim and two helpers on it now
      const hands = (s.counts && s.counts.running) || 0;
      d.tagName.textContent = hands > 1 ? `${s.first_name} +${hands - 1}` : s.first_name;
      d.tagRole.textContent = s.role;
      d.tag.setAttribute("aria-label", `${s.first_name}, ${s.role}: ${s.status_words}. ${s.now}`);
      d.tag.title = s.now;
      const b = d.bubble;
      if (s.bubble) {
        b.el.hidden = false;
        b.who.textContent = s.first_name;
        b.text.textContent = s.bubble.text;
        b.text.title = s.bubble.text;
        b.go.textContent = `${s.bubble.action} ▸`;
        b.go.href = s.bubble.href;
        b.go.setAttribute("aria-label", `${s.first_name}: ${s.bubble.text}. ${s.bubble.action}`);
      } else {
        b.el.hidden = true;
      }
    }
    if (this.parts.screen.instanceColor) this.parts.screen.instanceColor.needsUpdate = true;
    const v = state.office.vault;
    this.vaultCard.textContent = "";
    const title = document.createElement("b");
    title.textContent = "Lead Vault";
    this.vaultCard.classList.add("o-chip");
    this.vaultCard.title = "Open the stored leads";
    this.vaultCard.append(title, document.createTextNode(` · ${v.leads} leads`));
    const f = Object.fromEntries(state.office.funnel.map((r) => [r.key, r.n]));
    this.funnelCard.textContent = "";
    const ft = document.createElement("b");
    ft.textContent = "Funnel ▸";
    this.funnelCard.append(
      ft,
      document.createTextNode(`${f.discovered ?? 0} companies · ${f.reached ?? 0} reached · ${f.meeting ?? 0} meetings`),
    );
    this.drawWall(state);
    this.invalidate();
  }

  select(name) {
    this.selected = name && this.byName[name] ? name : null;
    for (const d of this.desks) d.tag.classList.toggle("is-selected", d.name === this.selected);
    const ring = this.parts.ring;
    if (this.selected) {
      const d = this.byName[this.selected];
      ring.position.set(d.x, 0.06, d.z + 0.35);
      ring.visible = true;
    } else {
      ring.visible = false;
    }
    this.invalidate();
  }

  setHover(name) {
    if (name === this.hoverName) return;
    if (this.hoverName) {
      const was = this.byName[this.hoverName];
      was.tag.classList.remove("is-hover");
      was.bubble.el.classList.remove("is-open");
    }
    this.hoverName = name;
    if (name) {
      const d = this.byName[name];
      d.tag.classList.add("is-hover");
      d.bubble.el.classList.add("is-open");
    }
    this.stage.classList.toggle("hovering", !!name);
  }

  setVisible(v) {
    this.visible = v;
    if (v) this.invalidate();
  }

  // ---- input: the office stays put; hover highlights a person's tag, a click opens their dashboard

  bindInput() {
    const c = this.canvas;
    let last = null;
    let queued = false;
    c.addEventListener("pointermove", (e) => {
      last = e;
      if (queued) return;
      queued = true; // at most one hit test per screen refresh, and it never redraws the 3D scene
      requestAnimationFrame(() => {
        queued = false;
        if (last) this.setHover(this.pick(last));
      });
    });
    c.addEventListener("pointerleave", () => {
      last = null;
      this.setHover(null);
    });
    c.addEventListener("click", (e) => {
      const name = this.pick(e);
      if (name) this.opts.onPick(name);
    });
  }

  pick(e) {
    const r = this.canvas.getBoundingClientRect();
    this.pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const hit = this.raycaster.intersectObjects(this.pickables, false)[0];
    if (!hit || hit.instanceId == null) return null;
    const idx = hit.object === this.parts.monitor ? Math.floor(hit.instanceId / 2) : hit.instanceId;
    return this.desks[idx] ? this.desks[idx].name : null;
  }

  placeCamera() {
    const cam = this.camera;
    cam.position.copy(this.target).addScaledVector(this.viewDir, 60);
    cam.lookAt(this.target);
    cam.zoom = 1;
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld();
  }

  resize() {
    const w = this.stage.clientWidth;
    const h = this.stage.clientHeight;
    if (!w || !h) return;
    this.width = w;
    this.height = h;
    this.renderer.setSize(w, h, false);
    // fit the whole floor (plus wall height) into view at zoom 1
    const cam = this.camera;
    const aspect = w / h;
    let half = 10;
    cam.left = -half * aspect;
    cam.right = half * aspect;
    cam.top = half;
    cam.bottom = -half;
    cam.zoom = 1;
    cam.position.copy(new this.T.Vector3(0, 0, 0)).addScaledVector(this.viewDir, 60);
    cam.lookAt(0, 0, 0);
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld();
    let need = 0;
    for (const x of [FLOOR.x0, FLOOR.x1]) {
      for (const z of [FLOOR.z0, FLOOR.z1]) {
        for (const y of [0, 5]) {
          const p = this.tmp.set(x, y, z).project(cam);
          need = Math.max(need, Math.abs(p.x), Math.abs(p.y));
        }
      }
    }
    half = half * need * 1.02;
    cam.left = -half * aspect;
    cam.right = half * aspect;
    cam.top = half;
    cam.bottom = -half;
    this.placeCamera();
    this.invalidate();
  }

  // ---- drawing: one frame when something changes, never a loop

  invalidate() {
    if (this.frameQueued || !this.visible) return;
    this.frameQueued = true;
    requestAnimationFrame(() => this.frame());
  }

  frame() {
    this.frameQueued = false;
    if (!this.visible) return;
    this.renderer.render(this.scene, this.camera);
    this.placeOverlay();
  }

  placeOverlay() {
    const w = this.width;
    const h = this.height;
    const placed = [];
    for (const a of this.anchors) {
      if (a.el.hidden) continue;
      const p = this.tmp.set(a.x, a.y, a.z).project(this.camera);
      a.sx = (p.x * 0.5 + 0.5) * w;
      a.sy = (-p.y * 0.5 + 0.5) * h - (a.lift || 0);
      placed.push(a);
    }
    const pills = placed.filter((a) => a.isBubble);
    const others = placed.filter((a) => !a.isBubble);
    this.placeVault(others);
    for (const a of others) {
      const off = a.center ? "translate(-50%, -100%)" : "";
      a.el.style.transform = `translate(${a.sx.toFixed(1)}px, ${a.sy.toFixed(1)}px) ${off}`;
      a.el.style.zIndex = String(Math.round(a.sy) + 1000);
    }
    this.placePills(pills, others);
  }

  // The Lead Vault label goes above its drums, else beside or below them, wherever no name tag is, so
  // it never covers a person (21 Nov). Moves the anchor's screen point; placeOverlay draws it.
  placeVault(others) {
    const a = this.vaultAnchor;
    if (!a || a.el.hidden) return;
    const w = this.width;
    const h = this.height;
    const at = (y) => {
      const p = this.tmp.set(a.x, y, a.z).project(this.camera);
      return [(p.x * 0.5 + 0.5) * w, (-p.y * 0.5 + 0.5) * h];
    };
    const [tx, ty] = at(1.85);
    const [, by] = at(0);
    const bw = a.el.offsetWidth;
    const bh = a.el.offsetHeight;
    const reach = 34; // half the drums' width on screen, roughly, plus a gap
    const spots = [
      [tx, ty - 4],
      [tx - reach - bw / 2, (ty + by) / 2 + bh / 2],
      [tx + reach + bw / 2, (ty + by) / 2 + bh / 2],
      [tx, by + bh + 6],
    ];
    const tags = others.filter((o) => o.el.classList.contains("o-tag")).map((o) => {
      const ow = o.el.offsetWidth;
      const oh = o.el.offsetHeight;
      return { x0: o.sx - ow / 2, y0: o.sy - oh, x1: o.sx + ow / 2, y1: o.sy };
    });
    const clear = ([sx, sy]) => {
      const b = { x0: sx - bw / 2, y0: sy - bh, x1: sx + bw / 2, y1: sy };
      return !tags.some((t) => b.x0 < t.x1 + 3 && t.x0 < b.x1 + 3 && b.y0 < t.y1 + 3 && t.y0 < b.y1 + 3);
    };
    [a.sx, a.sy] = spots.find(clear) || spots[0];
  }

  // Each action pill sits flush against its person's name tag: on the right, else on the left, else
  // just above, whichever is clear of every other name tag, card and pill. It never drifts away from
  // the person. Sizes are the closed (pill) sizes; an opened request floats above everything.
  placePills(pills, others) {
    const size = (a) => {
      if (!a.el.classList.contains("is-open") || !a.bw) {
        a.bw = a.el.offsetWidth;
        a.bh = a.el.offsetHeight;
      }
      return [a.bw, a.bh];
    };
    const boxOf = (a) => {
      const [bw, bh] = size(a);
      const x0 = a.center ? a.sx - bw / 2 : a.sx;
      const y0 = a.center ? a.sy - bh : a.sy;
      return { x0, y0, x1: x0 + bw, y1: y0 + bh };
    };
    const hit = (p, q) => p.x0 < q.x1 + 2 && q.x0 < p.x1 + 2 && p.y0 < q.y1 + 2 && q.y0 < p.y1 + 2;
    const fixed = others.filter((a) => a.el.className !== "o-label").map((a) => ({ a, b: boxOf(a) }));
    const done = [];
    for (const p of pills.sort((m, n) => n.tagAnchor.sy - m.tagAnchor.sy)) {
      const t = boxOf(p.tagAnchor);
      const [pw, ph] = size(p);
      const cx = (t.x0 + t.x1) / 2;
      const sides = [
        ["right", { x0: t.x1 + 3, y0: t.y1 - ph, x1: t.x1 + 3 + pw, y1: t.y1 }],
        ["left", { x0: t.x0 - 3 - pw, y0: t.y1 - ph, x1: t.x0 - 3, y1: t.y1 }],
        ["above", { x0: cx - pw / 2, y0: t.y0 - 8 - ph, x1: cx + pw / 2, y1: t.y0 - 8 }],
      ];
      const clear = (b) => !fixed.some((f) => f.a !== p.tagAnchor && hit(b, f.b)) && !done.some((d) => hit(b, d));
      const [side, b] = sides.find(([, c]) => clear(c)) || sides[0];
      done.push(b);
      p.el.dataset.side = side;
      const ax = side === "left" ? b.x1 : side === "above" ? cx : b.x0;
      const off = side === "left" ? "-100%" : side === "above" ? "-50%" : "0";
      p.el.style.transform = `translate(${ax.toFixed(1)}px, ${b.y1.toFixed(1)}px) translate(${off}, -100%)`;
      p.el.style.zIndex = String(Math.round(b.y1) + 2000);
    }
  }
}

// start last, so every constant and class above is initialised first
if (page) init();
