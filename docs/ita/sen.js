// 線の札(ドル円): チャートの写真 → 線・入る値段・損切り・利確・向きの一言
// 写真の読み取りは Claude(api.anthropic.com)。キーは使う人の端末の localStorage にだけ置く。
import { Anthropic } from './vendor/anthropic-sdk-1.17.0.mjs';

const $ = id => document.getElementById(id);
const KEYK = 'sen_key';
const MODEL = 'claude-opus-5-5';
const RR = 1.2;          // リスクリワード
const MIN_STOP = 0.08;   // 損切りの最小幅(円)。これより近いと手数料負けしやすい
const MAX_FILE = 25 * 1024 * 1024;

const store = {
  get: k => { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } },
  set: (k, v) => { try { localStorage.setItem(k, v); return true; } catch (e) { return false; } },
  del: k => { try { localStorage.removeItem(k); } catch (e) { /* なにもしない */ } },
};
let sessionKey = '';  // 保存できない端末(プライベート閲覧など)でも、開いている間は使えるように
const key = () => store.get(KEYK) || sessionKey;

let IMG1 = null, IMG2 = null;   // {canvas, w, h, b64, type, name}
let R = null;                   // 読み取りの結果
let SEL = -1;                   // 選んだ入り方
let CAL = null;                 // 目盛り合わせの途中: [{price,y}]
let busy = false;
let GEN = 0;                    // 写真を入れ替えるたびに増やす(古い読み取り結果を、新しい写真に描かないため)

// ---------------------------------------------------------------- 画像を、Claude がそのまま読む大きさにそろえる(座標がずれないように)
// https://platform.claude.com/docs/en/build-with-claude/vision-coordinates (Claude 4.7 以降: 長辺 2576px・4784 視覚トークン)
function resizedSize(w, h, maxEdge = 2576, maxTok = 4784) {
  const fits = (a, b) => Math.ceil(a / 28) * 28 <= maxEdge && Math.ceil(b / 28) * 28 <= maxEdge && Math.ceil(a / 28) * Math.ceil(b / 28) <= maxTok;
  if (fits(w, h)) return [w, h];
  if (h > w) { const [hh, ww] = resizedSize(h, w, maxEdge, maxTok); return [ww, hh]; }
  const asp = w / h; let lo = 1, hi = w;
  while (lo + 1 < hi) { const mid = (lo + hi) >> 1; if (fits(mid, Math.max(Math.round(mid / asp), 1))) lo = mid; else hi = mid; }
  return [lo, Math.max(Math.round(lo / asp), 1)];
}

async function loadImage(file) {
  if (!file) return null;
  if (!/^image\//.test(file.type)) throw new Error('画像のファイルを選んでください');
  if (file.size > MAX_FILE) throw new Error('画像が大きすぎます(25MBまで)');
  const url = URL.createObjectURL(file);
  try {
    const im = await new Promise((ok, ng) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => ng(new Error('画像を開けませんでした')); i.src = url; });
    const [w, h] = resizedSize(im.naturalWidth, im.naturalHeight);
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const g = c.getContext('2d'); g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h); g.drawImage(im, 0, 0, w, h);   // 透けた画像は白い背景に
    const b64 = c.toDataURL('image/jpeg', 0.92).split(',')[1];
    return { canvas: c, w, h, b64, type: 'image/jpeg', name: file.name };
  } finally { URL.revokeObjectURL(url); }
}

// ---------------------------------------------------------------- Claude へのお願い
const SCHEMA = {
  type: 'object', additionalProperties: false,
  required: ['axis', 'plot', 'lines', 'plans', 'bias', 'summary', 'caution'],
  properties: {
    axis: { type: 'array', items: { type: 'object', additionalProperties: false, required: ['price', 'y'], properties: { price: { type: 'number' }, y: { type: 'number' } } } },
    plot: { type: 'object', additionalProperties: false, required: ['x_left', 'x_right'], properties: { x_left: { type: 'number' }, x_right: { type: 'number' } } },
    lines: { type: 'array', items: { type: 'object', additionalProperties: false, required: ['price', 'touches', 'role', 'note'], properties: {
      price: { type: 'number' }, touches: { type: 'integer' }, role: { type: 'string', enum: ['上の線', '下の線', '抜けた線'] }, note: { type: 'string' } } } },
    plans: { type: 'array', items: { type: 'object', additionalProperties: false, required: ['kind', 'side', 'entry', 'stop', 'why'], properties: {
      kind: { type: 'string', enum: ['跳ね返り', '抜けた後の戻り'] }, side: { type: 'string', enum: ['買い', '売り'] },
      entry: { type: 'number' }, stop: { type: 'number' }, why: { type: 'string' } } } },
    bias: { type: 'object', additionalProperties: false, required: ['side', 'reason'], properties: {
      side: { type: 'string', enum: ['ロングが強い', 'ショートが強い', 'どちらでもない(線の間で売り買い)'] }, reason: { type: 'string' } } },
    summary: { type: 'string' },
    caution: { type: 'string' },
  },
};

const SYSTEM = `あなたは、ドル円(USD/JPY)の短い時間足のチャート画像から、練習用の「線の札」を作る係です。読む人は FX の初心者です。やさしい言葉で、短く書きます。売買の助言ではなく、損切りを守る練習のための目安です。

やること:
1. 目盛り(axis): 画像の右か左にある値段の目盛りの数字を、上と下を含めて3〜6個読み、それぞれの値段と、その数字(または横の目盛り線)の縦の位置 y を、画像の上端から数えたピクセルで返す。y は、渡した画像そのものの座標(0〜高さ)。小数は使ってよい。
2. 値動きの範囲(plot): ローソク足が描かれている枠の左端と右端の x(ピクセル)。
3. 線(lines): ローソク足の高値・安値が、同じ値段の近く(±0.02円以内)で2回以上止まって折り返した所を探し、強い順に最大5本。touches は止まった回数。role は、今の値段より上なら「上の線」、下なら「下の線」、一度はっきり抜けて今は反対側にあるなら「抜けた線」。note に、いつごろ止まったかを短く(例: 「5時台に2回、13時台に1回」)。一瞬だけ飛び出してすぐ戻った所は、だましとして線を崩さない。
4. 入り方(plans): 線ごとに、跳ね返りを狙う入り方を出す(上の線なら売り、下の線なら買い)。entry は線の値段。stop(損切り)は線の外側で、近くの飛び出し(だまし)より外、かつ entry から最低 0.08円 離す。はっきり抜けた線は、抜けた向きに「抜けた後の戻り」で入る案にする(上に抜けた線への戻りは買い、下に抜けた線への戻りは売り)。利確はアプリが リスクリワード${RR} で計算するので出さなくてよい。最大4つ。why は1行。
5. 向きの一言(bias): 高値と安値の切り上げ・切り下げ、どの線を抜けたかから、今「ロングが強い」「ショートが強い」「どちらでもない(線の間で売り買い)」のどれかを選び、理由を1〜2行で。長い時間足の画像があれば、それも見る。
6. summary: 全体の見方を2〜3行で。caution: 読み取りに自信がない所(目盛りが読みにくい・ドル円ではなさそう・時間足が分からない など)があれば1行で。なければ空の文字。

値段は、画像から読める細かさ(小数第3位まで)で返す。読めない値を作らない。画像がドル円のチャートでないときは、lines と plans を空にして caution に書く。`;

async function ask() {
  const content = [{ type: 'image', source: { type: 'base64', media_type: IMG1.type, data: IMG1.b64 } }];
  if (IMG2) content.push({ type: 'image', source: { type: 'base64', media_type: IMG2.type, data: IMG2.b64 } });
  content.push({ type: 'text', text: `1枚目がドル円の短い時間足のチャートで、大きさは 幅${IMG1.w}×高さ${IMG1.h} ピクセルです。座標はこの1枚目で返してください。` + (IMG2 ? '2枚目は同じ時刻の長い時間足です(向きの一言の参考)。' : '') });
  const client = new Anthropic({ apiKey: key(), dangerouslyAllowBrowser: true, maxRetries: 2, timeout: 240000 });
  const res = await client.beta.messages.create({
    model: MODEL, max_tokens: 16000,
    betas: ['server-side-fallback-2026-07-01'], fallbacks: 'default',
    thinking: { type: 'adaptive' },
    output_config: { effort: 'high', format: { type: 'json_schema', schema: SCHEMA } },
    system: SYSTEM,
    messages: [{ role: 'user', content }],
  });
  if (res.stop_reason === 'refusal') throw new Error('この画像は読み取れませんでした(断られました)。別の写真で試してください');
  if (res.stop_reason === 'max_tokens') throw new Error('読み取りが途中で切れました。もう一度押してください');
  const text = (res.content || []).filter(b => b.type === 'text').map(b => b.text).join('');
  let j; try { j = JSON.parse(text); } catch (e) { throw new Error('読み取り結果の形が崩れていました。もう一度押してください'); }
  return clean(j);
}

// 返ってきた値を、そのまま信じずに確かめる
function clean(j) {
  const num = v => (typeof v === 'number' && isFinite(v)) ? v : null;
  const str = v => (typeof v === 'string' ? v : '').slice(0, 400);
  const axis = (Array.isArray(j.axis) ? j.axis : []).map(a => ({ price: num(a && a.price), y: num(a && a.y) })).filter(a => a.price !== null && a.y !== null).slice(0, 12);
  const plot = j.plot && num(j.plot.x_left) !== null && num(j.plot.x_right) !== null ? { x_left: j.plot.x_left, x_right: j.plot.x_right } : null;
  const ROLES = ['上の線', '下の線', '抜けた線'];
  const lines = (Array.isArray(j.lines) ? j.lines : []).map(l => ({ price: num(l && l.price), touches: Math.max(0, Math.min(99, Math.round(num(l && l.touches) || 0))), role: ROLES.includes(l && l.role) ? l.role : '上の線', note: str(l && l.note) })).filter(l => l.price !== null).slice(0, 8);
  const plans = (Array.isArray(j.plans) ? j.plans : []).map(p => {
    const entry = num(p && p.entry), stop = num(p && p.stop);
    if (entry === null || stop === null || entry === stop) return null;
    const side = p.side === '売り' ? '売り' : '買い', d = side === '買い' ? 1 : -1;
    if ((entry - stop) * d <= 0) return null;   // 損切りが逆側にある案は捨てる
    const risk = Math.abs(entry - stop);
    return { kind: p.kind === '抜けた後の戻り' ? '抜けた後の戻り' : '跳ね返り', side, entry, stop, take: entry + d * RR * risk, risk, why: str(p.why) };
  }).filter(Boolean).slice(0, 6);
  const BIAS = ['ロングが強い', 'ショートが強い', 'どちらでもない(線の間で売り買い)'];
  const bias = { side: BIAS.includes(j.bias && j.bias.side) ? j.bias.side : 'どちらでもない(線の間で売り買い)', reason: str(j.bias && j.bias.reason) };
  return { axis, plot, lines, plans, bias, summary: str(j.summary), caution: str(j.caution) };
}

// ---------------------------------------------------------------- 値段 → 画像の縦位置(目盛りから、まっすぐな線をあてはめる)
function fitAxis(axis) {
  if (!axis || axis.length < 2) return null;
  const n = axis.length, mp = axis.reduce((s, a) => s + a.price, 0) / n, my = axis.reduce((s, a) => s + a.y, 0) / n;
  let sxy = 0, sxx = 0; for (const a of axis) { sxy += (a.price - mp) * (a.y - my); sxx += (a.price - mp) ** 2; }
  if (sxx === 0) return null;
  const b = sxy / sxx; if (!(b < 0)) return null;   // 値段が上がるほど、画像では上(y が小さい)のはず
  return p => my + b * (p - mp);
}

const f3 = v => v.toFixed(3);
const COL = { '上の線': '#ffb020', '下の線': '#22c8ff', '抜けた線': '#6dff95' };

function draw() {
  if (!IMG1 || !R) return;
  const c = $('out'), g = c.getContext('2d');
  c.width = IMG1.w; c.height = IMG1.h; g.drawImage(IMG1.canvas, 0, 0);
  const Y = fitAxis(R.axis);
  if (!Y) { $('next').textContent = '目盛りを読み取れなかったので、線を描けません。下の「⚙ 管理 → 目盛りを合わせ直す」で、目盛りを2か所押してください。'; return; }
  const x0 = R.plot ? Math.max(0, Math.min(IMG1.w, R.plot.x_left)) : 0, x1 = R.plot ? Math.max(x0 + 10, Math.min(IMG1.w, R.plot.x_right)) : IMG1.w;
  const fs = Math.max(12, Math.round(IMG1.w / 60)), lw = Math.max(1, Math.round(IMG1.w / 800));   // 細い線・文字は左端(右端=いまの値段を隠さない)
  g.font = `bold ${fs}px sans-serif`; g.textBaseline = 'bottom';
  const label = (txt, x, y, col, align) => {
    g.textAlign = align; const w = g.measureText(txt).width, pad = 4, bx = align === 'right' ? x - w - pad : x - pad;
    g.fillStyle = 'rgba(0,0,0,.65)'; g.fillRect(bx, y - fs - 2, w + pad * 2, fs + 4); g.fillStyle = col; g.fillText(txt, x, y);
  };
  for (const l of R.lines) {
    const y = Y(l.price); if (!(y > -50 && y < IMG1.h + 50)) continue;
    g.strokeStyle = COL[l.role]; g.globalAlpha = 0.8; g.lineWidth = lw; g.setLineDash([]);
    g.beginPath(); g.moveTo(x0, y); g.lineTo(x1, y); g.stroke();
    g.globalAlpha = 1; label(`${f3(l.price)}(${l.touches}回)`, x0 + 6, y - 3, COL[l.role], 'left');
  }
  const p = R.plans[SEL];
  if (p) {
    const xs = x0 + (x1 - x0) * 0.42, xe = x0 + (x1 - x0) * 0.82;   // 入る・損切り・利確は真ん中あたりに(右端は空ける)
    for (const [v, col, name] of [[p.entry, '#ffffff', '入る'], [p.stop, '#ff5a5a', '損切り'], [p.take, '#6dff95', '利確']]) {
      const y = Y(v); g.strokeStyle = col; g.lineWidth = lw; g.setLineDash([lw * 4, lw * 3]);
      g.beginPath(); g.moveTo(xs, y); g.lineTo(xe, y); g.stroke();
      label(`${name} ${f3(v)}`, xs + 6, y - 3, col, 'left');
    }
    g.setLineDash([]);
  }
}

const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function showResult() {
  $('s3').hidden = false; SEL = R.plans.length ? 0 : -1;
  $('next').textContent = R.plans.length ? '次にやること: 下の入り方を押すと、画像に「入る・損切り・利確」が出ます。値段が線に来たら、自分で入るか決めてください。' : '入り方の案はありませんでした。線だけ参考にしてください。';
  renderCards(); draw(); $('calib').disabled = false; if ($('ent')) renderNote();
}

function renderCards() {
  let h = `<div class="step"><div class="bias">向きの一言: ${esc(R.bias.side)}</div><div>${esc(R.bias.reason)}</div><div class="meta" style="margin-top:6px">${esc(R.summary)}</div>${R.caution ? `<div class="why">⚠ ${esc(R.caution)}</div>` : ''}</div>`;
  if (R.plans.length) h += '<h3 style="font-size:16px;margin:14px 0 4px">入り方(押すと画像に出ます)</h3>';
  R.plans.forEach((p, i) => {
    const cls = p.kind === '抜けた後の戻り' ? 'ret' : (p.side === '買い' ? 'buy' : 'sell');
    const near = p.risk < MIN_STOP - 1e-9 ? `<div class="why">⚠ 損切りまで ${(p.risk * 100).toFixed(1)}銭 と近いです。手数料負けしやすいので、8銭以上を勧めます。</div>` : '';
    h += `<div class="card ${i === SEL ? 'sel' : ''}" data-i="${i}"><b class="${cls}">${esc(p.kind)}・${esc(p.side)}</b>  入る <b>${f3(p.entry)}</b> / 損切り <b>${f3(p.stop)}</b> / 利確 <b>${f3(p.take)}</b><div class="meta">${esc(p.why)}(損切りまで ${(p.risk * 100).toFixed(1)}銭・利確まで ${(p.risk * RR * 100).toFixed(1)}銭)</div>${near}</div>`;
  });
  if (R.lines.length) {
    h += '<h3 style="font-size:16px;margin:14px 0 4px">線</h3>';
    for (const l of R.lines) h += `<div class="meta"><b style="color:${COL[l.role]}">${f3(l.price)} ${esc(l.role)}(${l.touches}回)</b> ${esc(l.note)}</div>`;
  }
  h += '<p class="meta" style="margin-top:10px">値段は写真から読んだので、0.01円ほどずれることがあります。実際の注文画面の値段で確かめてください。練習用の目安で、売買の助言ではありません。</p>';
  $('res').innerHTML = h;
  document.querySelectorAll('#res .card').forEach(el => el.onclick = () => { SEL = +el.dataset.i; renderCards(); draw(); if ($('ent')) renderNote(); });
}

// ---------------------------------------------------------------- 画面の動き
function refreshUI() {
  const hasKey = !!key();
  $('prep').hidden = hasKey;
  $('s1').classList.toggle('dim', !hasKey); $('s2').classList.toggle('dim', !hasKey); if ($('s4')) $('s4').classList.toggle('dim', !hasKey);
  $('f1').disabled = !hasKey || busy; $('f2').disabled = !hasKey || busy;
  const ready = hasKey && IMG1 && !busy;
  $('run').disabled = !ready;
  $('runwhy').textContent = busy ? '' : !hasKey ? '↑ 準備が終わると使えます' : !IMG1 ? '↑ 先に①で写真を入れてください' : '';
}

$('savekey').onclick = () => {
  const v = $('key').value.trim();
  if (!/^sk-ant-[A-Za-z0-9_\-]{10,}$/.test(v)) { $('keymsg').textContent = '⚠ キーの形が違います(sk-ant- で始まる文字です)'; return; }
  if (!store.set(KEYK, v)) { sessionKey = v; $('keymsg').textContent = 'この端末は保存できないので、画面を閉じるまでだけ使えます'; }
  $('key').value = ''; refreshUI();
};
$('delkey').onclick = () => { store.del(KEYK); sessionKey = ''; $('delmsg').textContent = '消しました'; refreshUI(); };

async function pick(n) {
  const f = $('f' + n).files[0]; if (!f) return;
  try {
    const im = await loadImage(f);
    GEN++; CAL = null; $('calmsg').textContent = '';
    if (n === 1) { IMG1 = im; R = null; SEL = -1; $('s3').hidden = true; $('calib').disabled = true; if ($('ent')) renderNote(); } else IMG2 = im;
    $('d' + n).classList.add('has'); $('l' + n).textContent = '✓ ' + f.name + '(押すと入れ替えます)';
  } catch (e) { $('runmsg').textContent = '⚠ ' + e.message; }
  refreshUI();
}
$('f1').onchange = () => pick(1); $('f2').onchange = () => pick(2);

$('run').onclick = async () => {
  if (busy || !IMG1 || !key()) return;
  busy = true; refreshUI(); $('runmsg').innerHTML = '<span class="spin"></span>読み取り中です(30秒〜1分ほど)…';
  const gen = GEN;
  try {
    const r = await ask();
    if (gen !== GEN) { $('runmsg').textContent = '写真が入れ替わったので、前の読み取り結果は捨てました。もう一度「線を引く」を押してください'; return; }
    R = r; $('runmsg').textContent = ''; showResult(); $('s3').scrollIntoView({ behavior: 'smooth' });
  }
  catch (e) {
    const s = e && e.status;
    $('runmsg').textContent = s === 401 ? '⚠ キーが使えません。⚙ 管理でキーを消して、入れ直してください'
      : s === 429 ? '⚠ 混み合っているか、利用の上限に達しました。少し待ってから押してください'
      : s === 400 && /credit|balance/i.test(String(e.message)) ? '⚠ Anthropic の残高が足りません。松田さんに知らせてください'
      : (e && e.message && !s && /[ぁ-んァ-ン一-龥]/.test(e.message)) ? '⚠ ' + e.message
      : '⚠ 読み取りに失敗しました。通信を確かめて、もう一度押してください';
  }
  finally { busy = false; refreshUI(); }
};

// 目盛りを合わせ直す: 画像の目盛りを2か所押して、値段を入れる
$('calib').onclick = () => { if (!R) return; CAL = []; $('calmsg').textContent = '画像の中の、1つ目の目盛りの数字を押してください'; $('s3').scrollIntoView({ behavior: 'smooth' }); };
$('out').addEventListener('click', ev => {
  if (!CAL) return;
  const c = $('out'), r = c.getBoundingClientRect(), y = (ev.clientY - r.top) * c.height / r.height;
  const v = parseFloat((prompt('押した所の値段を入れてください(例: 104.40)') || '').replace(/[^\d.]/g, ''));
  if (!isFinite(v)) { $('calmsg').textContent = '値段が読めませんでした。もう一度押してください'; return; }
  CAL.push({ price: v, y });
  if (CAL.length < 2) { $('calmsg').textContent = '2つ目の目盛りの数字を押してください(1つ目と離れた所)'; return; }
  if (!fitAxis(CAL)) { CAL = []; $('calmsg').textContent = '上下が逆か、同じ値段です。最初からやり直してください'; return; }
  R.axis = CAL; CAL = null; $('calmsg').textContent = '✓ 合わせ直しました'; draw();
});

$('zoom').onclick = () => { const w = $('outwrap'); w.classList.toggle('big'); $('zoom').textContent = w.classList.contains('big') ? '画像を元の大きさに戻す' : '画像を大きくする'; };

// ---------------------------------------------------------------- ④ 記録(入った・見送った → 利確・損切り・手で閉じた)
// 端末の localStorage にだけ置く。キーとは別の場所(sen_note)。外へは送らない。
const NOTEK = 'sen_note';
const NOTE_MAX = 2000;
const OUTS = { take: '利確で終わった', stop: '損切りで終わった', hand: '損切りを動かした・手で閉じた' };
const isOut = k => typeof k === 'string' && Object.keys(OUTS).includes(k);
const okT = v => typeof v === 'number' && isFinite(v) && isFinite(new Date(v).getTime());
function loadNote() {
  try {
    const a = JSON.parse(store.get(NOTEK) || '[]');
    const num = v => typeof v === 'number' && isFinite(v);
    // 壊れた記録・手で書き換えた記録は、形を確かめてから使う(画面を止めない)
    return Array.isArray(a) ? a.filter(x => x && typeof x === 'object' && okT(x.t) && num(x.entry) && num(x.stop) && num(x.take) && x.entry !== x.stop && (x.act === 'in' || x.act === 'skip'))
      .map(x => ({ t: x.t, act: x.act, kind: String(x.kind || '').slice(0, 20), side: x.side === '売り' ? '売り' : '買い', entry: x.entry, stop: x.stop, take: x.take,
        bias: String(x.bias || '').slice(0, 40), out: isOut(x.out) ? x.out : null, tc: okT(x.tc) ? x.tc : null, exit: num(x.exit) ? x.exit : null })).slice(-NOTE_MAX) : [];
  } catch (e) { return []; }
}
let NOTE = loadNote();
let NOTE_SAVED = true;
let LAST = { key: '', t: 0 };   // ★二度押しを1回にする
// ★ほかのタブ(ホーム画面のアプリとブラウザなど)の記録を消さないように、変える直前に読み直す
function edit(fn) { NOTE = loadNote(); const r = fn(); NOTE = NOTE.slice(-NOTE_MAX); NOTE_SAVED = store.set(NOTEK, JSON.stringify(NOTE)); renderNote(); return r; }
const pad = v => String(v).padStart(2, '0');
const hhmm = t => { const d = new Date(t); return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const ymdhm = t => { if (!okT(t)) return ''; const d = new Date(t); return `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const planText = n => `${esc(n.kind)}・${esc(n.side)} 入る ${f3(n.entry)} / 損切り ${f3(n.stop)} / 利確 ${f3(n.take)}`;
// ★R は保存した値段から出す(あとで利確の割合を変えても、昔の記録は変わらない)。損切りまでの幅を 1 とした損益
function rOf(n) {
  const d = n.side === '売り' ? -1 : 1, risk = Math.abs(n.entry - n.stop);
  const px = n.out === 'take' ? n.take : n.out === 'stop' ? n.stop : n.out === 'hand' ? n.exit : null;
  return px === null || !(risk > 0) ? null : (px - n.entry) * d / risk;
}
const rTxt = r => `${r >= 0 ? '+' : ''}${r.toFixed(1)}`;
const OPEN_OLD = 3 * 24 * 3600 * 1000;   // 3日たっても終わっていない「入った」は知らせる

function addNote(act) {
  const p = R && R.plans[SEL];
  if (!p) return;
  const k = [act, p.kind, p.side, p.entry, p.stop].join('|'), now = Date.now();
  if (LAST.key === k && now - LAST.t < 3000) return;   // 3秒以内の同じ押し直しは1回
  LAST = { key: k, t: now };
  edit(() => NOTE.push({ t: now, act, kind: p.kind, side: p.side, entry: p.entry, stop: p.stop, take: p.take, bias: R.bias.side, out: null, tc: null, exit: null }));
  $('notewhy').textContent = !NOTE_SAVED ? '⚠ 保存できませんでした(端末の空きが無いか、プライベート閲覧です)。この記録は画面を閉じると消えます'
    : act === 'in' ? '✓ 「入った」を残しました。終わったら下で、どう終わったかを押してください' : '✓ 「見送った」を残しました';
}

function closeNote(t, out) {
  if (!isOut(out)) return;
  let exit = null;
  if (out === 'hand') {
    const v = parseFloat((prompt('手で閉じた値段を入れてください(例: 150.120)。分からなければ空のままで OK') || '').replace(/[^\d.]/g, ''));
    exit = isFinite(v) && v > 0 ? v : null;
  }
  edit(() => { const n = NOTE.find(x => x.t === t && x.act === 'in' && !x.out); if (n) { n.out = out; n.tc = Date.now(); n.exit = exit; } });
}

function delOne(t) {
  if (!confirm('この記録を1件消します(押し間違いのとき用)。よろしいですか?')) return;
  edit(() => { const i = NOTE.findIndex(x => x.t === t); if (i >= 0) NOTE.splice(i, 1); });
}

function renderNote() {
  const p = R && R.plans[SEL];
  $('ent').disabled = !p; $('skp').disabled = !p;
  $('notesel').innerHTML = p ? `いま選んでいる入り方: <b>${planText(p)}</b>` : '';
  if (!p) $('notewhy').textContent = '↑ ②で線を引いて結果が出たら、入り方のカードを押すと使えます';
  else if (/結果が出たら/.test($('notewhy').textContent)) $('notewhy').textContent = '';
  const now = Date.now(), open = NOTE.filter(n => n.act === 'in' && !n.out);
  $('noteopen').innerHTML = open.length ? '<h3 style="font-size:16px;margin:12px 0 4px">終わったら、どう終わったかを押す</h3>' + open.map(n =>
    `<div class="trade"><div>${hhmm(n.t)} ${planText(n)}${now - n.t > OPEN_OLD ? '<div class="why">⚠ 3日以上 そのままです。終わっていたら、どう終わったかを押してください</div>' : ''}</div>` +
    Object.keys(OUTS).map(k => `<button data-t="${n.t}" data-o="${k}">${OUTS[k]}</button>`).join('') + `<button data-del="${n.t}">押し間違い(消す)</button></div>`).join('') : '';
  document.querySelectorAll('#noteopen button[data-o]').forEach(b => b.onclick = () => closeNote(+b.dataset.t, b.dataset.o));
  document.querySelectorAll('#noteopen button[data-del]').forEach(b => b.onclick = () => delOne(+b.dataset.del));
  const ins = NOTE.filter(n => n.act === 'in'), done = ins.filter(n => n.out);
  const tk = done.filter(n => n.out === 'take').length, st = done.filter(n => n.out === 'stop').length, hd = done.filter(n => n.out === 'hand').length;
  const rs = done.map(rOf).filter(r => r !== null), sumR = rs.reduce((a, b) => a + b, 0), noPx = done.length - rs.length;
  $('notesum').innerHTML = NOTE.length ? `これまで: 入った <b>${ins.length}</b>回(まだ終わっていない <b>${open.length}</b>回)・見送った <b>${NOTE.length - ins.length}</b>回` +
    (done.length ? `<br>終わった ${done.length}回: 利確 <b class="okc">${tk}</b>・損切り <b class="ngc">${st}</b>・損切りを動かした/手で閉じた <b>${hd}</b>` +
      `<br><b>決めた損切りか利確で終わった割合 ${Math.round((tk + st) / done.length * 100)}%</b>` +
      `<br>損益の合計 <b class="${sumR >= 0 ? 'okc' : 'ngc'}">${rTxt(sumR)}</b>(損切り1回ぶんの損を 1 として数えた値。損切り1回=−1・利確1回=+${RR})` +
      (noPx ? `<br><span class="why">⚠ 手で閉じた ${noPx}回は値段が無いので、合計に入っていません</span>` : '') : '') +
    (NOTE_SAVED ? '' : '<div class="why">⚠ この端末は記録を保存できません(空きが無いか、プライベート閲覧)。画面を閉じると消えます</div>') : 'まだ記録はありません。';
  $('notelist').innerHTML = NOTE.slice(-20).reverse().map(n => {
    const what = n.act === 'skip' ? '見送った' : n.out ? OUTS[n.out] : '入った(まだ終わっていない)';
    const r = rOf(n);
    return `<div class="meta">${hhmm(n.t)} <b>${what}</b>${r === null ? '' : `(${rTxt(r)})`} ${planText(n)} <button data-del="${n.t}" style="padding:2px 8px;font-size:13px">消す</button></div>`;
  }).join('');
  document.querySelectorAll('#notelist button[data-del]').forEach(b => b.onclick = () => delOne(+b.dataset.del));
}

if ($('ent')) {   // ★古い画面(html)と新しい部品(js)が混ざっても、ほかの所を止めない
  $('ent').onclick = () => addNote('in');
  $('skp').onclick = () => addNote('skip');
  $('noteexp').onclick = () => {
    NOTE = loadNote();
    if (!NOTE.length) { $('expmsg').textContent = 'まだ記録がありません'; return; }
    // 文字の先頭が = + - @ だと表計算が式として動かすので、' を付けて文字のままにする(数字はそのまま)
    const q = v => { let x = String(v == null ? '' : v); if (typeof v === 'string' && /^[=+\-@\t\r\n]/.test(x)) x = "'" + x; return `"${x.replace(/"/g, '""')}"`; };
    const rows = [['入った時刻', '入った/見送った', '入り方', '向き', '入る', '損切り', '利確', '向きの一言', '終わり方', '手で閉じた値段', '終わった時刻', '損益(損切り1回=-1)']]
      .concat(NOTE.map(n => { const r = rOf(n); return [ymdhm(n.t), n.act === 'in' ? '入った' : '見送った', n.kind, n.side, n.entry, n.stop, n.take, n.bias, n.out ? OUTS[n.out] : '', n.exit === null ? '' : n.exit, ymdhm(n.tc), r === null ? '' : Math.round(r * 100) / 100]; }));
    const blob = new Blob(['\ufeff' + rows.map(r => r.map(q).join(',')).join('\r\n')], { type: 'text/csv' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `線の札_記録_${ymdhm(Date.now()).slice(0, 10).replace(/\//g, '-')}.csv`;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    $('expmsg').textContent = `✓ ${NOTE.length}件を書き出しました`;
  };
  $('notedel').onclick = () => {
    NOTE = loadNote();
    if (!NOTE.length) { $('ndelmsg').textContent = 'まだ記録がありません'; return; }
    if (!confirm(`記録 ${NOTE.length}件を全部消します。元に戻せません。よろしいですか?`)) return;
    NOTE = []; store.del(NOTEK); NOTE_SAVED = true; renderNote(); $('ndelmsg').textContent = '消しました';
  };
  window.addEventListener('storage', e => { if (e.key === NOTEK) { NOTE = loadNote(); renderNote(); } });   // ほかのタブで変わったら映す
}

refreshUI();
if ($('ent')) renderNote();
