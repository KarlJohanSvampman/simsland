// =========================================================
// INTEL TAB -- what a character has found out about others (the user, 2026-12-15: "make a new tab in inspector called
// "Intel" and under secrets log all identified secrets and to whom it belongs, for example a sims phone code ... a
// protocol of what the target did (including name of target they speak to or otherwise in the room)").
//
//   Secrets     everything they've found out, newest first: what, whose, how they found out, when
//   Protocols   each time they spied on someone (seen + heard), eavesdropped (heard) or went through a phone (read) --
//               click one for the full record: when, what, who said it to whom, who else was there, where
// Data: backend/systems/intel.py, /admin/convtrace/<id>/intel.
// =========================================================

const REFRESH_MS = 15000;
let _last = { id: null, at: 0, data: null };

const KIND_ICON = { spy: "🕵️", eavesdrop: "👂", snoop: "📱" };
const ENTRY_ICON = { saw: "👁", heard: "👂", read: "📱", found: "🔓" };
const SECRET_ICON = { phone_code: "🔢", secret: "🤫" };

function dur(s) {
  if (s == null) return "";
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

export async function showIntel(el, c, ctx, force = false) {
  if (!el || !c) return;
  const now = Date.now();
  if (force || _last.id !== c.id || now - _last.at > REFRESH_MS) {
    const same = _last.id === c.id;
    _last = { id: c.id, at: now, data: same ? _last.data : null };
    try {
      const r = await fetch(`/admin/convtrace/${encodeURIComponent(c.id)}/intel?sim_id=default`);
      if (r.ok) _last.data = await r.json();
    } catch { /* keep what we had */ }
  }
  render(el, c, ctx);
}

function render(el, c, ctx) {
  const esc = ctx.esc;
  const d = _last.data || { secrets: [], protocols: [] };
  const secrets = (d.secrets || []).map((s) => `
    <div class="memoryRow" style="padding:4px 0">
      ${SECRET_ICON[s.kind] || "🤫"} <b>${esc(s.label || s.kind)}</b> · ${esc(s.owner_name || "someone")}
      <div style="margin:2px 0 0 18px">${esc(s.value ?? "")}</div>
      <div style="margin-left:18px;font-size:11px;opacity:.65">${esc(s.how || "")} · ${esc(ctx.clock ? ctx.clock(s.tick) : String(s.tick))}</div>
    </div>`).join("");
  const protos = (d.protocols || []).map((p, i) => {
    const n = (p.entries || []).length;
    const span = p.ended_tick != null ? dur(p.ended_tick - p.started_tick) : "going on";
    const verb = { spy: "Spied on", eavesdrop: "Listened in on", snoop: "Went through the phone of" }[p.kind] || p.kind;
    return `
    <div class="memoryRow" data-intel-proto="${i}" style="padding:4px 0;cursor:pointer">
      ${KIND_ICON[p.kind] || "•"} <b>${esc(verb)} ${esc(p.target_name || "someone")}</b>
      <div style="margin-left:18px;font-size:11px;opacity:.75">${esc(ctx.clock ? ctx.clock(p.started_tick) : String(p.started_tick))}
        · ${esc(span)} · ${n} noted${p.where ? ` · ${esc(p.where)}` : ""}${p.end_reason ? ` · ended: ${esc(p.end_reason)}` : ""}</div>
    </div>`;
  }).join("");
  el.innerHTML = ctx.section(`Secrets (${(d.secrets || []).length})`, secrets || ctx.empty("Nothing found out about anyone yet."))
    + ctx.section(`Protocols (${(d.protocols || []).length})`, protos || ctx.empty("No spying, eavesdropping or snooping yet."));
  el.onclick = (e) => {
    const row = e.target.closest("[data-intel-proto]");
    if (!row) return;
    const p = (d.protocols || [])[Number(row.dataset.intelProto)];
    if (p) openProtocol(p, ctx);
  };
}

function openProtocol(p, ctx) {
  const esc = ctx.esc;
  const verb = { spy: "Spying on", eavesdrop: "Listening in on", snoop: "Going through the phone of" }[p.kind] || p.kind;
  ctx.modal(`${verb} ${p.target_name || "someone"}`, (body) => {
    const rows = (p.entries || []).map((e) => {
      const withs = (e.with_names || []).filter(Boolean);
      return `<div style="padding:4px 0;border-bottom:1px solid rgba(255,255,255,.06)">
        <span style="opacity:.6;font-size:11px">${esc(ctx.clock ? ctx.clock(e.tick) : String(e.tick))}</span>
        ${ENTRY_ICON[e.type] || "•"} ${esc(e.text)}
        ${withs.length && e.type === "saw" ? `<div style="font-size:11px;opacity:.7;margin-left:18px">with ${esc(withs.join(", "))}</div>` : ""}
        ${e.where ? `<div style="font-size:11px;opacity:.6;margin-left:18px">${esc(e.where)}</div>` : ""}
      </div>`;
    }).join("");
    body.innerHTML = `<div style="font-size:12px;opacity:.75;margin-bottom:6px">
        ${esc(ctx.clock ? ctx.clock(p.started_tick) : "")}${p.ended_tick != null ? ` – ${esc(ctx.clock ? ctx.clock(p.ended_tick) : "")}` : " – now"}
        ${p.end_reason ? ` · ended: ${esc(p.end_reason)}` : ""}</div>` + (rows || "<i>Nothing noted.</i>");
  });
}
