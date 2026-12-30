// =========================================================
// A NEW VERSION OF THE PAGE
//
// A tab left open (a phone keeps them for days) goes on running the page as it was when it was opened, whatever has been fixed since
// (the user, 2026-12-30). The page asks now and then which scripts index.html names; when they aren't the ones running, it reloads:
// straight away when the tab is just being looked at again, otherwise when nothing has been touched for a while.
// =========================================================

const CHECK_MS = 60000, IDLE_MS = 20000;
const scripts = (html) => [...new Set(html.match(/assets\/[^"']+\.js/g) || [])].sort().join();
const running = scripts([...document.querySelectorAll("script[src], link[rel=modulepreload]")].map((e) => e.outerHTML).join(" "));

let touched = Date.now();
for (const kind of ["pointerdown", "keydown", "wheel"]) window.addEventListener(kind, () => { touched = Date.now(); }, { passive: true, capture: true });

async function check(now) {
  if (!running || document.hidden) return;                 // no hashed scripts: a dev server, which reloads by itself
  try {
    const res = await fetch(location.pathname, { cache: "no-store" });
    if (!res.ok) return;
    const latest = scripts(await res.text());
    if (latest && latest !== running && (now || Date.now() - touched > IDLE_MS)) location.reload();
  } catch { /* the server is restarting: next time */ }
}

setInterval(() => check(false), CHECK_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) check(true); });
window.addEventListener("pageshow", (e) => { if (e.persisted) check(true); });
