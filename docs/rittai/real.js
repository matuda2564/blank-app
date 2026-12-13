import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { DRACOLoader } from 'three/addons/loaders/DRACOLoader.js';
import { TilesRenderer } from '3d-tiles-renderer';
import { GoogleCloudAuthPlugin, GLTFExtensionsPlugin, ReorientationPlugin, TilesFadePlugin } from '3d-tiles-renderer/plugins';
import { WalkControls, startRecording, download } from './controls.js';
window.__boot = true;

const $ = id => document.getElementById(id);
const toast = (msg, ms = 3000) => { const t = $('toast'); t.textContent = msg; t.style.display = 'block'; clearTimeout(toast._t); toast._t = setTimeout(() => t.style.display = 'none', ms); };
const status = (msg, ms) => { const s = $('status'); if (!msg) { s.style.display = 'none'; return; } s.textContent = msg; s.style.display = 'block'; clearTimeout(status._t); if (ms) status._t = setTimeout(() => s.style.display = 'none', ms); };
const coarse = matchMedia('(pointer:coarse)').matches;
const KEY_NAME = 'rittai_gkey';
const store = { get: () => { try { return localStorage.getItem(KEY_NAME) || ''; } catch (_) { return ''; } }, set: v => { try { localStorage.setItem(KEY_NAME, v); return true; } catch (_) { return false; } }, del: () => { try { localStorage.removeItem(KEY_NAME); } catch (_) {} } };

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
  if (tiles) { scene.remove(tiles.group); tiles.dispose(); tiles = null; }
  loadFails = 0;
  tiles = new TilesRenderer();
  tiles.registerPlugin(new GoogleCloudAuthPlugin({ apiToken: apiKey, autoRefreshToken: true }));
  tiles.registerPlugin(new GLTFExtensionsPlugin({ dracoLoader: draco }));
  tiles.registerPlugin(new TilesFadePlugin());
  // 選んだ場所を原点に、上を +Y にする(ここから東西南北が m で測れる)
  tiles.registerPlugin(new ReorientationPlugin({ lat: lat * THREE.MathUtils.DEG2RAD, lon: lon * THREE.MathUtils.DEG2RAD, height: 40, recenter: true }));
  tiles.errorTarget = detail === 'fine' ? 4 : 10;
  tiles.setCamera(camera); tiles.setResolutionFromRenderer(camera, renderer);
  tiles.addEventListener('load-error', e => {
    loadFails++;
    const msg = String((e && (e.error && e.error.message)) || '');
    if (/40[03]|API key|INVALID|PERMISSION|forbidden/i.test(msg) || loadFails === 1 && /root/i.test(msg)) status('Google の鍵が使えませんでした。鍵の字・「Map Tiles API」が有効か・料金の設定を確かめてください。', 9000);
    else if (loadFails === 3) status('読み込めない部分があります。通信を確かめてください。', 5000);
  });
  tiles.addEventListener('load-tileset', () => { status('読み込み中…近くから細かくなります', 3000); $('empty').style.display = 'none'; });
  scene.add(tiles.group);
  here = { lat, lon };
}

// ---------- 高さ(実写の面に光線を当てて測る) ----------
const ray = new THREE.Raycaster(); ray.firstHitOnly = true;
const down = new THREE.Vector3(0, -1, 0), tmpV = new THREE.Vector3();
let lastGround = 0;
function groundAt(x, z) {
  if (!tiles) return lastGround;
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
  showHelp();
}
document.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));
function showHelp() {
  const h = $('help'); h.textContent = '';
  const add = (t, d) => { const p = document.createElement('div'); const b = document.createElement('b'); b.textContent = t; p.append(b, ' ' + d); h.appendChild(p); };
  if (mode === 'sky') { add('回す:', coarse ? '1本指でなぞる' : 'マウスでドラッグ'); add('近づく:', coarse ? '2本指で広げる' : 'ホイール'); add('ずらす:', coarse ? '2本指でなぞる' : '右ボタンでドラッグ'); }
  else { if (coarse) { add('進む:', '左下の丸を押したまま、行きたい方へずらす'); add('向きを変える:', '画面をなぞる'); } else { add('進む:', 'W A S D か ↑↓(Shift で速い)'); add('向きを変える:', 'マウスでドラッグ'); } if (mode === 'fly') add('高さ:', coarse ? '空から見るで全体が見えます' : 'E で上がる・Q で下がる'); }
  add('注意:', '実写の立体は、地面すれすれだと形がくずれて見えます。空からがいちばんきれいです。');
}
function go(lat, lon, name) {
  if (!apiKey) return;
  openTiles(lat, lon);
  camera.position.set(250, 420, 420); orbit.target.set(0, 0, 0); camera.lookAt(0, 0, 0); orbit.update();
  if (mode !== 'sky') setMode('sky');
  status((name || '') + ' を読み込んでいます…', 4000);
}
PLACES.forEach((p, i) => { const b = document.createElement('button'); b.textContent = p.n; b.onclick = () => { [...$('places').children].forEach((c, k) => c.classList.toggle('on', k === i)); go(p.lat, p.lon, p.n); if (innerWidth < 700) fold(true); }; $('places').appendChild(b); });
$('llGo').onclick = () => { const m = String($('llIn').value).match(/^\s*(-?\d+(?:\.\d+)?)\s*[,、 ]\s*(-?\d+(?:\.\d+)?)\s*$/); if (!m) { toast('「35.6895, 139.6917」の形で入れてください'); return; } const la = +m[1], lo = +m[2]; if (Math.abs(la) > 85 || Math.abs(lo) > 180) { toast('緯度・経度の数字を確かめてください'); return; } go(la, lo, '指定した場所'); };
$('detailBtn').onclick = () => { detail = detail === 'fine' ? 'normal' : 'fine'; $('detailBtn').textContent = '細かさ: ' + (detail === 'fine' ? '細かい(重い・料金多め)' : 'ふつう'); if (tiles) tiles.errorTarget = detail === 'fine' ? 4 : 10; };

// ---------- 鍵 ----------
function ready(on) {
  ['s1', 's2', 's3'].forEach(id => $(id).classList.toggle('off', !on));
  $('s1why').style.display = on ? 'none' : 'block';
  $('setup').style.display = on ? 'none' : 'block';
}
$('keySave').onclick = () => {
  const v = String($('keyIn').value || '').trim();
  if (!/^[A-Za-z0-9_\-]{20,80}$/.test(v)) { toast('鍵の形が違うようです。Google Cloud の「認証情報」に出ている鍵をそのまま入れてください', 5000); return; }
  apiKey = v; $('keyIn').value = '';
  if (!store.set(v)) toast('この端末に鍵を残せませんでした。次に開いたときも、もう一度入れてください', 5000);
  ready(true); go(PLACES[0].lat, PLACES[0].lon, PLACES[0].n); $('places').children[0].classList.add('on');
};
$('keyDel').onclick = () => { store.del(); apiKey = ''; if (tiles) { scene.remove(tiles.group); tiles.dispose(); tiles = null; } ready(false); $('empty').style.display = 'flex'; toast('この端末から鍵を消しました'); };
function fold(f) { const p = $('panel'); p.classList.toggle('folded', f); $('fold').textContent = f ? 'メニュー' : 'たたむ'; }
$('fold').onclick = () => fold(!$('panel').classList.contains('folded'));

// ---------- 録画 ----------
let rec = null;
$('recBtn').onclick = async () => {
  if (!rec) { rec = startRecording(canvas, 30, ['Google', ...currentAttr()]); if (!rec) { toast('この端末では録画できません。画面収録の機能を使ってください', 4000); return; } $('recBtn').classList.add('on'); $('recBtn').textContent = '■ 録画を止めて保存'; toast('録画中です'); }
  else { const r = rec; rec = null; $('recBtn').classList.remove('on'); $('recBtn').textContent = '● 録画をはじめる'; const blob = await r.stop(); download(blob, `real_${Date.now()}.${r.ext}`); toast('動画を保存しました。自分で見る用です(Google の決まりで、ほかの人に配るのはできません)', 6000); }
};

// ---------- 出典(Google の決まり) ----------
function currentAttr() { if (!tiles || !tiles.getAttributions) return []; const out = []; for (const a of tiles.getAttributions()) if (a && a.type === 'string' && a.value) out.push(String(a.value)); return out; }
let tAttr = 0;

// ---------- 動かす ----------
apiKey = store.get();
if (apiKey) { ready(true); } else { ready(false); }
setMode('sky');
if (apiKey) { go(PLACES[0].lat, PLACES[0].lon, PLACES[0].n); $('places').children[0].classList.add('on'); }
const clock = new THREE.Clock();
function frame() {
  requestAnimationFrame(frame);
  try {
    const dt = Math.min(0.1, clock.getDelta());
    if (mode === 'sky') orbit.update(); else walk.update(dt);
    camera.updateMatrixWorld();
    if (tiles) tiles.update();
    if ((tAttr += dt) > 1) { tAttr = 0; $('attrText').textContent = currentAttr().join(' / '); }
  } catch (e) { console.error(e); }
  renderer.render(scene, camera);
  if (rec) rec.frame();
}
window.__ready = true;
requestAnimationFrame(frame);
