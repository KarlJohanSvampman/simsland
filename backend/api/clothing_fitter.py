"""
api/clothing_fitter.py -- the clothing fitter (frontend/clothing_fitter.html): put a clothing mesh on a base body,
fit it (offset, rotation, scale per axis), weight it to the body's skeleton in the browser, and save the skinned GLB.

    GET  /api/clothing/bases      the base bodies (meshbank entries in "characters")
    GET  /api/clothing/sources    clothing meshes under resources/items/clothing (not the skinned outputs)
    POST /api/clothing/import     upload a new clothing mesh (+ its .mtl and textures) into its own folder
    GET  /api/clothing/fits       every saved fit: {item: {base: {offset, rotation, scale, inflate, smooth, source, output}}}
    GET  /api/clothing/templates  clothing item templates (id, name, slot, models) to link a saved fit to
    POST /api/clothing/save       the skinned GLB for one base: written to
                                  resources/items/clothing/skinned/<base>/<item>.glb, its fit kept in fits.json, and
                                  -- when a template is given -- item_templates[<id>].models[<base>] set to it

The live viewer (frontend/src/main.js::attachClothing) picks models[<the character's base model>] and binds the
clothing to the character's own bones by name.
"""

import json
import os
import re
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

router = APIRouter()

RESOURCES = Path("/resources")
CLOTHING = RESOURCES / "items" / "clothing"
SKINNED = CLOTHING / "skinned"
FITS = CLOTHING / "fits.json"
MESH_EXT = {".glb", ".gltf", ".obj", ".fbx"}
SIDE_EXT = {".mtl", ".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp", ".bin"}
SIM = "default"


def _slug(s):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(s or "").strip()).strip("_").lower()
    return s[:60] or "item"


def _safe_name(name):
    """A file or folder name with no path in it."""
    n = Path(str(name or "")).name
    if not n or n in (".", "..") or n.startswith("."):
        raise HTTPException(400, f"bad name: {name!r}")
    return n


def _url(p: Path):
    return "/resources/" + p.relative_to(RESOURCES).as_posix()


def _read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


@router.get("/clothing/bases")
def bases():
    bank = _read_json(RESOURCES / "meshbank.json", {})
    out = [{"key": k, "name": v.get("display_name") or k, "mesh": v.get("mesh")}
           for k, v in bank.items() if isinstance(v, dict) and v.get("category") == "characters" and v.get("mesh")]
    return sorted(out, key=lambda x: x["key"])


@router.get("/clothing/sources")
def sources():
    out = []
    if CLOTHING.exists():
        for p in sorted(CLOTHING.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in MESH_EXT or SKINNED in p.parents:
                continue
            mtl = p.with_suffix(".mtl")
            out.append({"name": p.stem, "folder": p.parent.relative_to(CLOTHING).as_posix(), "path": _url(p),
                        "kind": p.suffix.lower()[1:], "mtl": _url(mtl) if mtl.exists() else None})
    return out


@router.post("/clothing/import")
async def import_mesh(name: str = Form(...), files: List[UploadFile] = File(...)):
    folder = CLOTHING / _safe_name(name.strip())
    folder.mkdir(parents=True, exist_ok=True)
    saved, mesh = [], None
    for f in files:
        fn = _safe_name(f.filename)
        ext = Path(fn).suffix.lower()
        if ext not in MESH_EXT | SIDE_EXT:
            raise HTTPException(400, f"not a mesh, material or texture: {fn}")
        data = await f.read()
        with open(folder / fn, "wb") as out:
            out.write(data)
        saved.append(fn)
        if ext in MESH_EXT:
            mesh = folder / fn
    if not mesh:
        raise HTTPException(400, "no mesh among the files (.glb, .gltf, .obj or .fbx)")
    mtl = mesh.with_suffix(".mtl")
    return {"ok": True, "saved": saved, "source": {"name": mesh.stem, "folder": folder.name, "path": _url(mesh),
                                                   "kind": mesh.suffix.lower()[1:],
                                                   "mtl": _url(mtl) if mtl.exists() else None}}


@router.get("/clothing/fits")
def fits():
    return _read_json(FITS, {})


def _defs_path():
    return Path("/data/simulations") / SIM / "definitions.json"


@router.get("/clothing/templates")
def templates():
    defs = _read_json(_defs_path(), {})
    out = [{"id": k, "name": v.get("name") or k, "slot": v.get("slot"), "models": v.get("models") or {}}
           for k, v in (defs.get("item_templates") or {}).items() if isinstance(v, dict) and v.get("category") == "clothing"]
    return sorted(out, key=lambda x: (x["slot"] or "", x["name"]))


@router.post("/clothing/save")
async def save(base: str = Form(...), item: str = Form(...), fit: str = Form("{}"),
               template_id: Optional[str] = Form(None), file: UploadFile = File(...)):
    base_key, item_key = _slug(base), _slug(item)
    try:
        fit_data = json.loads(fit or "{}")
    except ValueError:
        raise HTTPException(400, "fit is not JSON")
    data = await file.read()
    if data[:4] != b"glTF":
        raise HTTPException(400, "not a binary glTF (.glb)")
    out = SKINNED / base_key / f"{item_key}.glb"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as f:
        f.write(data)
    url = _url(out)
    all_fits = _read_json(FITS, {})
    all_fits.setdefault(item_key, {})[base_key] = {**fit_data, "output": url}
    _write_json(FITS, all_fits)
    linked = None
    if template_id:
        path = _defs_path()
        defs = _read_json(path, None)
        tpl = ((defs or {}).get("item_templates") or {}).get(template_id)
        if tpl is None:
            raise HTTPException(404, f"no item template {template_id!r}")
        tpl.setdefault("models", {})[base_key] = url
        tpl["shared_skeleton"] = True
        _write_json(path, defs)
        try:                                              # the sim reads models from nowhere; the viewer reads the file
            from core.definitions import invalidate_definitions_cache
            invalidate_definitions_cache(SIM)
        except Exception as exc:                          # noqa: BLE001
            print(f"[clothing_fitter] definitions cache: {exc!r}")
        linked = template_id
    return {"ok": True, "path": url, "bytes": len(data), "linked": linked}
