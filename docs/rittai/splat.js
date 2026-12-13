import * as THREE from 'three';
import { SparkRenderer, SplatMesh, SparkControls } from '@sparkjsdev/spark';
window.__boot = true;

// 撮った立体の中を歩く: ガウシアン・スプラッティング(.ply / .spz / .splat / .ksplat)をこの端末の中だけで開く
const $ = id => document.getElementById(id);
const status = (msg, ms, info) => { const s = $('status'); if (!msg) { s.style.display = 'none'; return; } s.textContent = msg; s.className = info ? 'info' : ''; s.style.display = 'block'; clearTimeout(status._t); if (ms) status._t = setTimeout(() => { s.style.display = 'none'; }, ms); };
const coarse = matchMedia('(pointer:coarse)').matches;
// スマホは読み込みの間にファイルの2〜3倍のメモリを使うので、小さめで止める(止めずに進むと、画面が何も言わずに落ちる)
const MAX_BYTES = coarse ? 400 * 1024 ** 2 : 1.5 * 1024 ** 3;
const MAX_TEXT = coarse ? '400MB' : '1.5GB';
const LOAD_TIMEOUT = 120000;
const OK_EXT = /\.(ply|spz|splat|ksplat)$/i;

// ---------- 画面 ----------
const canvas = $('view');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: false });
renderer.setPixelRatio(Math.min(devicePixelRatio, coarse ? 1.5 : 2));
renderer.setSize(innerWidth, innerHeight);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b0f17);
const camera = new THREE.PerspectiveCamera(70, innerWidth / innerHeight, 0.01, 2000);
const rig = new THREE.Group(); rig.add(camera); scene.add(rig);
scene.add(new SparkRenderer({ renderer }));
addEventListener('resize', () => { renderer.setSize(innerWidth, innerHeight); camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); });

const controls = new SparkControls({ canvas });
let speed = 1, speedMul = 1; // m/秒の目安(読み込んだ大きさで決め直す)× 押した「ゆっくり/速く」
function setSpeed(v) { speed = v; controls.fpsMovement.moveSpeed = v * speedMul; controls.pointerControls.slideSpeed = 0.006 * Math.max(0.2, Math.min(v / 1.5, 10)); }
// PC でも上下は R/F でも動けるように(Spark の決まりは E で上がる・Q で下がる)
controls.fpsMovement.keycodeMoveMapping.KeyR = new THREE.Vector3(0, 1, 0);
controls.fpsMovement.keycodeMoveMapping.KeyF = new THREE.Vector3(0, -1, 0);

// スマホ: 左下の丸で進む(画面をなぞると向きが変わる)
const joy = { x: 0, y: 0, id: null };
(function attachJoystick(base, knob) {
  const set = (cx, cy) => { const r = base.getBoundingClientRect(), max = r.width / 2; let dx = cx - (r.left + max), dy = cy - (r.top + max); const m = Math.hypot(dx, dy); if (m > max) { dx *= max / m; dy *= max / m; } knob.style.transform = `translate(${dx}px, ${dy}px)`; joy.x = dx / max; joy.y = dy / max; };
  base.style.touchAction = 'none';
  base.addEventListener('pointerdown', e => { e.stopPropagation(); e.preventDefault(); joy.id = e.pointerId; base.setPointerCapture?.(e.pointerId); set(e.clientX, e.clientY); });
  base.addEventListener('pointermove', e => { if (e.pointerId === joy.id) set(e.clientX, e.clientY); });
  const end = e => { if (e.pointerId !== joy.id) return; joy.id = null; joy.x = 0; joy.y = 0; knob.style.transform = ''; };
  base.addEventListener('pointerup', end); base.addEventListener('pointercancel', end);
})($('joy'), $('joy').querySelector('i'));

// ---------- 読み込み ----------
let mesh = null, flipped = false, home = null, stats = null, busy = false;
function fold(f) { const p = $('panel'); p.classList.toggle('folded', f); $('fold').textContent = f ? 'メニュー' : 'たたむ'; if (typeof showJoy === 'function') showJoy(); }
$('fold').onclick = () => fold(!$('panel').classList.contains('folded'));
let loaded = false;
// スマホでメニューを開いている間は、操作の丸を隠す(メニューの下に重なって押せないため)
function showJoy() {
  const j = $('joy');
  if (!loaded || !coarse) { j.style.display = 'none'; return; }
  j.style.display = 'block';
  // 開いたメニューと重なるとき(背の低い画面)だけ隠す。タブレットのように重ならない画面では出したまま
  const a = $('panel').getBoundingClientRect(), b = j.getBoundingClientRect();
  if (!$('panel').classList.contains('folded') && a.bottom > b.top && a.left < b.right) j.style.display = 'none';
}
addEventListener('resize', () => showJoy());
function walkReady(on) { loaded = on; $('s2').classList.toggle('off', !on); $('s2why').style.display = on ? 'none' : 'block'; $('setup').style.display = on ? 'none' : 'block'; showJoy(); }

$('pick').onclick = () => { if (!busy) $('file').click(); };
$('file').onchange = async () => {
  const f = $('file').files && $('file').files[0]; $('file').value = '';
  if (!f || busy) return;
  if (!OK_EXT.test(f.name)) { status('開けるのは .ply・.spz・.splat・.ksplat のファイルです。Scaniverse なら「書き出し」で PLY か SPZ を選んでください。', 9000); return; }
  if (f.size > MAX_BYTES) { status('ファイルが大きすぎます(この端末では ' + MAX_TEXT + ' まで)。Scaniverse の書き出しで SPZ を選ぶと小さくなります。', 9000); return; }
  busy = true; $('pick').disabled = true; $('pickWhy').style.display = 'block';
  status('「' + f.name + '」を開いています…(大きいと1分ほどかかります)', 0, true);
  let next = null, timer = null;
  try {
    let bytes = new Uint8Array(await f.arrayBuffer());
    next = new SplatMesh({ fileBytes: bytes, fileName: f.name });
    bytes = null;
    // 計算の部品が答えないまま止まることがあるので、2分で見切る
    await Promise.race([next.initialized, new Promise((_, rej) => { timer = setTimeout(() => rej(new Error('timeout')), LOAD_TIMEOUT); })]);
    const st = measure(next);
    if (!st) throw new Error('empty');
    if (mesh) { scene.remove(mesh); mesh.dispose(); }
    mesh = next; next = null; stats = st; flipped = false; speedMul = 1;
    // PLY は「下が +Y」で書かれていることが多いので、最初から上下を直しておく
    if (/\.ply$/i.test(f.name)) flip();
    scene.add(mesh);
    goHome(true);
    walkReady(true);
    $('empty').style.display = 'none';
    const small = innerWidth < 700 || innerHeight < 600;
    status(small ? '開きました。上下が逆なら「メニュー」→ ②「上下を直す」' : '開きました。中を歩いてみてください。上下が逆なら ② の「上下を直す」を押します', 7000, true);
    if (small) fold(true);
  } catch (e) {
    console.error(e);
    if (next) { try { next.dispose(); } catch (_) {} }
    const m = e && e.message;
    status(m === 'timeout' ? '開くのに時間がかかりすぎたので止めました。ページを開き直して、小さめのファイル(SPZ)で試してください。'
      : m === 'empty' ? 'このファイルには、表示できる点がありません。書き出し直したファイルで試してください。'
      : 'このファイルは開けませんでした。ガウシアン・スプラッティングのファイルか、壊れていないかを確かめてください。', 10000);
  } finally {
    clearTimeout(timer);
    busy = false; $('pick').disabled = false; $('pickWhy').style.display = 'none';
  }
};

// 点の集まっている所を測る。撮った立体には遠くに飛び散った点や壊れた数字がまじるので、
// 真ん中は「中央値」、大きさは「5%〜95% の幅」で測り、数字でない点・遠すぎる点は数えない
function measure(m) {
  const n = (m.packedSplats && m.packedSplats.numSplats) || (m.extSplats && m.extSplats.numSplats) || 0;
  const step = Math.max(1, Math.floor((n || 1) / 200000));
  const xs = [], ys = [], zs = [];
  m.forEachSplat((i, c) => {
    if (i % step) return;
    const { x, y, z } = c;
    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) return;
    if (Math.abs(x) > 60000 || Math.abs(y) > 60000 || Math.abs(z) > 60000) return;
    xs.push(x); ys.push(y); zs.push(z);
  });
  if (xs.length < 10) return null;
  const q = (a, p) => a[Math.min(a.length - 1, Math.floor(p * a.length))];
  [xs, ys, zs].forEach(a => a.sort((u, v) => u - v));
  const c = new THREE.Vector3(q(xs, 0.5), q(ys, 0.5), q(zs, 0.5));
  const w = Math.max(q(xs, 0.95) - q(xs, 0.05), q(zs, 0.95) - q(zs, 0.05), q(ys, 0.95) - q(ys, 0.05));
  return { c, r: Math.max(0.5, Math.min(w, 200)) };
}
// 点の集まっている真ん中の少し手前に立つ
function goHome(measureAgain) {
  if (!mesh || !stats) return;
  if (measureAgain || !home) {
    mesh.updateMatrixWorld(true);
    home = { c: stats.c.clone().applyMatrix4(mesh.matrixWorld), r: stats.r };
    setSpeed(Math.max(0.3, Math.min(home.r * 0.25, 20)));
  }
  rig.position.set(home.c.x, home.c.y, home.c.z + home.r * 0.35);
  rig.quaternion.identity(); camera.quaternion.identity(); camera.position.set(0, 0, 0);
}
function flip() { if (!mesh) return; flipped = !flipped; mesh.quaternion.set(flipped ? 1 : 0, 0, 0, flipped ? 0 : 1); mesh.updateMatrixWorld(true); }
$('flipBtn').onclick = () => { flip(); goHome(true); };
$('homeBtn').onclick = () => goHome(false);
$('slowBtn').onclick = () => { speedMul /= 2; setSpeed(speed); status('ゆっくりにしました', 2000, true); };
$('fastBtn').onclick = () => { speedMul *= 2; setSpeed(speed); status('速くしました', 2000, true); };

// ---------- 説明 ----------
const help = $('help');
help.textContent = '';
for (const [t, d] of coarse
  ? [['進む:', '左下の丸を押したまま、行きたい方へずらす'], ['見回す:', '画面を1本指でなぞる'], ['横へずれる:', '画面を2本指でなぞる']]
  : [['進む:', 'W A S D か 矢印キー(Shift で速い)'], ['見回す:', 'マウスでドラッグ'], ['上下:', 'E か R で上がる・Q か F で下がる']]) {
  const p = document.createElement('div'); const b = document.createElement('b'); b.textContent = t; p.append(b, ' ' + d); help.appendChild(p);
}

// ---------- 動かす ----------
walkReady(false);
renderer.setAnimationLoop(() => {
  try {
    controls.fpsMovement.extraMove.set(joy.x, 0, joy.y);
    controls.update(rig, camera);
  } catch (e) { console.error(e); }
  renderer.render(scene, camera);
});
window.__ready = true;
