// src/politicsTab.js -- the inspector's Politics tab: how convinced they are of each inclination (the strongest is where they
// stand now), what they follow closely, and what has moved it lately (backend: systems/politics_personal.py).

const STYLE = `
.politics { font-size: 12px; line-height: 1.4; }
.politics h4 { margin: 12px 0 4px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; opacity: .75; }
.politics .hint { opacity: .6; font-size: 11px; margin: 0 0 6px; }
.politics .inc { padding: 6px 0; border-bottom: 1px solid rgba(255,255,255,.08); opacity: .75; }
.politics .inc.now { opacity: 1; }
.politics .inc.now b { color: #58a6ff; }
.politics .top { display: flex; justify-content: space-between; gap: 8px; }
.politics .desc { opacity: .65; font-size: 11px; }
.politics .track { position: relative; height: 6px; margin: 5px 0 3px; border-radius: 3px; background: rgba(255,255,255,.1); }
.politics .fill { position: absolute; top: 0; bottom: 0; border-radius: 3px; }
.politics .mid { position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: rgba(255,255,255,.5); }
.politics .log { font-size: 11px; padding: 2px 0; }
.politics .pos { color: #3fb950; } .politics .neg { color: #f85149; }
`;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(Math.round(v * 10) / 10)}`;

export function renderPolitics(el, c, ctx) {
  if (!el) return;
  if (!document.getElementById("politicsTabCss")) {
    const st = document.createElement("style");
    st.id = "politicsTabCss";
    st.textContent = STYLE;
    document.head.appendChild(st);
  }
  const incs = ctx.definitions.political_inclinations || {}, areas = ctx.definitions.political_areas || {}, p = c.politics;
  if (!p?.conviction) {
    el.innerHTML = `<div class="politics">Nothing yet: it is worked out within the hour.</div>`;
    return;
  }
  const list = Object.entries(p.conviction).sort((a, b) => b[1] - a[1]);
  const at = (v) => (Math.max(-100, Math.min(100, v)) + 100) / 2;
  el.innerHTML = `<div class="politics"><h4>Where they stand</h4><p class="hint">Conviction, −100 to 100. The strongest is where they stand now.</p>
    ${list.map(([k, v], i) => `<div class="inc ${i ? "" : "now"}"><div class="top"><b>${esc(incs[k]?.name || k)}${i ? "" : " · now"}</b><span>${signed(v)}</span></div>
      <div class="track"><div class="fill" style="left:${Math.min(50, at(v))}%;width:${Math.abs(at(v) - 50)}%;background:${esc(incs[k]?.color || "#8b949e")}"></div><div class="mid"></div></div>
      <div class="desc">${esc(incs[k]?.description)}</div></div>`).join("")}
    ${c.military?.status || (c.military_ties || []).length ? `<h4>Military</h4>${c.military?.status ? "<div>Has served.</div>" : ""}${(c.military_ties || []).map((t) => `<div>${esc(t.relation[0].toUpperCase() + t.relation.slice(1))} ${esc(t.name)} <span class="desc">${{ serving: "in the military", deployed: "away in the war", killed: "killed in the war" }[t.status] || ""}</span></div>`).join("")}` : ""}
    ${c.tax_return ? `<h4>Last tax return</h4><div>$${Math.round(c.tax_return.back || 0).toLocaleString()} back <span class="desc">${(c.tax_return.off || []).map((x) => esc(x[0])).join(", ") || "no deductions"}</span></div>` : ""}
    <h4>Follows closely</h4>${(p.areas || []).map((k) => `<div>${esc(areas[k]?.name || k)} <span class="desc">${esc(areas[k]?.description)}</span></div>`).join("") || "No area of politics in particular."}
    <h4>Lately</h4>${(p.log || []).slice(-12).reverse().map((x) => `<div class="log">${esc(ctx.when(x.tick))} · ${esc(incs[x.id]?.name || x.id)} <span class="${x.by > 0 ? "pos" : "neg"}">${signed(x.by)}</span> · ${esc(x.why)}</div>`).join("") || "Nothing has moved it yet."}</div>`;
}
