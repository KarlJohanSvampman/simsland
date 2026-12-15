// =========================================================
// EMERGENCIES TAB -- ongoing cases, 911 calls and police reports (the user, 2026-12-15: "log any ongoing cases under a new
// tab called Emergencies where all 911 calls should be logged as well as all police reports").
//   Cases     open first: missing things (searching / asking around / reported / investigation / insurance) and
//             incidents they're part of
//   911 calls who called, what they said, which service, what came of it -- click for the transcript
//   Reports   police reports -- click for statements and findings
// "Everyone" shows the whole sim. Data: backend/systems/emergencies_view.py, /admin/convtrace/<id>/emergencies.
// =========================================================

const REFRESH_MS = 15000;
let _everyone = false;
let _last = { key: null, at: 0, data: null };

const STAGE = { search: "searching the house", ask: "asking around", reported: "reported to the police",
  found: "found", closed: "closed" };

export async function showEmergencies(el, c, ctx, force = false) {
  if (!el || !c) return;
  const key = `${c.id}:${_everyone}`;
  const now = Date.now();
  if (force || _last.key !== key || now - _last.at > REFRESH_MS) {
    _last = { key, at: now, data: _last.key === key ? _last.data : null };
    try {
      const r = await fetch(`/admin/convtrace/${encodeURIComponent(c.id)}/emergencies?sim_id=default&everyone=${_everyone ? 1 : 0}`);
      if (r.ok) _last.data = await r.json();
    } catch { /* keep */ }
  }
  render(el, c, ctx);
}

function money(v) { return v == null ? "" : `$${Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}`; }

function render(el, c, ctx) {
  const esc = ctx.esc, clock = (t) => esc(ctx.clock ? ctx.clock(t) : String(t ?? ""));
  const d = _last.data || { cases: [], calls: [], reports: [] };
  const toggle = `<div style="margin-bottom:6px">
    <button class="plansViewBtn${_everyone ? "" : " active"}" data-em-everyone="0">${esc(c.name || "This person")}</button>
    <button class="plansViewBtn${_everyone ? " active" : ""}" data-em-everyone="1">Everyone</button></div>`;
  const cases = (d.cases || []).map((k, i) => {
    const bits = [];
    if (k.kind === "missing_item") {
      if (_everyone && k.owner) bits.push(esc(k.owner));
      bits.push(esc(STAGE[k.stage] || k.stage));
      if (k.value) bits.push(money(k.value));
      if (k.suspect) bits.push(`suspect: ${esc(k.suspect)}`);
      if (k.investigation === "open") bits.push(`investigation due ${clock(k.investigation_due)}`);
      if (k.outcome) bits.push(esc(k.outcome));
      if (k.claim) bits.push(`insurance: ${esc(k.claim.outcome)}${k.claim.paid ? ` ${money(k.claim.paid)}` : ""}`);
    } else {
      bits.push(esc(k.stage));
      if (k.offender) bits.push(`offender: ${esc(k.offender)}`);
      if (k.victim) bits.push(`victim: ${esc(k.victim)}`);
      if (k.people?.length && !k.offender) bits.push(esc(k.people.join(", ")));
    }
    return `<div class="memoryRow" data-em-case="${i}" style="padding:4px 0;cursor:pointer">
      ${k.open ? "🟠" : "⚪"} <b>${esc(k.title)}</b> <span style="opacity:.6;font-size:11px">${clock(k.tick)}</span>
      <div style="margin-left:18px;font-size:11px;opacity:.8">${bits.join(" · ")}</div></div>`;
  }).join("");
  const calls = (d.calls || []).map((x) => `<div class="memoryRow" ${x.conversation_id ? `data-em-call="${esc(x.conversation_id)}"` : ""}
      style="padding:4px 0;${x.conversation_id ? "cursor:pointer" : ""}">
      📞 <b>${esc(x.caller)}</b> → ${esc(x.service || "911")} <span style="opacity:.6;font-size:11px">${clock(x.tick)}</span>
      <div style="margin-left:18px">"${esc(x.said || "")}"</div>
      <div style="margin-left:18px;font-size:11px;opacity:.7">${esc(x.status || "")}${x.incident ? ` · ${esc(x.incident)}` : ""}</div></div>`).join("");
  const reports = (d.reports || []).map((r, i) => `<div class="memoryRow" data-em-report="${i}" style="padding:4px 0;cursor:pointer">
      🚔 <b>Case ${esc(r.case_number || "")}</b> · ${esc(String(r.type || "").replace(/_/g, " "))}
      <span style="opacity:.6;font-size:11px">${clock(r.tick)}</span>
      <div style="margin-left:18px">${esc(r.summary || "")}</div>
      <div style="margin-left:18px;font-size:11px;opacity:.7">${esc(r.officer || "")} · outcome: ${esc(r.outcome || "pending")}</div></div>`).join("");
  el.innerHTML = toggle
    + ctx.section(`Cases (${(d.cases || []).filter(k => k.open).length} open)`, cases || ctx.empty("No cases."))
    + ctx.section(`911 calls (${(d.calls || []).length})`, calls || ctx.empty("No 911 calls."))
    + ctx.section(`Police reports (${(d.reports || []).length})`, reports || ctx.empty("No police reports."));
  el.onclick = (e) => {
    const t = e.target.closest("[data-em-everyone]");
    if (t) { _everyone = t.dataset.emEveryone === "1"; showEmergencies(el, c, ctx, true); return; }
    const k = e.target.closest("[data-em-case]");
    if (k) { const x = d.cases[Number(k.dataset.emCase)]; if (x?.log?.length) ctx.modal(x.title, (b) => {
      b.innerHTML = x.log.map(l => `<div style="padding:3px 0"><span style="opacity:.6;font-size:11px">${clock(l.tick)}</span> ${esc(l.text)}</div>`).join("");
    }); return; }
    const cl = e.target.closest("[data-em-call]");
    if (cl && ctx.openConversation) { ctx.openConversation({ summary_only: true, id: cl.dataset.emCall, with: [] }); return; }
    const rp = e.target.closest("[data-em-report]");
    if (rp) {
      const r = d.reports[Number(rp.dataset.emReport)];
      ctx.modal(`Police report ${r.case_number || ""}`, (b) => {
        b.innerHTML = `<div>${esc(r.narrative || r.summary || "")}</div>
          ${(r.findings || []).length ? `<div style="margin-top:6px"><b>Findings</b><br>${r.findings.map(f => "• " + esc(f)).join("<br>")}</div>` : ""}
          <div style="margin-top:6px"><b>Statements</b></div>
          ${(r.interrogations || []).map(s => `<div style="padding:3px 0"><b>${esc(s.name)}</b> <span style="opacity:.6">(${esc(s.role)}, ${esc(s.stance || "")})</span><br>"${esc(s.statement || "")}"</div>`).join("") || "<i>None.</i>"}
          <div style="margin-top:6px;opacity:.8">Outcome: ${esc(r.outcome || "pending")}</div>`;
      });
    }
  };
}
