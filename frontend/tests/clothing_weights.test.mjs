// node frontend/tests/clothing_weights.test.mjs  (from the repo root, after npm install in frontend/)
// The clothing fitter's weighting on the real adult_male body and the Boot Jeans mesh: weights are valid, the result
// renders where it was fitted, the jeans follow the legs, and the GLB round trip keeps it bound.
import fs from "fs";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OBJLoader } from "three/examples/jsm/loaders/OBJLoader.js";
import { GLTFExporter } from "three/examples/jsm/exporters/GLTFExporter.js";
import { weighClothing } from "../src/clothing_weights.js";

const ROOT = new URL("../../", import.meta.url).pathname;
let fails = 0;
const check = (name, ok, detail = "") => { console.log((ok ? "ok   " : "FAIL ") + name + (ok ? "" : "  " + detail)); if (!ok) fails++; };

globalThis.self = globalThis;
globalThis.FileReader ??= class {                      // GLTFExporter's binary writer, outside a browser
  readAsArrayBuffer(blob) { blob.arrayBuffer().then(r => { this.result = r; this.onloadend?.(); }); }
  readAsDataURL(blob) { blob.arrayBuffer().then(r => { this.result = "data:application/octet-stream;base64," + Buffer.from(r).toString("base64"); this.onloadend?.(); }); }
};
const parseGLB = (buf) => new Promise((res, rej) => new GLTFLoader().parse(buf, "", res, rej));
const glbBuf = fs.readFileSync(ROOT + "resources/characters/adult_male.glb");
const gltf = await parseGLB(glbBuf.buffer.slice(glbBuf.byteOffset, glbBuf.byteOffset + glbBuf.byteLength)).catch(e => { console.log("parse failed", e); process.exit(1); });
const root = gltf.scene;
root.updateMatrixWorld(true);
const bodies = [];
root.traverse(o => { if (o.isSkinnedMesh) bodies.push(o); });
const body = bodies.reduce((a, m) => (m.geometry.attributes.position.count > a.geometry.attributes.position.count ? m : a));
const box = new THREE.Box3(), p = new THREE.Vector3();
for (const m of bodies) for (let i = 0; i < m.geometry.attributes.position.count; i += 5) { m.getVertexPosition(i, p); box.expandByPoint(p.applyMatrix4(m.matrixWorld)); }
const height = box.max.y - box.min.y;
check("the body loads, a sensible height", height > 1.2 && height < 2.2, height);
const B = { bodies, body, skeleton: body.skeleton, height };

// the jeans: this OBJ is already modelled in metres around this body (waist at the hips) -- fitted as it is
const obj = new OBJLoader().parse(fs.readFileSync(ROOT + "resources/items/clothing/Boot Jeans/Boot Jeans.obj", "utf8"));
const meshes = [];
obj.traverse(o => { if (o.isMesh) meshes.push(o); });
obj.updateMatrixWorld(true);
const t0 = Date.now();
const geos = weighClothing(B, meshes.map(m => ({ mesh: m })), { k: 4, iters: 2 });
check("weighed in reasonable time", Date.now() - t0 < 20000, `${Date.now() - t0} ms`);
const main = geos.reduce((a, g2, i) => (g2.attributes.position.count > geos[a].attributes.position.count ? i : a), 0);
check("one result per clothing mesh", geos.length === meshes.length, `${geos.length} / ${meshes.length}`);
const geo = geos[main];
const sw = geo.attributes.skinWeight.array, si = geo.attributes.skinIndex.array, n = geo.attributes.position.count;
let bad = 0;
for (let i = 0; i < n; i++) { const s = sw[i * 4] + sw[i * 4 + 1] + sw[i * 4 + 2] + sw[i * 4 + 3]; if (Math.abs(s - 1) > 1e-3) bad++; }
check("every vertex's weights add up to 1", bad === 0, bad);
const names = body.skeleton.bones.map(b => b.name);
const tally = {};
for (let i = 0; i < n * 4; i++) if (sw[i] > 0) tally[names[si[i]]] = (tally[names[si[i]]] || 0) + sw[i];
const top = Object.entries(tally).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([k]) => k);
check("the jeans are weighted to the legs and hips", top.every(b => /UpLeg|Leg|Foot|Toe|Hips|Spine$/.test(b)) && top.some(b => /UpLeg/.test(b)), top.join(", "));

// bound like the page does: at rest it renders where it was fitted
const sm = new THREE.SkinnedMesh(geo, new THREE.MeshStandardMaterial());
body.parent.add(sm);
sm.position.copy(body.position); sm.quaternion.copy(body.quaternion); sm.scale.copy(body.scale);
sm.updateMatrixWorld(true);
sm.bind(body.skeleton, body.bindMatrix.clone());
root.updateMatrixWorld(true);
const src = meshes[main], q = new THREE.Vector3();
let worst = 0;
for (let i = 0; i < n; i += 13) {
  sm.getVertexPosition(i, p); p.applyMatrix4(sm.matrixWorld);
  q.fromBufferAttribute(src.geometry.attributes.position, i).applyMatrix4(src.matrixWorld);
  worst = Math.max(worst, p.distanceTo(q));
}
check("bound, at rest it is exactly where it was fitted", worst < 1e-4, worst);

// bend the left knee: the jeans around the left shin move with it, the right leg's don't
const knee = body.skeleton.bones.find(b => /LeftLeg$/.test(b.name));
const shin = [];
for (let i = 0; i < n; i++) {
  let w = 0; for (let j = 0; j < 4; j++) if (names[si[i * 4 + j]].endsWith("LeftLeg")) w += sw[i * 4 + j];
  if (w > 0.9) shin.push(i);
}
const before = shin.map(i => { sm.getVertexPosition(i, p); return p.clone().applyMatrix4(sm.matrixWorld); });
knee.rotateX(1.2); root.updateMatrixWorld(true);
const moved = shin.map((i, j) => { sm.getVertexPosition(i, p); return p.applyMatrix4(sm.matrixWorld).distanceTo(before[j]); });
check("bending the knee moves the left shin's denim", shin.length > 20 && moved.reduce((a, b) => a + b, 0) / moved.length > 0.05,
      `${shin.length} verts, mean ${(moved.reduce((a, b) => a + b, 0) / Math.max(1, moved.length)).toFixed(3)}`);
knee.rotateX(-1.2); root.updateMatrixWorld(true);

// GLB round trip: only armature + jeans, still bound and still in place
for (const m of bodies) m.visible = false;
const ab = await new GLTFExporter().parseAsync(root, { binary: true, onlyVisible: true, animations: [] });
const back = await parseGLB(ab);
let skinned = [];
back.scene.traverse(o => { if (o.isSkinnedMesh) skinned.push(o); });
check("the saved GLB holds the jeans as one skinned mesh", skinned.length === 1, skinned.length);
const r = skinned[0];
back.scene.updateMatrixWorld(true);
// bind it to the ORIGINAL body's bones by name (what main.js does), and compare with the body-bound one
const byName = {}; root.traverse(o => { if (o.isBone) byName[o.name] = o; });
r.bind(new THREE.Skeleton(r.skeleton.bones.map(b => byName[b.name]), r.skeleton.boneInverses.map(m => m.clone())), r.bindMatrix.clone());
knee.rotateX(0.8); root.updateMatrixWorld(true); r.updateMatrixWorld(true);
let worst2 = 0;
for (let i = 0; i < n; i += 11) {
  sm.getVertexPosition(i, p); p.applyMatrix4(sm.matrixWorld);
  r.getVertexPosition(i, q);
  q.applyMatrix4(r.matrixWorld);
  worst2 = Math.max(worst2, p.distanceTo(q));
}
check("reloaded and bound to a character's bones by name, it moves exactly like the original", worst2 < 1e-3, worst2);
console.log(fails ? `\n${fails} failure(s)` : "\nall ok");
process.exit(fails ? 1 : 0);
