// =========================================================
// FANDOM TAB -- what a character likes and looks up to (the user, 2026-12-17: "a fandom tab ... favorite music, shows,
// sports and what teams they follow, and people/artists they are fans of and even sources of inspiration like historical
// figures or politicians").
//
//   TV            favourite kinds of show, favourite shows, what they can't stand
//   Music         favourite genres and artists, what they can't stand
//   Sports        the teams they follow
//   Idols         the celebrities they're fans of
//   Inspirations  who from history they look up to, and the outlook that colours how they think
//   Lately        what they've watched and listened to
// Data: backend/systems/fandom.py, /admin/social/fandom.
// =========================================================

const REFRESH_MS = 20000;
let _last = { id: null, at: 0, data: null };

const pretty = (s) => String(s || "").replace(/_/g, " ");

export async function showFandom(el, c, ctx, force = false) {
  if (!el || !c) return;
  const now = Date.now();
  if (force || _last.id !== c.id || now - _last.at > REFRESH_MS) {
    const same = _last.id === c.id;
    _last = { id: c.id, at: now, data: same ? _last.data : null };
    try {
      const r = await fetch(`/admin/social/fandom?sim_id=default&char_id=${encodeURIComponent(c.id)}`);
      if (r.ok) _last.data = await r.json();
    } catch { /* keep what we had */ }
  }
  render(el, ctx);
}

function chips(list, esc) {
  return (list || []).map((g) => `<span style="margin:2px;display:inline-block;padding:1px 7px;border-radius:9px;background:rgba(127,127,127,.18);font-size:12px">${esc(pretty(g))}</span>`).join("");
}

function render(el, ctx) {
  const esc = ctx.esc;
  const d = _last.data;
  if (!d || d.error) { el.innerHTML = ctx.empty(d && d.error ? d.error : "Loading…"); return; }
  const tv = `
    <div>${chips(d.tv.genres, esc) || ctx.empty("No favourite kinds of show.")}</div>
    ${(d.tv.shows || []).map((s) => `<div class="memoryRow" style="padding:3px 0">📺 <b>${esc(s.title)}</b>
      <span style="opacity:.7">· ${esc(pretty(s.genre))} · ${esc(s.about || "")}</span></div>`).join("")}
    ${d.tv.dislikes && d.tv.dislikes.length ? `<div style="opacity:.75;margin-top:4px">Can't stand: ${esc(d.tv.dislikes.map(pretty).join(", "))}</div>` : ""}`;
  const music = `
    <div>${chips(d.music.genres, esc)}</div>
    ${(d.music.artists || []).map((a) => `<div class="memoryRow" style="padding:3px 0">🎵 <b>${esc(a.name)}</b>
      <span style="opacity:.7">· ${esc(pretty(a.genre))}</span></div>`).join("")}
    ${d.music.dislikes && d.music.dislikes.length ? `<div style="opacity:.75;margin-top:4px">Can't stand: ${esc(d.music.dislikes.map(pretty).join(", "))}</div>` : ""}`;
  const sports = (d.sports.teams || []).length
    ? d.sports.teams.map((t) => `<div class="memoryRow" style="padding:3px 0">🏟 <b>${esc(t.team)}</b> <span style="opacity:.7">· ${esc(pretty(t.sport))}</span></div>`).join("")
    : ctx.empty(d.sports.watches ? "Watches sports, no team of their own." : "Not into sports.");
  const idols = (d.idols || []).length
    ? d.idols.map((i) => `<div class="memoryRow" style="padding:3px 0">⭐ <b>${esc(i.name)}</b> <span style="opacity:.7">· ${esc(pretty(i.category))}</span></div>`).join("")
    : ctx.empty("No idols.");
  const insp = (d.inspirations || []).length
    ? d.inspirations.map((i) => `<div class="memoryRow" style="padding:4px 0">🕯 <b>${esc(i.name)}</b>
        <span style="opacity:.7">· ${esc(pretty(i.field))}, ${esc(i.years)}</span>
        <div style="margin-left:18px">${esc(i.outlook)}</div>
        <div style="margin-left:18px;font-size:11px;opacity:.65">values: ${esc((i.values || []).join(", "))}${i.why ? ` · fits their ${esc(pretty(i.why))}` : ""}</div></div>`).join("")
    : ctx.empty("No one they look up to yet.");
  const recent = (d.recent || []).length
    ? d.recent.map((r) => `<div class="memoryRow" style="padding:2px 0;font-size:12px">${r.kind === "music" ? "🎵" : r.kind === "game" ? "🎮" : "📺"} ${esc(r.what)}
        <span style="opacity:.65">· ${esc(pretty(r.genre))} · ${esc(ctx.clock ? ctx.clock(r.tick) : String(r.tick))}</span></div>`).join("")
    : ctx.empty("Nothing yet.");
  const g = d.games || {}, st = g.stats || null;
  const games = `
    <div>${chips(g.genres, esc) || ctx.empty("Not much of a gamer.")}</div>
    ${(g.titles || []).map((t) => `<div class="memoryRow" style="padding:3px 0">🎮 <b>${esc(t.title)}</b> <span style="opacity:.7">· ${esc(pretty(t.genre))}</span></div>`).join("")}
    ${st ? `<div style="opacity:.75;margin-top:4px">Skill ${Math.round((st.level || 0) * 100)}/100 · played ${st.played || 0} · won ${st.wins || 0} · lost ${st.losses || 0}</div>` : ""}
    ${(d.esports || []).map((t) => `<div class="memoryRow" style="padding:3px 0">🏆 follows <b>${esc(t.name)}</b> <span style="opacity:.7">(e-sports)</span></div>`).join("")}`;
  const tr = d.trends || {};
  const heard = (tr.exposure || []).length
    ? tr.exposure.slice(0, 12).map((e) => `<div class="memoryRow" style="padding:2px 0">💬 <b>${esc(e.tag)}</b>
        <span style="opacity:.7">· ${esc(pretty(e.category))} · heard ${e.n}× · last via ${esc(e.how || "?")}</span></div>`).join("")
    : ctx.empty("Hasn't picked up on any trends yet.");
  const hot = (tr.trending || []).slice(0, 15).map((x) => `<span title="${esc(pretty(x.category))}${x.subcategory ? " / " + esc(pretty(x.subcategory)) : ""}"
      style="margin:2px;display:inline-block;padding:1px 7px;border-radius:9px;background:rgba(255,140,0,${(0.15 + 0.5 * (x.heat || 0)).toFixed(2)});font-size:12px">${esc(x.tag)}</span>`).join("");
  el.innerHTML = ctx.section("TV", tv) + ctx.section("Music", music) + ctx.section("Games", games)
    + ctx.section("Sports", sports) + ctx.section("Idols", idols) + ctx.section("Looks up to", insp)
    + ctx.section("Keeps hearing about", heard) + ctx.section("Trending now (top 15 of 50)", hot)
    + ctx.section("Lately", recent);
}
