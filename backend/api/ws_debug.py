"""
/debug/ws_status and /debug/loop_stats -- is the live feed healthy (the user, 2026-11-28: "make sure we get updates
without refreshing the page ... a websocket debug page that shows calls and responses -- a quick way to check the ws
is healthy and everything is up to date"). Read by frontend/ws_debug.html and the WS light on the view page.

    GET /debug/ws_status    (the gateway that answers) its connected pages: when each connected, what it was last sent
                            and when, how much, how many snapshots, what it last sent us; the replica it serves from --
                            which tick it's at and how long since the core's last frame; its own broadcast timings.
    GET /debug/loop_stats   (the core) where each tick's time goes: waiting for the world lock, the ensure_* passes,
                            the step itself, publishing to the gateways, persisting, broadcasting, sleeping.
"""

import sys
import time

from fastapi import APIRouter

from core.commands import core_only

router = APIRouter(prefix="/debug", tags=["debug"])


def _main():
    return sys.modules.get("main") or sys.modules.get("__main__")


def _summary(stats):
    rows = list(stats)
    if not rows:
        return {}
    keys = sorted({k for r in rows for k in r if k.endswith("_s")})
    out = {"n": len(rows)}
    for k in keys:
        vals = [r[k] for r in rows if isinstance(r.get(k), (int, float))]
        if vals:
            out[k] = {"avg": round(sum(vals) / len(vals), 3), "max": round(max(vals), 3)}
    span = rows[-1]["at"] - rows[0]["at"] if len(rows) > 1 else 0
    ticks = [r.get("tick") for r in rows if isinstance(r.get("tick"), (int, float))]
    if span > 0 and len(ticks) > 1:
        out["ticks_per_s"] = round((ticks[-1] - ticks[0]) / span, 2)
    return out


def _round(r):
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}


@router.get("/ws_status")
def ws_status():
    m = _main()
    now = time.time()
    clients = []
    for c in list(getattr(m, "_clients", []) or []):
        clients.append({
            "id": c.get("id"), "connected_s": round(now - c["connected_at"], 1) if c.get("connected_at") else None,
            "needs_full": c.get("needs_full"), "msgs": c.get("msgs", 0), "bytes": c.get("bytes", 0),
            "snapshots": c.get("snapshots", 0), "last_type": c.get("last_type"), "last_tick": c.get("last_tick"),
            "last_sent_ago_s": round(now - c["last_sent_at"], 1) if c.get("last_sent_at") else None,
            "received": c.get("received", 0),
            "last_received_ago_s": round(now - c["last_received_at"], 1) if c.get("last_received_at") else None,
            "viewport": [c.get("cx"), c.get("cy"), c.get("zoom")], "selected_id": c.get("selected_id"),
        })
    import socket
    out = {"role": getattr(getattr(m, "_commands", None), "ROLE", None), "gateway": socket.gethostname(), "time": now,
           "clients": clients}
    try:
        from core import replication
        feed = replication.current_feed
        if feed is not None:
            st = dict(feed.stats)
            out["replica"] = {"ready": feed.ready.is_set(), "tick": st.get("last_tick"), "frames": st.get("frames"),
                              "resyncs": st.get("resyncs"),
                              "last_frame_ago_s": round(now - st["last_frame_at"], 1) if st.get("last_frame_at") else None}
    except Exception as exc:                              # noqa: BLE001
        out["replica_error"] = repr(exc)
    stats = list(getattr(m, "_loop_stats", []) or [])
    out["broadcasts"] = {"summary": _summary(stats), "recent": [_round(r) for r in stats[-10:]]}
    return out


@router.get("/loop_stats")
@core_only
def loop_stats():
    m = _main()
    stats = list(getattr(m, "_loop_stats", []) or [])
    entry = None
    try:
        from core import world_state
        e = world_state._residents.get(getattr(m, "SIM_ID", "default"))
        entry = e.world.get("tick") if e else None
    except Exception:                                     # noqa: BLE001
        pass
    try:
        from core import replication
        repl = replication.publisher.report()
    except Exception as exc:                              # noqa: BLE001
        repl = {"error": repr(exc)}
    return {"tick": entry, "time": time.time(), "summary": _summary(stats), "recent": [_round(r) for r in stats[-30:]],
            "replication": repl}
