// src/time.js -- time the way people say it. Inside, the simulation counts seconds ("ticks"); nobody looking at a page should
// see that (the user, 2026-12-28: "all durations shown in UI ought to be given in seconds, minutes, hours, days, weeks, months").
//
//   duration(7200)            "2 hours"        duration(97200) "1 day 3 hours"
//   parseDuration("1.5 h")    5400             (null when it says no time)
//   toHuman(data)             for showing data: "duration_ticks": 7200 -> "duration_time": "2 hours"; "started_tick": 3557000 ->
//                             "started_when": "28 Dec 2026, 11:02"
//   fromHuman(data)           back again, for what is saved
//   syncClock()               pages without the live world: asks once what time it is there

const UNITS = [["month", 30 * 86400], ["week", 7 * 86400], ["day", 86400], ["hour", 3600], ["minute", 60], ["second", 1]];
const many = (n, u) => `${n} ${u}${n === 1 ? "" : "s"}`;

export function duration(seconds) {
  let s = Math.round(Number(seconds));
  if (!Number.isFinite(s)) return "";
  if (s < 0) return `-${duration(-s)}`;
  if (s === 0) return "0 seconds";
  const out = [];
  for (const [u, n] of UNITS) {
    if (out.length === 2 || (out.length && s < n && u === "second")) break;
    const k = Math.floor(s / n);
    if (!k && !out.length) continue;
    if (k) out.push(many(k, u));
    s -= k * n;
    if (!s) break;
  }
  return out.join(" ");
}

// every bit of it, so that nothing is lost on the way back
export function exactDuration(seconds) {
  if (!Number.isInteger(seconds) || seconds < 0) return seconds < 0 ? `-${exactDuration(-seconds)}` : `${seconds} seconds`;
  if (!seconds) return "0 seconds";
  let s = seconds;
  const out = [];
  for (const [u, n] of UNITS) { const k = Math.floor(s / n); if (k) out.push(many(k, u)); s -= k * n; }
  return out.join(" ");
}

export function parseDuration(text) {
  if (typeof text === "number") return text;
  const t = String(text ?? "").trim().toLowerCase(), minus = t.startsWith("-");
  const rx = /(\d+(?:\.\d+)?)\s*(months?|weeks?|days?|hours?|minutes?|seconds?|mins?|secs?|hrs?|mo|w|d|h|m|s)\b/g;
  let total = 0, found = false, m;
  while ((m = rx.exec(t))) {
    const u = m[2];
    const n = u.startsWith("mo") ? 30 * 86400 : u[0] === "w" ? 7 * 86400 : u[0] === "d" ? 86400 : u[0] === "h" ? 3600 : u[0] === "m" ? 60 : 1;
    total += Number(m[1]) * n;
    found = true;
  }
  if (!found || t.replace(rx, "").replace(/[\s,+-]|and/g, "")) return null;
  return minus ? -total : total;
}

let clock = null;                                       // {tick, at: Date} of the live world

export function setClock(tick, date) { clock = { tick, at: date }; }

export async function syncClock() {
  try {
    const r = await (await fetch("/api/clock")).json();
    const c = r.calendar;
    setClock(r.tick, new Date(c.year, c.month - 1, c.day, c.hour, c.minute, c.second || 0));
  } catch { /* no live world: the moments stay out */ }
}

export function moment(tick) {
  if (tick == null || !clock) return null;
  const d = new Date(clock.at.getTime() + (Number(tick) - clock.tick) * 1000);
  if (isNaN(d)) return null;
  const two = (n) => String(n).padStart(2, "0");
  return `${d.getDate()} ${d.toLocaleString("en", { month: "short" })} ${d.getFullYear()}, ${two(d.getHours())}:${two(d.getMinutes())}`;
}

// a moment as text to edit, and back
export const momentText = (tick) => (tick == null || tick === "" ? "" : moment(tick) ?? "");
export function parseMoment(text) {
  const t = Date.parse(String(text).replace(",", ""));
  return clock && !isNaN(t) ? Math.round(clock.tick + (t - clock.at.getTime()) / 1000) : null;
}

const LENGTH = /_ticks$/, POINT = /(^|_)ticks?$/;

export function label(key) {
  return String(key).replace(/_ticks$/, "_time").replace(/^tick$/, "when").replace(/_tick$/, "_when").replace(/_tick_/, "_when_");
}

// {type: "int", min: 2, max: 20, default: 4} under a length's name: those three are lengths too
const EDGES = ["min", "max", "default"];
const isRange = (x, kind) => x && typeof x === "object" && !Array.isArray(x) && EDGES.some((e) => typeof x[e] === kind);
const eachEdge = (x, f) => Object.fromEntries(Object.entries(x).map(([k, v]) => [k, EDGES.includes(k) ? f(v) : v]));

// round: for data that is saved again -- moments are left alone then (they belong to the live world, not to a template)
export function toHuman(v, { round = false } = {}) {
  if (Array.isArray(v)) return v.map((x) => toHuman(x, { round }));
  if (!v || typeof v !== "object") return v;
  const out = {};
  for (const [k, x] of Object.entries(v)) {
    if (LENGTH.test(k) && (typeof x === "number" || x === null)) out[label(k)] = x === null ? null : round ? exactDuration(x) : duration(x);
    else if (LENGTH.test(k) && isRange(x, "number")) out[label(k)] = eachEdge(x, round ? exactDuration : duration);
    else if (POINT.test(k) && (typeof x === "number" || x === null)) out[label(k)] = x === null ? null : round ? x : moment(x) ?? "(unknown)";
    else out[k] = toHuman(x, { round });
  }
  return out;
}

export function fromHuman(v) {
  if (Array.isArray(v)) return v.map(fromHuman);
  if (!v || typeof v !== "object") return v;
  const out = {};
  for (const [k, x] of Object.entries(v)) {
    if (k.endsWith("_time") && (x === null || typeof x === "number" || (typeof x === "string" && parseDuration(x) !== null))) out[k.replace(/_time$/, "_ticks")] = x === null ? null : parseDuration(x);
    else if (k.endsWith("_time") && isRange(x, "string") && EDGES.every((e) => x[e] == null || parseDuration(x[e]) !== null)) out[k.replace(/_time$/, "_ticks")] = eachEdge(x, parseDuration);
    else if ((k === "when" || k.endsWith("_when")) && (x === null || typeof x === "number")) out[k === "when" ? "tick" : k.replace(/_when$/, "_tick")] = x;
    else out[k] = fromHuman(x);
  }
  return out;
}
