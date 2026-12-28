// src/politicsWindow.js -- the politics window: who is in office and what they have promised, the policies in effect and what each
// inclination thinks of them, bills, how things are abroad (backend: systems/policy_view.py).

const STYLE = `
.polwin { font-size: 13px; line-height: 1.45; }
.polwin h4 { margin: 16px 0 6px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; opacity: .75; }
.polwin .card { padding: 8px 0; border-bottom: 1px solid rgba(255,255,255,.08); }
.polwin .top { display: flex; justify-content: space-between; gap: 10px; align-items: baseline; }
.polwin .dim { opacity: .65; font-size: 12px; }
.polwin .type { font-size: 11px; padding: 1px 6px; border-radius: 8px; background: rgba(255,255,255,.1); white-space: nowrap; }
.polwin .bar { height: 8px; border-radius: 4px; background: rgba(255,255,255,.1); margin: 5px 0 3px; overflow: hidden; }
.polwin .bar > div { height: 100%; background: #58a6ff; }
.polwin .bar > div.done { background: #3fb950; } .polwin .bar > div.failed { background: #f85149; }
.polwin .views { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 4px 12px; margin-top: 6px; }
.polwin .view { font-size: 11px; }
.polwin .track { position: relative; height: 5px; border-radius: 3px; background: rgba(255,255,255,.1); margin-top: 2px; }
.polwin .track i { position: absolute; top: 0; bottom: 0; border-radius: 3px; }
.polwin .track b { position: absolute; left: 50%; top: -1px; bottom: -1px; width: 1px; background: rgba(255,255,255,.5); }
.polwin .pos { color: #3fb950; } .polwin .neg { color: #f85149; }
.polwin details { margin-top: 6px; } .polwin summary { cursor: pointer; opacity: .8; }
`;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const signed = (v) => `<span class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(Math.round(v))}</span>`;
const TYPES = { subsidy: "Subsidy", deduction: "Deduction", tariff: "Trade", crackdown: "Crime", tax: "Tax", diplomacy: "Diplomacy" };

function views(approval, incs) {
  return `<div class="views">${Object.entries(incs).map(([k, i]) => {
    const v = Math.max(-100, Math.min(100, approval?.[k] ?? 0));
    return `<div class="view"><div class="top"><span>${esc(i.name?.split(" (")[0] || k)}</span>${signed(v)}</div>
      <div class="track"><i style="left:${v < 0 ? 50 + v / 2 : 50}%;width:${Math.abs(v) / 2}%;background:${esc(i.color || "#8b949e")}"></i><b></b></div></div>`;
  }).join("")}</div>`;
}

const promises = (o) => o.promises.map((p) => `<div class="card"><div class="top"><b>${esc(p.title)}</b><span>${p.kept === false ? "Not kept" : p.progress >= 100 ? "Kept" : `${Math.round(p.progress)} of 100`}</span></div>
  <div class="bar"><div class="${p.progress >= 100 ? "done" : p.kept === false ? "failed" : ""}" style="width:${Math.max(1, p.progress)}%"></div></div>
  ${p.hope ? `<div class="dim">${esc(p.hope)}</div>` : ""}</div>`).join("");

export function politicsWindow(d, when) {
  if (!document.getElementById("politicsWindowCss")) {
    const st = document.createElement("style");
    st.id = "politicsWindowCss";
    st.textContent = STYLE;
    document.head.appendChild(st);
  }
  const incs = d.inclinations || {}, e = d.election || {}, o = d.office, abroad = d.abroad;
  const party = (id) => (d.factions || []).find((f) => f.id === id)?.name || id;
  const votes = Object.entries(e.votes || {}).filter(([, n]) => n).sort((a, b) => b[1] - a[1]).map(([p, n]) => `${esc(party(p))} ${n}`).join(", ");
  const seats = (x) => Object.entries(x.seats || {}).sort((a, b) => b[1] - a[1]).map(([p, n]) => `${esc(p)} ${n}`).join(", ");
  const policies = [...(d.policies || [])].reverse(), bills = [...(d.legislation || [])].reverse();
  const bill = (b) => `<div class="card"><div class="top"><b>${esc(b.title)}</b><span class="dim">${b.status === "pending" ? `Vote ${esc(when(b.vote_tick))}` : `${b.status === "passed" ? "Passed" : "Voted down"}, ${b.votes_for} to ${b.votes_against}`}</span></div>
    ${b.status === "pending" ? `<div class="dim">${esc(d.bills?.[b.id]?.description)}${b.by ? ` Proposed by the ${esc(party(b.by))}.` : ""}</div>${views(d.bills?.[b.id]?.approval, incs)}` : ""}</div>`;
  return `<div class="polwin">
    <h4>In office</h4>
    ${o ? `<div class="top"><b>${esc(o.name)}</b><span class="dim">${Math.round(o.share)}% of the votes, since ${esc(when(o.since))}</span></div><div class="dim">Seats in the senate: ${seats(o)}</div>${promises(o)}`
        : `<div class="dim">${e.result ? `${esc(party(e.result))} won the last election${votes ? ` (${votes})` : ""}. ` : ""}Promises are made after the next election.</div>`}
    <div class="dim" style="margin-top:6px">Next election in ${e.days_until_election ?? "?"} days${e.campaign_active ? ", the campaign is on" : ""}.</div>
    ${(d.past_offices || []).length ? `<details><summary>Earlier governments</summary>${d.past_offices.map((x) => `<div class="card"><b>${esc(x.name)}</b> <span class="dim">${esc(when(x.since))} – ${esc(when(x.until))}</span>${promises(x)}</div>`).join("")}</details>` : ""}
    <h4>Policies</h4><div class="dim">What each inclination thinks of them, from −100 to 100. "The town" is everybody who can vote.</div>
    ${policies.map((p) => `<div class="card"><div class="top"><b>${esc(p.title)}</b><span class="type">${esc(TYPES[p.type] || p.type)}</span></div>
      <div class="dim">${esc(p.description)}</div>
      <div class="dim">${p.working ? "In effect" : `From ${esc(when(p.effect_at))}`}${p.until ? ` until ${esc(when(p.until))}` : ""}${p.by ? ` · ${esc(p.by)}` : ""} · The town: ${signed(p.town)}</div>${views(p.approval, incs)}</div>`).join("") || `<div class="dim">None yet.</div>`}
    <h4>Bills</h4>${bills.slice(0, 8).map(bill).join("") || `<div class="dim">None waiting.</div>`}
    ${abroad ? `<h4>Abroad</h4>${abroad.war ? `<div class="neg"><b>${esc(abroad.war)}</b></div>` : ""}
      <div class="top"><span>Visitors</span><span>${abroad.tourism}% of usual</span></div><div class="top"><span>Threat against the country</span><span>${abroad.threat} of 100</span></div>
      ${abroad.countries.map((c) => `<div class="top"><span>Tension with ${esc(c.name)}</span><span>${c.tension} of 100</span></div>`).join("")}
      ${abroad.no_go ? `<div class="neg">The town centre is closed off until ${esc(when(abroad.no_go.until))}.</div>` : ""}
      ${abroad.protest ? `<div>Protest against ${esc(abroad.protest.against)}, ${esc(when(abroad.protest.start))}. ${abroad.protest.went.length} of those who live here went.</div>` : ""}` : ""}
    <h4>Parties</h4>${(d.factions || []).map((f) => `<div class="top"><span>${esc(f.name)}</span><span class="dim">${f.member_count} here</span></div>`).join("")}
  </div>`;
}
