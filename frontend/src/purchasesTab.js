// =========================================================
// PURCHASES TAB -- everything bought, products and services (the user, 2026-12-15: "all bought products and services
// also deserve its own tab 'Purchases'").
//   Shopping list   what they mean to get, all at once on the next trip or order (backend/systems/wants.py)
//   Services    the household's subscriptions now (insurance, internet, ...), with weekly cost and provider -- paid with
//               the weekly household bill -- and insurance claims made
//   Purchases   what they bought, newest first: price (or weekly cost), where from, and for a delivery whether it's on
//               its way (and when it's due) or has arrived
// Data: backend/systems/purchases.py, /admin/convtrace/<id>/purchases.
// =========================================================

const REFRESH_MS = 15000;
let _last = { id: null, at: 0, data: null };

function money(v) {
  if (v == null) return "";
  const n = Number(v);
  return `$${n >= 100 ? Math.round(n).toLocaleString() : n.toFixed(2)}`;
}

function dur(s) {
  if (s == null) return "";
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s < 86400) return `${Math.round(s / 3600)} h`;
  return `${(s / 86400).toFixed(1)} days`;
}

export async function showPurchases(el, c, ctx, force = false) {
  if (!el || !c) return;
  const now = Date.now();
  if (force || _last.id !== c.id || now - _last.at > REFRESH_MS) {
    _last = { id: c.id, at: now, data: _last.id === c.id ? _last.data : null };
    try {
      const r = await fetch(`/admin/convtrace/${encodeURIComponent(c.id)}/purchases?sim_id=default`);
      if (r.ok) _last.data = await r.json();
    } catch { /* keep */ }
  }
  const esc = ctx.esc, clock = (t) => esc(ctx.clock ? ctx.clock(t) : String(t ?? ""));
  const d = _last.data || { purchases: [], subscriptions: [], claims: [] };
  const subs = (d.subscriptions || []).map(s => `<div class="memoryRow" style="padding:3px 0">
      🔁 <b>${esc(s.name)}</b> · ${esc(s.provider || "")} · ${money(s.weekly_cost)}/week
      <span style="opacity:.6;font-size:11px">${esc(String(s.category || "").replace(/_/g, " "))}${s.payout_max ? ` · covers up to ${money(s.payout_max)}` : ""}</span></div>`).join("");
  const list = (d.shopping_list || []).map(w => `<div class="memoryRow" style="padding:3px 0">
      🛒 <b>${esc(w.what)}</b>${w.why ? ` · ${esc(w.why)}` : ""}
      <div style="margin-left:18px;font-size:11px;opacity:.75">${w.needed ? "needed · " : ""}since ${clock(w.since)}</div></div>`).join("");
  const claims = (d.claims || []).map(k => `<div class="memoryRow" style="padding:3px 0">
      🧾 Claim: ${esc(k.what || "")} · ${esc(k.company || "no insurer")} — <b>${esc(k.outcome)}</b>${k.paid ? ` ${money(k.paid)}` : ""}${k.agreed && k.outcome !== "paid" ? ` (of ${money(k.agreed)})` : ""}
      <span style="opacity:.6;font-size:11px">${clock(k.tick)}</span></div>`).join("");
  const rows = (d.purchases || []).map(p => {
    const cost = p.kind === "service" ? `${money(p.weekly_cost)}/week` : money(p.price);
    const st = p.status === "on its way" ? `on its way${p.arrives_in_s != null ? `, due in ${dur(p.arrives_in_s)}` : ""}` : p.status;
    return `<div class="memoryRow" style="padding:3px 0">
      ${p.kind === "service" ? "🔁" : "📦"} <b>${esc(p.name)}</b> · ${esc(cost)}${p.provider ? ` · ${esc(p.provider)}` : ""}
      <div style="margin-left:18px;font-size:11px;opacity:.75">${clock(p.tick)} · ${esc(String(p.how || "").replace(/_/g, " "))} · ${esc(st || "")}</div></div>`;
  }).join("");
  el.innerHTML = ctx.section(`Shopping list (${(d.shopping_list || []).length})`, list || ctx.empty("Nothing on it."))
    + ctx.section(`Services (${(d.subscriptions || []).length}${d.weekly_total ? ` · ${money(d.weekly_total)}/week` : ""})`,
      (subs || ctx.empty("No services.")) + claims)
    + ctx.section(`Purchases (${(d.purchases || []).length})`, rows || ctx.empty("Nothing bought yet."));
}
