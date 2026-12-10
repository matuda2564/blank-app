// 自動の答え合わせ: 板ラダーの本番の合図(1分足の押し目終了)を、ためた1分足で『あとから』回して、成績を記録する。
// 使い方: node tools/ita_forward.js <ためる場所>    → <ためる場所>/forward/summary.json と forward/<源>.json
//
// ★合図と出口の計算は、docs/ita/ladder.html の中の部品(scSignals・scSim)をそのまま読み込んで使う。
//   書き写さないので、画面と答え合わせが食い違うことはない(画面の部品を直せば、答え合わせも同じに変わる)。
// ★置き方は画面の自動記録と同じ: 合図の次の足の始値で入る・入った足から損切りを見る・+1R から1R幅で追う・最大40本。
//   損切り幅が 2.7ドルより広い合図は見送り(画面の『見送り(損切り幅が広い)』と同じ)。
// ★PAXG は、合図を決めた研究(2025-11〜2026-10)のあと=2026-11-01 から数える。研究で見ていない期間だけ。
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');

const ROOT = process.argv[2];
if (!ROOT) { console.error('使い方: node tools/ita_forward.js <ためる場所>'); process.exit(2); }
const LADDER = path.join(__dirname, '..', 'docs', 'ita', 'ladder.html');
const RULE = { rmax: 2.7, K: 40, entry: '次の足の始値', exit: '+1Rから1R幅で追う・最大40本', costs: [0.28, 0.38, 0.48] };
const SOURCES = [
  { id: 'PAXG', name: 'PAXG(Binance・研究と同じデータ源)', dir: 'paxg1m', start: Date.UTC(2026, 10, 1) },
  { id: 'GOLD', name: 'ゴールド(Hyperliquid・板ラダーの画面と同じデータ源)', dir: 'c/GOLD/1m', start: null },
];

// ---- 画面の部品を読み込む(合図の計算のかたまりだけ) ----
function loadCore() {
  const html = fs.readFileSync(LADDER, 'utf8');
  const a = html.indexOf('// ================= v41: 1分用「押し目終了」合図の計算');
  const endMark = "if (typeof module !== 'undefined') module.exports";
  const b = html.indexOf(endMark, a);
  if (a < 0 || b < 0) throw new Error('ladder.html の中に、合図の計算のかたまりが見つからない');
  const code = html.slice(a, html.indexOf('\n', b) + 1);
  const ctx = { module: { exports: {} }, Math, Number, Array, Float64Array, Int8Array, Int32Array, Infinity, NaN, isNaN };
  vm.createContext(ctx); vm.runInContext(code, ctx, { timeout: 5000 });
  const m = ctx.module.exports;
  if (typeof m.scSignals !== 'function' || typeof m.scSim !== 'function') throw new Error('部品が読めない');
  return m;
}

function loadBars(dir) {
  const d = path.join(ROOT, dir); if (!fs.existsSync(d)) return [];
  const m = new Map();
  for (const f of fs.readdirSync(d).filter(f => /^\d{4}-\d{2}-\d{2}\.csv$/.test(f)).sort())
    for (const line of fs.readFileSync(path.join(d, f), 'utf8').split('\n').slice(1)) {
      const a = line.split(','); if (a.length < 6) continue;
      const b = { t: +a[0], o: +a[1], h: +a[2], l: +a[3], c: +a[4] };
      if (Number.isSafeInteger(b.t) && b.t % 60000 === 0 && [b.o, b.h, b.l, b.c].every(x => isFinite(x) && x > 0) && b.l <= Math.min(b.o, b.c) && b.h >= Math.max(b.o, b.c)) m.set(b.t, b);
    }
  return [...m.values()].sort((x, y) => x.t - y.t);
}

function stats(tr, cost) {
  const n = tr.length; if (!n) return { n: 0 };
  const p = tr.map(x => x.gross - cost), mean = p.reduce((s, x) => s + x, 0) / n, win = p.filter(x => x > 0).length / n;
  // 日ごとの平均で t 値(同じ日の取引は似た動きをするので、1件ずつより控えめな数え方)
  const byDay = new Map(); tr.forEach((x, i) => { const k = Math.floor(x.t / 86400000); byDay.set(k, (byDay.get(k) || 0) + p[i]); });
  const dv = [...byDay.values()], dm = dv.reduce((s, x) => s + x, 0) / dv.length, sd = Math.sqrt(dv.reduce((s, x) => s + (x - dm) ** 2, 0) / Math.max(1, dv.length - 1));
  // 1回あたり平均のぶれの幅(95%): 日を1かたまりとして5,000回 選び直す(同じ材料なら毎回同じ数字)
  const dn = new Map(); tr.forEach(x => { const k = Math.floor(x.t / 86400000); dn.set(k, (dn.get(k) || 0) + 1); });
  const keys = [...byDay.keys()], S = keys.map(k => byDay.get(k)), C = keys.map(k => dn.get(k)), bs = []; let seed = 12345;
  const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  for (let b = 0; b < 5000; b++) { let a = 0, c = 0; for (let i = 0; i < S.length; i++) { const k = Math.floor(rnd() * S.length); a += S[k]; c += C[k]; } bs.push(a / c); }
  bs.sort((x, y) => x - y);
  return { n, mean: +mean.toFixed(4), win: +win.toFixed(4), sum: +(mean * n).toFixed(2), days: dv.length, t: sd > 0 ? +(dm / sd * Math.sqrt(dv.length)).toFixed(2) : null,
    lo: +bs[Math.floor(0.025 * bs.length)].toFixed(4), hi: +bs[Math.floor(0.975 * bs.length)].toFixed(4) };
}

function run(core, src) {
  const bars = loadBars(src.dir);
  if (bars.length < 2000) return { id: src.id, name: src.name, note: '1分足がまだ足りない(' + bars.length + '本)', bars: bars.length };
  const start = src.start != null ? src.start : bars[0].t + 86400000;   // 画面と同じ源は、ため始めて1日の助走のあとから
  const sigs = core.scSignals(bars).filter(s => s.t >= start);
  const trades = [], lates = [], skip = { wide: 0, gap: 0, open: 0 };
  for (const s of sigs) {
    if (s.R > RULE.rmax + 1e-9) { skip.wide++; continue; }
    if (s.j + 1 >= bars.length) { skip.open++; continue; }
    const nx = bars[s.j + 1];
    if (nx.t - s.t !== 60000) { skip.gap++; continue; }                     // 次の足が抜けている
    if (s.sgn > 0 ? nx.o <= s.stop : nx.o >= s.stop) { skip.gap++; continue; }   // 次の足の始値が損切りの外側(画面も見送り)
    const r = core.scSim(bars, s, { delay: true, chkEntry: true, K: RULE.K, cost: 0 });
    if (!r) { skip.open++; continue; }                                      // まだ決着していない(最後の足まで来た)
    // 入りが1分遅れたら(手で入れるので、遅れることがある): 合図の2本あとの始値で入る
    const late = s.j + 2 < bars.length ? core.scSim(bars, Object.assign({}, s, { j: s.j + 1 }), { delay: true, chkEntry: true, K: RULE.K, cost: 0 }) : null;
    if (late) lates.push({ t: s.t, gross: late.gross });
    trades.push({ t: s.t, sgn: s.sgn, ent: +nx.o.toFixed(4), stop: +s.stop.toFixed(4), R: +r.R.toFixed(4), gross: +r.gross.toFixed(4), res: r.res, hour: new Date(s.t + 60000).getUTCHours() });
  }
  const sum = {}, good = trades.filter(x => x.hour < 6);
  RULE.costs.forEach(c => { sum['c' + c] = { all: stats(trades, c), h0_6: stats(good, c), buy: stats(trades.filter(x => x.sgn > 0), c), sell: stats(trades.filter(x => x.sgn < 0), c), late1: stats(lates, c) }; });
  const months = {}; trades.forEach(x => { const k = new Date(x.t).toISOString().slice(0, 7); (months[k] = months[k] || []).push(x); });
  const byMonth = Object.fromEntries(Object.entries(months).map(([k, v]) => [k, stats(v, 0.28)]));
  return { id: src.id, name: src.name, from: new Date(start).toISOString().slice(0, 10), to: new Date(bars[bars.length - 1].t).toISOString().slice(0, 16) + 'Z', bars: bars.length, signals: sigs.length, skip, summary: sum, byMonth, trades };
}

function main() {
  const core = loadCore(), out = path.join(ROOT, 'forward'); fs.mkdirSync(out, { recursive: true });
  const summary = { rule: RULE, research: '研究(PAXG 2025-11〜2026-10・約4,100回): コスト0.28ドル込みで 1回あたり平均 +0.12〜0.25ドル', sources: {} };
  for (const src of SOURCES) {
    const r = run(core, src);
    fs.writeFileSync(path.join(out, src.id + '.json'), JSON.stringify(r));
    const { trades, ...head } = r; summary.sources[src.id] = head;
    const a = r.summary && r.summary['c0.28'] && r.summary['c0.28'].all;
    console.log(src.id, r.note || `${r.from}〜 ${a.n}回 平均 ${a.mean}ドル/回(コスト0.28) 勝ち ${(a.win * 100).toFixed(0)}% t ${a.t}`);
  }
  fs.writeFileSync(path.join(out, 'summary.json'), JSON.stringify(summary));
}
main();
