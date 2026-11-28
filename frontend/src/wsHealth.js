// =========================================================
// WS LIGHT (next to the status light) -- is the live feed healthy and is what's on screen up to date? Green: updates
// arriving and shown; amber: slow (no update for 3 s), or what's shown is behind what's arrived (still applying), or
// the feed is behind the sim; red: no connection, or silent for 6 s (the page reconnects by itself then, straight away,
// and tries again if a connection isn't open within 5 s). Hover for the numbers. Click: while red, reconnect now; otherwise open the live-feed debug
// page (ws_debug.html). Reads window.__wsHealth, kept by main.js::connectWS.
// =========================================================

let coreTick = null;

async function pollSim() {
  try {
    const r = await fetch("/debug/loop_stats", { cache: "no-store" });
    if (r.ok) coreTick = (await r.json()).tick;
  } catch { /* the light says what it can */ }
}

function mount() {
  const style = document.createElement("style");
  style.textContent = `
    #wsHealth { position: fixed; top: 10px; z-index: 10000; height: 34px; padding: 0 9px; display: flex; align-items: center;
      gap: 6px; background: rgba(0,0,0,0.85); color: #ddd; border: 1px solid #444; border-radius: 6px; cursor: pointer;
      font: 12px monospace; user-select: none; }
    #wsHealth i { width: 10px; height: 10px; border-radius: 50%; background: #888; display: inline-block; }
    #wsHealth.ok i { background: #3fb950; box-shadow: 0 0 6px #3fb950; }
    #wsHealth.warn i { background: #d29922; box-shadow: 0 0 6px #d29922; }
    #wsHealth.bad i { background: #f85149; box-shadow: 0 0 6px #f85149; }`;
  document.head.appendChild(style);
  const el = document.createElement("div");
  el.id = "wsHealth";
  el.innerHTML = "<i></i><span>WS</span>";
  el.addEventListener("click", (e) => {
    if (el.classList.contains("bad") && window.__wsReconnect && !e.shiftKey) window.__wsReconnect();
    else window.open("/ws_debug.html", "_blank");
  });
  document.body.appendChild(el);
  return el;
}

const el = mount();

function render() {
  const H = window.__wsHealth || {};
  const now = Date.now();
  const age = H.lastAt ? now - H.lastAt : null;
  const behindShown = H.lastTick != null && H.appliedTick != null ? H.lastTick - H.appliedTick : 0;
  const behindSim = coreTick != null && H.lastTick != null ? coreTick - H.lastTick : null;
  let cls = "ok", why = "live -- up to date";
  if (H.state !== "open") { cls = "bad"; why = H.state === "connecting" ? "connecting…" : "not connected (reconnecting)"; }
  else if (age == null) { cls = "warn"; why = "waiting for the first update"; }
  else if (age > 6000) { cls = "bad"; why = `silent for ${(age / 1000).toFixed(0)} s`; }
  else if (age > 3000) { cls = "warn"; why = `slow: last update ${(age / 1000).toFixed(1)} s ago`; }
  else if (behindShown > 5) { cls = "warn"; why = `the page is ${behindShown} ticks behind what it received (still drawing)`; }
  else if (behindSim != null && behindSim > 10) { cls = "warn"; why = `${behindSim} ticks behind the sim`; }
  el.className = cls;
  el.title = [why,
    `received tick ${H.lastTick ?? "—"}, shown ${H.appliedTick ?? "—"}, sim ${coreTick ?? "—"}`,
    `last message ${age == null ? "—" : (age / 1000).toFixed(1) + " s ago"} (${H.lastType || "—"})`,
    `${Math.max(0, H.reconnects || 0)} reconnects · ${((H.bytes || 0) / 1048576).toFixed(1)} MB received`,
    cls === "bad" ? "click: reconnect now (shift-click: debug page)" : "click: live-feed debug page"].join("\n");
  // sit left of the sound button / status light
  const left = document.getElementById("phoneSoundToggle") || document.getElementById("ollamaStatus");
  if (left) {
    const r = left.getBoundingClientRect();
    el.style.right = `${window.innerWidth - r.left + 6}px`;
  }
}

pollSim();
setInterval(pollSim, 5000);
setInterval(render, 1000);
render();
