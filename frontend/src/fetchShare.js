// =========================================================
// ONE REQUEST AT A TIME PER URL -- a GET to the server that is the same as one still waiting for its answer is not
// sent again: it gets the same answer when that one comes. Live 2026-12-14 the inspector asked for a character's
// finances every few seconds and, with the server slow, six of those were waiting at once, each adding to what made it
// slow. Imported first by main.js, so every module's fetch() goes through it. Only same-origin GETs without a body or
// an abort signal (a caller that may cancel keeps its own request); everything else is passed through untouched.
// =========================================================

const _realFetch = window.fetch.bind(window);
const _waiting = new Map();          // url -> Promise<Response>

window.fetch = function sharedFetch(input, init) {
  const method = (init?.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
  if (method !== "GET" || init?.body || init?.signal || input instanceof Request) return _realFetch(input, init);
  let url;
  try { url = new URL(String(input), location.href); } catch (e) { return _realFetch(input, init); }
  if (url.origin !== location.origin) return _realFetch(input, init);
  const key = url.href + "|" + (init?.cache || "");
  let p = _waiting.get(key);
  if (!p) {
    p = _realFetch(input, init);
    _waiting.set(key, p);
    const done = () => { if (_waiting.get(key) === p) _waiting.delete(key); };
    p.then(done, done);
  }
  return p.then((res) => res.clone());   // each caller its own body; the original is never read
};
