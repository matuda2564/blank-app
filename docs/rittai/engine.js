// まちデータ v2 から街を組み立てる仕組み(どの街でも同じ)。
// 本物の街(PLATEAU から作ったデータ)も、漫画の地図から作ったデータも、同じ形で受け取る。
// データに無い所(窓・入口・お店・夜の明かり・木・人・車)は、決まりで「予想して」作る。
import * as THREE from 'three';

// ---------- 読み込み ----------
export function parseMachi(buf) {
  const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const hl = dv.getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(buf.subarray(4, 4 + hl)));
  if (head.format !== 'machi' || head.v !== 2) throw new Error('データの形が違います');
  const base = 4 + hl;
  const T = { Int16Array, Uint16Array, Uint32Array, Uint8Array, Float32Array };
  const arr = {};
  for (const [name, b] of Object.entries(head.blobs || {})) {
    const C = T[b.t]; if (!C) throw new Error('データの形が違います');
    if (!Number.isInteger(b.o) || !Number.isInteger(b.n) || b.o < 0 || b.n < 0 || base + b.o + b.n * C.BYTES_PER_ELEMENT > buf.length) throw new Error('データの形が違います');
    const off = buf.byteOffset + base + b.o;
    arr[name] = off % C.BYTES_PER_ELEMENT === 0 ? new C(buf.buffer, off, b.n) : new C(buf.slice(base + b.o, base + b.o + b.n * C.BYTES_PER_ELEMENT).buffer);
  }
  validate(head, arr);
  return { head, arr };
}
function validate(h, a) {
  const bad = () => { throw new Error('データの形が違います'); };
  const B = h.buildings || bad();
  if (!(h.q > 0) || !h.ground || !(h.ground.half > 0 && h.ground.half <= 10000) || !Number.isInteger(h.ground.n) || h.ground.n < 2 || h.ground.n > 5000) bad();
  if (!a.ground || a.ground.length !== h.ground.n * h.ground.n) bad();
  if (!h.grid || !a.grid || a.grid.length !== h.grid.n * h.grid.n || !a.walkz || a.walkz.length !== a.grid.length) bad();
  for (const k of ['h', 'base', 'use', 'floors']) if (!Array.isArray(B[k]) || B[k].length !== B.n) bad();
  if (!Array.isArray(B.names)) bad();
  if (a.bpos) { const nv = a.bpos.length / 3; if (!a.bbid || a.bbid.length !== nv || !a.bidx) bad(); for (let i = 0; i < a.bidx.length; i++) if (a.bidx[i] >= nv) bad(); for (let i = 0; i < a.bbid.length; i++) if (a.bbid[i] >= B.n) bad(); }
  if (a.rpos && (!a.rcls || a.rcls.length * 3 !== a.rpos.length)) bad();
  if (a.fpos && (!a.fcls || a.fcls.length * 3 !== a.fpos.length)) bad();
  const R = h.roads || { nodes: [], edges: [] };
  for (const e of R.edges || []) if (!Array.isArray(e) || !(e[0] < R.nodes.length) || !(e[1] < R.nodes.length) || !Array.isArray(e[2]) || e[2].length < 2) bad();
  // 座標は地面の範囲の中だけ(極端な値で道の線を作り続けないように)
  const lim = h.ground.half * 1.2, okP = p => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]) && Math.abs(p[0]) <= lim && Math.abs(p[1]) <= lim;
  for (const e of R.edges || []) for (const p of e[2]) if (!okP(p)) bad();
  if (h.credit !== undefined && (!Array.isArray(h.credit) || h.credit.some(c => typeof c !== 'string'))) bad();
  for (const k of ['light', 'signal', 'sign', 'subway', 'bus']) { const L = (h.props || {})[k]; if (L !== undefined && (!Array.isArray(L) || L.some(p => !okP(p)))) bad(); }
  const okZ = v => v === undefined || (Number.isFinite(v) && Math.abs(v) < 5000);
  if (h.trees !== undefined && (!Array.isArray(h.trees) || h.trees.some(p => !okP(p) || !okZ(p[2]) || !okZ(p[3])))) bad();
  if (h.places !== undefined && (!Array.isArray(h.places) || h.places.some(p => !p || typeof p.n !== 'string' || !okP([p.x, p.y])))) bad();
}

// ---------- 高さと升目 ----------
export function makeTerrain(D) {
  const G = D.head.ground, H = D.arr.ground, GN = G.n;
  const groundAt = (x, z) => { // three の x, z
    let fi = (x + G.half) / G.step, fj = (-z + G.half) / G.step;
    fi = Math.max(0, Math.min(GN - 1.001, fi)); fj = Math.max(0, Math.min(GN - 1.001, fj));
    const i = Math.floor(fi), j = Math.floor(fj), u = fi - i, v = fj - j, h = (a, b) => H[b * GN + a] * G.q;
    return (1 - u) * (1 - v) * h(i, j) + u * (1 - v) * h(i + 1, j) + (1 - u) * v * h(i, j + 1) + u * v * h(i + 1, j + 1);
  };
  const g = D.head.grid, N = g.n, grid = D.arr.grid, wz = D.arr.walkz;
  const cellOf = (x, z) => { const i = Math.floor((x + g.half) / g.cell), j = Math.floor((-z + g.half) / g.cell); return (i < 0 || j < 0 || i >= N || j >= N) ? -1 : j * N + i; };
  const kindAt = (x, z) => { const k = cellOf(x, z); return k < 0 ? 255 : grid[k]; };
  const walkAt = (x, z) => { const k = cellOf(x, z); return k < 0 ? groundAt(x, z) : wz[k] * 0.1; };
  return { groundAt, kindAt, walkAt, cellOf, N, half: g.half, cell: g.cell };
}

// ---------- 地面 ----------
export async function buildGround(D, renderer) {
  const G = D.head.ground, H = D.arr.ground, GN = G.n;
  const pos = new Float32Array(GN * GN * 3), uv = new Float32Array(GN * GN * 2);
  for (let j = 0; j < GN; j++) for (let i = 0; i < GN; i++) {
    const k = j * GN + i; pos[k * 3] = -G.half + i * G.step; pos[k * 3 + 1] = H[k] * G.q - 0.2; pos[k * 3 + 2] = -(-G.half + j * G.step);
    uv[k * 2] = i / (GN - 1); uv[k * 2 + 1] = j / (GN - 1);
  }
  const idx = new Uint32Array((GN - 1) * (GN - 1) * 6); let t = 0;
  for (let j = 0; j < GN - 1; j++) for (let i = 0; i < GN - 1; i++) { const a = j * GN + i, b = a + 1, c = a + GN, d = c + 1; idx[t++] = a; idx[t++] = b; idx[t++] = c; idx[t++] = b; idx[t++] = d; idx[t++] = c; }
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(pos, 3)); geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); geo.setIndex(new THREE.BufferAttribute(idx, 1)); geo.computeVertexNormals();
  let tex = null;
  if (G.image) { tex = await new THREE.TextureLoader().loadAsync(G.image).catch(() => null); if (tex) { tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = renderer.capabilities.getMaxAnisotropy(); } }
  const mat = new THREE.MeshStandardMaterial({ map: tex, color: tex ? 0xd8d8d8 : 0x8a8f86, roughness: 1, envMapIntensity: 0.4 });
  const m = new THREE.Mesh(geo, mat); m.receiveShadow = true; return m;
}

// ---------- 建物(形があれば形、無ければ足元の形から立ち上げる) ----------
// 予想の決まり: 用途ごとに 階の高さ・窓の幅・色・1階のお店・入口 を決める(シェーダーで描く)
export function buildBuildings(D) {
  const B = D.head.buildings, q = D.head.q;
  let pos, bid, idx;
  if (D.arr.bpos) { pos = D.arr.bpos; bid = D.arr.bbid; idx = D.arr.bidx; }
  else { const e = extrudeFootprints(B); pos = e.pos; bid = e.bid; idx = e.idx; }
  const nv = bid.length, aBld = new Float32Array(nv * 4);
  for (let i = 0; i < nv; i++) {
    const b = bid[i]; aBld[i * 4] = B.base[b]; aBld[i * 4 + 1] = B.h[b]; aBld[i * 4 + 2] = B.use[b] || 0; aBld[i * 4 + 3] = (b * 0.61803398875) % 1;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('aBld', new THREE.BufferAttribute(aBld, 4));
  geo.setIndex(new THREE.BufferAttribute(idx, 1));
  geo.computeBoundingSphere();
  const mat = facadeMaterial(D.arr.bpos ? q : 1);
  const mesh = new THREE.Mesh(geo, mat);
  mesh.rotation.x = -Math.PI / 2; mesh.scale.setScalar(D.arr.bpos ? q : 1);
  mesh.castShadow = true; mesh.receiveShadow = true; mesh.frustumCulled = false;
  mesh.userData.bid = bid;
  return mesh;
}

// 足元の形(多角形)から立ち上げる(漫画の地図など、形の無いデータ用)。座標は m(東・北・上)
export function extrudeFootprints(B) {
  const P = [], I = [], BI = [];
  (B.footprints || []).forEach((poly, b) => {
    if (!Array.isArray(poly) || poly.length < 3) return;
    const z0 = B.base[b] || 0, z1 = z0 + (B.h[b] || 6), v0 = BI.length;
    const pts = poly.map(([x, y]) => new THREE.Vector2(x, y));
    if (THREE.ShapeUtils.isClockWise(pts)) pts.reverse();
    const n = pts.length;
    for (let k = 0; k < n; k++) { const a = pts[k], c = pts[(k + 1) % n]; const s = BI.length; P.push(a.x, a.y, z0, c.x, c.y, z0, c.x, c.y, z1, a.x, a.y, z1); BI.push(b, b, b, b); I.push(s, s + 1, s + 2, s, s + 2, s + 3); }
    const s = BI.length; for (const p of pts) { P.push(p.x, p.y, z1); BI.push(b); }
    for (const t of THREE.ShapeUtils.triangulateShape(pts, [])) I.push(s + t[0], s + t[1], s + t[2]);
    void v0;
  });
  return { pos: new Float32Array(P), bid: new Uint16Array(BI), idx: new Uint32Array(I) };
}

const FACADE_GLSL = /* glsl */`
uniform float uNight; uniform float uQ;
varying vec4 vBld; varying vec3 vLoc;
float hsh(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
vec3 pal(float u, float s){
  // 用途ごとの外壁の色(予想)
  if (u < 0.5) { u = 3.0; }
  int k = int(floor(s * 4.0));
  if (u < 1.5 || (u > 5.5 && u < 7.5)) { // 事務所・役所・ホテル
    if (k == 0) return vec3(0.70,0.71,0.72); if (k == 1) return vec3(0.38,0.40,0.43); if (k == 2) return vec3(0.68,0.64,0.57); return vec3(0.52,0.56,0.60);
  } else if (u < 2.5) { // お店
    if (k == 0) return vec3(0.86,0.85,0.83); if (k == 1) return vec3(0.80,0.74,0.64); if (k == 2) return vec3(0.55,0.40,0.31); return vec3(0.28,0.28,0.30);
  } else if (u < 3.5) { // マンション
    if (k == 0) return vec3(0.88,0.86,0.82); if (k == 1) return vec3(0.78,0.71,0.60); if (k == 2) return vec3(0.58,0.44,0.34); return vec3(0.66,0.66,0.64);
  } else if (u < 5.5) { // 家・お店つきの家
    if (k == 0) return vec3(0.86,0.82,0.72); if (k == 1) return vec3(0.70,0.62,0.52); if (k == 2) return vec3(0.62,0.66,0.70); return vec3(0.90,0.89,0.86);
  }
  return vec3(0.62,0.63,0.62); // 倉庫・工場
}
`;

export function facadeMaterial(q) {
  const mat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.85, metalness: 0.0, flatShading: true, envMapIntensity: 0.35 }); // 面の向きは画素ごとに求める(データに法線が無いため)
  mat.userData.uniforms = { uNight: { value: 0 }, uQ: { value: q } };
  mat.onBeforeCompile = sh => {
    Object.assign(sh.uniforms, mat.userData.uniforms);
    sh.vertexShader = 'attribute vec4 aBld;\nuniform float uQ;\nvarying vec4 vBld;\nvarying vec3 vLoc;\n' + sh.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvLoc = position * uQ; vBld = aBld;');
    sh.fragmentShader = FACADE_GLSL + sh.fragmentShader
      .replace('#include <color_fragment>', `#include <color_fragment>
        vec3 nL = normalize(cross(dFdx(vLoc), dFdy(vLoc)));
        float use = vBld.z < 0.5 ? (vBld.y > 14.0 ? 1.0 : 3.0) : vBld.z;
        float seed = vBld.w, hh = vLoc.z - vBld.x, bh = vBld.y;
        vec3 wall = pal(use, seed) * 0.78;
        float glassAmt = 0.0; vec3 emis = vec3(0.0);
        float isWall = 1.0 - step(0.55, abs(nL.z));
        if (isWall > 0.5) {
          vec2 t2 = normalize(vec2(-nL.y, nL.x));
          float along = dot(vLoc.xy, t2);
          bool office = use < 1.5 || (use > 5.5 && use < 7.5);
          bool shop = use > 1.5 && use < 2.5;
          bool mixedShop = use > 4.5 && use < 5.5;
          bool home = use > 2.5 && use < 5.5;
          bool tower = office && bh > 45.0;
          float fh = office ? 3.8 : (shop ? 4.2 : (home ? 2.95 : 4.5));
          float bay = tower ? 1.6 : (office ? 2.2 : (shop ? 3.2 : (use > 3.5 && use < 4.5 ? 2.7 : 3.4)));
          float fl = floor(hh / fh), fv = fract(hh / fh);
          float bi = floor(along / bay), bu = fract(along / bay);
          float ground = (shop || mixedShop || (office && bh > 10.0)) ? 4.5 : 0.0;
          if (hh < ground) {
            // 1階: お店の大きなガラスと入口、上に看板の帯
            float door = step(hsh(vec2(bi, seed * 91.0)), 0.22);
            float frame = step(0.06, bu) * step(bu, 0.94);
            if (hh > 0.35 && hh < 3.1 && frame > 0.5) { glassAmt = door > 0.5 ? 0.6 : 0.85; if (door > 0.5 && bu > 0.3 && bu < 0.7) wall = vec3(0.10); }
            if (hh >= 3.2 && hh < 4.2 && (shop || mixedShop)) {
              float c = hsh(vec2(floor(along / (bay * 2.0)), seed * 17.0));
              vec3 sign = c < 0.2 ? vec3(0.85,0.12,0.1) : c < 0.4 ? vec3(0.95,0.75,0.1) : c < 0.6 ? vec3(0.1,0.35,0.75) : c < 0.8 ? vec3(0.12,0.55,0.25) : vec3(0.95);
              wall = sign; emis += sign * uNight * 0.6;
            }
            if (glassAmt > 0.0) emis += vec3(1.0, 0.85, 0.6) * uNight * 0.6 * step(0.3, hsh(vec2(bi, seed)));
          } else if (hh > 0.6 && hh < bh - 0.8) {
            // 上の階: 窓
            vec2 x0 = tower ? vec2(0.04, 0.96) : vec2(0.16, 0.84);
            vec2 y0 = tower ? vec2(0.12, 0.92) : (home ? vec2(0.30, 0.82) : vec2(0.22, 0.86));
            float wx = step(x0.x, bu) * step(bu, x0.y), wy = step(y0.x, fv) * step(fv, y0.y);
            // 遠くでは窓の模様が細かすぎてちらつくので、平均の色へならす
            float fw = max(fwidth(along / bay), fwidth(hh / fh));
            float blur = smoothstep(0.08, 0.35, fw);
            float avgWin = (x0.y - x0.x) * (y0.y - y0.x);
            float win = mix(wx * wy, avgWin, blur);
            float lit = step(hsh(vec2(bi * 1.7 + fl, seed * 33.0 + fl)), home ? 0.3 : 0.22);
            lit = mix(lit, home ? 0.3 : 0.22, blur);
            glassAmt = win * (tower ? 0.95 : 0.8);
            emis += (home ? vec3(1.0, 0.7, 0.4) : vec3(0.95, 0.9, 0.8)) * lit * win * uNight * 0.3;
            if (home && fv < 0.18 && win < 0.5) wall = mix(wall, vec3(0.92), 0.5 * (1.0 - blur)); // ベランダの手すり
            if (fv < 0.05 && blur < 0.5) wall *= 0.88; // 階の境目
          } else if (hh <= 0.6) { wall *= 0.7; }
          wall *= 0.88 + 0.12 * hsh(vec2(floor(along / 7.0), floor(hh / 9.0) + seed * 10.0));
          vec3 glass = mix(vec3(0.07, 0.10, 0.13), vec3(0.24, 0.32, 0.40), hsh(vec2(bi, fl)) * 0.6);
          diffuseColor.rgb = mix(wall, glass, glassAmt);
        } else {
          // 屋根
          float n = hsh(floor(vLoc.xy * 0.5));
          diffuseColor.rgb = mix(vec3(0.55, 0.56, 0.56), vec3(0.42, 0.43, 0.44), n * 0.6) * (use > 3.5 && use < 5.5 ? vec3(0.85, 0.8, 0.78) : vec3(1.0));
        }
        float vGlass = glassAmt;
        vec3 vEmis = emis;
      `)
      .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\n roughnessFactor = mix(roughnessFactor, 0.12, vGlass);')
      .replace('#include <metalnessmap_fragment>', '#include <metalnessmap_fragment>\n metalnessFactor = mix(metalnessFactor, 0.7, vGlass);')
      .replace('#include <emissivemap_fragment>', '#include <emissivemap_fragment>\n totalEmissiveRadiance += vEmis;');
  };
  return mat;
}

// ---------- 道の面 ----------
export function buildRoads(D) {
  const q = D.head.q, p = D.arr.rpos, c = D.arr.rcls; if (!p) return null;
  const col = new Uint8Array(c.length * 3);
  const C = { 1: [168, 162, 150], 2: [58, 60, 64], 3: [66, 68, 72], 4: [96, 112, 90] };
  for (let i = 0; i < c.length; i++) { const v = C[c[i]] || C[1]; col[i * 3] = v[0]; col[i * 3 + 1] = v[1]; col[i * 3 + 2] = v[2]; }
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(p, 3)); geo.setAttribute('color', new THREE.BufferAttribute(col, 3, true));
  const cls = new Float32Array(c.length); for (let i = 0; i < c.length; i++) cls[i] = c[i]; geo.setAttribute('aCls', new THREE.BufferAttribute(cls, 1));
  const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.95, flatShading: true, envMapIntensity: 0.3, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  mat.onBeforeCompile = sh => {
    sh.vertexShader = 'attribute float aCls; varying float vCls; varying vec3 vL; uniform float uQ;\n' + sh.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\n vCls = aCls; vL = position * uQ;');
    sh.uniforms.uQ = { value: q };
    sh.fragmentShader = 'varying float vCls; varying vec3 vL;\nfloat hs(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233))) * 43758.5453); }\n' + sh.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
      if (vCls < 1.5) { // 歩道: 敷石の目地
        vec2 g = fract(vL.xy / 0.6); float j = step(0.06, g.x) * step(0.06, g.y);
        diffuseColor.rgb *= mix(0.82, 1.0, j) * (0.95 + 0.1 * hs(floor(vL.xy / 0.6)));
      } else { diffuseColor.rgb *= 0.9 + 0.2 * hs(floor(vL.xy * 3.0)); }`);
  };
  const m = new THREE.Mesh(geo, mat); m.rotation.x = -Math.PI / 2; m.scale.setScalar(q); m.position.y = 0.03; m.receiveShadow = true; m.frustumCulled = false;
  return m;
}

// 車線の白い破線(車の道すじから)
export function buildLaneMarks(D) {
  const E = (D.head.roads && D.head.roads.edges) || []; const P = [];
  for (const [, , s] of E) for (let k = 1; k < s.length; k++) {
    const [ax, ay, az] = s[k - 1], [bx, by, bz] = s[k]; const L = Math.hypot(bx - ax, by - ay); if (L < 0.5) continue;
    const dx = (bx - ax) / L, dy = (by - ay) / L, nx = -dy * 0.08, ny = dx * 0.08;
    for (let t = 0; t + 3 <= L; t += 8) {
      const x0 = ax + dx * t, y0 = ay + dy * t, x1 = ax + dx * (t + 3), y1 = ay + dy * (t + 3), z0 = (az ?? 0) + (bz - az) * t / L + 0.07, z1 = (az ?? 0) + (bz - az) * (t + 3) / L + 0.07;
      P.push(x0 + nx, z0, -(y0 + ny), x0 - nx, z0, -(y0 - ny), x1 + nx, z1, -(y1 + ny), x0 - nx, z0, -(y0 - ny), x1 - nx, z1, -(y1 - ny), x1 + nx, z1, -(y1 + ny));
    }
  }
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(P), 3));
  const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0xe8e8e0, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 })); m.frustumCulled = false; return m;
}

// ---------- 柵・アーケード・地下出入口・バス停などの形 ----------
export function buildFurniture(D) {
  const q = D.head.q, p = D.arr.fpos, c = D.arr.fcls; if (!p) return null;
  const C = { 1: [150, 152, 150], 2: [120, 125, 130], 3: [110, 110, 105], 4: [70, 95, 120], 5: [90, 110, 100], 6: [200, 70, 60] };
  const col = new Uint8Array(c.length * 3); for (let i = 0; i < c.length; i++) { const v = C[c[i]] || C[3]; col.set(v, i * 3); }
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(p, 3)); geo.setAttribute('color', new THREE.BufferAttribute(col, 3, true));
  const m = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.7, metalness: 0.2, flatShading: true, side: THREE.DoubleSide }));
  m.rotation.x = -Math.PI / 2; m.scale.setScalar(q); m.castShadow = true; m.frustumCulled = false; return m;
}

// ---------- 街灯・信号・標識・地下の入口の目印・木(たくさん並べる物) ----------
function inst(geo, mat, list, place) {
  const m = new THREE.InstancedMesh(geo, mat, Math.max(1, list.length)); const o = new THREE.Object3D();
  list.forEach((p, i) => { place(o, p, i); o.updateMatrix(); m.setMatrixAt(i, o.matrix); });
  m.count = list.length; m.frustumCulled = false; return m;
}
export function buildProps(D, T) {
  const P = D.head.props || {}, g = new THREE.Group();
  const toW = p => [p[0], p[2], -p[1]];
  // 街灯: 柱+腕+灯
  const lights = (P.light || []).filter(p => p[3] > 2.5 || true);
  const poleMat = new THREE.MeshStandardMaterial({ color: 0x5d6166, roughness: 0.6, metalness: 0.5 });
  const lampMat = new THREE.MeshStandardMaterial({ color: 0xf4f1e6, emissive: 0xffe2a8, emissiveIntensity: 0 });
  g.add(inst(new THREE.CylinderGeometry(0.07, 0.1, 1, 6).translate(0, 0.5, 0), poleMat, lights, (o, p) => { const [x, y, z] = toW(p); o.position.set(x, y, z); o.scale.set(1, Math.max(4, Math.min(12, p[3] || 8)), 1); }));
  const lamps = inst(new THREE.BoxGeometry(0.9, 0.18, 0.35), lampMat, lights, (o, p, i) => { const [x, y, z] = toW(p); o.position.set(x, y + Math.max(4, Math.min(12, p[3] || 8)), z); o.rotation.y = (i * 2.39) % 6.28; });
  g.add(lamps);
  // 夜の光のにじみ
  const glowPos = new Float32Array(lights.length * 3); lights.forEach((p, i) => { const [x, y, z] = toW(p); glowPos.set([x, y + Math.max(4, Math.min(12, p[3] || 8)) - 0.2, z], i * 3); });
  const gg = new THREE.BufferGeometry(); gg.setAttribute('position', new THREE.BufferAttribute(glowPos, 3));
  const glow = new THREE.Points(gg, new THREE.PointsMaterial({ size: 7, map: glowTexture(), color: 0xffd9a0, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0 }));
  glow.frustumCulled = false; g.add(glow);
  // 信号: 柱+箱+3つの灯(赤・黄・青を時間で切り替える)
  const sig = P.signal || [];
  g.add(inst(new THREE.CylinderGeometry(0.09, 0.11, 1, 6).translate(0, 0.5, 0), poleMat, sig, (o, p) => { const [x, y, z] = toW(p); o.position.set(x, y, z); o.scale.set(1, Math.max(3, Math.min(7, p[3] || 5)), 1); }));
  const boxGeo = new THREE.BoxGeometry(1.25, 0.42, 0.32);
  g.add(inst(boxGeo, new THREE.MeshStandardMaterial({ color: 0x2b2e33 }), sig, (o, p, i) => { const [x, y, z] = toW(p); o.position.set(x, y + Math.max(3, Math.min(7, p[3] || 5)) - 0.3, z); o.rotation.y = (i * 1.7) % 6.28; }));
  const bulbs = new THREE.InstancedMesh(new THREE.SphereGeometry(0.13, 8, 6), new THREE.MeshBasicMaterial({ color: 0xffffff }), Math.max(1, sig.length * 3));
  { const o = new THREE.Object3D(); sig.forEach((p, i) => { const [x, y, z] = toW(p), r = (i * 1.7) % 6.28, top = Math.max(3, Math.min(7, p[3] || 5)) - 0.3; for (let k = 0; k < 3; k++) { const off = (k - 1) * 0.4; o.position.set(x + Math.cos(r) * off - Math.sin(r) * 0.17, y + top, z - Math.sin(r) * off - Math.cos(r) * 0.17); o.updateMatrix(); bulbs.setMatrixAt(i * 3 + k, o.matrix); bulbs.setColorAt(i * 3 + k, new THREE.Color(0x222222)); } }); bulbs.count = sig.length * 3; bulbs.frustumCulled = false; }
  g.add(bulbs);
  // 標識: 柱+板
  const signs = P.sign || [];
  g.add(inst(new THREE.CylinderGeometry(0.04, 0.04, 1, 5).translate(0, 0.5, 0), poleMat, signs, (o, p) => { const [x, y, z] = toW(p); o.position.set(x, y, z); o.scale.set(1, Math.max(1.5, Math.min(4, p[3] || 2.5)), 1); }));
  const plate = inst(new THREE.CylinderGeometry(0.32, 0.32, 0.04, 14).rotateX(Math.PI / 2), new THREE.MeshStandardMaterial({ color: 0xffffff }), signs.filter(p => !p[4]), (o, p, i) => { const [x, y, z] = toW(p); o.position.set(x, y + Math.max(1.5, Math.min(4, p[3] || 2.5)) - 0.2, z); o.rotation.y = (i * 2.1) % 6.28; });
  signs.filter(p => !p[4]).forEach((p, i) => plate.setColorAt(i, new THREE.Color([0x1f5fbf, 0xd02a2a, 0x1f5fbf, 0xf2f2f2][i % 4])));
  g.add(plate);
  // 地下の入口の目印(青い柱)
  const sub = P.subway || [];
  g.add(inst(new THREE.BoxGeometry(0.5, 2.4, 0.5).translate(0, 1.2, 0), new THREE.MeshStandardMaterial({ color: 0x1d5fb8, emissive: 0x0b2b66, emissiveIntensity: 0.3 }), sub, (o, p) => { const [x, y, z] = toW(p); o.position.set(x, y, z); }));
  g.userData = { lampMat, glow, bulbs, nSig: sig.length };
  return g;
}
let _glow = null;
function glowTexture() {
  if (_glow) return _glow;
  const c = document.createElement('canvas'); c.width = c.height = 64; const x = c.getContext('2d');
  const gr = x.createRadialGradient(32, 32, 0, 32, 32, 32); gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.3, 'rgba(255,220,160,0.5)'); gr.addColorStop(1, 'rgba(255,200,120,0)');
  x.fillStyle = gr; x.fillRect(0, 0, 64, 64); _glow = new THREE.CanvasTexture(c); return _glow;
}
export function updateSignals(props, t) {
  const { bulbs, nSig } = props.userData; if (!nSig) return;
  const c = new THREE.Color();
  for (let i = 0; i < nSig; i++) {
    const ph = ((t + i * 7.3) % 40) / 40; // 40秒で1回り: 青→黄→赤
    const on = ph < 0.55 ? 2 : ph < 0.62 ? 1 : 0;
    for (let k = 0; k < 3; k++) { c.set(k === on ? [0xff2a2a, 0xffc21a, 0x19d17a][k] : 0x222222); bulbs.setColorAt(i * 3 + k, c); }
  }
  bulbs.instanceColor.needsUpdate = true;
}
export function buildTrees(D) {
  const T = D.head.trees || [], g = new THREE.Group();
  const trunk = inst(new THREE.CylinderGeometry(0.15, 0.22, 1, 5).translate(0, 0.5, 0), new THREE.MeshStandardMaterial({ color: 0x5a4636, roughness: 1 }), T, (o, p) => { o.position.set(p[0], p[2], -p[1]); o.scale.set(1, p[3] * 0.45, 1); });
  const crownGeo = new THREE.IcosahedronGeometry(1, 1);
  const crown = inst(crownGeo, new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.9, flatShading: true }), T, (o, p, i) => { const r = Math.max(1.4, p[3] * 0.28); o.position.set(p[0], p[2] + p[3] * 0.62, -p[1]); o.scale.set(r, r * 1.15, r); o.rotation.y = i; });
  const c = new THREE.Color(); T.forEach((p, i) => { c.setHSL(0.25 + ((i * 0.37) % 1) * 0.07, 0.5, 0.13 + ((i * 0.53) % 1) * 0.08); crown.setColorAt(i, c); });
  trunk.castShadow = crown.castShadow = true;
  g.add(trunk, crown); return g;
}

// ---------- 車(道すじの上を左側通行で走る) ----------
export class Traffic {
  constructor(D, scene, count = 140) {
    const R = D.head.roads || { nodes: [], edges: [] };
    this.edges = R.edges.map(([a, b, s]) => { const L = []; let acc = 0; L.push(0); for (let k = 1; k < s.length; k++) { acc += Math.hypot(s[k][0] - s[k - 1][0], s[k][1] - s[k - 1][1]); L.push(acc); } return { a, b, s, L, len: acc }; });
    this.adj = new Map(); this.edges.forEach((e, i) => { for (const n of [e.a, e.b]) { if (!this.adj.has(n)) this.adj.set(n, []); this.adj.get(n).push(i); } });
    this.n = this.edges.length ? count : 0;
    const body = new THREE.BoxGeometry(1.75, 0.75, 4.3).translate(0, 0.62, 0);
    const cab = new THREE.BoxGeometry(1.55, 0.6, 2.2).translate(0, 1.3, -0.2);
    const geo = mergeGeos([body, cab]);
    this.mesh = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ roughness: 0.35, metalness: 0.6 }), Math.max(1, this.n));
    this.mesh.castShadow = true; this.mesh.frustumCulled = false;
    const cols = [0xf2f2f2, 0x1c1c1c, 0x9aa0a6, 0x2f4f86, 0xb12a2a, 0x2a2a2a, 0xe7e1d0, 0x3c6e47];
    this.cars = [];
    for (let i = 0; i < this.n; i++) { this.mesh.setColorAt(i, new THREE.Color(cols[i % cols.length])); this.cars.push(this._spawn(null)); }
    this.lights = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ size: 2.2, map: glowTexture(), color: 0xfff1cc, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0 }));
    this.lightPos = new Float32Array(Math.max(1, this.n) * 2 * 3); this.lights.geometry.setAttribute('position', new THREE.BufferAttribute(this.lightPos, 3)); this.lights.frustumCulled = false;
    scene.add(this.mesh, this.lights); this.o = new THREE.Object3D();
  }
  _spawn(near) {
    let ei = Math.floor(Math.random() * this.edges.length);
    if (near) { for (let t = 0; t < 80; t++) { const k = Math.floor(Math.random() * this.edges.length), p = this.edges[k].s[0]; const d = Math.hypot(p[0] - near.x, -p[1] - near.z); if (d < 320 && d > 15) { ei = k; break; } } }
    const e = this.edges[ei];
    return { e: ei, dir: Math.random() < 0.5 ? 1 : -1, d: Math.random() * e.len, v: 0, vmax: 8 + Math.random() * 6 };
  }
  _pt(e, d, dir) {
    const E = this.edges[e], dd = dir > 0 ? d : E.len - d; let k = 1; while (k < E.L.length - 1 && E.L[k] < dd) k++;
    const a = E.s[k - 1], b = E.s[k], f = (dd - E.L[k - 1]) / Math.max(1e-6, E.L[k] - E.L[k - 1]);
    let dx = b[0] - a[0], dy = b[1] - a[1]; const L = Math.hypot(dx, dy) || 1; dx /= L; dy /= L; if (dir < 0) { dx = -dx; dy = -dy; }
    return { x: a[0] + (b[0] - a[0]) * f, y: a[1] + (b[1] - a[1]) * f, z: (a[2] ?? 0) + ((b[2] ?? 0) - (a[2] ?? 0)) * f, dx, dy };
  }
  update(dt, cam, night) {
    if (!this.n) return;
    // はじめの1回と、遠くへ飛んだときは、見ている所のまわりに車を置き直す
    if (!this.at || Math.hypot(cam.x - this.at.x, cam.z - this.at.z) > 400) { this.at = { x: cam.x, z: cam.z }; for (const c of this.cars) Object.assign(c, this._spawn(cam)); }
    const byEdge = new Map(); this.cars.forEach((c, i) => { const k = c.e * 2 + (c.dir > 0 ? 1 : 0); if (!byEdge.has(k)) byEdge.set(k, []); byEdge.get(k).push(i); });
    for (let i = 0; i < this.n; i++) {
      const c = this.cars[i], E = this.edges[c.e];
      // 前の車との間をあける
      let gap = 1e9; for (const j of byEdge.get(c.e * 2 + (c.dir > 0 ? 1 : 0)) || []) { if (j === i) continue; const g = this.cars[j].d - c.d; if (g > 0 && g < gap) gap = g; }
      const target = gap < 9 ? 0 : gap < 20 ? c.vmax * 0.4 : c.vmax;
      c.v += Math.max(-8 * dt, Math.min(3 * dt, target - c.v));
      c.d += c.v * dt;
      if (c.d >= E.len) {
        const node = c.dir > 0 ? E.b : E.a, opts = (this.adj.get(node) || []).filter(k => k !== c.e);
        const next = opts.length ? opts[Math.floor(Math.random() * opts.length)] : c.e;
        const NE = this.edges[next]; c.dir = NE.a === node ? 1 : -1; if (next === c.e) c.dir = -c.dir; c.e = next; c.d = 0;
      }
      let p = this._pt(c.e, c.d, c.dir);
      if (Math.hypot(p.x - cam.x, -p.y - cam.z) > 420) { Object.assign(c, this._spawn(cam)); p = this._pt(c.e, c.d, c.dir); }
      const lx = p.x - p.dy * 1.7, ly = p.y + p.dx * 1.7; // 左側を走る
      this.o.position.set(lx, p.z + 0.02, -ly); this.o.rotation.set(0, Math.atan2(-p.dx, p.dy), 0); /* 車の前(-z)を進む向きへ */ this.o.updateMatrix(); this.mesh.setMatrixAt(i, this.o.matrix);
      this.lightPos.set([lx + p.dx * 2.3 - p.dy * 0.6, p.z + 0.7, -(ly + p.dy * 2.3 + p.dx * 0.6), lx + p.dx * 2.3 + p.dy * 0.6, p.z + 0.7, -(ly + p.dy * 2.3 - p.dx * 0.6)], i * 6);
    }
    this.mesh.instanceMatrix.needsUpdate = true;
    this.lights.geometry.attributes.position.needsUpdate = true; this.lights.material.opacity = night;
  }
}

// ---------- 人(歩道・広場を歩く) ----------
export class Crowd {
  constructor(T, scene, count = 260) {
    this.T = T; this.n = count;
    const body = new THREE.CylinderGeometry(0.2, 0.17, 0.75, 7).translate(0, 1.12, 0);
    const legs = new THREE.CylinderGeometry(0.16, 0.12, 0.75, 6).translate(0, 0.38, 0);
    const head = new THREE.SphereGeometry(0.13, 8, 6).translate(0, 1.66, 0);
    this.mesh = new THREE.InstancedMesh(mergeGeos([body, legs, head]), new THREE.MeshStandardMaterial({ roughness: 0.9 }), count);
    this.mesh.castShadow = true; this.mesh.frustumCulled = false;
    const cols = [0x1d2533, 0x3b3b3b, 0xe9e4da, 0x6c2b2b, 0x2a4f7a, 0x8a7a64, 0x4a5d3a, 0xc9b38f, 0x111111];
    this.p = []; for (let i = 0; i < count; i++) { this.mesh.setColorAt(i, new THREE.Color(cols[(i * 7) % cols.length])); this.p.push({ x: 0, z: 0, h: Math.random() * 6.28, v: 1.1 + Math.random() * 0.5, ph: Math.random() * 6, ok: false }); }
    scene.add(this.mesh); this.o = new THREE.Object3D();
  }
  walkable(x, z) { const k = this.T.kindAt(x, z); return k === 1 || k === 3 || k === 0 || k === 8; }
  _place(p, cam) { for (let t = 0; t < 40; t++) { const a = Math.random() * 6.28, r = 15 + Math.random() * 220, x = cam.x + Math.cos(a) * r, z = cam.z + Math.sin(a) * r; if (this.T.kindAt(x, z) === 1) { p.x = x; p.z = z; p.ok = true; return; } } p.ok = false; }
  update(dt, cam) {
    for (let i = 0; i < this.n; i++) {
      const p = this.p[i];
      if (!p.ok || Math.hypot(p.x - cam.x, p.z - cam.z) > 260) this._place(p, cam);
      if (!p.ok) { this.o.position.set(0, -999, 0); this.o.updateMatrix(); this.mesh.setMatrixAt(i, this.o.matrix); continue; }
      const nx = p.x + Math.sin(p.h) * p.v * dt, nz = p.z + Math.cos(p.h) * p.v * dt;
      const ahead = this.walkable(p.x + Math.sin(p.h) * 1.2, p.z + Math.cos(p.h) * 1.2);
      if (ahead && this.walkable(nx, nz)) { p.x = nx; p.z = nz; if (Math.random() < 0.004) p.h += (Math.random() - 0.5) * 1.2; }
      else p.h += (Math.random() < 0.5 ? 1 : -1) * (0.6 + Math.random() * 1.6);
      p.ph += dt * p.v * 5;
      const y = this.T.walkAt(p.x, p.z) + Math.abs(Math.sin(p.ph)) * 0.04;
      this.o.position.set(p.x, y, p.z); this.o.rotation.set(0, p.h, Math.sin(p.ph) * 0.04); this.o.updateMatrix(); this.mesh.setMatrixAt(i, this.o.matrix);
    }
    this.mesh.instanceMatrix.needsUpdate = true;
  }
}

export function mergeGeos(list) {
  const P = [], N = [], I = []; let off = 0;
  for (const g0 of list) { const g = g0.index ? g0 : g0; const p = g.attributes.position, n = g.attributes.normal; for (let i = 0; i < p.count; i++) { P.push(p.getX(i), p.getY(i), p.getZ(i)); N.push(n.getX(i), n.getY(i), n.getZ(i)); } const ix = g.index ? g.index.array : Array.from({ length: p.count }, (_, i) => i); for (const k of ix) I.push(k + off); off += p.count; }
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.Float32BufferAttribute(P, 3)); geo.setAttribute('normal', new THREE.Float32BufferAttribute(N, 3)); geo.setIndex(I); return geo;
}

// ---------- 空と時間 ----------
export function makeSky(scene) {
  const geo = new THREE.SphereGeometry(4000, 32, 16);
  const mat = new THREE.ShaderMaterial({ side: THREE.BackSide, depthWrite: false, fog: false, uniforms: { top: { value: new THREE.Color() }, bottom: { value: new THREE.Color() }, sunDir: { value: new THREE.Vector3(0, 1, 0) }, sunCol: { value: new THREE.Color() } },
    vertexShader: 'varying vec3 vW; void main(){ vW = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
    fragmentShader: 'uniform vec3 top; uniform vec3 bottom; uniform vec3 sunDir; uniform vec3 sunCol; varying vec3 vW; void main(){ float h = clamp(vW.y*1.6+0.15,0.0,1.0); vec3 c = mix(bottom, top, pow(h,0.8)); float s = max(dot(normalize(vW), normalize(sunDir)), 0.0); c += sunCol * (pow(s, 600.0)*2.0 + pow(s, 8.0)*0.25); gl_FragColor = vec4(c,1.0); }' });
  const sky = new THREE.Mesh(geo, mat); sky.renderOrder = -10; sky.frustumCulled = false; scene.add(sky); return sky;
}
// t: 0〜24 の時刻
export function setTime(t, env) {
  const { scene, sun, hemi, sky, facade, props, traffic } = env;
  const a = (t - 6) / 12 * Math.PI; // 6時に日の出、18時に日の入り
  const el = Math.sin(a), ss = x => x * x * (3 - 2 * x), day = ss(Math.max(0, Math.min(1, el / 0.45))), night = 1 - ss(Math.max(0, Math.min(1, el * 4 + 0.6)));
  const dir = new THREE.Vector3(-Math.cos(a) * 0.8, Math.max(0.05, el), 0.45).normalize();
  sun.position.copy(dir).multiplyScalar(600); env.sunDir = dir.clone();
  const warm = Math.max(0, 1 - Math.abs(el) * 2.6); // 朝夕の色
  sun.color.setRGB(1, 0.93 - warm * 0.38, 0.86 - warm * 0.6); sun.intensity = 0.4 + 1.6 * day;
  hemi.intensity = 0.12 + 0.7 * day; hemi.color.setRGB(0.75 + 0.1 * day, 0.82 + 0.1 * day, 1); hemi.groundColor.setRGB(0.35 * day + 0.05, 0.33 * day + 0.05, 0.3 * day + 0.07);
  const top = new THREE.Color().setRGB(0.22, 0.45, 0.85).lerp(new THREE.Color(0.02, 0.03, 0.08), night).lerp(new THREE.Color(0.35, 0.35, 0.6), warm * 0.4);
  const bottom = new THREE.Color().setRGB(0.75, 0.84, 0.95).lerp(new THREE.Color(0.08, 0.08, 0.14), night).lerp(new THREE.Color(1.0, 0.6, 0.4), warm * 0.6);
  sky.material.uniforms.top.value.copy(top); sky.material.uniforms.bottom.value.copy(bottom); sky.material.uniforms.sunDir.value.copy(dir); sky.material.uniforms.sunCol.value.setRGB(1, 0.8, 0.6).multiplyScalar(day);
  scene.fog.color.copy(bottom); scene.background = bottom;
  facade.userData.uniforms.uNight.value = night;
  if (props) { props.userData.lampMat.emissiveIntensity = night * 2.2; props.userData.glow.material.opacity = night * 0.85; }
  env.night = night; void traffic;
  return night;
}
