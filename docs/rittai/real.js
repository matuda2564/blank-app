import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { DRACOLoader } from 'three/addons/loaders/DRACOLoader.js';
import { TilesRenderer } from '3d-tiles-renderer';
import { GoogleCloudAuthPlugin, GLTFExtensionsPlugin, ReorientationPlugin, TilesFadePlugin } from '3d-tiles-renderer/plugins';
import { WalkControls } from './controls.js';
window.__boot = true;

const $ = id => document.getElementById(id);
const toast = (msg, ms = 3000) => { const t = $('toast'); t.textContent = msg; t.style.display = 'block'; clearTimeout(toast._t); toast._t = setTimeout(() => t.style.display = 'none', ms); };
const status = (msg, ms) => { const s = $('status'); if (!msg) { s.style.display = 'none'; return; } s.textContent = msg; s.style.display = 'block'; clearTimeout(status._t); if (ms) status._t = setTimeout(() => s.style.display = 'none', ms); };
const coarse = matchMedia('(pointer:coarse)').matches;
const KEY_NAME = 'rittai_gkey';
// 鍵は「覚えておく」ならこの端末(localStorage)、外せばこのページを開いている間だけ(sessionStorage)
const store = { get: () => { try { return sessionStorage.getItem(KEY_NAME) || localStorage.getItem(KEY_NAME) || ''; } catch (_) { return ''; } }, set: (v, keep) => { try { (keep ? localStorage : sessionStorage).setItem(KEY_NAME, v); (keep ? sessionStorage : localStorage).removeItem(KEY_NAME); return true; } catch (_) { return false; } }, del: () => { try { localStorage.removeItem(KEY_NAME); sessionStorage.removeItem(KEY_NAME); } catch (_) {} } };

// ---------- 画面 ----------
const canvas = $('view');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, coarse ? 1.5 : 2));
renderer.setSize(innerWidth, innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xbfd6ee);
scene.fog = new THREE.Fog(0xbfd6ee, 3000, 12000);
const camera = new THREE.PerspectiveCamera(60, innerWidth / innerHeight, 0.5, 30000);
scene.add(new THREE.HemisphereLight(0xffffff, 0x888888, 3));
addEventListener('resize', () => { renderer.setSize(innerWidth, innerHeight); camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); if (tiles) tiles.setResolutionFromRenderer(camera, renderer); });

// ---------- 行き先 ----------
const PLACES = [
  { n: '新宿駅 東口', lat: 35.6913, lon: 139.7013 },
  { n: '新宿駅 西口', lat: 35.6905, lon: 139.6985 },
  { n: '都庁の前', lat: 35.6894, lon: 139.6922 },
  { n: '歌舞伎町', lat: 35.6951, lon: 139.7016 },
  { n: '東京ディズニーシー', lat: 35.6267, lon: 139.8851 },
  { n: '東京ディズニーランド', lat: 35.6329, lon: 139.8804 },
  { n: '浅草・雷門', lat: 35.7111, lon: 139.7964 },
  { n: '渋谷 スクランブル交差点', lat: 35.6595, lon: 139.7005 },
];

// ---------- Google の実写3D ----------
let tiles = null, apiKey = '', detail = 'normal', here = null, loadFails = 0;
const draco = new DRACOLoader().setDecoderPath('https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/libs/draco/gltf/');
function openTiles(lat, lon) {
  if (tiles) { scene.remove(tiles.group); tiles.dispose(); tiles = null; } here = null;
  loadFails = 0;
  tiles = new TilesRenderer();
  tiles.registerPlugin(new GoogleCloudAuthPlugin({ apiToken: apiKey, autoRefreshToken: true }));
  tiles.registerPlugin(new GLTFExtensionsPlugin({ dracoLoader: draco }));
  tiles.registerPlugin(new TilesFadePlugin());
  // 選んだ場所を原点に、上を +Y にする(ここから東西南北が m で測れる)
  tiles.registerPlugin(new ReorientationPlugin({ lat: lat * THREE.MathUtils.DEG2RAD, lon: lon * THREE.MathUtils.DEG2RAD, height: 40, recenter: true }));
  setDetail();
  tiles.setCamera(camera); tiles.setResolutionFromRenderer(camera, renderer);
  tiles.addEventListener('load-error', e => {
    loadFails++;
    const msg = String((e && (e.error && e.error.message)) || '');
    if (/40[03]|API key|INVALID|PERMISSION|forbidden/i.test(msg)) { badKey(); }
    else if (/429|quota|RESOURCE_EXHAUSTED/i.test(msg)) status('Google の1日に使える量を超えました。明日また開くか、Google Cloud の「割り当て」を見直してください。', 10000);
    else if (loadFails === 1 || loadFails === 3) status('読み込めませんでした。通信を確かめて、もう一度行き先を選んでください。', 7000);
  });
  tiles.addEventListener('load-tileset', () => { $('empty').style.display = 'none'; });
  scene.add(tiles.group);
  here = { lat, lon };
  placeReady(true);
}
// ② ③ は、行き先を選んで読み込みが始まってから使える(押せない理由を横に出す)
function placeReady(on) { ['s2', 's3'].forEach(id => $(id).classList.toggle('off', !on)); ['s2why', 's3why'].forEach(id => { $(id).style.display = on ? 'none' : 'block'; }); }

// 細かさ: 歩く・飛ぶときは近くを細かく読む(空からは粗くても見た目が変わらない)
function setDetail() { if (!tiles) return; const near = mode !== 'sky'; tiles.errorTarget = detail === 'fine' ? (near ? 2 : 4) : (near ? 5 : 10); }

// ---------- 高さ(実写の面に光線を当てて測る) ----------
const ray = new THREE.Raycaster(); ray.firstHitOnly = true;
const down = new THREE.Vector3(0, -1, 0), tmpV = new THREE.Vector3();
let lastGround = 0, gX = 1e9, gZ = 1e9, gT = 0;
// 光線を毎こま当てると、スマホでは重くて読み込みまで遅くなる。少し動いたときか 0.3 秒ごとだけ測り直す
function groundAt(x, z) {
  if (!tiles) return lastGround;
  const now = performance.now();
  if (Math.hypot(x - gX, z - gZ) < 0.7 && now - gT < 300) return lastGround;
  gX = x; gZ = z; gT = now;
  ray.set(tmpV.set(x, (camera.position.y || 0) + 300, z), down); ray.far = 2000;
  const hit = ray.intersectObject(tiles.group, true)[0];
  if (hit) lastGround = hit.point.y;
  return lastGround;
}
function tryMove(x, z, nx, nz, fly) {
  if (fly || !tiles) return { x: nx, z: nz };
  // 進む先に壁があれば止まる(胸の高さで前を測る)
  const dx = nx - x, dz = nz - z, L = Math.hypot(dx, dz); if (L < 1e-6) return { x, z };
  ray.set(tmpV.set(x, camera.position.y - 0.4, z), new THREE.Vector3(dx / L, 0, dz / L)); ray.far = L + 0.6;
  if (ray.intersectObject(tiles.group, true)[0]) return { x, z };
  return { x: nx, z: nz };
}

// ---------- 操作 ----------
const walk = new WalkControls(camera, canvas, { tryMove, groundAt, eye: 1.6, speed: 4, runMul: 4, flyMul: 10 });
walk.attachJoystick($('joy'), $('joy').querySelector('i')); walk.enabled = false;
const orbit = new OrbitControls(camera, canvas); orbit.enableDamping = true; orbit.maxPolarAngle = Math.PI * 0.49; orbit.minDistance = 20; orbit.maxDistance = 8000;
let mode = 'sky';
function setMode(m) {
  mode = m; document.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === m));
  walk.enabled = m !== 'sky'; walk.fly = m === 'fly'; orbit.enabled = m === 'sky';
  $('joy').style.display = (walk.enabled && coarse) ? 'block' : 'none';
  if (m === 'sky') { const t = new THREE.Vector3(camera.position.x, groundAt(camera.position.x, camera.position.z), camera.position.z); orbit.target.copy(t); camera.position.set(t.x + 250, t.y + 350, t.z + 350); camera.rotation.order = 'XYZ'; orbit.update(); }
  else { const x = m === 'walk' ? orbit.target.x : camera.position.x, z = m === 'walk' ? orbit.target.z : camera.position.z; walk.flyH = 80; walk.place(x, z, 0); if (m === 'walk') { walk.pos.y = groundAt(x, z) + 1.6; } }
  setDetail(); showHelp();
}
document.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));
function showHelp() {
  const h = $('help'); h.textContent = '';
  const add = (t, d) => { const p = document.createElement('div'); const b = document.createElement('b'); b.textContent = t; p.append(b, ' ' + d); h.appendChild(p); };
  if (mode === 'sky') { add('回す:', coarse ? '1本指でなぞる' : 'マウスでドラッグ'); add('近づく:', coarse ? '2本指で広げる' : 'ホイール'); add('ずらす:', coarse ? '2本指でなぞる' : '右ボタンでドラッグ'); }
  else { if (coarse) { add('進む:', '左下の丸を押したまま、行きたい方へずらす'); add('向きを変える:', '画面をなぞる'); } else { add('進む:', 'W A S D か ↑↓(Shift で速い)'); add('向きを変える:', 'マウスでドラッグ'); } if (mode === 'fly') add('高さ:', coarse ? '空から見るで全体が見えます' : 'E で上がる・Q で下がる'); }
  add('注意:', '実写の立体は空から撮った写真で作っているので、地面すれすれだと形がくずれて見えます。本物の写真の中を歩くなら、下の「📷 写真で歩く」を押してください。');
}
$('streetBtn').onclick = () => {
  let la = here ? here.lat : 35.6267, lo = here ? here.lon : 139.8851;
  // いま見ている所(画面の真ん中の地面)の緯度・経度に直す(1度 ≒ 南北 111km)
  const p = mode === 'sky' ? orbit.target : camera.position;
  // この部品では x が西・z が北(3d-tiles-renderer の ReorientationPlugin の決まり)
  if (here) { la += p.z / 111320; lo += -p.x / (111320 * Math.cos(la * Math.PI / 180)); }
  try { sessionStorage.setItem('rittai_go', '1'); } catch (_) {}
  location.href = 'street.html?lat=' + la.toFixed(6) + '&lon=' + lo.toFixed(6);
};
function go(lat, lon, name) {
  if (!apiKey) return;
  openTiles(lat, lon);
  camera.position.set(250, 420, 420); orbit.target.set(0, 0, 0); camera.lookAt(0, 0, 0); orbit.update();
  if (mode !== 'sky') setMode('sky');
  status((name || '') + ' を読み込んでいます…', 4000);
}
PLACES.forEach((p, i) => { const b = document.createElement('button'); b.textContent = p.n; b.onclick = () => { [...$('places').children].forEach((c, k) => c.classList.toggle('on', k === i)); go(p.lat, p.lon, p.n); if (innerWidth < 700) fold(true); }; $('places').appendChild(b); });
$('llGo').onclick = () => { const m = String($('llIn').value).match(/^\s*(-?\d+(?:\.\d+)?)\s*[,、 ]\s*(-?\d+(?:\.\d+)?)\s*$/); if (!m) { toast('「35.6895, 139.6917」の形で入れてください'); return; } const la = +m[1], lo = +m[2]; if (Math.abs(la) > 85 || Math.abs(lo) > 180) { toast('緯度・経度の数字を確かめてください'); return; } go(la, lo, '指定した場所'); };
$('detailBtn').onclick = () => { detail = detail === 'fine' ? 'normal' : 'fine'; $('detailBtn').textContent = '細かさ: ' + (detail === 'fine' ? '細かい(重い)' : 'ふつう'); setDetail(); };

// ---------- 鍵 ----------
function ready(on) {
  ['s1', 's2'].forEach(id => $(id).classList.toggle('off', !on));
  placeReady(on && !!here);
  $('s1why').style.display = on ? 'none' : 'block';
  $('setup').style.display = on ? 'none' : 'block';
}
$('keySave').onclick = () => {
  const v = String($('keyIn').value || '').trim();
  if (!/^[A-Za-z0-9_\-]{20,80}$/.test(v)) { toast('鍵の形が違うようです。Google Cloud の「認証情報」に出ている鍵をそのまま入れてください', 5000); return; }
  apiKey = v; $('keyIn').value = '';
  if (!store.set(v, $('keyKeep').checked)) toast('この端末に鍵を残せませんでした。次に開いたときも、もう一度入れてください', 5000);
  ready(true); status('① で行き先を選ぶと、読み込みが始まります', 5000);
};
function badKey() {
  if (!apiKey) return;
  store.del(); apiKey = '';
  if (tiles) { scene.remove(tiles.group); tiles.dispose(); tiles = null; } here = null;
  ready(false); fold(false); $('empty').style.display = 'flex';
  status('Google の鍵が使えませんでした。鍵の字・「Map Tiles API」が有効か・お支払いの設定を確かめて、もう一度入れてください。', 12000);
}
$('keyDel').onclick = () => { store.del(); apiKey = ''; if (tiles) { scene.remove(tiles.group); tiles.dispose(); tiles = null; } here = null; ready(false); $('empty').style.display = 'flex'; toast('この端末から鍵を消しました'); };
function fold(f) { const p = $('panel'); p.classList.toggle('folded', f); $('fold').textContent = f ? 'メニュー' : 'たたむ'; }
$('fold').onclick = () => fold(!$('panel').classList.contains('folded'));

// 録画は付けない(Google の決まりで、実写3D を保存して外へ出すことはできないため)

// ---------- 出典(Google の決まり) ----------
function currentAttr() { if (!tiles || !tiles.getAttributions) return []; const out = []; for (const a of tiles.getAttributions()) if (a && a.type === 'string' && a.value) out.push(String(a.value)); return out; }
let tAttr = 0, tLoad = 0;

// ---------- 動かす ----------
apiKey = store.get();
if (apiKey) { ready(true); } else { ready(false); }
setMode('sky');
if (apiKey) status('① で行き先を選ぶと、読み込みが始まります', 5000); // 開いただけでは読み込まない(料金がかからないように)
const clock = new THREE.Clock();
function frame() {
  requestAnimationFrame(frame);
  try {
    const dt = Math.min(0.1, clock.getDelta());
    if (mode === 'sky') orbit.update(); else walk.update(dt);
    camera.updateMatrixWorld();
    if (tiles) tiles.update();
    if ((tLoad += dt) > 0.5) { tLoad = 0; const st = tiles && tiles.stats; const n = st ? (st.queued || 0) + (st.downloading || 0) + (st.parsing || 0) : 0; const el = $('loading'); if (n > 0) { el.textContent = '読み込み中…あと ' + n + ' 個(止まると細かくなります)'; el.style.display = 'block'; } else el.style.display = 'none'; }
    if ((tAttr += dt) > 1) { tAttr = 0; $('attrText').textContent = currentAttr().join(' / '); }
  } catch (e) { console.error(e); }
  renderer.render(scene, camera);
}
window.__ready = true;
requestAnimationFrame(frame);
