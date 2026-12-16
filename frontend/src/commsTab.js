// =========================================================
// COMMS TAB -- the person's communication over phone and internet (the user, 2026-11-28; split 2026-12-15: "lets make it
// so that the messages & calls is just a log of all outgoing and incoming messages and calls without any details other
// than timestamp and make sure they're ordered most recent at the top, and then show all the details ... lets rename the
// left one to "Phone Log" and the other "Communications"").
//
//   Phone Log        every call, text, email and voicemail, in and out, newest first -- when, which way, what kind, who.
//                    Their one message store (backend/systems/inbox.py, /admin/convtrace/<id>/phone_log).
//   Communications   the details: what's waiting on their phone; the calls, text threads, emails and voicemails, going on
//                    now first (ringing / talking / waiting for an answer, what's still to come) -- click one for the
//                    whole thread (backend/api/conversation_trace.py); and what they did on their phone or computer
//                    (c.screen_log, backend/systems/screen_activity.py) -- click one for what came of it.
// =========================================================

const REFRESH_MS = 15000;
let _view = "log";
let _last = { id: null, at: 0, rows: [], log: [] };

const MEDIUM_ICON = { call: "📞", text: "💬", email: "✉️", voicemail: "📵" };
// a call that connected: the phone on a green badge (the user, 2026-12-16)
const CONNECTED = `<span title="connected" style="background:#238636;border-radius:4px;padding:0 3px">📞</span>`;
const ALERT_ICON = { text: "💬", email: "✉️", missed_call: "📵", voicemail: "📵", notification: "🔔", call: "📞" };
const DEVICE_ICON = { phone: "📱", computer: "💻" };

function secs(s) {
  if (s == null) return "";
  if (s < 60) return `${Math.max(0, Math.round(s))} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

function liveStatus(r) {
  const s = r.script;
  if (!s) return r.active ? "going on" : (r.end_reason || "ended").replace(/_/g, " ");
  if (s.status === "writing" && !(r.lines || []).length) return "starting…";
  if (r.medium === "call" && (r.lines || []).length === 0) return "ringing…";
  if (r.medium === "call") return "on the call";
  if (s.read_in_s != null) return `not read yet (looks in ~${secs(s.read_in_s)})`;
  if (s.next_in_s != null && (r.medium === "text" || r.medium === "email")) return `typing… (~${secs(s.next_in_s)})`;
  return s.status === "writing" ? "writing…" : "going on";
}

export async function showComms(el, c, ctx, force = false) {
  if (!el || !c) return;
  const now = Date.now();
  if (force || _last.id !== c.id || now - _last.at > REFRESH_MS) {
    const same = _last.id === c.id;
    _last = { id: c.id, at: now, rows: same ? _last.rows : [], log: same ? _last.log : [] };
    const id = encodeURIComponent(c.id);
    try {
      if (_view === "log") {
        const r = await fetch(`/admin/convtrace/${id}/phone_log?sim_id=default&limit=200`);
        if (r.ok) _last.log = (await r.json()).entries || [];
      } else {
        const r = await fetch(`/admin/convtrace/${id}?sim_id=default&limit=60&remote=1`);
        if (r.ok) _last.rows = ((await r.json()).conversations || []).filter(x => (x.medium || "in_person") !== "in_person");
      }
    } catch { /* keep what we had */ }
  }
  if (_view === "log") renderLog(el, c, ctx);
  else renderDetails(el, c, ctx);
}

function toggle() {
  return `<div class="plansViewToggle">
    <button class="plansViewBtn${_view === "log" ? " active" : ""}" data-comms-view="log">Phone Log</button>
    <button class="plansViewBtn${_view === "details" ? " active" : ""}" data-comms-view="details">Communications</button>
  </div>`;
}

const KIND_LABEL = { call: "Call", text: "SMS", email: "Email", voicemail: "Voicemail", app: "Message" };

function renderLog(el, c, ctx) {
  const esc = ctx.esc;
  const log = _last.log || [];
  const row = e => {
    const out = e.dir === "out";
    const kind = KIND_LABEL[e.kind] || e.kind;
    const who = esc(e.with_name || "someone");
    const what = e.kind === "voicemail"
      ? (out ? `Called ${who}, no answer — left a voicemail` : `Missed call from ${who} — voicemail`)
      : `${kind} ${out ? "to" : "from"} ${who}`;
    return `<div style="display:flex;gap:8px;padding:3px 0;border-bottom:1px solid rgba(255,255,255,.06)">
      <span style="opacity:.55;min-width:118px">${esc(ctx.fmt(e.tick) || "")}</span>
      <span style="min-width:14px">${out ? "↗" : "↙"}</span>
      <span>${e.kind === "call" && (e.conv_id || e.connected) ? CONNECTED : (MEDIUM_ICON[e.kind] || "•")} ${what}</span></div>`;
  };
  el.innerHTML = toggle() + ctx.section(`Phone Log (${log.length})`,
    log.length ? log.map(row).join("") : ctx.empty("No calls, texts, emails or voicemails yet."));
  wire(el, c, ctx);
}

function wire(el, c, ctx) {
  el.querySelectorAll("[data-comms-view]").forEach(b => b.addEventListener("click", () => {
    _view = b.dataset.commsView;
    showComms(el, c, ctx, true);
  }));
}

function renderDetails(el, c, ctx) {
  const esc = ctx.esc;
  const alerts = (c.phone_alerts || []).slice().reverse();
  const ring = c.phone_ringing;
  let waiting = "";
  if (ring || alerts.length) {
    waiting = ctx.section("Waiting on their phone",
      (ring ? `<div class="viewerCard">📞 <b>${esc(ring.from_name || "someone")}</b> is calling…</div>` : "") +
      alerts.map(a => `<div class="viewerCard">${ALERT_ICON[a.kind] || "•"} <b>${esc(a.from_name || "")}</b>
        ${a.text ? `<span style="opacity:.85">${esc(a.text)}</span>` : `<span style="opacity:.6">${esc(a.kind.replace(/_/g, " "))}</span>`}
        <span style="opacity:.5;font-size:.85em">· ${esc(ctx.clock(a.tick) || "")}</span></div>`).join(""));
  }
  const rows = _last.rows;
  const card = (r, i) => {
    const last = (r.lines || []).slice(-1)[0];
    return `<div class="viewerCard viewerCardClickable" data-comms-conv="${i}">
      <div>${r.medium === "call" && (r.lines || []).length ? CONNECTED : (MEDIUM_ICON[r.medium] || "•")} <b>${esc((r.with || []).join(", ") || "someone")}</b>
        <span style="opacity:.6">· ${r.medium === "voicemail" ? (r.direction === "out" ? "voicemail left" : "voicemail") : `${esc(r.medium)} · ${(r.lines || []).length} lines`}</span>
        · <span style="color:${r.active ? "#3fb950" : "#8b949e"}">${esc(liveStatus(r))}</span></div>
      ${last ? `<div style="font-size:.9em;opacity:.85">${esc(last.speaker_name || "")}: ${esc(last.utterance || "")}</div>` : ""}
      <div style="opacity:.5;font-size:.85em">${esc(ctx.fmt(r.started_tick) || "")}</div>
    </div>`;
  };
  const live = rows.map((r, i) => [r, i]).filter(([r]) => r.active);
  const done = rows.map((r, i) => [r, i]).filter(([r]) => !r.active);
  const device = deviceSection(c, ctx);
  el.innerHTML = toggle() + waiting +
    ctx.section(`Going on (${live.length})`, live.length ? live.map(([r, i]) => card(r, i)).join("") : ctx.empty("Nothing going on right now.")) +
    ctx.section(`Calls, texts, emails and voicemails (${done.length})`, done.length ? done.map(([r, i]) => card(r, i)).join("") : ctx.empty("No calls, texts or emails yet.")) +
    device.html;
  wire(el, c, ctx);
  el.querySelectorAll("[data-comms-conv]").forEach(n => n.addEventListener("click", () => openThread(_last.rows[+n.dataset.commsConv], ctx)));
  el.querySelectorAll("[data-device-entry]").forEach(n => n.addEventListener("click", () => openDeviceEntry(device.log[+n.dataset.deviceEntry], ctx)));
}

function openThread(r, ctx) {
  if (!r) return;
  const esc = ctx.esc;
  ctx.modal(`${MEDIUM_ICON[r.medium] || ""} ${r.medium === "call" ? "Call" : r.medium === "email" ? "Emails" : r.medium === "voicemail" ? "Voicemail —" : "Texts"} with ${(r.with || []).join(", ")}`, (body) => {
    const lines = (r.lines || []).map(l => `<div class="eventModalRow">
      <div class="eventModalRowMeta">${esc(ctx.clock(l.tick) || "")} · ${esc(l.speaker_name || "")}${l.speech_act ? ` · ${esc(l.speech_act)}` : ""}</div>
      <div>${esc(l.utterance || "")}</div></div>`).join("");
    const up = (r.script && r.script.upcoming) || [];
    const coming = up.length ? `<div style="margin:10px 0 4px;font-weight:600">Still to come (${up.length})</div>` +
      up.map(l => `<div class="eventModalRow" style="opacity:.5"><div class="eventModalRowMeta">${esc(l.speaker_name || "")}${l.speech_act ? ` · ${esc(l.speech_act)}` : ""}</div><div>${esc(l.utterance || "")}</div></div>`).join("") : "";
    const head = `<div style="opacity:.75;margin-bottom:8px">${esc(liveStatus(r))}${r.subject ? ` · about ${esc(r.subject)}` : ""}${r.tone ? ` · ${esc(String(r.tone))}` : ""}</div>`;
    body.innerHTML = head + (lines || ctx.empty("Nothing said yet.")) + coming;
  });
}

function deviceSection(c, ctx) {
  const esc = ctx.esc;
  const log = (c.screen_log || []).slice().reverse();
  const card = (e, i) => {
    const res = e.results || {};
    const hint = res.summary || res.outcome || res.applied_for || res.bought || res.looked_up || "";
    const dur = e.ended_tick && e.since_tick ? ` · ${secs(e.ended_tick - e.since_tick)}` : (i === 0 && !e.ended_tick ? " · now" : "");
    return `<div class="viewerCard viewerCardClickable" data-device-entry="${i}">
      <div>${DEVICE_ICON[e.device] || "•"} <b>${esc(e.app || "")}</b> <span style="opacity:.6">· ${esc(ctx.clock(e.since_tick) || "")}${dur}</span></div>
      <div style="font-size:.9em">${esc(e.what || "")}</div>
      ${hint ? `<div style="font-size:.85em;opacity:.7">${esc(String(hint))}</div>` : ""}
    </div>`;
  };
  return { log, html: ctx.section(`On their phone or computer (${log.length})`,
    log.length ? log.map(card).join("") : ctx.empty("Nothing on their phone or computer yet.")) };
}

const RESULT_LABEL = { summary: "Found", outcome: "Result", applied_for: "Applied for", looked_up: "Looked up", learned: "Learned",
                       bought: "Bought", listed: "Listed for sale", posted: "Posted" };

function openDeviceEntry(e, ctx) {
  if (!e) return;
  const esc = ctx.esc;
  const row = (k, v) => v == null || v === "" ? "" :
    `<div class="eventModalRow"><div class="eventModalRowMeta">${esc(k)}</div><div>${v}</div></div>`;
  const res = e.results || {};
  let html = row("On", `${DEVICE_ICON[e.device] || ""} ${esc(e.device || "")} — ${esc(e.app || "")}`) +
    row("Doing", esc(e.what || "")) +
    row("When", esc(ctx.fmt(e.since_tick) || "") + (e.ended_tick ? ` – ${esc(ctx.clock(e.ended_tick) || "")} (${secs(e.ended_tick - e.since_tick)})` : "")) +
    row("Why, in their words", e.in_their_words ? esc(e.in_their_words) : null) +
    row("With", e.with ? esc(ctx.name(e.with)) : null);
  for (const [k, label] of Object.entries(RESULT_LABEL)) {
    if (res[k] != null) html += row(label, esc(String(res[k])));
  }
  if (res.sent) {
    const s = res.sent;
    html += row("Sent", `${s.to ? "to " + esc(ctx.isCharacter(s.to) ? ctx.name(s.to) : String(s.to)) : ""}${s.subject ? ` — <b>${esc(s.subject)}</b>` : ""}<div style="white-space:pre-wrap;margin-top:3px">${esc(s.body || "")}</div>`);
  }
  if ((res.items || []).length) {
    html += row(res.summary ? "What came up" : "Items", `<ul style="margin:2px 0 0 18px;padding:0">${res.items.map(x => `<li>${esc(String(x))}</li>`).join("")}</ul>`);
  }
  if (!Object.keys(res).length) html += `<div style="opacity:.55;margin-top:6px">Nothing recorded beyond what they were doing.</div>`;
  ctx.modal(`${e.app || "Phone / computer"}: ${e.what || ""}`.slice(0, 90), (body) => { body.innerHTML = html; });
}
