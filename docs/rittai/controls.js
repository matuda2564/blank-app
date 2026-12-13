// 歩く操作(キーボード・マウスのドラッグ・スマホの指)を1か所にまとめる。
// 街の画面と写真の画面の両方で使う。
// 外から渡すもの:
//   camera     … three.js のカメラ
//   el         … 操作を受け取る要素(canvas)
//   tryMove(x, z, nx, nz) → 動いたあとの位置 {x, z}(壁で止める・範囲に収める)
//   groundAt(x, z) → その場所の地面の高さ
export class WalkControls {
  constructor(camera, el, opt = {}) {
    this.camera = camera;
    this.el = el;
    this.tryMove = opt.tryMove || ((x, z, nx, nz) => ({ x: nx, z: nz }));
    this.groundAt = opt.groundAt || (() => 0);
    this.eye = opt.eye ?? 1.6;
    this.speed = opt.speed ?? 4;        // 歩く速さ(1秒あたり)
    this.runMul = opt.runMul ?? 4;
    this.flyMul = opt.flyMul ?? 12;
    this.yaw = 0; this.pitch = 0;
    this.pos = { x: 0, y: 0, z: 0 };
    this.keys = new Set();
    this.joy = { x: 0, y: 0 };
    this.run = false;
    this.fly = false;
    this.flyH = 60;
    this.enabled = true;
    this._look = null;
    this._joyId = null;
    this._bind();
  }

  place(x, z, yaw = this.yaw) {
    this.pos.x = x; this.pos.z = z; this.yaw = yaw; this.pitch = 0;
    this.pos.y = this.groundAt(x, z) + this.eye;
  }

  _bind() {
    const el = this.el;
    // 文字を入れる所では何も受け取らない。ボタンの上のスペース・Enter は「押す」に使う(歩く操作に取らない)
    const isTyping = e => { const t = e.target && e.target.tagName; if (['INPUT', 'SELECT', 'TEXTAREA'].includes(t)) return true; return ['BUTTON', 'SUMMARY', 'A', 'LABEL'].includes(t) && (e.key === ' ' || e.key === 'Enter'); };
    this._kd = e => { if (!this.enabled || isTyping(e)) return; const k = e.key.toLowerCase(); if (['w', 'a', 's', 'd', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright', 'shift', 'q', 'e', ' '].includes(k)) { this.keys.add(k); if (k.startsWith('arrow') || k === ' ') e.preventDefault(); } };
    this._ku = e => this.keys.delete(e.key.toLowerCase());
    window.addEventListener('keydown', this._kd);
    window.addEventListener('keyup', this._ku);
    window.addEventListener('blur', () => this.keys.clear());
    el.style.touchAction = 'none';
    el.addEventListener('pointerdown', e => {
      if (!this.enabled) return;
      if (this._look) return;
      this._look = { id: e.pointerId, x: e.clientX, y: e.clientY };
      el.setPointerCapture?.(e.pointerId);
    });
    el.addEventListener('pointermove', e => {
      if (!this._look || e.pointerId !== this._look.id) return;
      const dx = e.clientX - this._look.x, dy = e.clientY - this._look.y;
      this._look.x = e.clientX; this._look.y = e.clientY;
      const s = e.pointerType === 'touch' ? 0.006 : 0.004;
      this.yaw -= dx * s;
      this.pitch = Math.max(-1.45, Math.min(1.45, this.pitch - dy * s));
    });
    const end = e => { if (this._look && e.pointerId === this._look.id) this._look = null; };
    el.addEventListener('pointerup', end);
    el.addEventListener('pointercancel', end);
  }

  // 画面左下の丸い操作盤(スマホ用)。base は外側の丸、knob は内側の丸
  attachJoystick(base, knob) {
    const R = () => base.clientWidth / 2;
    const set = (cx, cy) => {
      const r = base.getBoundingClientRect();
      let dx = cx - (r.left + r.width / 2), dy = cy - (r.top + r.height / 2);
      const m = Math.hypot(dx, dy), max = R();
      if (m > max) { dx *= max / m; dy *= max / m; }
      knob.style.transform = `translate(${dx}px, ${dy}px)`;
      this.joy.x = dx / max; this.joy.y = dy / max;
    };
    base.style.touchAction = 'none';
    base.addEventListener('pointerdown', e => { e.stopPropagation(); this._joyId = e.pointerId; base.setPointerCapture?.(e.pointerId); set(e.clientX, e.clientY); });
    base.addEventListener('pointermove', e => { if (e.pointerId === this._joyId) set(e.clientX, e.clientY); });
    const end = e => { if (e.pointerId !== this._joyId) return; this._joyId = null; this.joy.x = 0; this.joy.y = 0; knob.style.transform = ''; };
    base.addEventListener('pointerup', end);
    base.addEventListener('pointercancel', end);
  }

  update(dt) {
    dt = Math.min(dt, 0.1);
    const k = this.keys;
    let f = 0, s = 0;
    if (k.has('w') || k.has('arrowup')) f += 1;
    if (k.has('s') || k.has('arrowdown')) f -= 1;
    if (k.has('d')) s += 1;
    if (k.has('a')) s -= 1;
    if (k.has('arrowleft')) this.yaw += 1.8 * dt;
    if (k.has('arrowright')) this.yaw -= 1.8 * dt;
    f += -this.joy.y; s += this.joy.x;
    const mag = Math.hypot(f, s); if (mag > 1) { f /= mag; s /= mag; }
    let v = this.speed * ((this.run || k.has('shift')) ? this.runMul : 1) * (this.fly ? this.flyMul : 1);
    const sy = Math.sin(this.yaw), cy = Math.cos(this.yaw);
    // 前 = -z を yaw で回す
    const dx = (-sy * f + cy * s) * v * dt, dz = (-cy * f - sy * s) * v * dt;
    if (dx || dz) {
      if (this.fly) { this.pos.x += dx; this.pos.z += dz; const p = this.tryMove(this.pos.x, this.pos.z, this.pos.x, this.pos.z, true); this.pos.x = p.x; this.pos.z = p.z; }
      else { const p = this.tryMove(this.pos.x, this.pos.z, this.pos.x + dx, this.pos.z + dz, false); this.pos.x = p.x; this.pos.z = p.z; }
    }
    if (this.fly) {
      if (k.has('e') || k.has(' ')) this.flyH += 30 * dt * (k.has('shift') ? 4 : 1);
      if (k.has('q')) this.flyH -= 30 * dt * (k.has('shift') ? 4 : 1);
      this.flyH = Math.max(5, Math.min(800, this.flyH));
      const g = this.groundAt(this.pos.x, this.pos.z);
      this.pos.y += ((g + this.flyH) - this.pos.y) * Math.min(1, dt * 4);
    } else {
      const g = this.groundAt(this.pos.x, this.pos.z) + this.eye;
      this.pos.y += (g - this.pos.y) * Math.min(1, dt * 10);
    }
    const c = this.camera;
    c.position.set(this.pos.x, this.pos.y, this.pos.z);
    c.rotation.order = 'YXZ';
    c.rotation.set(this.pitch, this.yaw, 0);
  }

  dispose() {
    window.removeEventListener('keydown', this._kd);
    window.removeEventListener('keyup', this._ku);
  }
}

// 画面(canvas)を動画として保存する。対応していない端末では null を返す
// credit(文字の配列)を渡すと、動画の右下にその文字を焼き込む(データの出典を動画にも残すため)。
// そのときは、描くたびに返り値の frame() を呼ぶ。
export function startRecording(canvas, fps = 30, credit = null) {
  if (!canvas.captureStream || typeof MediaRecorder === 'undefined') return null;
  const types = ['video/mp4;codecs=avc1', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
  const type = types.find(t => MediaRecorder.isTypeSupported?.(t));
  if (!type) return null;
  let src = canvas, frame = () => {};
  if (credit && credit.length) {
    const out = document.createElement('canvas');
    out.width = canvas.width; out.height = canvas.height;
    const g = out.getContext('2d');
    if (!out.captureStream || !g) return null;
    const fs0 = Math.max(12, Math.round(out.height / 48));
    frame = () => {
      if (out.width !== canvas.width || out.height !== canvas.height) { out.width = canvas.width; out.height = canvas.height; }
      g.drawImage(canvas, 0, 0);
      // 文字の大きさは、いちばん長い行が横幅に収まるように決める(縦長の画面で切れないように)
      let fs = fs0; g.font = `${fs}px system-ui, sans-serif`;
      const widest = Math.max(...credit.map(t => g.measureText(t).width));
      const room = out.width * 0.96;
      if (widest > room) { fs = Math.max(8, Math.floor(fs * room / widest)); g.font = `${fs}px system-ui, sans-serif`; }
      g.textAlign = 'right'; g.textBaseline = 'bottom';
      g.lineWidth = Math.max(2, fs / 5); g.strokeStyle = 'rgba(0,0,0,.75)'; g.fillStyle = '#fff';
      credit.forEach((t, i) => { const y = out.height - fs * 0.6 - (credit.length - 1 - i) * fs * 1.3; g.strokeText(t, out.width - out.width * 0.02, y); g.fillText(t, out.width - out.width * 0.02, y); });
    };
    frame();
    src = out;
  }
  const stream = src.captureStream(fps);
  const rec = new MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: 8_000_000 });
  const chunks = [];
  rec.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
  const done = new Promise(res => { rec.onstop = () => res(new Blob(chunks, { type: type.split(';')[0] })); });
  rec.start(500);
  return { stop: () => { rec.stop(); return done; }, frame, ext: type.includes('mp4') ? 'mp4' : 'webm' };
}

export function download(blob, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

// マウスや指でボタンを押したあとは、ボタンから手を離す(続けて押すスペースキーが、同じボタンをもう一度押してしまわないように)
// キーボードで押したとき(detail が 0)はそのままにする
document.addEventListener('click', e => { const b = e.target && e.target.closest && e.target.closest('button'); if (b && e.detail > 0) b.blur(); });
