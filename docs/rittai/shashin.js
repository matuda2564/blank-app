import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { WalkControls, startRecording, download } from './controls.js';
window.__boot = true; // ここまで来たら画面の部品は届いている(boot.js の見張りを止める)

const $ = id => document.getElementById(id);
const toast = (msg, ms = 3000) => { const t = $('toast'); t.textContent = msg; t.style.display = 'block'; clearTimeout(toast._t); toast._t = setTimeout(() => t.style.display = 'none', ms); };
const status = s => { $('status').textContent = s; };

// ---------- 画面 ----------
const canvas = $('view');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene(); scene.background = new THREE.Color(0x0b0f17);
const camera = new THREE.PerspectiveCamera(60, innerWidth / innerHeight, 0.01, 500);
// 写真の横幅が画面に収まるように画角を決める(縦長のスマホでも写真全体が見える)
let imgTanX = Math.tan(55 / 2 * Math.PI / 180) * 1.5;
function fitFov() {
  camera.aspect = innerWidth / innerHeight;
  const need = 2 * Math.atan(imgTanX / camera.aspect) * 180 / Math.PI;
  camera.fov = Math.min(110, Math.max(55, need));
  camera.updateProjectionMatrix();
}
addEventListener('resize', () => { renderer.setSize(innerWidth, innerHeight); fitFov(); });

// 歩ける範囲: 撮った位置のまわり(前に進みすぎると写真の外へ出るので止める)
let RANGE = { x: 1.2, zf: 2.5, zb: 1.2 };
const walk = new WalkControls(camera, canvas, {
  eye: 0, speed: 0.8, runMul: 2.5, flyMul: 1,
  groundAt: () => 0,
  tryMove: (x, z, nx, nz) => ({ x: Math.max(-RANGE.x, Math.min(RANGE.x, nx)), z: Math.max(-RANGE.zf, Math.min(RANGE.zb, nz)) }),
});
walk.attachJoystick($('joy'), $('joy').querySelector('i'));
walk.enabled = false;
const orbit = new OrbitControls(camera, canvas); orbit.enabled = false; orbit.enableDamping = true;
let view = 'walk';

// ---------- ① 写真を入れる ----------
let srcImage = null; // ImageBitmap(縮めたもの)
let busy = false;      // ②を処理している間は写真を入れ替えない
let loadingImg = 0;    // 写真を読み込んでいる途中(この間は②を押せない)
let thumbUrl = null;
const MAX_SIDE = 2048, MAX_PIXELS = 60e6, MIN_SIDE = 32;
async function setImageFromBlob(blob) {
  if (busy) { toast('いま立体にしています。終わってから入れてください'); return; }
  if (!blob || !/^image\//.test(blob.type || 'image/')) { toast('画像のファイルを選んでください'); return; }
  if (blob.size > 40e6) { toast('写真が大きすぎます(40MBまで)'); return; }
  let bmp = null;
  loadingImg++; $('make').disabled = true;
  try {
    // まず大きさだけ調べる(縦横の画素数が極端な画像は断る)
    const dims = await new Promise((res, rej) => { const u = URL.createObjectURL(blob); const im = new Image(); im.onload = () => { URL.revokeObjectURL(u); res([im.naturalWidth, im.naturalHeight]); }; im.onerror = () => { URL.revokeObjectURL(u); rej(new Error('bad')); }; im.src = u; });
    const [w, h] = dims;
    if (!w || !h) throw new Error('bad');
    if (w * h > MAX_PIXELS) { toast('写真の画素数が多すぎます(6000万画素まで)。小さくしてから入れてください', 5000); return; }
    if (Math.max(w, h) / Math.min(w, h) > 8) { toast('写真が細長すぎます(長い辺が短い辺の8倍までにしてください)', 5000); return; }
    if (Math.min(w, h) < MIN_SIDE) { toast('写真が小さすぎるか、細長すぎます(短い辺が32画素以上の写真にしてください)', 5000); return; }
    // 展開するときに長い辺 2048 画素まで縮める(メモリを使いすぎない)
    const s = Math.min(1, MAX_SIDE / Math.max(w, h));
    bmp = await createImageBitmap(blob, { imageOrientation: 'from-image', resizeWidth: Math.max(1, Math.round(w * s)), resizeHeight: Math.max(1, Math.round(h * s)), resizeQuality: 'high' });
  } catch (e) { toast('この写真は読めませんでした'); return; }
  finally { loadingImg--; if (srcImage && !busy && loadingImg === 0) $('make').disabled = false; }
  if (srcImage && srcImage.close) srcImage.close();
  srcImage = bmp;
  if (thumbUrl) URL.revokeObjectURL(thumbUrl);
  thumbUrl = URL.createObjectURL(blob);
  const th = $('thumb'); th.src = thumbUrl; th.style.display = 'block';
  $('s2').classList.remove('off'); $('make').disabled = false; $('makeWhy').textContent = '';
  status('写真を入れました。②の「立体にする」を押してください。');
}
$('file').onchange = e => { const f = e.target.files && e.target.files[0]; if (f) setImageFromBlob(f); e.target.value = ''; };
const drop = $('drop');
['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => { const f = e.dataTransfer.files && e.dataTransfer.files[0]; if (f) setImageFromBlob(f); });
addEventListener('paste', e => { const it = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image/')); if (it) setImageFromBlob(it.getAsFile()); });
$('pick').onclick = () => $('file').click();
$('sample').onclick = async () => { const r = await fetch('sample_sky.jpg'); setImageFromBlob(await r.blob()); };

// ---------- ② 立体にする(奥行きをAIで読む) ----------
let depthPipe = null;
async function getPipe() {
  if (depthPipe) return depthPipe;
  $('bar').style.display = 'block';
  status('AIの部品を読み込んでいます(最初の1回だけ・約27MB)…');
  const tf = await import('https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.7.1/dist/transformers.min.js');
  tf.env.allowLocalModels = false;
  const MODEL = 'onnx-community/depth-anything-v2-small', REV = '4472b7362082ad9968fee890ca0f1e5aca36b93d'; // 版を固定(勝手に中身が変わらないように)
  const files = {};
  const progress = p => {
    if (p.status === 'progress' && p.total) { files[p.file] = [p.loaded, p.total]; let a = 0, b = 0; for (const [x, y] of Object.values(files)) { a += x; b += y; } $('bar').firstElementChild.style.width = (a / b * 100).toFixed(0) + '%'; }
  };
  let device = 'wasm';
  try { if (navigator.gpu && await navigator.gpu.requestAdapter()) device = 'webgpu'; } catch (_) {}
  try {
    depthPipe = await tf.pipeline('depth-estimation', MODEL, { revision: REV, device, dtype: device === 'webgpu' ? 'fp16' : 'q8', progress_callback: progress });
  } catch (e) {
    if (device !== 'wasm') depthPipe = await tf.pipeline('depth-estimation', MODEL, { revision: REV, device: 'wasm', dtype: 'q8', progress_callback: progress });
    else throw e;
  }
  depthPipe._tf = tf;
  return depthPipe;
}

function imageToCanvas(img, maxSide) {
  const s = Math.min(1, maxSide / Math.max(img.width, img.height));
  const c = document.createElement('canvas'); c.width = Math.round(img.width * s); c.height = Math.round(img.height * s);
  c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); return c;
}

let mesh = null, backdrop = null, depthData = null, texCanvas = null;
$('make').onclick = async () => {
  if (!srcImage || busy || loadingImg) return;
  busy = true; $('make').disabled = true; $('sample').disabled = true; $('pick').disabled = true;
  try {
    const pipe = await getPipe();
    status('奥行きを読み取っています…(数秒〜30秒)');
    $('bar').firstElementChild.style.width = '100%';
    texCanvas = imageToCanvas(srcImage, 2048);
    const small = imageToCanvas(srcImage, 518);
    const raw = pipe._tf.RawImage.fromCanvas(small);
    const out = await pipe(raw);
    const d = out.predicted_depth; // 近いほど大きい(相対的な逆奥行き)
    const [h, w] = d.dims.length === 3 ? d.dims.slice(1) : d.dims;
    depthData = { w, h, data: Float32Array.from(d.data) };
    buildMesh();
    $('s3').classList.remove('off'); lockStep3(false);
    status('できました。③で中を歩いてください。');
    $('empty').style.display = 'none';
    if (innerWidth < 600) { $('panel').classList.add('folded'); $('fold').textContent = 'メニュー'; }
  } catch (e) {
    console.error(e);
    status('うまくいきませんでした。');
    toast(/fetch|network|load/i.test(String(e && e.message)) ? 'AIの部品を読み込めませんでした。通信を確かめて、もう一度押してください。' : 'うまくいきませんでした。もう一度押すか、別の写真で試してください。', 5000);
  } finally { busy = false; $('make').disabled = false; $('sample').disabled = false; $('pick').disabled = false; $('bar').style.display = 'none'; }
};

// ---------- 立体を組み立てる ----------
let style = 'photo';
const FOV = 55; // 写真を撮ったときの画角(だいたい)
function buildMesh() {
  if (!depthData) return;
  if (mesh) { scene.remove(mesh); mesh.geometry.dispose(); mesh.material.dispose(); if (mesh.material.map) mesh.material.map.dispose(); }
  const { w, h, data } = depthData;
  let mn = Infinity, mx = -Infinity; for (const v of data) { if (v < mn) mn = v; if (v > mx) mx = v; }
  const strength = +$('depth').value;
  const aspect = texCanvas.width / texCanvas.height;
  const GW = Math.max(2, Math.min(w, 320)), GH = Math.max(2, Math.round(GW / aspect));
  const tanY = Math.tan(FOV / 2 * Math.PI / 180), tanX = tanY * aspect;
  const sample = (u, v) => { const x = Math.min(w - 1, Math.max(0, u * (w - 1))), y = Math.min(h - 1, Math.max(0, v * (h - 1))); const i = Math.floor(x), j = Math.floor(y), fx = x - i, fy = y - j, i1 = Math.min(w - 1, i + 1), j1 = Math.min(h - 1, j + 1);
    return (1 - fx) * (1 - fy) * data[j * w + i] + fx * (1 - fy) * data[j * w + i1] + (1 - fx) * fy * data[j1 * w + i] + fx * fy * data[j1 * w + i1]; };
  const pos = new Float32Array(GW * GH * 3), uv = new Float32Array(GW * GH * 2), dist = new Float32Array(GW * GH);
  for (let j = 0; j < GH; j++) for (let i = 0; i < GW; i++) {
    const u = i / (GW - 1), v = j / (GH - 1);
    const disp = (sample(u, v) - mn) / (mx - mn + 1e-6);             // 0(遠い)〜1(近い)
    const D = 1 / (0.12 + disp * (0.9 * strength) + 0.02) * 0.6;       // 奥行き(m のつもり)
    const k = j * GW + i; dist[k] = D;
    pos[k * 3] = (u * 2 - 1) * tanX * D; pos[k * 3 + 1] = (1 - v * 2) * tanY * D; pos[k * 3 + 2] = -D;
    uv[k * 2] = u; uv[k * 2 + 1] = 1 - v;
  }
  // 奥行きが急に変わる所(物の境目)はつながない → 伸びた膜にならない
  const idx = [];
  const tear = 0.08 + 0.05 / strength;
  for (let j = 0; j < GH - 1; j++) for (let i = 0; i < GW - 1; i++) {
    const a = j * GW + i, b = a + 1, c = a + GW, e = c + 1;
    const ok = (p, q, r) => { const m1 = Math.min(dist[p], dist[q], dist[r]), m2 = Math.max(dist[p], dist[q], dist[r]); return (m2 - m1) / m1 < tear; };
    if (ok(a, c, b)) idx.push(a, c, b);
    if (ok(b, c, e)) idx.push(b, c, e);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  g.setIndex(idx);
  const tex = new THREE.CanvasTexture(style === 'manga' ? mangaCanvas(texCanvas) : texCanvas);
  tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
  if (style === 'dots') {
    const pg = new THREE.BufferGeometry(); pg.setAttribute('position', g.getAttribute('position')); pg.setAttribute('uv', g.getAttribute('uv'));
    const cols = new Float32Array(GW * GH * 3); const ctx = texCanvas.getContext('2d'); const id = ctx.getImageData(0, 0, texCanvas.width, texCanvas.height).data;
    for (let k = 0; k < GW * GH; k++) { const x = Math.round(uv[k * 2] * (texCanvas.width - 1)), y = Math.round((1 - uv[k * 2 + 1]) * (texCanvas.height - 1)); const o = (y * texCanvas.width + x) * 4; cols[k * 3] = (id[o] / 255) ** 2.2; cols[k * 3 + 1] = (id[o + 1] / 255) ** 2.2; cols[k * 3 + 2] = (id[o + 2] / 255) ** 2.2; }
    pg.setAttribute('color', new THREE.BufferAttribute(cols, 3));
    mesh = new THREE.Points(pg, new THREE.PointsMaterial({ size: 0.012, vertexColors: true, sizeAttenuation: true }));
    tex.dispose();
  } else {
    mesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: tex, side: THREE.DoubleSide }));
  }
  scene.add(mesh);
  // 後ろに同じ写真をぼかして貼る(物の境目のすき間から黒が見えないように)
  if (backdrop) { scene.remove(backdrop); backdrop.geometry.dispose(); backdrop.material.map?.dispose(); backdrop.material.dispose(); backdrop = null; }
  if (style !== 'dots') {
    let far = 0; for (const v of dist) far = Math.max(far, v); far *= 1.08;
    const bc = document.createElement('canvas'); bc.width = 256; bc.height = Math.max(2, Math.round(256 / aspect));
    const bx = bc.getContext('2d'); bx.filter = 'blur(6px) brightness(0.8)'; bx.drawImage(texCanvas, 0, 0, bc.width, bc.height);
    const bt = new THREE.CanvasTexture(bc); bt.colorSpace = THREE.SRGBColorSpace;
    backdrop = new THREE.Mesh(new THREE.PlaneGeometry(2 * tanX * far * 1.3, 2 * tanY * far * 1.3), new THREE.MeshBasicMaterial({ map: bt, depthWrite: false }));
    backdrop.position.z = -far; backdrop.renderOrder = -1; scene.add(backdrop);
  }
  // 歩ける範囲を写真の奥行きに合わせる
  let near = Infinity; for (const v of dist) near = Math.min(near, v);
  RANGE = { x: near * tanX * 0.9, zf: near * 0.85, zb: near * 0.6 };
  imgTanX = tanX; fitFov();
  setView(view);
}
function mangaCanvas(src) {
  const c = document.createElement('canvas'); c.width = src.width; c.height = src.height;
  const ctx = c.getContext('2d'); ctx.drawImage(src, 0, 0);
  const im = ctx.getImageData(0, 0, c.width, c.height), p = im.data, W = c.width, Hh = c.height;
  const g = new Float32Array(W * Hh); for (let i = 0; i < W * Hh; i++) g[i] = 0.3 * p[i * 4] + 0.59 * p[i * 4 + 1] + 0.11 * p[i * 4 + 2];
  for (let y = 0; y < Hh; y++) for (let x = 0; x < W; x++) {
    const i = y * W + x;
    const gx = (g[i + (x < W - 1 ? 1 : 0)] - g[i - (x > 0 ? 1 : 0)]), gy = (g[i + (y < Hh - 1 ? W : 0)] - g[i - (y > 0 ? W : 0)]);
    const edge = Math.min(1, Math.hypot(gx, gy) / 60);
    let tone = g[i] > 170 ? 255 : g[i] > 95 ? (((x + y) % 4 === 0) ? 70 : 245) : 40; // 白・網点・黒の3段
    const v = Math.round(tone * (1 - edge) + 10 * edge);
    p[i * 4] = p[i * 4 + 1] = p[i * 4 + 2] = v;
  }
  ctx.putImageData(im, 0, 0); return c;
}
function resetView() {
  if (view === 'walk') { walk.place(0, 0, 0); }
  else { orbit.target.set(0, 0, -1.5); camera.position.set(0.8, 0.4, 0.8); orbit.update(); }
}
$('depth').oninput = () => { clearTimeout(buildMesh._t); buildMesh._t = setTimeout(buildMesh, 120); };
document.querySelectorAll('[data-style]').forEach(b => b.onclick = () => { style = b.dataset.style; document.querySelectorAll('[data-style]').forEach(x => x.classList.toggle('on', x === b)); buildMesh(); });
function setView(v) {
  view = v; document.querySelectorAll('[data-view]').forEach(b => b.classList.toggle('on', b.dataset.view === v));
  walk.enabled = v === 'walk'; orbit.enabled = v === 'look';
  $('joy').style.display = (v === 'walk' && matchMedia('(pointer:coarse)').matches && depthData) ? 'block' : 'none';
  resetView(); showHelp();
}
document.querySelectorAll('[data-view]').forEach(b => b.onclick = () => setView(b.dataset.view));
$('reset').onclick = resetView;
function showHelp() {
  const coarse = matchMedia('(pointer:coarse)').matches, h = $('help'); h.textContent = '';
  const add = (t, d) => { const p = document.createElement('div'); const b = document.createElement('b'); b.textContent = t; p.append(b, ' ' + d); h.appendChild(p); };
  if (view === 'walk') {
    if (coarse) { add('進む:', '左下の丸を押したまま、行きたい方へずらす'); add('向きを変える:', '画面をなぞる'); }
    else { add('進む:', 'W A S D か ↑↓'); add('向きを変える:', 'マウスで画面をドラッグ'); }
  } else { add('回す:', coarse ? '1本指でなぞる' : 'ドラッグ'); add('近づく:', coarse ? '2本指で広げる' : 'ホイール'); }
}
function lockStep3(lock) {
  document.querySelectorAll('#s3 button, #s3 input').forEach(el => el.disabled = lock);
  $('s3why').style.display = lock ? 'block' : 'none';
}
setView('walk'); lockStep3(true);

// ---------- 録画 ----------
let rec = null;
$('recBtn').onclick = async () => {
  if (!rec) {
    rec = startRecording(canvas, 30);
    if (!rec) { toast('この端末では録画できません。画面収録の機能を使ってください。', 4000); return; }
    $('recBtn').classList.add('on'); $('recBtn').textContent = '■ 録画を止めて保存'; toast('録画中です。動かしてください。');
  } else {
    const r = rec; rec = null; $('recBtn').classList.remove('on'); $('recBtn').textContent = '● 録画をはじめる';
    const blob = await r.stop(); download(blob, `rittai_${Date.now()}.${r.ext}`); toast('動画を保存しました');
  }
};
$('fold').onclick = () => { const p = $('panel'); p.classList.toggle('folded'); $('fold').textContent = p.classList.contains('folded') ? 'メニュー' : 'たたむ'; };

// ---------- 動かす ----------
const clock = new THREE.Clock();
(function frame() {
  const dt = clock.getDelta();
  if (view === 'walk' && depthData) walk.update(dt); else if (view === 'look') orbit.update();
  renderer.render(scene, camera);
  if (rec) rec.frame();
  requestAnimationFrame(frame);
})();
window.__ready = true;
