import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { WalkControls, startRecording, download } from './controls.js';
import { parseMachi, makeTerrain, buildGround, buildBuildings, buildRoads, buildLaneMarks, buildFurniture, buildProps, buildTrees, updateSignals, Traffic, Crowd, makeSky, setTime } from './engine.js';
window.__boot = true; // ここまで来たら画面の部品は届いている(boot.js の見張りを止める)

const $ = id => document.getElementById(id);
const toast = (msg, ms = 2600) => { const t = $('toast'); t.textContent = msg; t.style.display = 'block'; clearTimeout(toast._t); toast._t = setTimeout(() => t.style.display = 'none', ms); };
const DATA_URL = 'shinjuku.dat';
const coarse = matchMedia('(pointer:coarse)').matches;

// 読み込みの途中で何か起きたら、読み込み画面に理由を出す(固まったままにしない)
const showLoadError = () => { if (window.__ready) return; const t = $('loadText'); if (t && !t.textContent.startsWith('読み込めませんでした')) t.textContent = '読み込めませんでした: 街のデータが壊れているか、通信が途中で切れました。ページを開き直してください。'; };
addEventListener('error', showLoadError);
addEventListener('unhandledrejection', showLoadError);

async function fetchProgress(url, onp) {
  const r = await fetch(url);
  if (!r.ok) throw new Error('街のデータを読めませんでした(' + r.status + ')');
  const total = +r.headers.get('content-length') || 0;
  if (!r.body || !total) return new Uint8Array(await r.arrayBuffer());
  const reader = r.body.getReader(); const parts = []; let got = 0;
  for (;;) { const { done, value } = await reader.read(); if (done) break; parts.push(value); got += value.length; onp(got / total); }
  const out = new Uint8Array(got); let o = 0; for (const p of parts) { out.set(p, o); o += p.length; } return out;
}
async function gunzip(u8) {
  if (typeof DecompressionStream === 'undefined') throw new Error('このブラウザは古いため開けません。新しい Chrome か Safari で開いてください');
  try { const ds = new Blob([u8]).stream().pipeThrough(new DecompressionStream('gzip')); return new Uint8Array(await new Response(ds).arrayBuffer()); }
  catch (_) { throw new Error('データの形が違います'); }
}

let D;
try {
  const gz = await fetchProgress(DATA_URL, p => { $('loadBar').style.width = (p * 75).toFixed(0) + '%'; });
  D = parseMachi(await gunzip(gz));
} catch (e) {
  $('loadText').textContent = '読み込めませんでした: ' + (/データの形|古いため/.test(e.message) ? e.message : '街のデータが壊れているか、通信が途中で切れました') + '。ページを開き直してください。';
  throw e;
}
$('loadBar').style.width = '80%';
const CREDIT = D.head.credit || [];

// ---------- 画面 ----------
const canvas = $('view');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, coarse ? 1.5 : 2));
renderer.setSize(innerWidth, innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 0.72;
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
const scene = new THREE.Scene(); scene.fog = new THREE.Fog(0xbfd8f2, 250, 2200);
const camera = new THREE.PerspectiveCamera(65, innerWidth / innerHeight, 0.3, 9000);
addEventListener('resize', () => { renderer.setSize(innerWidth, innerHeight); camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); });

const T = makeTerrain(D);
const ground = await buildGround(D, renderer); scene.add(ground);
const buildings = buildBuildings(D); scene.add(buildings);
const roads = buildRoads(D); if (roads) scene.add(roads);
const lanes = buildLaneMarks(D); scene.add(lanes);
const furn = buildFurniture(D); if (furn) scene.add(furn);
const props = buildProps(D, T); scene.add(props);
const trees = buildTrees(D); scene.add(trees);
const sky = makeSky(scene);
const hemi = new THREE.HemisphereLight(0xdfe9ff, 0x6b6253, 1.2);
const sun = new THREE.DirectionalLight(0xffffff, 2.5);
sun.shadow.mapSize.set(2048, 2048); const sc = sun.shadow.camera; sc.left = -160; sc.right = 160; sc.top = 160; sc.bottom = -160; sc.near = 10; sc.far = 1600; sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.4;
scene.add(hemi, sun, sun.target);
const traffic = new Traffic(D, scene, coarse ? 80 : 160);
const crowd = new Crowd(T, scene, coarse ? 160 : 320);
$('loadBar').style.width = '92%';

// 空の色を、ガラスの映り込みにも使う
const pmrem = new THREE.PMREMGenerator(renderer);
const envScene = new THREE.Scene(); const envSky = makeSky(envScene);
const env = { scene, sun, hemi, sky, facade: buildings.material, props, traffic, night: 0 };
let envRT = null;
function applyTime(t) {
  setTime(t, env);
  setTime(t, { ...env, scene: envScene, sky: envSky, sun: new THREE.DirectionalLight(), hemi: new THREE.HemisphereLight(), props: null, facade: buildings.material });
  if (envRT) envRT.dispose(); envRT = pmrem.fromScene(envScene, 0.04); scene.environment = envRT.texture;
}
envScene.fog = new THREE.Fog(0, 1e5, 2e5); // setTime が fog の色を使うので置いておく(空には効かない)

// ---------- 建物ごとの中心と大きさ(届け先・名前の札に使う) ----------
const B = D.head.buildings, nB = B.n;
const bc = new Float32Array(nB * 6).fill(NaN); // minx, maxx, miny, maxy (東・北)
{
  const pos = buildings.geometry.attributes.position.array, bid = buildings.userData.bid, s = D.arr.bpos ? D.head.q : 1;
  for (let i = 0; i < bid.length; i++) {
    const b = bid[i], x = pos[i * 3] * s, y = pos[i * 3 + 1] * s, o = b * 6;
    if (isNaN(bc[o])) { bc[o] = bc[o + 1] = x; bc[o + 2] = bc[o + 3] = y; }
    else { if (x < bc[o]) bc[o] = x; if (x > bc[o + 1]) bc[o + 1] = x; if (y < bc[o + 2]) bc[o + 2] = y; if (y > bc[o + 3]) bc[o + 3] = y; }
  }
}
const bCenter = b => [(bc[b * 6] + bc[b * 6 + 1]) / 2, (bc[b * 6 + 2] + bc[b * 6 + 3]) / 2];
const USE_NAME = B.useLegend || {};

// ---------- 歩く ----------
const LIM = T.half - 5;
const blocked = (x, z) => T.kindAt(x, z) === 9 || T.kindAt(x, z) === 255;
function tryMove(x, z, nx, nz, fly) {
  nx = Math.max(-LIM, Math.min(LIM, nx)); nz = Math.max(-LIM, Math.min(LIM, nz));
  if (fly) return { x: nx, z: nz };
  const free = (px, pz) => !blocked(px, pz) && !blocked(px + Math.sign(px - x) * 0.4, pz) && !blocked(px, pz + Math.sign(pz - z) * 0.4);
  if (free(nx, nz)) return { x: nx, z: nz };
  if (free(nx, z)) return { x: nx, z };
  if (free(x, nz)) return { x, z: nz };
  return { x, z };
}
// 立つ場所: 歩道か広場で、しかも見通しがきく所(建物のすき間や中庭に立たないように)
function openness(x, z) { let best = 0; for (let k = 0; k < 16; k++) { const a = k / 16 * Math.PI * 2, dx = Math.cos(a), dz = Math.sin(a); let d = 0; while (d < 40 && !blocked(x + dx * d, z + dz * d)) d += 2; best = Math.max(best, d); } return best; }
function nearestFree(x, z) {
  const ok = (px, pz) => { const k = T.kindAt(px, pz); return (k === 1 || k === 0) && openness(px, pz) >= 40; }; // 車道・建物の中・建物の下は避ける
  if (ok(x, z)) return [x, z];
  for (let r = 2; r < 160; r += 2) for (let a = 0; a < 24; a++) { const px = x + Math.cos(a / 24 * Math.PI * 2) * r, pz = z + Math.sin(a / 24 * Math.PI * 2) * r; if (ok(px, pz)) return [px, pz]; }
  return [x, z];
}
const walk = new WalkControls(camera, canvas, { tryMove, groundAt: (x, z) => T.walkAt(x, z), eye: 1.6, speed: 4, runMul: 4, flyMul: 12 });
walk.attachJoystick($('joy'), $('joy').querySelector('i'));
$('runBtn').onclick = () => { walk.run = !walk.run; $('runBtn').classList.toggle('on', walk.run); };
const orbit = new OrbitControls(camera, canvas);
orbit.enableDamping = true; orbit.maxPolarAngle = Math.PI * 0.49; orbit.minDistance = 30; orbit.maxDistance = 3500; orbit.enabled = false;

// ---------- 行き先 ----------
const PLACES = (D.head.places || []).map(p => ({ n: p.n, x: p.x, z: -p.y }));
let placeIdx = 0;
PLACES.forEach((pl, i) => {
  const b = document.createElement('button'); b.textContent = pl.n; if (i === 0) b.classList.add('on');
  b.onclick = () => { placeIdx = i; [...$('places').children].forEach((c, k) => c.classList.toggle('on', k === i)); goPlace(); foldIfNarrow(); };
  $('places').appendChild(b);
});
let mode = 'walk', tourT = 0; const tourCenter = new THREE.Vector3();
function bestYaw(x, z) { let yaw = 0, best = -1; for (let k = 0; k < 48; k++) { const a = k / 48 * Math.PI * 2, dx = -Math.sin(a), dz = -Math.cos(a); let d = 0; while (d < 400 && !blocked(x + dx * d, z + dz * d)) d += 1; if (d > best) { best = d; yaw = a; } } return yaw; }
function goPlace() {
  const pl = PLACES[placeIdx] || { x: 0, z: 0 }; const [x, z] = nearestFree(pl.x, pl.z);
  walk.place(x, z, bestYaw(x, z)); walk.pitch = 0.08;
  if (mode === 'sky') skyAt(x, z);
  if (mode === 'tour') { tourCenter.set(x, T.groundAt(x, z), z); tourT = 0; }
}
function skyAt(x, z) { orbit.target.set(x, T.groundAt(x, z), z); camera.position.set(x + 250, T.groundAt(x, z) + 420, z + 420); camera.rotation.order = 'XYZ'; orbit.update(); }
function setMode(m) {
  mode = m;
  document.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === m));
  walk.enabled = (m === 'walk' || m === 'fly'); walk.fly = (m === 'fly'); if (m === 'fly') walk.flyH = 60;
  orbit.enabled = (m === 'sky');
  const showJoy = walk.enabled && coarse;
  $('joy').style.display = $('joyLabel').style.display = showJoy ? 'block' : 'none';
  $('runBtn').style.display = showJoy && m === 'walk' ? 'block' : 'none';
  if (m === 'walk') { const [x, z] = nearestFree(walk.pos.x, walk.pos.z); walk.place(x, z, walk.yaw); }
  if (m === 'fly') walk.place(walk.pos.x, walk.pos.z, walk.yaw);
  if (m === 'sky') skyAt(walk.pos.x, walk.pos.z);
  if (m === 'tour') { tourCenter.set(walk.pos.x, T.groundAt(walk.pos.x, walk.pos.z), walk.pos.z); tourT = 0; }
  showHelp();
}
document.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));
function showHelp() {
  const h = $('help'); h.textContent = '';
  const add = (t, d) => { const p = document.createElement('div'); const b = document.createElement('b'); b.textContent = t; p.append(b, ' ' + d); h.appendChild(p); };
  if (mode === 'walk' || mode === 'fly') {
    if (coarse) { add('進む:', '左下の丸を押したまま、行きたい方へずらす'); add('向きを変える:', '画面をなぞる'); }
    else { add('進む:', 'W A S D か ↑↓(Shift を押すと速い)'); add('向きを変える:', 'マウスで画面をドラッグ、または ← →'); }
    if (mode === 'fly') add('高さ:', coarse ? '空から見るに切り替えると全体が見えます' : 'E(またはスペース)で上がる・Q で下がる');
    add('建物のこと:', '建物を軽く押すと、名前・使い道・高さが出ます');
  } else if (mode === 'sky') { add('回す:', coarse ? '1本指でなぞる' : 'マウスでドラッグ'); add('近づく:', coarse ? '2本指で広げる' : 'ホイールを回す'); }
  else add('自動で回ります。', '①で選んだ所のまわりを、空からぐるっと回ります。録画すると動画になります。');
}
function foldIfNarrow() { if (innerWidth < 700 && !$('panel').classList.contains('folded')) { $('panel').classList.add('folded'); $('fold').textContent = 'メニュー'; toast('見方・時間・ゲームは、左上の「メニュー」から変えられます'); } }
$('fold').onclick = () => { const p = $('panel'); p.classList.toggle('folded'); $('fold').textContent = p.classList.contains('folded') ? 'メニュー' : 'たたむ'; };

// ---------- 時間 ----------
let timeNow = 13, timeRun = false;
document.querySelectorAll('[data-time]').forEach(b => b.onclick = () => { timeNow = +b.dataset.time; timeRun = false; $('timeRun').classList.remove('on'); markTime(); applyTime(timeNow); });
function markTime() { document.querySelectorAll('[data-time]').forEach(b => b.classList.toggle('on', Math.abs(+b.dataset.time - timeNow) < 0.01)); }
$('timeRun').onclick = () => { timeRun = !timeRun; $('timeRun').classList.toggle('on', timeRun); if (timeRun) toast('1秒で約4分ずつ進みます'); };

// ---------- 見た目の設定 ----------
let shadows = !coarse;
function setShadows(on) { shadows = on; sun.castShadow = on; $('shadowBtn').textContent = '影: ' + (on ? 'あり' : 'なし'); $('shadowBtn').classList.toggle('on', on); }
$('shadowBtn').onclick = () => setShadows(!shadows);
let showLife = true;
$('crowdBtn').onclick = () => { showLife = !showLife; traffic.mesh.visible = traffic.lights.visible = crowd.mesh.visible = showLife; $('crowdBtn').classList.toggle('on', showLife); $('crowdBtn').textContent = '人と車: ' + (showLife ? 'あり' : 'なし'); };
let lineMode = false, edges = null; const facadeMat = buildings.material, darkMat = new THREE.MeshBasicMaterial({ color: 0x05070c, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
$('lineBtn').onclick = () => {
  lineMode = !lineMode; $('lineBtn').classList.toggle('on', lineMode);
  if (lineMode && !edges) { toast('線画を作っています…(数秒)'); setTimeout(() => { edges = new THREE.LineSegments(new THREE.EdgesGeometry(buildings.geometry, 25), new THREE.LineBasicMaterial({ color: 0x9fe3ff, transparent: true, opacity: 0.8 })); edges.rotation.x = -Math.PI / 2; edges.scale.copy(buildings.scale); edges.frustumCulled = false; scene.add(edges); applyLine(); }, 30); return; }
  applyLine();
};
function applyLine() { if (edges) edges.visible = lineMode; buildings.material = lineMode ? darkMat : facadeMat; ground.material.color.set(lineMode ? 0x2a3242 : 0xd8d8d8); if (roads) roads.visible = !lineMode; }

// ---------- 名前の札 ----------
const LABEL_MAX = 10, labels = [];
for (let i = 0; i < LABEL_MAX + 1; i++) { const d = document.createElement('div'); d.className = 'label'; d.style.display = 'none'; document.body.appendChild(d); labels.push(d); }
const named = (B.names || []).map(n => ({ ...n, v: new THREE.Vector3(n.x, n.z + 4, -n.y) }));
const tmp = new THREE.Vector3();
function placeLabel(L, v, text) {
  tmp.copy(v).project(camera); if (tmp.z > 1 || Math.abs(tmp.x) > 1.1 || Math.abs(tmp.y) > 1.1) { L.style.display = 'none'; return false; }
  if (L.textContent !== text) L.textContent = text; L.style.display = 'block';
  L.style.transform = `translate(${((tmp.x + 1) / 2 * innerWidth).toFixed(0)}px, ${((1 - tmp.y) / 2 * innerHeight).toFixed(0)}px) translate(-50%, -100%)`; return true;
}
function updateLabels() {
  const cam = camera.position, far = (mode === 'walk') ? 600 : 2500, list = [];
  for (const n of named) { const d = cam.distanceTo(n.v); if (d > far) continue; tmp.copy(n.v).project(camera); if (tmp.z > 1 || Math.abs(tmp.x) > 1.1 || Math.abs(tmp.y) > 1.1) continue; list.push({ n, d }); }
  const seen = new Set(), uniq = []; for (const it of list.sort((a, b) => a.d - b.d)) { if (seen.has(it.n.n)) continue; seen.add(it.n.n); uniq.push(it); }
  uniq.sort((a, b) => (b.n.z - a.n.z) - (a.d - b.d) * 0.02);
  for (let i = 0; i < LABEL_MAX; i++) { const it = uniq[i]; if (!it) { labels[i].style.display = 'none'; continue; } placeLabel(labels[i], it.n.v, it.n.n); }
  const gl = labels[LABEL_MAX]; gl.classList.add('goal');
  if (game.on && game.target != null) placeLabel(gl, game.v, '📦 ' + game.name); else gl.style.display = 'none';
}

// 建物を押すと名前・使い道・高さ
const ray = new THREE.Raycaster(); let downAt = null;
canvas.addEventListener('pointerdown', e => { downAt = { x: e.clientX, y: e.clientY, t: performance.now() }; });
canvas.addEventListener('pointerup', e => {
  if (!downAt || Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 6 || performance.now() - downAt.t > 400) return;
  ray.setFromCamera(new THREE.Vector2(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1), camera);
  const hit = ray.intersectObject(buildings, false)[0], box = $('info');
  if (!hit) { box.style.display = 'none'; return; }
  const b = buildings.userData.bid[hit.face.a], nm = (B.names || []).find(n => n.i === b);
  box.textContent = (nm ? nm.n : '名前の無い建物') + ' ・ ' + (USE_NAME[B.use[b]] || 'わからない') + ' ・ 高さ 約' + Math.round(B.h[b]) + 'm' + (B.floors[b] ? ' ・ ' + B.floors[b] + '階建て' : '') + ' ・ ここから ' + Math.round(hit.distance) + 'm';
  box.style.display = 'block'; clearTimeout(box._t); box._t = setTimeout(() => box.style.display = 'none', 5000);
});

// ---------- 小さな地図 ----------
const mapFull = document.createElement('canvas');
{
  const N = T.N, g = D.arr.grid; mapFull.width = N; mapFull.height = N; const x = mapFull.getContext('2d'); const im = x.createImageData(N, N);
  const C = { 0: [26, 30, 38], 1: [120, 118, 108], 2: [60, 62, 70], 3: [70, 72, 80], 4: [60, 90, 60], 8: [110, 110, 120], 9: [200, 200, 205] };
  for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) { const c = C[g[j * N + i]] || C[0], o = ((N - 1 - j) * N + i) * 4; im.data[o] = c[0]; im.data[o + 1] = c[1]; im.data[o + 2] = c[2]; im.data[o + 3] = 255; }
  x.putImageData(im, 0, 0);
}
const mapCtx = $('map').getContext('2d');
function drawMap() {
  const W = 300, R = 150, scale = 1.0; // 1升目(2m)= 1点 → 半径 300m
  const px = (walk.pos.x + T.half) / T.cell, pz = (walk.pos.z + T.half) / T.cell; // 画像の上が北
  const yaw = mode === 'sky' ? Math.atan2(camera.position.x - orbit.target.x, camera.position.z - orbit.target.z) : walk.yaw;
  mapCtx.save(); mapCtx.clearRect(0, 0, W, W); mapCtx.beginPath(); mapCtx.arc(R, R, R, 0, Math.PI * 2); mapCtx.clip();
  mapCtx.fillStyle = '#0b0f17'; mapCtx.fillRect(0, 0, W, W);
  mapCtx.translate(R, R); mapCtx.rotate(yaw); mapCtx.scale(scale, scale); mapCtx.drawImage(mapFull, -px, -pz);
  if (game.on && game.target != null) { const [gx, gy] = bCenter(game.target); let tx = (gx + T.half) / T.cell - px, tz = (-gy + T.half) / T.cell - pz; const L = Math.hypot(tx, tz), maxR = R - 14; if (L > maxR) { tx *= maxR / L; tz *= maxR / L; } mapCtx.fillStyle = '#ffcc4d'; mapCtx.beginPath(); mapCtx.arc(tx, tz, 10, 0, Math.PI * 2); mapCtx.fill(); } // 範囲の外の届け先は、ふちに寄せて出す
  mapCtx.restore();
  mapCtx.fillStyle = '#4fb3ff'; mapCtx.beginPath(); mapCtx.moveTo(R, R - 14); mapCtx.lineTo(R - 9, R + 10); mapCtx.lineTo(R + 9, R + 10); mapCtx.closePath(); mapCtx.fill();
  mapCtx.fillStyle = '#fff'; mapCtx.font = 'bold 22px system-ui'; mapCtx.textAlign = 'center';
  const nx = R - Math.sin(-yaw) * (R - 18), ny = R - Math.cos(-yaw) * (R - 18); mapCtx.fillText('北', nx, ny + 8);
}

// ---------- 配達ゲーム ----------
const game = { on: false, target: null, name: '', left: 0, score: 0, v: new THREE.Vector3(), beacon: null };
const beacon = new THREE.Mesh(new THREE.CylinderGeometry(4, 4, 400, 20, 1, true).translate(0, 200, 0), new THREE.MeshBasicMaterial({ color: 0xffcc4d, transparent: true, opacity: 0.35, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide }));
beacon.visible = false; scene.add(beacon);
const candidates = []; for (let b = 0; b < nB; b++) if (!isNaN(bc[b * 6]) && B.h[b] >= 6 && (bc[b * 6 + 1] - bc[b * 6]) > 6) candidates.push(b);
let best = 0; try { const v = Number(localStorage.getItem('rittai_best')); best = Number.isFinite(v) ? Math.max(0, Math.min(9999, Math.floor(v))) : 0; } catch (_) {}
function pickTarget() {
  const px = walk.pos.x, py = -walk.pos.z;
  for (let t = 0; t < 400; t++) {
    const b = Math.random() < 0.35 && named.length ? (B.names[Math.floor(Math.random() * B.names.length)].i) : candidates[Math.floor(Math.random() * candidates.length)];
    const [x, y] = bCenter(b); const d = Math.hypot(x - px, y - py);
    if (d > 150 && d < 550 && Math.abs(x) < T.half - 50 && Math.abs(y) < T.half - 50) {
      const nm = (B.names || []).find(n => n.i === b);
      game.target = b; game.name = nm ? nm.n : (USE_NAME[B.use[b]] || '建物') + '(' + Math.round(B.h[b]) + 'm)';
      game.v.set(x, B.base[b] + B.h[b] + 6, -y);
      beacon.position.set(x, T.groundAt(x, -y), -y); beacon.visible = true; return;
    }
  }
}
function startGame() {
  game.on = true; game.left = 180; game.score = 0; pickTarget();
  if (mode !== 'walk' && mode !== 'fly') setMode('walk');
  $('gameBtn').classList.add('on'); $('gameBtn').textContent = '■ ゲームをやめる';
  $('hud').style.display = 'block'; $('arrow').style.display = 'block';
  toast('黄色い光の建物まで荷物を届けてください。走ると速いです(' + (coarse ? '「走る」ボタン' : 'Shift') + ')', 4500);
  foldIfNarrow();
}
function endGame(msg) {
  game.on = false; beacon.visible = false; $('hud').style.display = 'none'; $('arrow').style.display = 'none';
  $('gameBtn').classList.remove('on'); $('gameBtn').textContent = '📦 配達ゲームをはじめる';
  if (msg) { if (game.score > best) { best = game.score; try { localStorage.setItem('rittai_best', String(best)); } catch (_) {} } toast(msg + ' 届けた数: ' + game.score + '件(これまでの最高 ' + best + '件)', 6000); }
}
$('gameBtn').onclick = () => game.on ? endGame('ゲームをやめました。') : startGame();
function updateGame(dt) {
  if (!game.on || game.target == null) return;
  game.left -= dt;
  const b = game.target, px = walk.pos.x, py = -walk.pos.z;
  const dx = Math.max(bc[b * 6] - px, 0, px - bc[b * 6 + 1]), dy = Math.max(bc[b * 6 + 2] - py, 0, py - bc[b * 6 + 3]), dist = Math.hypot(dx, dy);
  if (dist < 6 && mode === 'walk') { game.score++; game.left += 45; toast('📦 届けました!(' + game.score + '件目・時間 +45秒)', 2500); pickTarget(); return; }
  if (game.left <= 0) { endGame('時間切れです。'); return; }
  const [cx, cy] = bCenter(b); const ang = Math.atan2(-(cx - px), (cy - py)) - walk.yaw; // 画面の上 = 進む向き
  $('arrow').querySelector('i').style.transform = `rotate(${(-ang * 180 / Math.PI).toFixed(1)}deg)`;
  $('arrow').style.display = (mode === 'walk' || mode === 'fly') ? 'block' : 'none'; // 空から・ぐるっとでは向きの基準が違うので出さない
  $('arrow').style.top = ($('hud').getBoundingClientRect().bottom + 42).toFixed(0) + 'px'; // ゲームの表示の下に置く(表示が何行になっても重ならない)
  const m = Math.floor(game.left / 60), s = Math.floor(game.left % 60);
  $('hudTo').textContent = '📦 届け先: ' + game.name;
  $('hudSub').textContent = 'あと ' + Math.round(Math.hypot(cx - px, cy - py)) + 'm ・ 残り ' + m + ':' + String(s).padStart(2, '0') + ' ・ 届けた ' + game.score + '件' + (mode === 'fly' ? ' ・ 届けるときは「歩く」で' : '');
}

// ---------- 録画 ----------
let rec = null;
$('recBtn').onclick = async () => {
  if (!rec) {
    rec = startRecording(canvas, 30, CREDIT);
    if (!rec) { toast('この端末では録画できません。画面収録の機能を使ってください。', 4000); return; }
    $('recBtn').classList.add('on'); $('recBtn').textContent = '■ 録画を止めて保存'; toast('録画中です。動かしてください。');
  } else {
    const r = rec; rec = null; $('recBtn').classList.remove('on'); $('recBtn').textContent = '● 録画をはじめる';
    const blob = await r.stop();
    download(blob, `shinjuku_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.${r.ext}`);
    toast('動画を保存しました(' + (blob.size / 1e6).toFixed(1) + 'MB)。動画の右下に出典が入っています。SNS などに載せるときは、説明文にも同じ出典を書いてください。', 7000);
  }
};

// ---------- 動かす ----------
applyTime(timeNow); setShadows(shadows);
goPlace(); setMode('walk');
const clock = new THREE.Clock(); let tSig = 0, tMap = 0;
let frameErr = false;
function frame() {
  requestAnimationFrame(frame); // 途中で失敗しても、次の画面は描き続ける
  try { step(); } catch (e) { if (!frameErr) { frameErr = true; console.error(e); toast('一部の表示でうまくいかない所がありました。おかしいときはページを開き直してください。', 6000); } }
  renderer.render(scene, camera); // 途中の処理が失敗しても、画面は描く
  if (rec) rec.frame();
}
function step() {
  const dt = Math.min(0.1, clock.getDelta());
  if (mode === 'walk' || mode === 'fly') walk.update(dt);
  else if (mode === 'sky') orbit.update();
  else if (mode === 'tour') {
    tourT += dt; const a = tourT * 0.12, r = 520 - Math.min(200, tourT * 6), hgt = 330 - Math.min(150, tourT * 4);
    camera.position.set(tourCenter.x + Math.cos(a) * r, tourCenter.y + hgt, tourCenter.z + Math.sin(a) * r); camera.lookAt(tourCenter.x, tourCenter.y + 40, tourCenter.z);
  }
  if (timeRun) { timeNow = (timeNow + dt * 4 / 60) % 24; if ((tSig += dt) > 2) { tSig = 0; applyTime(timeNow); markTime(); } }
  const focus = mode === 'sky' ? orbit.target : (mode === 'tour' ? tourCenter : camera.position);
  if (showLife) { traffic.update(dt, focus, env.night); crowd.update(dt, focus); }
  updateSignals(props, clock.elapsedTime);
  sun.target.position.set(focus.x, 0, focus.z); sun.position.copy(env.sunDir || sun.position).multiplyScalar(600).add(sun.target.position); // 影は自分のまわりだけ
  updateGame(dt);
  updateLabels();
  if ((tMap += dt) > 0.1) { tMap = 0; drawMap(); }
}
$('loadBar').style.width = '100%';
$('loading').style.display = 'none';
window.__ready = true;
requestAnimationFrame(frame);
