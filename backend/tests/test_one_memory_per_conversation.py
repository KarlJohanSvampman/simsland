"""One memory per person per conversation: lines add keywords, salient lines add their words; no per-line memories;
no sightings of someone you're talking with."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import dialogue_memory as DM


def _setup(monkeypatch, salient=False):
    import systems.memory_detail as MD
    monkeypatch.setattr(MD, "compute_salience", lambda **k: salient)
    a = {"id": "a", "name": "Patrick Moore", "memories": []}
    b = {"id": "b", "name": "Rebecca Carter", "memories": []}
    conv = {"id": "conv1", "participants": ["a", "b"], "_mem_written": ["a"]}
    a["memories"].append({"text": 'Talked with Rebecca Carter. I said: "Hi"', "conv_id": "conv1", "tags": ["conversation"]})
    return {"tick": 10, "characters": {"a": a, "b": b}}, a, b, conv


def test_routine_lines_write_nothing_new(monkeypatch):
    w, a, b, conv = _setup(monkeypatch)
    import brain.memory as BM
    stored = []
    real = BM.store_memory
    monkeypatch.setattr(BM, "store_memory", lambda c, text, **k: (stored.append(text), c["memories"].append(
        {"text": text, **{kk: v for kk, v in k.items() if kk in ("conv_id", "tags", "kind")}}))[0])
    for line in ("Sure, yeah.", "The community garden needs volunteers.", "Patrick, gardening Saturday?"):
        DM.remember_dialogue(a, b, line, w, conv=conv)
    assert len(a["memories"]) == 1 and len(b["memories"]) == 1          # one each, ever
    assert stored == ["Talked with Patrick Moore."]                      # the listener's one memory
    assert "garden" in " ".join(b["memories"][0]["tags"]) and "garden" in " ".join(a["memories"][0]["tags"])


def test_salient_line_quoted_on_the_one_memory(monkeypatch):
    w, a, b, conv = _setup(monkeypatch, salient=True)
    b["memories"].append({"text": "Talked with Patrick Moore.", "conv_id": "conv1", "tags": []})
    DM.remember_dialogue(a, b, "Stay away from my wife.", w, conv=conv)
    assert a["memories"][0]["text"].endswith('I said: "Stay away from my wife."')
    assert b["memories"][0]["text"] == 'Talked with Patrick Moore. Patrick Moore said: "Stay away from my wife."'
    DM.render(b["memories"][0], base="Talked with Patrick Moore about his wife.")
    assert b["memories"][0]["text"].startswith("Talked with Patrick Moore about his wife. Patrick Moore said:")


def test_no_sighting_of_who_you_talk_with():
    from systems import social_memory as SM
    w = {"tick": 50000, "conversations": {"c": {"active": True, "participants": ["a", "b"]}}}
    assert SM._talking_with({"id": "a"}, "b", w)
    c = {"id": "a", "memories": [{"kind": "sighting", "people": ["b"], "tick": 49000}]}
    assert SM._recent_sighting(c, "b", 50000) and not SM._recent_sighting(c, "x", 50000)
