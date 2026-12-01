"""
api/clothing_fitter.py: bases from the meshbank, clothing sources (not the skinned outputs), import into its own
folder, save a skinned GLB per base with its fit, and link it to an item template.

Run:   python tests/test_clothing_fitter.py
"""
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, "/app"); sys.path.insert(0, ".")
failures = []
def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)

from fastapi import FastAPI
from fastapi.testclient import TestClient
import api.clothing_fitter as CF

tmp = Path(tempfile.mkdtemp())
CF.RESOURCES = tmp / "resources"
CF.CLOTHING = CF.RESOURCES / "items" / "clothing"
CF.SKINNED = CF.CLOTHING / "skinned"
CF.FITS = CF.CLOTHING / "fits.json"
defs_file = tmp / "definitions.json"
CF._defs_path = lambda: defs_file
(CF.CLOTHING / "Boot Jeans").mkdir(parents=True)
(CF.CLOTHING / "Boot Jeans" / "Boot Jeans.obj").write_text("v 0 0 0\n")
(CF.CLOTHING / "Boot Jeans" / "Boot Jeans.mtl").write_text("newmtl a\n")
(CF.SKINNED / "adult_male").mkdir(parents=True)
(CF.SKINNED / "adult_male" / "old.glb").write_bytes(b"glTF....")
(CF.RESOURCES / "meshbank.json").write_text(json.dumps({
    "adult_male": {"category": "characters", "mesh": "/resources/characters/adult_male.glb"},
    "sofa": {"category": "props", "mesh": "/resources/props/sofa.glb"}}))
defs_file.write_text(json.dumps({"item_templates": {
    "jeans": {"name": "Jeans", "category": "clothing", "slot": "legs"},
    "apple": {"name": "Apple", "category": "food"}}}))

app = FastAPI(); app.include_router(CF.router, prefix="/api")
cl = TestClient(app)

b = cl.get("/api/clothing/bases").json()
check("bases: the characters in the meshbank", [x["key"] for x in b] == ["adult_male"], b)
s = cl.get("/api/clothing/sources").json()
check("sources: the clothing meshes, with their .mtl, not the skinned outputs",
      [(x["name"], x["kind"], bool(x["mtl"])) for x in s] == [("Boot Jeans", "obj", True)], s)
t = cl.get("/api/clothing/templates").json()
check("templates: clothing only", [x["id"] for x in t] == ["jeans"], t)

r = cl.post("/api/clothing/import", data={"name": "Rain Coat"},
            files=[("files", ("coat.obj", b"v 0 0 0\n")), ("files", ("coat.mtl", b"newmtl a\n")), ("files", ("coat.png", b"png"))])
check("import: into its own folder", r.status_code == 200 and (CF.CLOTHING / "Rain Coat" / "coat.png").exists()
      and r.json()["source"]["path"] == "/resources/items/clothing/Rain Coat/coat.obj", r.text)
r = cl.post("/api/clothing/import", data={"name": "x"}, files=[("files", ("evil.exe", b"MZ"))])
check("import: only meshes, materials and textures", r.status_code == 400)
r = cl.post("/api/clothing/import", data={"name": "../../etc"}, files=[("files", ("a.obj", b"v 0 0 0"))])
check("import: no climbing out of the clothing folder", r.status_code == 200 and (CF.CLOTHING / "etc" / "a.obj").exists()
      and not (tmp / "etc").exists(), r.text)

r = cl.post("/api/clothing/save", data={"base": "adult_male", "item": "Boot Jeans", "fit": json.dumps({"uniform": 1.02}),
                                         "template_id": "jeans"},
            files={"file": ("x.glb", b"glTF\x02\x00\x00\x00rest")})
j = r.json()
check("save: the GLB under skinned/<base>/<item>.glb", r.status_code == 200 and j["path"] ==
      "/resources/items/clothing/skinned/adult_male/boot_jeans.glb" and (CF.SKINNED / "adult_male" / "boot_jeans.glb").exists(), r.text)
fits = cl.get("/api/clothing/fits").json()
check("save: the fit is kept, per item and base", fits["boot_jeans"]["adult_male"]["uniform"] == 1.02
      and fits["boot_jeans"]["adult_male"]["output"] == j["path"], fits)
d = json.loads(defs_file.read_text())
check("save: the template wears it on that body", d["item_templates"]["jeans"]["models"] == {"adult_male": j["path"]}
      and d["item_templates"]["jeans"]["shared_skeleton"] is True, d["item_templates"]["jeans"])
r = cl.post("/api/clothing/save", data={"base": "adult_male", "item": "x"}, files={"file": ("x.glb", b"not a glb")})
check("save: refuses what isn't a GLB", r.status_code == 400)

print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
sys.exit(1 if failures else 0)
