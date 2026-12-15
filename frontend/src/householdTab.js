// =========================================================
// HOUSEHOLD TAB -- everything the household has, where it is and whose it is (the user, 2026-12-15: "the roster of
// household items, along with which room they are kept in, optionally what storage container if they're not in a pile
// or just individually on the floor or on a surface, also who owns them but also if they are for common usage such as a
// vacuum cleaner").
//   by room, then by where in it: a piece of storage furniture, on a surface, on the floor, a pile, on someone, a
//   wardrobe, the pantry. Each thing: how many, whose (or "common use"), roughly what it's worth.
//   Filter: everything / common use / one person's.
// Data: backend/systems/household_roster.py, /admin/convtrace/<id>/household_items.
// =========================================================

const REFRESH_MS = 20000;
let _last = { id: null, at: 0, data: null };
let _filter = "all";
let _open = {};

const WHERE_ICON = { storage: "🗄", surface: "🪑", floor: "⬇", pile: "📚", carried: "👖", held: "✋", worn: "👕",
  closet: "🚪", pantry: "🥫", kept: "📍" };

export async function showHousehold(el, c, ctx, force = false) {
  if (!el || !c) return;
  const now = Date.now();
  if (force || _last.id !== c.id || now - _last.at > REFRESH_MS) {
    _last = { id: c.id, at: now, data: _last.id === c.id ? _last.data : null };
    try {
      const r = await fetch(`/admin/convtrace/${encodeURIComponent(c.id)}/household_items?sim_id=default`);
      if (r.ok) _last.data = await r.json();
    } catch { /* keep */ }
  }
  render(el, c, ctx);
}

function money(v) { return v ? `$${v >= 100 ? Math.round(v).toLocaleString() : Number(v).toFixed(0)}` : ""; }

function render(el, c, ctx) {
  const esc = ctx.esc;
  const d = _last.data || { rows: [], counts: {} };
  const owners = Object.keys(d.counts?.by_owner || {}).sort();
  const btn = (key, label) => `<button class="plansViewBtn${_filter === key ? " active" : ""}" data-hh-filter="${esc(key)}">${esc(label)}</button>`;
  const head = `<div style="margin-bottom:6px">${esc(d.household || "No household")} · ${d.counts?.items || 0} things</div>
    <div style="margin-bottom:6px;display:flex;flex-wrap:wrap;gap:3px">${btn("all", "Everything")}${btn("common", `Common use (${d.counts?.common || 0})`)}
    ${owners.map(o => btn(o, `${o.split(" ")[0]} (${d.counts.by_owner[o]})`)).join("")}</div>`;
  const rows = (d.rows || []).filter(r => _filter === "all" || (_filter === "common" ? r.common : r.owner === _filter));
  const rooms = {};
  for (const r of rows) ((rooms[r.room || "elsewhere"] ||= {})[r.container || r.where] ||= []).push(r);
  const body = Object.keys(rooms).sort().map(room => {
    const groups = rooms[room];
    const n = Object.values(groups).reduce((a, g) => a + g.length, 0);
    const open = _open[room] ?? true;
    const inner = !open ? "" : Object.keys(groups).sort().map(cont => {
      const g = groups[cont];
      const icon = WHERE_ICON[g[0].where] || "•";
      return `<div style="margin:3px 0 0 10px"><span style="opacity:.75">${icon} ${esc(cont)}</span>
        ${g.map(r => `<div style="margin-left:22px;font-size:12px">${esc(r.name)}${r.quantity > 1 ? ` ×${r.quantity}` : ""}
          <span style="opacity:.65">· ${r.common ? "common use" : esc(r.owner || "?")}${r.value ? ` · ${money(r.value)}` : ""}${r.litter ? " · left out" : ""}</span></div>`).join("")}</div>`;
    }).join("");
    return `<div class="memoryRow" style="padding:4px 0"><b data-hh-room="${esc(room)}" style="cursor:pointer">${open ? "▾" : "▸"} ${esc(room)}</b>
      <span style="opacity:.6;font-size:11px">(${n})</span>${inner}</div>`;
  }).join("");
  el.innerHTML = head + (body || ctx.empty("Nothing here."));
  el.onclick = (e) => {
    const f = e.target.closest("[data-hh-filter]");
    if (f) { _filter = f.dataset.hhFilter; render(el, c, ctx); return; }
    const r = e.target.closest("[data-hh-room]");
    if (r) { const k = r.dataset.hhRoom; _open[k] = !(_open[k] ?? true); render(el, c, ctx); }
  };
}
