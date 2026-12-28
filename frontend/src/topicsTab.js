// src/topicsTab.js -- the inspector's Topics tab: what they like to talk about, a list for each person they know, and what
// they never talk about by choice (backend: systems/topic_lists.py; the categories in definitions.conversation_categories).

const STYLE = `
.topics { font-size: 12px; line-height: 1.4; }
.topics h4 { margin: 12px 0 4px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; opacity: .75; }
.topics .hint { opacity: .6; font-size: 11px; margin: 0 0 6px; }
.topics select { width: 100%; box-sizing: border-box; font: inherit; color: inherit; background: #1b1f27; border: 1px solid rgba(255,255,255,.2); border-radius: 6px; padding: 5px 6px; margin: 0 0 6px; }
.topics .row { display: flex; gap: 8px; padding: 5px 0; border-bottom: 1px solid rgba(255,255,255,.08); }
.topics .row > span:first-child { width: 1.6em; text-align: right; opacity: .6; }
.topics .row > div { flex: 1; min-width: 0; }
.topics .row.top b { color: #58a6ff; }
.topics .sub { opacity: .65; font-size: 11px; }
.topics .row button { background: none; border: none; color: inherit; cursor: pointer; opacity: .6; font-size: 14px; padding: 0 6px; }
.topics .row button:hover { opacity: 1; }
`;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const state = { char: null, other: null, html: null };

export function renderTopics(el, c, ctx) {
  if (!el || (el.contains(document.activeElement) && document.activeElement.tagName === "SELECT" && state.char === c.id)) return;   // choosing
  if (!document.getElementById("topicsTabCss")) {
    const st = document.createElement("style");
    st.id = "topicsTabCss";
    st.textContent = STYLE;
    document.head.appendChild(st);
  }
  const cats = ctx.definitions.conversation_categories || {}, traits = ctx.definitions.trait_templates || {};
  const label = (id) => { const [k, s] = id.split("/"); return (cats[k]?.name || k) + (s ? `: ${cats[k]?.topics?.[s]?.name || s}` : ""); };
  const lists = c.topic_lists || {}, ids = Object.keys(lists);
  if (state.char !== c.id) Object.assign(state, { char: c.id, other: null });
  if (!ids.includes(state.other)) state.other = ids[0] || null;
  const rows = (lists[state.other]?.topics || []).map((x, i) => `<div class="row ${i ? "" : "top"}"><span>${i + 1}</span><div><b>${esc(cats[x.id]?.name || x.id)}</b>
    <div class="sub">talked about ${x.talks}× · turned down ${x.rejects}×${x.last ? ` · last ${esc(ctx.when(x.last))}` : ""}</div></div></div>`).join("");
  const mine = [...new Set([...(c.traits || []), ...(c.personality_traits || [])])];
  const never = Object.entries(c.excluded_topics || {}).map(([id, why]) => [id, why, true]);
  for (const t of mine) for (const id of traits[t]?.excluded_topics || []) if (!never.some((n) => n[0] === id)) never.push([id, `because of being ${t.replace(/_/g, " ")}`, false]);
  const options = Object.entries(cats).map(([k, t]) => `<optgroup label="${esc(t.name || k)}"><option value="${esc(k)}">All of ${esc(t.name || k)}</option>${
    Object.entries(t.topics || {}).map(([s, x]) => `<option value="${esc(k)}/${esc(s)}">${esc(x.name || s)}</option>`).join("")}</optgroup>`).join("");
  const html = `<div class="topics"><h4>Likes to talk about</h4>
    <p class="hint">The one at the top is what they bring up first. A list for each person.</p>
    ${ids.length ? `<select data-other aria-label="With whom">${ids.map((id) => `<option value="${esc(id)}" ${id === state.other ? "selected" : ""}>With ${esc(ctx.name(id) || lists[id].name)}</option>`).join("")}</select>` : ""}
    ${rows || "No lists yet: they are made within the hour, or when they meet somebody."}
    <h4>Never talks about</h4>
    ${never.map(([id, why, own]) => `<div class="row"><span></span><div>${esc(label(id))}<div class="sub">${esc(why)}</div></div>${own ? `<button data-in="${esc(id)}" aria-label="Allow ${esc(label(id))} again">×</button>` : ""}</div>`).join("") || "Nothing is ruled out."}
    <select data-out aria-label="Add something they never talk about" style="margin-top:8px"><option value="">Add something they never talk about…</option>${options}</select></div>`;
  if (html === state.html && el.firstChild) return;
  state.html = html;
  el.innerHTML = html;
  const send = (body) => fetch(`/api/characters/${encodeURIComponent(c.id)}/topics`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .then((r) => r.json()).then((d) => { if (d.excluded_topics) { c.excluded_topics = d.excluded_topics; renderTopics(el, c, ctx); } });
  el.querySelector("[data-other]")?.addEventListener("change", (e) => { state.other = e.target.value; e.target.blur(); renderTopics(el, c, ctx); });
  el.querySelector("[data-out]").addEventListener("change", (e) => { const v = e.target.value; e.target.blur(); if (v) send({ exclude: v }); });
  el.querySelectorAll("[data-in]").forEach((b) => b.addEventListener("click", () => send({ include: b.dataset.in })));
}
