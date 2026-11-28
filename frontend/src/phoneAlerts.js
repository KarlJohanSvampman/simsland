// =========================================================
// PHONE ALERTS -- someone is trying to reach them (backend/systems/talk_scripts.py): a ringing phone, texts and emails
// waiting unread, missed calls, notifications. Shown as a small badge above the person (CSS2DObject, like the speech
// bubble) and announced with a sound when a new one comes in -- a ring for a call, a ping for a text, a blip for the
// rest. The 🔔 button by the status light turns the sounds off (remembered in this browser).
// =========================================================

const KEY = "holosims.phoneSounds";
const badges = {};              // id -> { cssObject, div }
const seen = {};                // id -> Set of alert ids already announced (first sight: seeded silently)
const ringing = {};             // id -> conv id of the call already announced
let ctx = null;

function soundsOn() {
  try { return localStorage.getItem(KEY) !== "off"; } catch { return true; }
}

function setSounds(on) {
  try { localStorage.setItem(KEY, on ? "on" : "off"); } catch { /* storage unavailable */ }
  const b = document.getElementById("phoneSoundToggle");
  if (b) { b.textContent = on ? "🔔" : "🔕"; b.title = on ? "Phone sounds on (click to mute)" : "Phone sounds off (click to turn on)"; }
}

function audio() {
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
  }
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  return ctx;
}

function tone(freqs, start, dur, vol) {
  const a = audio();
  if (!a) return;
  const t0 = a.currentTime + start;
  const g = a.createGain();
  g.gain.setValueAtTime(0, t0);
  g.gain.linearRampToValueAtTime(vol, t0 + 0.01);
  g.gain.setValueAtTime(vol, t0 + dur - 0.03);
  g.gain.linearRampToValueAtTime(0, t0 + dur);
  g.connect(a.destination);
  for (const f of freqs) {
    const o = a.createOscillator();
    o.type = "sine";
    o.frequency.value = f;
    o.connect(g);
    o.start(t0);
    o.stop(t0 + dur + 0.02);
  }
}

export function playSound(kind, loud = true) {
  if (!soundsOn()) return;
  const v = loud ? 0.12 : 0.05;
  if (kind === "call") {                       // a phone ringing: two rings
    tone([440, 480], 0, 0.4, v); tone([440, 480], 0.6, 0.4, v);
    tone([440, 480], 1.8, 0.4, v); tone([440, 480], 2.4, 0.4, v);
  } else if (kind === "text") {                // a text: a rising ping
    tone([880], 0, 0.09, v); tone([1320], 0.11, 0.14, v);
  } else if (kind === "email") {
    tone([660], 0, 0.12, v); tone([990], 0.14, 0.12, v);
  } else if (kind === "missed_call" || kind === "voicemail") {
    tone([660], 0, 0.12, v); tone([440], 0.15, 0.2, v);
  } else {                                     // a notification
    tone([740], 0, 0.1, v * 0.8);
  }
}

const ICON = { text: "💬", email: "✉️", missed_call: "📵", voicemail: "📵", notification: "🔔", call: "📞" };

function badgeFor(id, CSS2DObject) {
  if (badges[id]) return badges[id];
  const div = document.createElement("div");
  div.className = "phone-alert-badge";
  div.style.cssText = `
    background: rgba(20,24,32,0.88); color: #fff; padding: 2px 7px; border-radius: 10px;
    font: 12px sans-serif; white-space: nowrap; pointer-events: none;
    border: 1px solid rgba(255,255,255,0.35); box-shadow: 0 2px 6px rgba(0,0,0,0.3);`;
  const cssObject = new CSS2DObject(div);
  cssObject.position.set(0, 3.0, 0);
  badges[id] = { cssObject, div };
  return badges[id];
}

/** Called on every state update with the characters, their meshes and the selected character. */
export function updatePhoneAlerts(state, sims, CSS2DObject, selectedId) {
  const chars = state.characters || {};
  for (const [id, c] of Object.entries(chars)) {
    const model = sims[id];
    if (!model) continue;
    const alerts = c.phone_alerts || [];
    const ring = c.phone_ringing;
    // sounds for what's new
    const first = !seen[id];
    const known = seen[id] || (seen[id] = new Set());
    for (const a of alerts) {
      if (known.has(a.id)) continue;
      known.add(a.id);
      if (!first) playSound(a.kind, id === selectedId);
    }
    if (ring && ringing[id] !== ring.conv_id) {
      ringing[id] = ring.conv_id;
      if (!first) playSound("call", id === selectedId);
    } else if (!ring) {
      delete ringing[id];
    }
    // the badge
    const counts = {};
    for (const a of alerts) counts[a.kind] = (counts[a.kind] || 0) + 1;
    const parts = [];
    if (ring) parts.push(`📞 ${ring.from_name || "someone"} calling…`);
    for (const k of ["text", "email", "missed_call", "voicemail", "notification"]) {
      if (counts[k]) parts.push(`${ICON[k]}${counts[k] > 1 ? counts[k] : ""}`);
    }
    const { cssObject, div } = badgeFor(id, CSS2DObject);
    if (!model.getObjectById(cssObject.id)) model.add(cssObject);
    if (parts.length) {
      div.textContent = parts.join("  ");
      div.title = alerts.map(a => `${ICON[a.kind] || ""} ${a.from_name || ""}${a.text ? ": " + a.text : ""}`).join("\n");
      div.style.animation = ring ? "phoneRing 0.6s ease-in-out infinite" : "";
      cssObject.visible = true;
    } else {
      cssObject.visible = false;
    }
  }
  for (const id in badges) {
    if (chars[id]) continue;
    const m = sims[id];
    if (m) m.remove(badges[id].cssObject);
    delete badges[id];
    delete seen[id];
  }
}

// the mute button, next to the status light
(function mountToggle() {
  if (document.getElementById("phoneSoundToggle")) return;
  const style = document.createElement("style");
  style.textContent = `
    @keyframes phoneRing { 0%,100% { transform: translateX(0) } 25% { transform: translateX(-2px) } 75% { transform: translateX(2px) } }
    #phoneSoundToggle { position: fixed; top: 10px; right: 10px; z-index: 10000; height: 34px; width: 34px;
      background: rgba(0,0,0,0.85); color: #ddd; border: 1px solid #444;
      border-radius: 6px; cursor: pointer; font-size: 15px; }`;
  document.head.appendChild(style);
  const b = document.createElement("button");
  b.id = "phoneSoundToggle";
  b.addEventListener("click", () => { audio(); setSounds(!soundsOn()); if (soundsOn()) playSound("text"); });
  document.body.appendChild(b);
  setSounds(soundsOn());
  // the status light is a variable width: sit just left of it
  const place = () => {
    const light = document.getElementById("ollamaStatus");
    if (light) b.style.right = `${16 + light.offsetWidth}px`;
  };
  place();
  setInterval(place, 2000);
  // browsers only allow sound after the first click somewhere on the page
  document.addEventListener("pointerdown", () => audio(), { once: true });
})();
