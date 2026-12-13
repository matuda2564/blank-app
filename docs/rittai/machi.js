import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { WalkControls, startRecording, download } from './controls.js';
window.__boot = true; // ここまで来たら画面の部品は届いている(boot.js の見張りを止める)

const $ = id => document.getElementById(id);
const CREDIT = ['3D都市モデル(Project PLATEAU)新宿区(2025年度)(国土交通省)を加工して作成', '出典: 国土地理院(標高タイル・シームレス空中写真)を加工して作成'];
const toast = (msg, ms = 2600) => { const t = $('toast'); t.textContent = msg; t.style.display = 'block'; clearTimeout(toast._t); toast._t = setTimeout(() => t.style.display = 'none', ms); };

// ---------- 読み込み ----------
async function fetchProgress(url, onp) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(url + ' を読めませんでした(' + r.status + ')');
  const total = +r.headers.get('content-length') || 0;
  if (!r.body || !total) return new Uint8Array(await r.arrayBuffer());
  const reader = r.body.getReader(); const parts = []; let got = 0;
  for (;;) { const { done, value } = await reader.read(); if (done) break; parts.push(value); got += value.length; onp(got / total); }
  const out = new Uint8Array(got); let o = 0; for (const p of parts) { out.set(p, o); o += p.length; } return out;
}
async function gunzip(u8) {
  if (typeof DecompressionStream === 'undefined') throw new Error('このブラウザは古いため開けません。新しい Chrome か Safari で開いてください。');
  const ds = new Blob([u8]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Uint8Array(await new Response(ds).arrayBuffer());
}

// 読み込みの途中で何か起きたら、読み込み画面に理由を出す(固まったままにしない)
const showLoadError = () => { if (window.__ready) return; const t = $('loadText'); if (t && !t.textContent.startsWith('読み込めませんでした')) t.textContent = '読み込めませんでした: 街のデータが壊れているか、通信が途中で切れました。ページを開き直してください。'; };
addEventListener('error', e => showLoadError(e.message || 'エラー'));
addEventListener('unhandledrejection', e => showLoadError((e.reason && e.reason.message) || 'エラー'));

let D;
try {
  const gz = await fetchProgress('shinjuku.dat', p => { $('loadBar').style.width = (p * 80).toFixed(0) + '%'; });
  const buf = await gunzip(gz);
  const dv = new DataView(buf.buffer);
  const hl = dv.getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(buf.subarray(4, 4 + hl)));
  let o = 4 + hl;
  const nvA = head.nv + (head.nv % 2);
  const P16 = new Int16Array(buf.buffer, o, nvA * 3); o += nvA * 6;
  const B16 = new Uint16Array(buf.buffer, o, nvA); o += nvA * 2;
  const T = new Uint32Array(buf.buffer, o, head.nt * 3); o += head.nt * 12;
  const GN = head.ground.n;
  const H = new Int16Array(buf.buffer, o, GN * GN);
  // 中身の形を確かめる(壊れたデータで固まらないように)
  const okInt = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
  const g = head.ground || {};
  if (!okInt(head.nv, 3, 5e6) || !okInt(head.nt, 1, 1e7) || !okInt(head.nb, 1, 1e6) || !Array.isArray(head.bh) || head.bh.length !== head.nb || !Array.isArray(head.names)
      || !(g.half > 0 && g.half <= 5000) || !(g.step > 0) || !okInt(g.n, 2, 4000) || Math.abs((g.n - 1) * g.step - g.half * 2) > 1e-6 || !(head.q > 0) || !(g.q > 0)
      || buf.length !== o + GN * GN * 2) throw new Error('データの形が違います');
  for (let k = 0; k < T.length; k++) if (T[k] >= head.nv) throw new Error('データの形が違います');
  for (let k = 0; k < B16.length; k++) if (B16[k] >= head.nb) throw new Error('データの形が違います');
  D = { head, P16, B16, T, H, GN };
} catch (e) {
  $('loadText').textContent = '読み込めませんでした: ' + (/データの形|古いため/.test(e.message) ? e.message : '街のデータが壊れているか、通信が途中で切れました') + '。ページを開き直してください。';
  throw e;
}
$('loadBar').style.width = '85%';

// ---------- 画面 ----------
const canvas = $('view');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: false });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(65, innerWidth / innerHeight, 0.3, 8000);
addEventListener('resize', () => { renderer.setSize(innerWidth, innerHeight); camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); });

const { head, P16, B16, T, H, GN } = D;
const Q = head.q, G = head.ground;

// 地面の高さ(three の x, z → 高さ y)
function groundAt(x, z) {
  const e = x, n = -z;
  let fi = (e + G.half) / G.step, fj = (n + G.half) / G.step;
  fi = Math.max(0, Math.min(GN - 1.001, fi)); fj = Math.max(0, Math.min(GN - 1.001, fj));
  const i = Math.floor(fi), j = Math.floor(fj), u = fi - i, v = fj - j;
  const h = (a, b) => H[b * GN + a] * G.q;
  return (1 - u) * (1 - v) * h(i, j) + u * (1 - v) * h(i + 1, j) + (1 - u) * v * h(i, j + 1) + u * v * h(i + 1, j + 1);
}

// 建物
const bgeo = new THREE.BufferGeometry();
bgeo.setAttribute('position', new THREE.BufferAttribute(P16, 3));
bgeo.setIndex(new THREE.BufferAttribute(T, 1));
const bidAttr = new THREE.BufferAttribute(B16, 1);
// 高さで少しだけ色を変える(高いほど青み)
const colors = new Uint8Array(P16.length);
for (let i = 0; i < B16.length; i++) {
  const h = head.bh[B16[i]] || 0; const t = Math.min(1, h / 200);
  colors[i * 3] = 228 - t * 40; colors[i * 3 + 1] = 230 - t * 22; colors[i * 3 + 2] = 236;
}
bgeo.setAttribute('color', new THREE.BufferAttribute(colors, 3, true));
bgeo.computeBoundingSphere();
const bmatPhoto = new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true });
const bmatLine = new THREE.MeshBasicMaterial({ color: 0x05070c, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
const bmatNight = new THREE.MeshLambertMaterial({ color: 0x1c2333, flatShading: true, emissive: 0x0a0d16 });
const buildings = new THREE.Mesh(bgeo, bmatPhoto);
buildings.rotation.x = -Math.PI / 2;
buildings.scale.setScalar(Q);
buildings.frustumCulled = false;
scene.add(buildings);

// 地面(標高+航空写真)
const tgeo = new THREE.BufferGeometry();
{
  const pos = new Float32Array(GN * GN * 3), uv = new Float32Array(GN * GN * 2);
  for (let j = 0; j < GN; j++) for (let i = 0; i < GN; i++) {
    const k = j * GN + i, e = -G.half + i * G.step, n = -G.half + j * G.step;
    pos[k * 3] = e; pos[k * 3 + 1] = H[k] * G.q - 0.15; pos[k * 3 + 2] = -n;
    uv[k * 2] = i / (GN - 1); uv[k * 2 + 1] = j / (GN - 1);
  }
  const idx = new Uint32Array((GN - 1) * (GN - 1) * 6); let t = 0;
  for (let j = 0; j < GN - 1; j++) for (let i = 0; i < GN - 1; i++) {
    const a = j * GN + i, b = a + 1, c = a + GN, d = c + 1;
    idx[t++] = a; idx[t++] = b; idx[t++] = c; idx[t++] = b; idx[t++] = d; idx[t++] = c; // 上から見て表になる向き
  }
  tgeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  tgeo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  tgeo.setIndex(new THREE.BufferAttribute(idx, 1));
  tgeo.computeVertexNormals();
}
const photoTex = await new THREE.TextureLoader().loadAsync('shinjuku_photo.jpg').catch(() => null);
if (photoTex) { photoTex.colorSpace = THREE.SRGBColorSpace; photoTex.anisotropy = renderer.capabilities.getMaxAnisotropy(); }
const gmat = new THREE.MeshLambertMaterial({ map: photoTex, color: 0xffffff });
const ground = new THREE.Mesh(tgeo, gmat);
scene.add(ground);
$('loadBar').style.width = '95%';

// 光と空
const hemi = new THREE.HemisphereLight(0xdfe9ff, 0x6b6253, 1.6);
const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(-600, 900, 400);
scene.add(hemi, sun);

// 線画(必要になったときに作る)
let edges = null;
function buildEdges() {
  if (edges) return edges;
  const eg = new THREE.EdgesGeometry(bgeo, 25);
  const m = new THREE.LineBasicMaterial({ color: 0x9fe3ff, transparent: true, opacity: 0.75 });
  edges = new THREE.LineSegments(eg, m);
  edges.rotation.x = -Math.PI / 2; edges.scale.setScalar(Q); edges.frustumCulled = false;
  scene.add(edges);
  return edges;
}

// ---------- 壁(歩くときにぶつかる所)を 1m の升目に ----------
const OCC_N = Math.round(G.half * 2), occ = new Uint8Array(OCC_N * OCC_N);
{
  const p = P16;
  const mark = (e, n) => { const i = Math.floor(e + G.half), j = Math.floor(n + G.half); if (i >= 0 && j >= 0 && i < OCC_N && j < OCC_N) occ[j * OCC_N + i] = 1; };
  for (let t = 0; t < T.length; t += 3) {
    const a = T[t] * 3, b = T[t + 1] * 3, c = T[t + 2] * 3;
    const ax = p[a] * Q, ay = p[a + 1] * Q, az = p[a + 2] * Q, bx = p[b] * Q, by = p[b + 1] * Q, bz = p[b + 2] * Q, cx = p[c] * Q, cy = p[c + 1] * Q, cz = p[c + 2] * Q;
    const zmin = Math.min(az, bz, cz);
    const g = groundAt((ax + bx + cx) / 3, -(ay + by + cy) / 3);
    if (zmin > g + 2.2) continue;                 // 頭より上だけの部分(高架・ひさし)はくぐれる
    if (Math.max(az, bz, cz) < g + 0.4) continue;  // 地面すれすれの平らな所は歩ける
    const area2 = Math.abs((bx - ax) * (cy - ay) - (cx - ax) * (by - ay));
    const zr = Math.max(az, bz, cz) - zmin;
    if (zr < 0.5 && area2 > 0.5) continue;        // 平らな屋根
    for (const [x0, y0, x1, y1] of [[ax, ay, bx, by], [bx, by, cx, cy], [cx, cy, ax, ay]]) {
      const L = Math.hypot(x1 - x0, y1 - y0), n = Math.max(1, Math.ceil(L / 0.5));
      for (let s = 0; s <= n; s++) mark(x0 + (x1 - x0) * s / n, y0 + (y1 - y0) * s / n);
    }
  }
}
// 外とつながっている升目だけを「歩ける」にする(建物の中から始まらないように)
{
  const N = OCC_N, q = new Int32Array(N * N); let h = 0, t = 0;
  const push = k => { if (occ[k] === 0) { occ[k] = 2; q[t++] = k; } };
  for (let i = 0; i < N; i++) { push(i); push((N - 1) * N + i); push(i * N); push(i * N + N - 1); }
  while (h < t) { const k = q[h++], i = k % N, j = (k - i) / N; if (i > 0) push(k - 1); if (i < N - 1) push(k + 1); if (j > 0) push(k - N); if (j < N - 1) push(k + N); }
}
const blocked = (x, z) => { const i = Math.floor(x + G.half), j = Math.floor(-z + G.half); if (i < 0 || j < 0 || i >= OCC_N || j >= OCC_N) return true; return occ[j * OCC_N + i] !== 2; };
const LIM = G.half - 5;
function tryMove(x, z, nx, nz, fly) {
  nx = Math.max(-LIM, Math.min(LIM, nx)); nz = Math.max(-LIM, Math.min(LIM, nz));
  if (fly) return { x: nx, z: nz };
  const free = (px, pz) => !blocked(px, pz) && !blocked(px + Math.sign(px - x) * 0.35, pz) && !blocked(px, pz + Math.sign(pz - z) * 0.35);
  if (free(nx, nz)) return { x: nx, z: nz };
  if (free(nx, z)) return { x: nx, z };
  if (free(x, nz)) return { x, z: nz };
  return { x, z };
}
function nearestFree(x, z) {
  if (!blocked(x, z)) return [x, z];
  for (let r = 1; r < 60; r++) for (let a = 0; a < 16; a++) {
    const px = x + Math.cos(a / 16 * Math.PI * 2) * r, pz = z + Math.sin(a / 16 * Math.PI * 2) * r;
    if (!blocked(px, pz)) return [px, pz];
  }
  return [x, z];
}

// ---------- 行き先 ----------
const LAT0 = head.origin.lat, LON0 = head.origin.lon;
const ll = (lat, lon) => [ (lon - LON0) * 111320 * Math.cos(LAT0 * Math.PI / 180), -(lat - LAT0) * 110950 ]; // → three の x, z
const PLACES = [
  { n: '新宿駅 東口', p: ll(35.6913, 139.7013), look: [0, 0] },
  { n: '新宿駅 西口', p: ll(35.6905, 139.6985), look: [-700, 100] },
  { n: '南口・バスタ新宿', p: ll(35.6884, 139.7008), look: [0, -900] },
  { n: '都庁の前', p: ll(35.6894, 139.6922), look: [-760, 97] },
  { n: '歌舞伎町', p: ll(35.6951, 139.7016), look: [150, -900] },
  { n: '新宿三丁目', p: ll(35.6906, 139.7050), look: [0, 0] },
  { n: '新宿御苑', p: ll(35.6858, 139.7103), look: [700, 800] },
];
let placeIdx = 0;
for (const [i, pl] of PLACES.entries()) {
  const b = document.createElement('button'); b.textContent = pl.n; if (i === 0) b.classList.add('on');
  b.onclick = () => { placeIdx = i; [...$('places').children].forEach((c, k) => c.classList.toggle('on', k === i)); goPlace(); foldIfNarrow(); };
  $('places').appendChild(b);
}

// ---------- 操作 ----------
const walk = new WalkControls(camera, canvas, { tryMove, groundAt, eye: 1.6, speed: 4, runMul: 4, flyMul: 12 });
walk.attachJoystick($('joy'), $('joy').querySelector('i'));
$('runBtn').onclick = () => { walk.run = !walk.run; $('runBtn').classList.toggle('on', walk.run); };
const orbit = new OrbitControls(camera, canvas);
orbit.enableDamping = true; orbit.maxPolarAngle = Math.PI * 0.49; orbit.minDistance = 30; orbit.maxDistance = 3500; orbit.enabled = false;

let mode = 'walk', tourT = 0, tourCenter = new THREE.Vector3();
function goPlace() {
  const pl = PLACES[placeIdx]; const [x, z] = nearestFree(pl.p[0], pl.p[1]);
  // いちばん遠くまで見通せる向き(通りの方)を向く
  let yaw = 0, best = -1;
  for (let k = 0; k < 48; k++) {
    const a = k / 48 * Math.PI * 2, dx = -Math.sin(a), dz = -Math.cos(a); let d = 0;
    while (d < 400 && !blocked(x + dx * d, z + dz * d)) d += 1;
    if (d > best) { best = d; yaw = a; }
  }
  if (mode === 'walk' || mode === 'fly') { walk.place(x, z, yaw); walk.pitch = 0.12; }
  if (mode === 'sky') { orbit.target.set(x, groundAt(x, z), z); camera.position.set(x + 250, groundAt(x, z) + 420, z + 420); orbit.update(); }
  if (mode === 'tour') { tourCenter.set(x, groundAt(x, z), z); tourT = 0; }
  walk.pos.x = x; walk.pos.z = z;
}
function setMode(m) {
  mode = m;
  document.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === m));
  walk.enabled = (m === 'walk' || m === 'fly'); walk.fly = (m === 'fly'); if (m === 'fly') walk.flyH = 60;
  orbit.enabled = (m === 'sky');
  const showJoy = walk.enabled && matchMedia('(pointer:coarse)').matches;
  $('joy').style.display = $('joyLabel').style.display = showJoy ? 'block' : 'none';
  $('runBtn').style.display = showJoy && m === 'walk' ? 'block' : 'none';
  if (m === 'walk' || m === 'fly') { walk.place(walk.pos.x, walk.pos.z, walk.yaw); if (m === 'walk') { const [x, z] = nearestFree(walk.pos.x, walk.pos.z); walk.place(x, z, walk.yaw); } }
  if (m === 'sky') { const x = walk.pos.x, z = walk.pos.z; orbit.target.set(x, groundAt(x, z), z); camera.position.set(x + 250, groundAt(x, z) + 420, z + 420); camera.rotation.order = 'XYZ'; orbit.update(); }
  if (m === 'tour') { tourCenter.set(walk.pos.x, groundAt(walk.pos.x, walk.pos.z), walk.pos.z); tourT = 0; }
  showHelp();
}
document.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));

function showHelp() {
  const coarse = matchMedia('(pointer:coarse)').matches;
  const h = $('help'); h.textContent = '';
  const add = (t, d) => { const p = document.createElement('div'); const b = document.createElement('b'); b.textContent = t; p.append(b, ' ' + d); h.appendChild(p); };
  if (mode === 'walk' || mode === 'fly') {
    if (coarse) { add('進む:', '左下の丸を押したまま、行きたい方へずらす'); add('向きを変える:', '画面をなぞる'); }
    else { add('進む:', 'W A S D か ↑↓(Shift を押すと速い)'); add('向きを変える:', 'マウスで画面をドラッグ、または ← →'); }
    if (mode === 'fly') add('高さ:', coarse ? '空から見るに切り替えると全体が見えます' : 'E(またはスペース)で上がる・Q で下がる');
    add('建物の名前:', '建物を軽く押すと出ます');
  } else if (mode === 'sky') {
    add('回す:', coarse ? '1本指でなぞる' : 'マウスでドラッグ');
    add('近づく:', coarse ? '2本指で広げる' : 'ホイールを回す');
    add('ずらす:', coarse ? '2本指でなぞる' : '右ボタンでドラッグ');
  } else {
    add('自動で回ります。', '①で選んだ所のまわりを、空からぐるっと回ります。録画すると動画になります。');
  }
}

// ---------- 見た目 ----------
let look = 'photo';
function setLook(l) {
  look = l;
  document.querySelectorAll('[data-look]').forEach(b => b.classList.toggle('on', b.dataset.look === l));
  if (l === 'line') {
    toast('線画を作っています…(数秒)');
    setTimeout(() => {
      buildEdges(); edges.visible = true; edges.material.color.set(0x9fe3ff);
      buildings.material = bmatLine; gmat.color.set(0x2a3242); scene.background = new THREE.Color(0x03050a); scene.fog = new THREE.Fog(0x03050a, 300, 2600);
      hemi.intensity = 1.2; sun.intensity = 0.3;
    }, 30);
    return;
  }
  if (edges) edges.visible = false;
  if (l === 'photo') { buildings.material = bmatPhoto; gmat.color.set(0xffffff); scene.background = new THREE.Color(0xbfd8f2); scene.fog = new THREE.Fog(0xbfd8f2, 600, 3200); hemi.intensity = 1.6; sun.intensity = 1.6; }
  if (l === 'night') {
    buildEdges(); edges.visible = true; edges.material.color.set(0xffc46b);
    buildings.material = bmatNight; gmat.color.set(0x3a3f52); scene.background = new THREE.Color(0x070a14); scene.fog = new THREE.Fog(0x070a14, 200, 2400); hemi.intensity = 0.5; sun.intensity = 0.15;
  }
}
document.querySelectorAll('[data-look]').forEach(b => b.onclick = () => setLook(b.dataset.look));
setLook('photo');

// ---------- 名前の札 ----------
const LABEL_MAX = 10;
const labels = [];
for (let i = 0; i < LABEL_MAX; i++) { const d = document.createElement('div'); d.className = 'label'; d.style.display = 'none'; document.body.appendChild(d); labels.push(d); }
const named = head.names.map(n => ({ ...n, v: new THREE.Vector3(n.x, n.z + 4, -n.y) }));
const tmp = new THREE.Vector3();
function updateLabels() {
  const cam = camera.position, far = (mode === 'walk') ? 700 : 2500;
  const list = [];
  for (const n of named) {
    const d = cam.distanceTo(n.v); if (d > far) continue;
    tmp.copy(n.v).project(camera); if (tmp.z > 1 || tmp.x < -1.1 || tmp.x > 1.1 || tmp.y < -1.1 || tmp.y > 1.1) continue;
    list.push({ n, d, x: (tmp.x + 1) / 2 * innerWidth, y: (1 - tmp.y) / 2 * innerHeight });
  }
  list.sort((a, b) => (b.n.z - a.n.z) - (a.d - b.d) * 0.02);
  // 同じ名前(駅など、いくつかに分かれている建物)は1つだけ
  const seen = new Set();
  const uniq = []; for (const it of list.slice().sort((a, b) => a.d - b.d)) { if (seen.has(it.n.n)) continue; seen.add(it.n.n); uniq.push(it); }
  list.length = 0; list.push(...uniq.sort((a, b) => (b.n.z - a.n.z) - (a.d - b.d) * 0.02));
  for (let i = 0; i < LABEL_MAX; i++) {
    const L = labels[i], it = list[i];
    if (!it) { L.style.display = 'none'; continue; }
    if (L.textContent !== it.n.n) L.textContent = it.n.n;
    L.style.display = 'block'; L.style.transform = `translate(${it.x.toFixed(0)}px, ${it.y.toFixed(0)}px) translate(-50%, -100%)`;
  }
}

// 建物を押すと名前と高さ
const ray = new THREE.Raycaster(); let downAt = null;
canvas.addEventListener('pointerdown', e => { downAt = { x: e.clientX, y: e.clientY, t: performance.now() }; });
canvas.addEventListener('pointerup', e => {
  if (!downAt || Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 6 || performance.now() - downAt.t > 400) return;
  const m = new THREE.Vector2(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  ray.setFromCamera(m, camera);
  const hit = ray.intersectObject(buildings, false)[0];
  const box = $('info');
  if (!hit) { box.style.display = 'none'; return; }
  const b = B16[hit.face.a]; const nm = head.names.find(n => n.i === b);
  const h = head.bh[b];
  box.textContent = (nm ? nm.n + ' ・ ' : '名前の無い建物 ・ ') + '高さ 約' + Math.round(h) + 'm' + (nm && nm.f ? ' ・ ' + nm.f + '階建て' : '') + ' ・ ここから ' + Math.round(hit.distance) + 'm';
  box.style.display = 'block'; clearTimeout(box._t); box._t = setTimeout(() => box.style.display = 'none', 5000);
});

// ---------- 録画 ----------
let rec = null;
$('recBtn').onclick = async () => {
  if (!rec) {
    rec = startRecording(canvas, 30, CREDIT);
    if (!rec) { toast('この端末では録画できません。画面収録の機能を使ってください。', 4000); return; }
    $('recBtn').classList.add('on'); $('recBtn').textContent = '■ 録画を止めて保存';
    toast('録画中です。動かしてください。');
  } else {
    const r = rec; rec = null;
    $('recBtn').classList.remove('on'); $('recBtn').textContent = '● 録画をはじめる';
    const blob = await r.stop();
    download(blob, `shinjuku_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.${r.ext}`);
    toast('動画を保存しました(' + (blob.size / 1e6).toFixed(1) + 'MB)。動画の右下に出典が入っています。SNS などに載せるときは、説明文にも同じ出典を書いてください。', 7000);
  }
};

// ---------- たたむ ----------
$('fold').onclick = () => { const p = $('panel'); p.classList.toggle('folded'); $('fold').textContent = p.classList.contains('folded') ? 'メニュー' : 'たたむ'; };
// スマホでは、はじめはメニューを開いておき、行き先を選んだらたたむ
function foldIfNarrow() { if (innerWidth < 600 && !$('panel').classList.contains('folded')) { $('panel').classList.add('folded'); $('fold').textContent = 'メニュー'; toast('見方や見た目は、左上の「メニュー」から変えられます'); } }

// ---------- 動かす ----------
goPlace(); setMode('walk');
const clock = new THREE.Clock();
function frame() {
  const dt = clock.getDelta();
  if (mode === 'walk' || mode === 'fly') walk.update(dt);
  else if (mode === 'sky') orbit.update();
  else if (mode === 'tour') {
    tourT += dt;
    const a = tourT * 0.12, r = 520 - Math.min(200, tourT * 6), hgt = 330 - Math.min(150, tourT * 4);
    camera.position.set(tourCenter.x + Math.cos(a) * r, tourCenter.y + hgt, tourCenter.z + Math.sin(a) * r);
    camera.lookAt(tourCenter.x, tourCenter.y + 40, tourCenter.z);
  }
  updateLabels();
  renderer.render(scene, camera);
  if (rec) rec.frame();
  requestAnimationFrame(frame);
}
$('loadBar').style.width = '100%';
$('loading').style.display = 'none';
window.__ready = true;
requestAnimationFrame(frame);
