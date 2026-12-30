"""Ollama's machine got a new address: another of its known ones is used (the user, 2026-12-30). Run: python -m pytest -q tests/test_other_address.py"""
import asyncio
import http.server
import json
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Fake(http.server.BaseHTTPRequestHandler):
    def _say(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._say({"models": [{"name": "m:latest"}]})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self._say({"message": {"content": "hello"}})

    def log_message(self, *a):
        pass


@pytest.fixture
def P(tmp_path, monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from llm import provider
    gone, here = "http://127.0.0.1:9", f"http://127.0.0.1:{srv.server_port}"
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"default": "local", "profiles": {
        "local": {"provider": "ollama", "base_url": gone, "other_urls": [here], "model": "m"},
        "alone": {"provider": "ollama", "base_url": gone, "model": "m"}}}))
    monkeypatch.setenv("LLM_PROFILES_FILE", str(f))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(provider, "_at_url", {})
    provider.here, provider.gone = here, gone
    yield provider
    srv.shutdown()


def test_a_call_finds_it(P):
    assert P.base_url("local") == P.gone
    assert asyncio.run(P.chat([{"role": "user", "content": "hi"}], timeout=10, profile="local")) == "hello"
    assert P.base_url("local") == P.here


def test_so_does_the_light(P):
    s = P.status(2.0, "local")
    assert (s["state"], s["base_url"]) == ("up", P.here)


def test_nowhere_else_to_look(P):
    import httpx
    with pytest.raises(httpx.ConnectError):
        asyncio.run(P.chat([{"role": "user", "content": "hi"}], timeout=10, profile="alone"))
    assert P.status(2.0, "alone")["state"] == "down"
