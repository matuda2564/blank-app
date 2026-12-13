import * as THREE from 'three';
import { SparkRenderer, SplatMesh, SparkControls } from '@sparkjsdev/spark';
window.__boot = true;

// 撮った立体の中を歩く: ガウシアン・スプラッティング(.ply / .spz / .splat / .ksplat)をこの端末の中だけで開く
const $ = id => document.getElementById(id);
const status = (msg, ms, info) => { const s = $('status'); if (!msg) { s.style.display = 'none'; return; } s.textContent = msg; s.className = info ? 'info' : ''; s.style.display = 'block'; clearTimeout(status._t); if (ms) status._t = setTimeout(() => { s.style.display = 'none'; }, ms); };
const coarse = matchMedia('(pointer:coarse)').matches;
const MAX_BYTES = 1.5 * 1024 ** 3; // これより大きいとスマホでは開けない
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
let speed = 1; // m/秒の目安(読み込んだ大きさで決め直す)
function setSpeed(v) { speed = v; controls.fpsMovement.moveSpeed = v; }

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
let mesh = null, flipped = false, home = null, busy = false;
function fold(f) { const p = $('panel'); p.classList.toggle('folded', f); $('fold').textContent = f ? 'メニュー' : 'たたむ'; }
$('fold').onclick = () => fold(!$('panel').classList.contains('folded'));
function walkReady(on) { $('s2').classList.toggle('off', !on); $('s2why').style.display = on ? 'none' : 'block'; $('joy').style.display = on && coarse ? 'block' : 'none'; }

$('pick').onclick = () => { if (!busy) $('file').click(); };
$('file').onchange = async () => {
  const f = $('file').files && $('file').files[0]; $('file').value = '';
  if (!f || busy) return;
  if (!OK_EXT.test(f.name)) { status('開けるのは .ply・.spz・.splat・.ksplat のファイルです。Scaniverse なら「書き出し」で PLY か SPZ を選んでください。', 9000); return; }
  if (f.size > MAX_BYTES) { status('ファイルが大きすぎます(1.5GB まで)。Scaniverse の書き出しで、小さめ(SPZ)にしてください。', 9000); return; }
  busy = true; $('pick').disabled = true; $('pickWhy').style.display = 'block';
  status('「' + f.name + '」を開いています…(大きいと1分ほどかかります)', 0, true);
  try {
    const bytes = new Uint8Array(await f.arrayBuffer());
    const next = new SplatMesh({ fileBytes: bytes, fileName: f.name });
    await next.initialized;
    if (mesh) { scene.remove(mesh); mesh.dispose(); }
    mesh = next; flipped = false;
    // PLY は「下が +Y」で書かれていることが多いので、最初から上下を直しておく
    if (/\.ply$/i.test(f.name)) flip();
    scene.add(mesh);
    goHome(true);
    walkReady(true);
    $('empty').style.display = 'none';
    status('開きました。中を歩いてみてください。上下が逆なら ② の「上下を直す」を押します', 7000, true);
    if (innerWidth < 700 || innerHeight < 600) fold(true);
  } catch (e) {
    console.error(e);
    status('このファイルは開けませんでした。ガウシアン・スプラッティングのファイルか、壊れていないかを確かめてください。', 9000);
  } finally {
    busy = false; $('pick').disabled = false; $('pickWhy').style.display = 'none';
  }
};

// いちばん大事な所(点の集まっている真ん中)の少し手前に立つ
function goHome(measure) {
  if (!mesh) return;
  if (measure || !home) {
    mesh.updateMatrixWorld(true);
    const box = mesh.getBoundingBox(true).applyMatrix4(mesh.matrixWorld);
    const c = box.getCenter(new THREE.Vector3()), sz = box.getSize(new THREE.Vector3());
    const r = Math.max(0.5, Math.min(Math.max(sz.x, sz.z), 200));
    home = { c, r };
    setSpeed(Math.max(0.3, Math.min(r * 0.25, 20)));
  }
  rig.position.set(home.c.x, home.c.y, home.c.z + home.r * 0.35);
  rig.quaternion.identity(); camera.quaternion.identity(); camera.position.set(0, 0, 0);
}
function flip() { if (!mesh) return; flipped = !flipped; mesh.quaternion.set(flipped ? 1 : 0, 0, 0, flipped ? 0 : 1); mesh.updateMatrixWorld(true); }
$('flipBtn').onclick = () => { flip(); goHome(true); };
$('homeBtn').onclick = () => goHome(false);
$('slowBtn').onclick = () => { setSpeed(speed / 2); status('ゆっくりにしました', 2000, true); };
$('fastBtn').onclick = () => { setSpeed(speed * 2); status('速くしました', 2000, true); };

// ---------- 説明 ----------
const help = $('help');
help.textContent = '';
for (const [t, d] of coarse
  ? [['進む:', '左下の丸を押したまま、行きたい方へずらす'], ['見回す:', '画面を1本指でなぞる'], ['横へずれる:', '画面を2本指でなぞる']]
  : [['進む:', 'W A S D か 矢印キー(Shift で速い)'], ['見回す:', 'マウスでドラッグ'], ['上下:', 'R で上がる・F で下がる']]) {
  const p = document.createElement('div'); const b = document.createElement('b'); b.textContent = t; p.append(b, ' ' + d); help.appendChild(p);
}

// ---------- 動かす ----------
walkReady(false);
renderer.setAnimationLoop(() => {
  try {
    controls.fpsMovement.extraMove.set(joy.x, 0, joy.y);
    controls.update(rig);
  } catch (e) { console.error(e); }
  renderer.render(scene, camera);
});
window.__ready = true;
