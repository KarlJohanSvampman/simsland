// Weighting a fitted clothing mesh to a body's skeleton (src/clothing_fitter.js) -- no DOM, so it runs (and is
// tested) in Node too: frontend/tests/clothing_weights.test.mjs.
//
// weighClothing(base, clothMeshes, {k, iters}) -> [BufferGeometry with position/normal (in the body's bind space),
//   uv, index, groups, skinIndex, skinWeight] -- one per clothing mesh.
//   base: {bodies: [SkinnedMesh], skeleton, body (the main SkinnedMesh), height}, posed as the clothing was fitted
//   clothMeshes: [{mesh, keys}] -- keys: a seam-weld key per vertex (weldKey), so split vertices share weights
//
// Each clothing vertex takes the skin weights of its k nearest body vertices (in the pose it was fitted in), blended
// by inverse squared distance; the weights are smoothed over the clothing's own surface (`iters` passes); the top four
// bones are kept. The vertex is then taken back into the body's bind space through its own blend of bone transforms,
// so bound to the body's skeleton with the body's bind matrix it renders exactly where it was fitted.

import * as THREE from "three";

export function weldKey(x, y, z, q) {
  return `${Math.round(x / q)},${Math.round(y / q)},${Math.round(z / q)}`;
}

// ── nearest body vertices ─────────────────────────────────────────────────────────────────────────────────────────────────────────
// A uniform grid over the body's vertices for nearest-neighbour lookups.
export class Grid {
  constructor(pts, cell) {
    this.pts = pts; this.cell = cell; this.map = new Map();
    for (let i = 0; i < pts.length / 3; i++) {
      const k = this.key(this.ix(pts[i * 3]), this.ix(pts[i * 3 + 1]), this.ix(pts[i * 3 + 2]));
      let a = this.map.get(k);
      if (!a) this.map.set(k, a = []);
      a.push(i);
    }
  }
  ix(v) { return Math.max(-500, Math.min(500, Math.floor(v / this.cell))); }
  key(x, y, z) { return (x + 512) * 1048576 + (y + 512) * 1024 + (z + 512); }
  knn(x, y, z, k) {
    const cx = this.ix(x), cy = this.ix(y), cz = this.ix(z);
    const best = [];                                     // [[d2, i]] sorted
    for (let r = 0; r < 120; r++) {
      for (let dx = -r; dx <= r; dx++) for (let dy = -r; dy <= r; dy++) for (let dz = -r; dz <= r; dz++) {
        if (Math.max(Math.abs(dx), Math.abs(dy), Math.abs(dz)) !== r) continue;
        const a = this.map.get(this.key(cx + dx, cy + dy, cz + dz));
        if (!a) continue;
        for (const i of a) {
          const ex = this.pts[i * 3] - x, ey = this.pts[i * 3 + 1] - y, ez = this.pts[i * 3 + 2] - z;
          const d2 = ex * ex + ey * ey + ez * ez;
          if (best.length < k || d2 < best[best.length - 1][0]) {
            best.push([d2, i]);
            best.sort((p, q) => p[0] - q[0]);
            if (best.length > k) best.pop();
          }
        }
      }
      if (best.length >= k && best[best.length - 1][0] <= (r * this.cell) ** 2) break;
    }
    return best;
  }
}

export function bodySamples(B) {
  const index = new Map(B.skeleton.bones.map((b, i) => [b.name, i]));
  const pts = [], inf = [];                            // inf: per sample [[bone, w], ...]
  const p = new THREE.Vector3();
  const seen = new Set(), q = (B.height || 1.75) * 1e-5;
  for (const m of B.bodies) {
    const g = m.geometry, si = g.attributes.skinIndex, sw = g.attributes.skinWeight;
    if (!si || !sw) continue;
    for (let i = 0; i < g.attributes.position.count; i++) {
      m.getVertexPosition(i, p);
      p.applyMatrix4(m.matrixWorld);
      const key = weldKey(p.x, p.y, p.z, q);
      if (seen.has(key)) continue;                     // a seam's split copies: one sample, or k counts it twice
      seen.add(key);
      const list = [];
      for (let j = 0; j < 4; j++) {
        const w = sw.getComponent(i, j);
        if (w <= 0) continue;
        const bi = index.get(m.skeleton.bones[si.getComponent(i, j)]?.name);
        if (bi !== undefined) list.push([bi, w]);
      }
      if (!list.length) continue;
      pts.push(p.x, p.y, p.z);
      inf.push(list);
    }
  }
  return { pts: new Float32Array(pts), inf };
}

export function weighClothing(B, clothMeshes, { k = 4, iters = 2 } = {}) {
  const nb = B.skeleton.bones.length;
  const { pts, inf } = bodySamples(B);
  if (!inf.length) throw new Error("the body has no skin weights");
  const grid = new Grid(pts, B.height / 60);
  const S_j = B.skeleton.bones.map((b, i) => new THREE.Matrix4().multiplyMatrices(b.matrixWorld, B.skeleton.boneInverses[i]));
  const bindInv = B.body.bindMatrix.clone().invert();
  const out = [];
  const p = new THREE.Vector3(), nrm = new THREE.Vector3();
  const M = new THREE.Matrix4(), Minv = new THREE.Matrix4(), N3 = new THREE.Matrix3(), nm = new THREE.Matrix3();
  for (const cm of clothMeshes) {
    const mesh = cm.mesh, g = mesh.geometry, n = g.attributes.position.count;
    mesh.updateMatrixWorld(true);
    const world = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      p.fromBufferAttribute(g.attributes.position, i).applyMatrix4(mesh.matrixWorld);
      world[i * 3] = p.x; world[i * 3 + 1] = p.y; world[i * 3 + 2] = p.z;
    }
    // nearest body vertices -> weights per bone
    const W = new Float32Array(n * nb);
    for (let i = 0; i < n; i++) {
      const near = grid.knn(world[i * 3], world[i * 3 + 1], world[i * 3 + 2], k);
      let sum = 0;
      for (const [d2, si] of near) {
        const w = 1 / (d2 + 1e-8);
        sum += w;
        for (const [bi, bw] of inf[si]) W[i * nb + bi] += w * bw;
      }
      if (sum > 0) for (let b = 0; b < nb; b++) W[i * nb + b] /= sum;
    }
    smoothWeights(W, nb, n, g, cm.keys || keysFor(g), iters);
    // top four
    const skinIndex = new Uint16Array(n * 4), skinWeight = new Float32Array(n * 4);
    for (let i = 0; i < n; i++) {
      const top = [];
      for (let b = 0; b < nb; b++) {
        const w = W[i * nb + b];
        if (w <= 1e-4) continue;
        if (top.length < 4) { top.push([w, b]); top.sort((x, y) => y[0] - x[0]); }
        else if (w > top[3][0]) { top[3] = [w, b]; top.sort((x, y) => y[0] - x[0]); }
      }
      const s = top.reduce((a, t) => a + t[0], 0) || 1;
      top.forEach(([w, b], j) => { skinIndex[i * 4 + j] = b; skinWeight[i * 4 + j] = w / s; });
      if (!top.length) skinWeight[i * 4] = 1;
    }
    // back into the body's bind space, through the vertex's own blend of bone transforms
    const geo = new THREE.BufferGeometry();
    const bindPos = new Float32Array(n * 3), bindNor = new Float32Array(n * 3);
    if (!g.attributes.normal) g.computeVertexNormals();
    nm.getNormalMatrix(mesh.matrixWorld);
    for (let i = 0; i < n; i++) {
      M.set(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0);
      for (let j = 0; j < 4; j++) {
        const w = skinWeight[i * 4 + j];
        if (!w) continue;
        const e = S_j[skinIndex[i * 4 + j]].elements, me = M.elements;
        for (let q = 0; q < 16; q++) me[q] += e[q] * w;
      }
      Minv.copy(M).invert().premultiply(bindInv);
      p.set(world[i * 3], world[i * 3 + 1], world[i * 3 + 2]).applyMatrix4(Minv);
      bindPos[i * 3] = p.x; bindPos[i * 3 + 1] = p.y; bindPos[i * 3 + 2] = p.z;
      N3.setFromMatrix4(Minv);
      nrm.fromBufferAttribute(g.attributes.normal, i).applyMatrix3(nm).applyMatrix3(N3).normalize();
      bindNor[i * 3] = nrm.x; bindNor[i * 3 + 1] = nrm.y; bindNor[i * 3 + 2] = nrm.z;
    }
    geo.setAttribute("position", new THREE.BufferAttribute(bindPos, 3));
    geo.setAttribute("normal", new THREE.BufferAttribute(bindNor, 3));
    if (g.attributes.uv) geo.setAttribute("uv", g.attributes.uv.clone());
    geo.setAttribute("skinIndex", new THREE.Uint16BufferAttribute(skinIndex, 4));
    geo.setAttribute("skinWeight", new THREE.BufferAttribute(skinWeight, 4));
    if (g.index) geo.setIndex(g.index.clone());
    for (const gr of g.groups) geo.addGroup(gr.start, gr.count, gr.materialIndex);
    out.push(geo);
  }
  return out;
}

function keysFor(g) {
  const pos = g.attributes.position;
  g.computeBoundingBox();
  const q = g.boundingBox.getSize(new THREE.Vector3()).length() * 1e-5 || 1e-6;
  return Array.from({ length: pos.count }, (_, i) => weldKey(pos.getX(i), pos.getY(i), pos.getZ(i), q));
}

// Seam-welded Laplacian smoothing: split vertices of one point share their weights, then each point moves halfway
// toward the average of its neighbours, `iters` times.
function smoothWeights(W, nb, n, g, keys, iters) {
  const id = new Map(), weld = new Int32Array(n);
  for (let i = 0; i < n; i++) {
    let w = id.get(keys[i]);
    if (w === undefined) id.set(keys[i], w = id.size);
    weld[i] = w;
  }
  const m = id.size;
  const P = new Float32Array(m * nb), cnt = new Float32Array(m);
  for (let i = 0; i < n; i++) { cnt[weld[i]]++; for (let b = 0; b < nb; b++) P[weld[i] * nb + b] += W[i * nb + b]; }
  for (let w = 0; w < m; w++) for (let b = 0; b < nb; b++) P[w * nb + b] /= cnt[w] || 1;
  if (iters > 0) {
    const nbrs = Array.from({ length: m }, () => new Set());
    const idx = g.index ? g.index.array : null;
    const tris = idx ? idx.length : n;
    for (let t = 0; t + 2 < tris; t += 3) {
      const a = weld[idx ? idx[t] : t], b = weld[idx ? idx[t + 1] : t + 1], c = weld[idx ? idx[t + 2] : t + 2];
      nbrs[a].add(b).add(c); nbrs[b].add(a).add(c); nbrs[c].add(a).add(b);
    }
    const lists = nbrs.map(s => [...s].filter((x, i, arr) => x >= 0));
    let cur = P, next = new Float32Array(m * nb);
    for (let it = 0; it < iters; it++) {
      for (let w = 0; w < m; w++) {
        const L = lists[w];
        for (let b = 0; b < nb; b++) {
          let s = 0;
          for (const o of L) s += cur[o * nb + b];
          next[w * nb + b] = L.length ? 0.5 * cur[w * nb + b] + 0.5 * s / L.length : cur[w * nb + b];
        }
      }
      [cur, next] = [next, cur];
    }
    P.set(cur);
  }
  for (let i = 0; i < n; i++) for (let b = 0; b < nb; b++) W[i * nb + b] = P[weld[i] * nb + b];
}

