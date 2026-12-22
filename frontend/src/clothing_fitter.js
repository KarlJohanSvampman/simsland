// Clothing fitter (frontend/clothing_fitter.html, backend/api/clothing_fitter.py).
//
// 1. Pick a base body and a clothing mesh (or import one). The clothing is centred on the body and sized from its
//    units (centimetre meshes are scaled down).
// 2. Fit it: offset, rotation and scale per axis (or uniform), and inflate -- pushed out along its surface so the body
//    doesn't poke through.
// 3. Compute weights: each clothing vertex takes the skin weights of its nearest body vertices (inverse-distance
//    blend over k neighbours), smoothed over the clothing's own surface, top four bones kept. The vertices are taken
//    back into the body's bind space through those weights, so the result is a SkinnedMesh on the body's own skeleton,
//    with the body's bind matrix.
// 4. Test it with the body's animations or the Bend slider; save. The exported GLB holds the armature and the clothing
//    only; the live viewer (src/main.js::attachClothing) binds it to each character's bones by name.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OBJLoader } from "three/examples/jsm/loaders/OBJLoader.js";
import { MTLLoader } from "three/examples/jsm/loaders/MTLLoader.js";
import { FBXLoader } from "three/examples/jsm/loaders/FBXLoader.js";
import { GLTFExporter } from "three/examples/jsm/exporters/GLTFExporter.js";
import { weighClothing, weldKey } from "./clothing_weights.js";

const $ = (id) => document.getElementById(id);
const DEG = Math.PI / 180;

// ── scene ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
const view = $("view");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
renderer.outputColorSpace = THREE.SRGBColorSpace;
view.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x1b1f24);
const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 200);
camera.position.set(0, 1.2, 3.2);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 1, 0);
scene.add(new THREE.HemisphereLight(0xffffff, 0x444455, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(2, 4, 3);
scene.add(sun);
const grid = new THREE.GridHelper(4, 16, 0x3a4048, 0x2a2f36);
scene.add(grid);
const clock = new THREE.Clock();

function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h);
  camera.aspect = w / Math.max(1, h);
  camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
resize();

// ── state ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
const S = {
  bases: [], sources: [], fits: {}, templates: [],
  base: null,            // {key, mesh, root, bodies: [SkinnedMesh], body, skeleton, rest: Map, clips, mixer, height, center}
  cloth: null,           // {source, root (fit transforms), inner, meshes: [{mesh, orig, normals}]}
  result: null,          // [SkinnedMesh] once weighted
  action: null,
};

const fit = { offset: [0, 0, 0], rotation: [0, 0, 0], scale: [1, 1, 1], uniform: 1, inflate: 0 };
const bonePose = new Map(); // bone -> [local X, Y, Z] rotation offsets in degrees
const boneUI = {};

function status(msg, kind = "") {
  const el = $("status");
  el.textContent = msg;
  el.className = kind;
}

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

const gltfLoader = new GLTFLoader();
const fbxLoader = new FBXLoader();

// ── loading ───────────────────────────────────────────────────────────────────────────────────────────────────────────
async function loadBase(key) {
  const b = S.bases.find(x => x.key === key);
  if (!b) return;
  dropResult();
  if (S.base) scene.remove(S.base.root);
  status(`loading ${b.key}…`);
  const gltf = await gltfLoader.loadAsync(b.mesh);
  const root = gltf.scene;
  scene.add(root);
  root.updateMatrixWorld(true);
  const bodies = [];
  root.traverse(o => { if (o.isSkinnedMesh) { bodies.push(o); o.frustumCulled = false; } });
  if (!bodies.length) { status(`${b.key} has no skinned mesh`, "err"); return; }
  const body = bodies.reduce((a, m) => (m.geometry.attributes.position.count > a.geometry.attributes.position.count ? m : a));
  const rest = new Map();
  body.skeleton.bones.forEach(bone => rest.set(bone, [bone.position.clone(), bone.quaternion.clone(), bone.scale.clone()]));
  const box = new THREE.Box3();
  for (const m of bodies) {
    m.geometry.computeBoundingBox();
    const p = new THREE.Vector3();
    const n = m.geometry.attributes.position.count;
    for (let i = 0; i < n; i += 7) {                    // the posed body, not the raw geometry (the units may differ)
      m.getVertexPosition(i, p);
      box.expandByPoint(p.applyMatrix4(m.matrixWorld));
    }
  }
  const height = box.max.y - box.min.y;
  const center = box.getCenter(new THREE.Vector3());
  S.base = { ...b, root, bodies, body, skeleton: body.skeleton, rest, clips: gltf.animations || [],
             mixer: new THREE.AnimationMixer(root), height, center };
  grid.position.y = box.min.y;
  controls.target.copy(center);
  camera.position.set(center.x, center.y + height * 0.1, center.z + height * 1.9);
  camera.near = height / 200; camera.far = height * 60; camera.updateProjectionMatrix();
  $("anim").innerHTML = `<option value="">rest pose</option>` +
    S.base.clips.map((c, i) => `<option value="${i}">${c.name}</option>`).join("");
  $("showBone").innerHTML = `<option value="">(textures)</option>` +
     body.skeleton.bones.map((bn, i) => `<option value="${i}">${bn.name.replace(/^mixamorig:?/, "")}</option>`).join("");
  $("poseBone").innerHTML = body.skeleton.bones.map((bn, i) =>
    `<option value="${i}">${bn.name.replace(/^mixamorig:?/, "")}</option>`).join("");
  bonePose.clear();
  buildBoneRotationUI();
  buildAxisRanges();
  applyBodyView();
  if (S.cloth) { autoPlace(); applyFit(); }
  status(`${b.key}: ${body.skeleton.bones.length} bones, ${bodies.length} body mesh${bodies.length > 1 ? "es" : ""}`);
  maybeLoadSavedFit(false);
}

async function loadClothObject(src) {
  const dir = src.path.slice(0, src.path.lastIndexOf("/") + 1);
  if (src.kind === "glb" || src.kind === "gltf") return (await gltfLoader.loadAsync(src.path)).scene;
  if (src.kind === "fbx") return fbxLoader.loadAsync(src.path);
  const obj = new OBJLoader();
  if (src.mtl) {
    const mtl = new MTLLoader();
    mtl.setResourcePath(dir);
    const mats = await mtl.loadAsync(src.mtl);
    mats.preload();
    obj.setMaterials(mats);
  }
  return obj.loadAsync(src.path);
}

// Smooth normals across UV seams (the split vertices of one point get the same normal), so inflating doesn't tear it.
function weldedNormals(geom) {
  const pos = geom.attributes.position;
  if (!geom.attributes.normal) geom.computeVertexNormals();
  const nor = geom.attributes.normal;
  geom.computeBoundingBox();
  const q = geom.boundingBox.getSize(new THREE.Vector3()).length() * 1e-5 || 1e-6;
  const acc = new Map();
  const keys = new Array(pos.count);
  for (let i = 0; i < pos.count; i++) {
    const k = weldKey(pos.getX(i), pos.getY(i), pos.getZ(i), q);
    keys[i] = k;
    const a = acc.get(k) || [0, 0, 0];
    a[0] += nor.getX(i); a[1] += nor.getY(i); a[2] += nor.getZ(i);
    acc.set(k, a);
  }
  const out = new Float32Array(pos.count * 3);
  for (let i = 0; i < pos.count; i++) {
    const a = acc.get(keys[i]);
    const l = Math.hypot(a[0], a[1], a[2]) || 1;
    out[i * 3] = a[0] / l; out[i * 3 + 1] = a[1] / l; out[i * 3 + 2] = a[2] / l;
  }
  return { normals: out, keys };
}

async function loadCloth(path) {
  const src = S.sources.find(s => s.path === path);
  if (!src) return;
  dropResult();
  if (S.cloth) scene.remove(S.cloth.root);
  status(`loading ${src.name}…`);
  let obj;
  try { obj = await loadClothObject(src); }
  catch (e) { status(`couldn't load ${src.path}: ${e.message || e}`, "err"); return; }
  const root = new THREE.Group();
  const inner = new THREE.Group();
  inner.add(obj);
  root.add(inner);
  scene.add(root);
  const meshes = [];
  obj.updateMatrixWorld(true);
  const found = [];
  obj.traverse(o => { if (o.isMesh) found.push(o); });
  for (let o of found) {
    if (o.isSkinnedMesh) {                                // an already skinned mesh: take it as it is posed, unskinned
      const g = o.geometry.clone();
      const p = new THREE.Vector3();
      for (let i = 0; i < g.attributes.position.count; i++) { o.getVertexPosition(i, p); g.attributes.position.setXYZ(i, p.x, p.y, p.z); }
      g.deleteAttribute("skinIndex"); g.deleteAttribute("skinWeight");
      const m = new THREE.Mesh(g, o.material);
      m.matrix.copy(o.matrix); m.matrix.decompose(m.position, m.quaternion, m.scale);
      o.parent.add(m); o.parent.remove(o); o = m;
    }
    o.geometry = o.geometry.clone();
    const { normals, keys } = weldedNormals(o.geometry);
    o.frustumCulled = false;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    mats.forEach(m => { if (m) m.side = THREE.DoubleSide; });
    meshes.push({ mesh: o, orig: o.geometry.attributes.position.array.slice(), normals, keys });
  }
  if (!meshes.length) { status(`${src.name} has no mesh`, "err"); return; }
  S.cloth = { source: src, root, inner, meshes };
  autoPlace();
  resetFit(false);
  $("item").value = src.name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
  applyFit();
  applyBodyView();
  status(`${src.name}: ${meshes.reduce((n, m) => n + m.mesh.geometry.attributes.position.count, 0)} vertices`);
  maybeLoadSavedFit(false);
}

// Centre the clothing's bounding box on its own origin, so it scales and turns about its middle; size it from its
// units against the body (a centimetre mesh on a metre body is a hundred times too big).
function autoPlace() {
  const c = S.cloth;
  if (!c) return;
  c.root.position.set(0, 0, 0); c.root.rotation.set(0, 0, 0); c.root.scale.setScalar(1);
  c.inner.position.set(0, 0, 0);
  c.inner.scale.setScalar(1);
  for (const m of c.meshes || []) { m.mesh.geometry.attributes.position.array.set(m.orig); m.mesh.geometry.attributes.position.needsUpdate = true; }
  c.root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(c.inner);
  const size = box.getSize(new THREE.Vector3());
  const ctr = box.getCenter(new THREE.Vector3());
  let unit = 1;
  const h = S.base?.height || 1.75;
  const big = Math.max(size.x, size.y, size.z);
  if (big > h * 8) unit = 0.01;
  else if (big < h / 50) unit = 100;
  c.inner.scale.setScalar(unit);
  c.inner.position.copy(ctr).multiplyScalar(-unit);
  c.unitScale = unit;
  c.size = size.multiplyScalar(unit);
}

// ── fitting ───────────────────────────────────────────────────────────────────────────────────────────────────────────
const AXES = ["x", "y", "z"];
const ui = {};

function axisRow(container, group, axis, min, max, step, value) {
  const row = document.createElement("div");
  row.className = "axis";
  row.innerHTML = `<b class="${axis === "u" ? "u" : axis}">${axis === "u" ? "all" : axis.toUpperCase()}</b>` +
    `<input type="range" min="${min}" max="${max}" step="${step}" value="${value}">` +
    `<input type="number" step="${step}" value="${value}">`;
  container.appendChild(row);
  const [range, num] = row.querySelectorAll("input");
  const set = (v, from) => {
    v = Number(v);
    if (!Number.isFinite(v)) return;
    if (from !== range) range.value = v;
    if (from !== num) num.value = +v.toFixed(4);
    writeFit(group, axis, v);
    applyFit();
  };
  range.addEventListener("input", () => set(range.value, range));
  num.addEventListener("change", () => set(num.value, num));
  ui[`${group}.${axis}`] = { range, num, setRange: (a, b, s) => { range.min = a; range.max = b; range.step = s; num.step = s; } };
}

function writeFit(group, axis, v) {
  if (group === "uniform") fit.uniform = v;
  else if (group === "inflate") fit.inflate = v;
  else fit[group][AXES.indexOf(axis)] = v;
}

function showFit() {
  for (const g of ["offset", "rotation", "scale"]) AXES.forEach((a, i) => {
    const u = ui[`${g}.${a}`];
    u.range.value = fit[g][i]; u.num.value = +(+fit[g][i]).toFixed(4);
  });
  ui["uniform.u"].range.value = fit.uniform; ui["uniform.u"].num.value = fit.uniform;
  ui["inflate.u"].range.value = fit.inflate; ui["inflate.u"].num.value = fit.inflate;
}

function buildUI() {
  AXES.forEach(a => axisRow($("offset"), "offset", a, -0.5, 0.5, 0.001, 0));
  AXES.forEach(a => axisRow($("rotation"), "rotation", a, -180, 180, 0.5, 0));
  AXES.forEach(a => axisRow($("scale"), "scale", a, 0.5, 1.5, 0.001, 1));
  axisRow($("scale"), "uniform", "u", 0.25, 4, 0.001, 1);
  axisRow($("inflate"), "inflate", "u", 0, 3, 0.05, 0);
}

function buildAxisRanges() {
  const h = S.base?.height || 1.75;
  AXES.forEach(a => ui[`offset.${a}`].setRange(-h * 0.6, h * 0.6, h / 2000));
}

function buildBoneRotationUI() {
  const container = $("boneRotation");
  container.innerHTML = "";
  AXES.forEach(axis => {
    const row = document.createElement("div");
    row.className = "axis";
    row.innerHTML = `<b class="${axis}">${axis.toUpperCase()}</b>` +
      `<input type="range" min="-180" max="180" step="1" value="0">` +
      `<input type="number" min="-180" max="180" step="1" value="0">`;
    container.appendChild(row);
    const [range, num] = row.querySelectorAll("input");
    const set = (value, source) => {
      const v = Math.max(-180, Math.min(180, Number(value)));
      if (!Number.isFinite(v)) return;
      if (source !== range) range.value = v;
      if (source !== num) num.value = v;
      const bone = selectedPoseBone();
      if (!bone) return;
      const values = bonePose.get(bone) || [0, 0, 0];
      values[AXES.indexOf(axis)] = v;
      bonePose.set(bone, values);
      stopPreviewAndApplyPose();
    };
    range.addEventListener("input", () => set(range.value, range));
    num.addEventListener("change", () => set(num.value, num));
    boneUI[axis] = { range, num };
  });
}

function selectedPoseBone() {
  return S.base?.skeleton.bones[+$("poseBone").value] || null;
}

function showBonePose() {
  const values = bonePose.get(selectedPoseBone()) || [0, 0, 0];
  AXES.forEach((axis, i) => {
    boneUI[axis].range.value = values[i];
    boneUI[axis].num.value = values[i];
  });
}

function applyManualPose() {
  if (!S.base) return;
  for (const [bone, [p, q, s]] of S.base.rest) {
    bone.position.copy(p);
    bone.quaternion.copy(q);
    bone.scale.copy(s);
    const degrees = bonePose.get(bone);
    if (degrees) {
      bone.quaternion.multiply(new THREE.Quaternion().setFromEuler(
        new THREE.Euler(degrees[0] * DEG, degrees[1] * DEG, degrees[2] * DEG, "XYZ")));
    }
  }
  S.base.root.updateMatrixWorld(true);
}

function stopPreviewAndApplyPose() {
  if (!S.base) return;
  S.base.mixer.stopAllAction();
  S.action = null;
  $("anim").value = "";
  $("bend").value = 0;
  applyManualPose();
}

function resetFit(apply = true) {
  Object.assign(fit, { offset: [0, 0, 0], rotation: [0, 0, 0], scale: [1, 1, 1], uniform: 1, inflate: 0 });
  showFit();
  if (apply) applyFit();
}

function applyFit() {
  const c = S.cloth;
  if (!c) return;
  if (S.result) dropResult();
  const ctr = S.base?.center || new THREE.Vector3(0, 0.9, 0);
  c.root.position.set(ctr.x + fit.offset[0], ctr.y + fit.offset[1], ctr.z + fit.offset[2]);
  c.root.rotation.set(fit.rotation[0] * DEG, fit.rotation[1] * DEG, fit.rotation[2] * DEG, "XYZ");
  c.root.scale.set(fit.scale[0] * fit.uniform, fit.scale[1] * fit.uniform, fit.scale[2] * fit.uniform);
  c.root.updateMatrixWorld(true);
  applyInflate();
}

// Push every vertex out along its (seam-welded) normal by `inflate` centimetres in the world, whatever the scale.
function applyInflate() {
  const c = S.cloth;
  const d = (fit.inflate || 0) / 100;
  const n = new THREE.Vector3(), off = new THREE.Vector3();
  const nm = new THREE.Matrix3(), inv = new THREE.Matrix3();
  for (const m of c.meshes) {
    const pos = m.mesh.geometry.attributes.position;
    const arr = pos.array;
    if (!d) { arr.set(m.orig); pos.needsUpdate = true; m.mesh.geometry.computeBoundingSphere(); continue; }
    nm.getNormalMatrix(m.mesh.matrixWorld);
    inv.setFromMatrix4(m.mesh.matrixWorld).invert();
    for (let i = 0; i < pos.count; i++) {
      n.set(m.normals[i * 3], m.normals[i * 3 + 1], m.normals[i * 3 + 2]).applyMatrix3(nm).normalize();
      off.copy(n).multiplyScalar(d).applyMatrix3(inv);
      arr[i * 3] = m.orig[i * 3] + off.x; arr[i * 3 + 1] = m.orig[i * 3 + 1] + off.y; arr[i * 3 + 2] = m.orig[i * 3 + 2] + off.z;
    }
    pos.needsUpdate = true;
    m.mesh.geometry.computeBoundingSphere();
  }
}

function applyBodyView() {
  if (!S.base) return;
  const show = $("showBody").checked, xray = $("xray").checked;
  for (const m of S.base.bodies) {
    m.visible = show;
    const mats = Array.isArray(m.material) ? m.material : [m.material];
    mats.forEach(mt => { if (!mt) return; mt.transparent = xray; mt.opacity = xray ? 0.35 : 1; mt.depthWrite = !xray; });
  }
  const wire = $("wire").checked;
  const all = [...(S.cloth?.meshes.map(m => m.mesh) || []), ...(S.result || [])];
  for (const m of all) (Array.isArray(m.material) ? m.material : [m.material]).forEach(mt => { if (mt) mt.wireframe = wire; });
}

// ── pose ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
function restPose() {
  if (!S.base) return;
  S.base.mixer.stopAllAction();
  S.action = null;
  for (const [bone, [p, q, s]] of S.base.rest) { bone.position.copy(p); bone.quaternion.copy(q); bone.scale.copy(s); }
  bonePose.clear();
  showBonePose();
  S.base.root.updateMatrixWorld(true);
}

function boneLike(re) {
  return S.base.skeleton.bones.filter(b => re.test(b.name));
}

// Bend: arms down from the T-pose, elbows and knees bent, hips a little -- applied on top of the rest pose.
function applyBend(t) {
  if (!S.base || S.action) return;
  for (const [bone, [p, q, s]] of S.base.rest) { bone.position.copy(p); bone.quaternion.copy(q); bone.scale.copy(s); }
  if (t > 0) {
    // about WORLD axes (the body faces +Z, its left arm along +X), whatever each bone's own axes are
    const X = new THREE.Vector3(1, 0, 0), Z = new THREE.Vector3(0, 0, 1);
    const pq = new THREE.Quaternion(), dq = new THREE.Quaternion();
    const rot = (bones, axis, ang) => bones.forEach(b => {
      S.base.root.updateMatrixWorld(true);
      b.parent.getWorldQuaternion(pq);
      dq.setFromAxisAngle(axis, ang);
      b.quaternion.premultiply(pq.clone().invert().multiply(dq).multiply(pq));
    });
    rot(boneLike(/Spine1?$/), X, 0.15 * t);
    rot(boneLike(/LeftArm$/), Z, -1.2 * t);  rot(boneLike(/RightArm$/), Z, 1.2 * t);
    rot(boneLike(/(Left|Right)ForeArm$/), X, -1.0 * t);     // elbows forward, once the arms hang
    rot(boneLike(/(Left|Right)UpLeg$/), X, -0.8 * t);
    rot(boneLike(/(Left|Right)Leg$/), X, 1.4 * t);
  }
  S.base.root.updateMatrixWorld(true);
}

async function computeWeights() {
  if (!S.base || !S.cloth) { status("pick a body and a clothing mesh first", "err"); return; }
  $("weigh").disabled = true;
  status("weighting…");
  await new Promise(r => setTimeout(r, 20));
  try {
    // Weight against the pose the fitter is currently showing. Do not call
    // restPose() here: that would silently discard the arm pose the user set
    // up to fit a shirt or sweater around raised/bent arms.
    S.base.mixer.stopAllAction();
    S.action = null;
    $("anim").value = ""; $("bend").value = 0;
    applyManualPose();
    applyFit();
    S.cloth.root.updateMatrixWorld(true);
    const k = Math.max(1, Math.min(12, +$("k").value || 4));
    const iters = Math.max(0, Math.min(20, +$("smooth").value || 0));
    const B = S.base;
    const results = weighClothing(B, S.cloth.meshes, { k, iters });
    const out = [];
    let total = 0;
    results.forEach((geo, n) => {
      const mesh = S.cloth.meshes[n].mesh;
      total += geo.attributes.position.count;
      const mats = (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).map(toStandard);
      const sm = new THREE.SkinnedMesh(geo, Array.isArray(mesh.material) ? mats : mats[0]);
      sm.name = ($("item").value || "clothing") + (results.length > 1 ? `_${n}` : "");
      sm.frustumCulled = false;
      B.body.parent.add(sm);
      sm.position.copy(B.body.position); sm.quaternion.copy(B.body.quaternion); sm.scale.copy(B.body.scale);
      sm.updateMatrixWorld(true);
      sm.bind(B.skeleton, B.body.bindMatrix.clone());
      sm.userData.weights = { skinIndex: geo.attributes.skinIndex.array, skinWeight: geo.attributes.skinWeight.array };
      out.push(sm);
    });
    S.result = out;
    S.cloth.root.visible = false;
    setMode(true);
    applyBodyView();
    showBoneWeights();
    status(`weighted ${total} vertices to ${B.skeleton.bones.length} bones (k=${k}, smoothing ${iters}) -- try an animation or Bend, then save`, "ok");
  } catch (e) {
    console.error(e);
    status(`weighting failed: ${e.message || e}`, "err");
  } finally {
    $("weigh").disabled = false;
  }
}

function toStandard(m) {
  if (!m) return new THREE.MeshStandardMaterial({ color: 0x999999, roughness: 0.85, side: THREE.DoubleSide });
  if (m.isMeshStandardMaterial) { const c = m.clone(); c.side = THREE.DoubleSide; return c; }
  return new THREE.MeshStandardMaterial({
    name: m.name, color: m.color ? m.color.clone() : new THREE.Color(0xffffff), map: m.map || null,
    normalMap: m.normalMap || null, alphaMap: m.alphaMap || null, transparent: !!m.transparent,
    opacity: m.opacity ?? 1, roughness: 0.85, metalness: 0, side: THREE.DoubleSide,
  });
}

// Colour the result by one bone's weight (blue none -> red full), or back to its textures.
function showBoneWeights() {
  if (!S.result) return;
  const sel = $("showBone").value;
  for (const sm of S.result) {
    if (sel === "") {
      if (sm.userData.savedMaterial) { sm.material = sm.userData.savedMaterial; delete sm.userData.savedMaterial; }
      continue;
    }
    const bi = +sel, { skinIndex, skinWeight } = sm.userData.weights, n = skinWeight.length / 4;
    const col = new Float32Array(n * 3), c = new THREE.Color();
    for (let i = 0; i < n; i++) {
      let w = 0;
      for (let j = 0; j < 4; j++) if (skinIndex[i * 4 + j] === bi) w += skinWeight[i * 4 + j];
      c.setHSL(0.66 * (1 - w), 0.9, 0.5);
      col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b;
    }
    sm.geometry.setAttribute("color", new THREE.BufferAttribute(col, 3));
    if (!sm.userData.savedMaterial) sm.userData.savedMaterial = sm.material;
    sm.material = new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, wireframe: $("wire").checked });
  }
}

function dropResult() {
  if (S.result) {
    for (const sm of S.result) { sm.parent?.remove(sm); sm.geometry.dispose(); }
    S.result = null;
  }
  if (S.cloth) S.cloth.root.visible = true;
  setMode(false);
}

function setMode(result) {
  const el = $("mode");
  el.textContent = result ? "weighted -- testing" : "fitting";
  el.className = result ? "result" : "";
  $("save").disabled = !result;
  $("backToFit").disabled = !result;
}

// ── saving ────────────────────────────────────────────────────────────────────────────────────────────────────────────
async function save() {
  if (!S.result) return;
  const item = ($("item").value || "").trim();
  if (!item) { status("give the item a name", "err"); return; }
  $("save").disabled = true;
  status("exporting…");
  restPose();
  $("anim").value = ""; $("bend").value = 0;
  for (const sm of S.result) if (sm.userData.savedMaterial) { sm.material = sm.userData.savedMaterial; delete sm.userData.savedMaterial; }
  $("showBone").value = "";
  // only the armature and the clothing go in the file
  const hidden = [];
  S.base.root.traverse(o => { if (o.isMesh && !S.result.includes(o) && o.visible) { o.visible = false; hidden.push(o); } });
  try {
    const glb = await new GLTFExporter().parseAsync(S.base.root, { binary: true, onlyVisible: true, animations: [] });
    const fd = new FormData();
    fd.append("base", S.base.key);
    fd.append("item", item);
    fd.append("fit", JSON.stringify({ ...fit, source: S.cloth.source.path, k: +$("k").value, smooth: +$("smooth").value,
                                      unit_scale: S.cloth.unitScale }));
    if ($("template").value) fd.append("template_id", $("template").value);
    fd.append("file", new Blob([glb], { type: "model/gltf-binary" }), `${item}.glb`);
    const r = await fetch("/api/clothing/save", { method: "POST", body: fd });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(j.detail || r.statusText);
    S.fits = await getJSON("/api/clothing/fits").catch(() => S.fits);
    if (j.linked) S.templates = await getJSON("/api/clothing/templates").catch(() => S.templates);
    status(`saved ${j.path} (${(j.bytes / 1024).toFixed(0)} KB)` + (j.linked ? ` -- ${j.linked} wears it on ${S.base.key}` : ""), "ok");
  } catch (e) {
    status(`save failed: ${e.message || e}`, "err");
  } finally {
    hidden.forEach(o => { o.visible = true; });
    applyBodyView();
    $("save").disabled = false;
  }
}

function savedFit() {
  const item = ($("item").value || "").toLowerCase().replace(/[^a-z0-9_-]+/g, "_");
  return S.fits?.[item]?.[S.base?.key] || null;
}

function maybeLoadSavedFit(explicit) {
  if (!S.base || !S.cloth) return;
  const f = savedFit();
  if (!f) { if (explicit) status(`no saved fit for ${$("item").value} on ${S.base.key}`, "err"); return; }
  if (!explicit && f.source && f.source !== S.cloth.source.path) return;
  Object.assign(fit, { offset: f.offset || [0, 0, 0], rotation: f.rotation || [0, 0, 0], scale: f.scale || [1, 1, 1],
                       uniform: f.uniform ?? 1, inflate: f.inflate ?? 0 });
  if (f.k) $("k").value = f.k;
  if (f.smooth !== undefined) $("smooth").value = f.smooth;
  showFit();
  applyFit();
  status(`loaded the saved fit for ${$("item").value} on ${S.base.key}`, "ok");
}

// ── import ────────────────────────────────────────────────────────────────────────────────────────────────────────────
async function importFiles(files) {
  if (!files.length) return;
  const mesh = [...files].find(f => /\.(glb|gltf|obj|fbx)$/i.test(f.name));
  if (!mesh) { status("pick the mesh file too (.obj, .glb, .gltf or .fbx), with its .mtl and textures", "err"); return; }
  const name = prompt("Name of the new clothing item (its folder under resources/items/clothing):",
                      mesh.name.replace(/\.[^.]+$/, ""));
  if (!name) return;
  const fd = new FormData();
  fd.append("name", name);
  for (const f of files) fd.append("files", f, f.name);
  status(`uploading ${files.length} file(s)…`);
  const r = await fetch("/api/clothing/import", { method: "POST", body: fd });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j.ok) { status(`import failed: ${j.detail || r.statusText}`, "err"); return; }
  await refreshSources();
  $("source").value = j.source.path;
  await loadCloth(j.source.path);
}

async function refreshSources() {
  S.sources = await getJSON("/api/clothing/sources");
  $("source").innerHTML = `<option value="">(pick a clothing mesh)</option>` +
    S.sources.map(s => `<option value="${s.path}">${s.folder ? s.folder + " / " : ""}${s.name}.${s.kind}</option>`).join("");
}

// ── wiring ────────────────────────────────────────────────────────────────────────────────────────────────────────────
buildUI();
$("base").addEventListener("change", e => loadBase(e.target.value));
$("source").addEventListener("change", e => e.target.value && loadCloth(e.target.value));
$("importBtn").addEventListener("click", () => $("importFiles").click());
$("importFiles").addEventListener("change", e => { importFiles([...e.target.files]); e.target.value = ""; });
$("resetFit").addEventListener("click", () => resetFit(true));
$("loadFit").addEventListener("click", () => maybeLoadSavedFit(true));
["showBody", "xray", "wire"].forEach(id => $(id).addEventListener("change", applyBodyView));
$("weigh").addEventListener("click", computeWeights);
$("backToFit").addEventListener("click", () => { restPose(); $("anim").value = ""; $("bend").value = 0; dropResult(); applyBodyView(); });
$("showBone").addEventListener("change", showBoneWeights);
$("poseBone").addEventListener("change", showBonePose);
$("resetPose").addEventListener("click", () => {
  bonePose.clear();
  stopPreviewAndApplyPose();
  showBonePose();
});
$("save").addEventListener("click", save);
$("anim").addEventListener("change", e => {
  if (!S.base) return;
  restPose();
  $("bend").value = 0;
  if (e.target.value === "") return;
  S.action = S.base.mixer.clipAction(S.base.clips[+e.target.value]);
  S.action.play();
});
$("bend").addEventListener("input", e => { if (S.action) { $("anim").value = ""; restPose(); } applyBend(+e.target.value); });

function tick() {
  const dt = clock.getDelta();
  if (S.base && S.action) S.base.mixer.update(dt);
  controls.update();
  renderer.render(scene, camera);
  $("hud").textContent = S.base ? `${S.base.key} · ${S.base.height.toFixed(2)} m tall` +
    (S.cloth ? ` · ${S.cloth.source.name} (unit ×${S.cloth.unitScale})` : "") : "";
  requestAnimationFrame(tick);
}
tick();

(async () => {
  try {
    [S.bases, S.fits, S.templates] = await Promise.all([
      getJSON("/api/clothing/bases"), getJSON("/api/clothing/fits").catch(() => ({})),
      getJSON("/api/clothing/templates").catch(() => []),
    ]);
    await refreshSources();
  } catch (e) {
    status(`couldn't reach the backend: ${e.message || e}`, "err");
    return;
  }
  $("base").innerHTML = S.bases.map(b => `<option value="${b.key}">${b.name}</option>`).join("");
  $("template").innerHTML = `<option value="">(don't link)</option>` + S.templates.map(t =>
    `<option value="${t.id}">${t.slot ? t.slot + " · " : ""}${t.name}${Object.keys(t.models).length ? " ✓" : ""}</option>`).join("");
  if (S.bases.length) await loadBase(S.bases[0].key);
})();
