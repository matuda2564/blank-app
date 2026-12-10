// 松田さんの入り方を調べる: XS(MT5)の取引履歴の、1回1回の「入った瞬間」に、画面の指標がどうなっていたかを再現して数える。
// 使い方: node tools/ita_matsuda.js <取引履歴(MT5 のレポート .html / .htm / .csv)> <PAXG 1分足のフォルダ(paxg1m)> [出力の .md]
//
// ★本物の取引履歴は、リポジトリに入れない(blank-app のきまり 2)。セッションの作業場所で使い、使い終わったら消す。
// ★指標の計算は、板ラダーの画面の部品(scStructure・scSignals)をそのまま読み込んで使う(書き写さない)。
// ★値段は PAXG(Binance)の1分足で再現する。XS の値段とは少しずれる(差はレポートに出す)。
// ★MT5 の時刻は業者のサーバーの時刻(多くは冬 GMT+2・夏 GMT+3)。決め打ちせず、約定値と PAXG の値段がいちばん合う時差を探す。
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');

const [, , HIST, PAXG, OUT] = process.argv;
if (!HIST || !PAXG) { console.error('使い方: node tools/ita_matsuda.js <取引履歴> <paxg1m のフォルダ> [出力.md]'); process.exit(2); }

function loadCore() {
  const html = fs.readFileSync(path.join(__dirname, '..', 'docs', 'ita', 'ladder.html'), 'utf8');
  const a = html.indexOf('// ================= v41: 1分用「押し目終了」合図の計算'), b = html.indexOf("if (typeof module !== 'undefined') module.exports", a);
  if (a < 0 || b < 0) throw new Error('ladder.html の中に、合図の計算のかたまりが見つからない');
  const ctx = { module: { exports: {} }, Math, Number, Array, Float64Array, Int8Array, Int32Array, Infinity, NaN, isNaN };
  vm.createContext(ctx); vm.runInContext(html.slice(a, html.indexOf('\n', b) + 1), ctx, { timeout: 5000 }); return ctx.module.exports;
}

// ---- 取引履歴を読む(MT5 のレポートの「ポジション」の表、または CSV) ----
const TYPE = s => /buy|買/i.test(s) ? 1 : /sell|売/i.test(s) ? -1 : 0;
const NUM = s => { const x = parseFloat(String(s).replace(/[\s, ]/g, '')); return isFinite(x) ? x : NaN; };
const TIME = s => { const m = String(s).match(/(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?/); return m ? Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0)) : NaN; };  // 業者の時刻のまま(あとで時差を引く)
function rowsOf(text) {
  if (/<t[dr][\s>]/i.test(text)) {
    return [...text.matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/gi)].map(m => [...m[1].matchAll(/<t[dh][^>]*>([\s\S]*?)<\/t[dh]>/gi)].map(c => c[1].replace(/<[^>]+>/g, '').replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').trim()));
  }
  return text.split(/\r?\n/).map(l => l.split(/\t|,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map(c => c.replace(/^"|"$/g, '').trim()));
}
function parseTrades(file) {
  const raw = fs.readFileSync(file); let text = raw.toString('utf8'); if (raw[0] === 0xff && raw[1] === 0xfe) text = raw.toString('utf16le');   // MT5 の HTML は UTF-16 のことがある
  const rows = rowsOf(text), out = [];
  for (const r of rows) {
    // ポジションの行: 時間 / ポジション番号 / 銘柄 / タイプ / 数量 / 価格 / S/L / T/P / 時間 / 価格 / … / 損益
    const ti = r.findIndex(c => !isNaN(TIME(c))); if (ti < 0) continue;
    const t2i = r.findIndex((c, k) => k > ti && !isNaN(TIME(c))); if (t2i < 0) continue;
    const typ = r.slice(ti + 1, t2i).map(TYPE).find(x => x !== 0); if (!typ) continue;
    const sym = r.slice(ti + 1, t2i).find(c => /XAU|GOLD|金/i.test(c)); if (!sym) continue;
    const nums = r.slice(ti + 1, t2i).filter(c => /^\s*\d{1,2}[,\s]?\d{3}\.\d+\s*$/.test(c)).map(NUM).filter(x => x > 500 && x < 20000);   // 金の値段(小数点つきで 500〜20000。ポジション番号は小数点が無いので入らない)
    const ent = nums[0], exPx = NUM(r[t2i + 1]);
    if (!(ent > 0) || !(exPx > 0)) continue;
    out.push({ tSrv: TIME(r[ti]), side: typ, ent, tExSrv: TIME(r[t2i]), ex: exPx, vol: r.slice(ti + 1, t2i).map(NUM).find(x => isFinite(x) && x > 0 && x < 100) || null, profit: NUM(r[r.length - 1]) });
  }
  return out.sort((a, b) => a.tSrv - b.tSrv);
}

function loadBars(dir) {
  const m = new Map();
  for (const f of fs.readdirSync(dir).filter(f => /^\d{4}-\d{2}-\d{2}\.csv$/.test(f)).sort())
    for (const line of fs.readFileSync(path.join(dir, f), 'utf8').split('\n').slice(1)) { const a = line.split(','); if (a.length < 5) continue; const b = { t: +a[0], o: +a[1], h: +a[2], l: +a[3], c: +a[4] }; if (b.t > 0 && b.c > 0) m.set(b.t, b); }
  return [...m.values()].sort((x, y) => x.t - y.t);
}
function agg(bars, min) {   // 1分足 → min分足(始まりの時刻でまとめる)
  const ms = min * 60000, out = []; let cur = null;
  for (const b of bars) { const k = Math.floor(b.t / ms) * ms; if (!cur || cur.t !== k) { if (cur) out.push(cur); cur = { t: k, o: b.o, h: b.h, l: b.l, c: b.c }; } else { cur.h = Math.max(cur.h, b.h); cur.l = Math.min(cur.l, b.l); cur.c = b.c; } }
  if (cur) out.push(cur); return out;
}
const idxAt = (arr, t) => { let lo = 0, hi = arr.length - 1, r = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (arr[m].t <= t) { r = m; lo = m + 1; } else hi = m - 1; } return r; };

function main() {
  const core = loadCore(), trades = parseTrades(HIST), bars = loadBars(PAXG);
  if (!trades.length) { console.error('取引が1件も読めなかった(金の取引の行が見つからない)'); process.exit(1); }
  if (bars.length < 1000) { console.error('PAXG の1分足が足りない'); process.exit(1); }
  // ---- 時差を探す: 入った値段と、その分の PAXG の値段の差が、いちばんそろう時差(-12〜+12時間) ----
  let best = null;
  for (let h = -12; h <= 12; h++) {
    const d = trades.map(x => { const i = idxAt(bars, x.tSrv - h * 3600e3); return i >= 0 && x.tSrv - h * 3600e3 - bars[i].t < 120e3 ? x.ent - bars[i].c : null; }).filter(x => x != null).sort((a, b) => a - b);
    if (d.length < Math.max(3, trades.length * 0.5)) continue;
    const med = d[d.length >> 1], mad = d.map(x => Math.abs(x - med)).sort((a, b) => a - b)[d.length >> 1];
    if (!best || mad < best.mad) best = { h, med, mad, n: d.length };
  }
  if (!best) { console.error('取引の時刻と PAXG の値段が合わない(期間が重なっていない可能性)'); process.exit(1); }
  const off = best.h * 3600e3;
  // ---- 各時間足の流れ(画面と同じ計算) ----
  const TF = { '1m': 1, '5m': 5, '15m': 15, '1h': 60, '4h': 240 }, S = {};
  for (const [k, m] of Object.entries(TF)) { const b = m === 1 ? bars : agg(bars, m); S[k] = { b, st: core.scStructure(b) }; }
  const sig1 = core.scSignals(bars);
  function feat(t, side) {   // t = 入った時刻(UTC)。その時点で「確定していた足」だけで見る
    const f = { side, jst: (new Date(t).getUTCHours() + 9) % 24 };
    for (const [k, m] of Object.entries(TF)) { const x = S[k]; const i = idxAt(x.b, t - m * 60000); f[k] = i >= 0 ? x.st.state[i] : null; }   // 終わっていた足
    const i1 = idxAt(bars, t - 60000); const A = i1 >= 0 ? S['1m'].st.A[i1] : NaN, P = i1 >= 0 ? bars[i1].c : NaN;
    let sg = null;
    for (let k = sig1.length - 1; k >= 0; k--) { if (sig1[k].t > t - 60000) continue; if (sig1[k].t < t - 6 * 60000) break; if (sig1[k].sgn === side) { sg = sig1[k]; break; } }
    f.sig5 = !!sg; f.sigWide = sg ? sg.R > 2.7 : null;
    const st = S['1m'].st; f.dH2 = i1 >= 0 && A > 0 ? (st.H2[i1] - P) / A : null; f.dL2 = i1 >= 0 && A > 0 ? (P - st.L2[i1]) / A : null;
    const i15 = idxAt(bars, t - 16 * 60000); f.mv15 = i15 >= 0 && A > 0 ? side * (P - bars[i15].c) / A : null;   // 入る前15分の動き(入った向きにプラス)
    return f;
  }
  const T = trades.map(x => { const t = x.tSrv - off, f = feat(t, x.side), i = idxAt(bars, t); return { ...x, t, f, res: x.side * (x.ex - x.ent), gap: i >= 0 ? x.ent - bars[i].c - best.med : null }; });
  // 比べる相手: 同じ期間の、全部の1分足から買い・売りに入った場合
  const t0 = Math.min(...T.map(x => x.t)) - 86400e3, t1 = Math.max(...T.map(x => x.t)) + 86400e3, base = [];
  for (let i = 0; i < bars.length; i += 7) { if (bars[i].t < t0 || bars[i].t > t1) continue; base.push(feat(bars[i].t, 1), feat(bars[i].t, -1)); }
  // ---- 特徴ごとに: 松田さんが入ったときの割合 / ふだんの割合 / 松田さんの勝ち ----
  const F = [
    ['画面の合図が5分以内に出ていた(同じ向き)', f => f.sig5],
    ['4時間足と同じ向き', f => f['4h'] === f.side], ['4時間足と逆向き', f => f['4h'] === -f.side],
    ['1時間足と同じ向き', f => f['1h'] === f.side], ['15分足と同じ向き', f => f['15m'] === f.side],
    ['5分足と同じ向き', f => f['5m'] === f.side], ['1分足と同じ向き', f => f['1m'] === f.side], ['1分足と逆向き(押し目・戻りの最中)', f => f['1m'] === -f.side],
    ['入る前15分で、入る向きに 1ATR以上 動いていた(追いかけ)', f => f.mv15 != null && f.mv15 >= 1], ['入る前15分で、逆向きに 1ATR以上 動いていた(逆張り)', f => f.mv15 != null && f.mv15 <= -1],
    ['日本時間 9〜15時', f => f.jst >= 9 && f.jst < 15], ['日本時間 15〜21時', f => f.jst >= 15 && f.jst < 21], ['日本時間 21〜3時', f => f.jst >= 21 || f.jst < 3], ['日本時間 3〜9時', f => f.jst >= 3 && f.jst < 9],
  ];
  const pc = x => (x * 100).toFixed(0) + '%', usd = x => (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(2);
  let md = `# 松田さんの入り方(XS の取引履歴 × 画面の指標の再現)\n\n`;
  md += `- 取引 ${T.length}回(${new Date(T[0].t).toISOString().slice(0, 10)}〜${new Date(T[T.length - 1].t).toISOString().slice(0, 10)})・買い ${T.filter(x => x.side > 0).length} / 売り ${T.filter(x => x.side < 0).length}\n`;
  md += `- 業者の時刻 = 世界時 ${best.h >= 0 ? '+' : ''}${best.h}時間 と判定(約定値と PAXG の値段の差がいちばんそろう時差・合った件数 ${best.n})。XS と PAXG の値段の差(中央) ${usd(best.med)}ドル\n`;
  const W = T.filter(x => x.res > 0).length; md += `- 値幅の結果(手数料・スワップ前): 1回あたり平均 ${usd(T.reduce((s, x) => s + x.res, 0) / T.length)}ドル/オンス・勝ち ${pc(W / T.length)}\n\n`;
  md += `| どんなとき | 松田さんが入ったとき | ふだん(全部の時間) | 何倍よく入るか | その形で入った回の勝ち | 1回あたり(ドル/オンス) |\n|---|---|---|---|---|---|\n`;
  for (const [nm, fn] of F) {
    const a = T.filter(x => fn(x.f)), pb = base.filter(fn).length / base.length, pa = a.length / T.length;
    md += `| ${nm} | ${a.length}回(${pc(pa)}) | ${pc(pb)} | ${pb > 0 ? (pa / pb).toFixed(2) + '倍' : '―'} | ${a.length ? pc(a.filter(x => x.res > 0).length / a.length) : '―'} | ${a.length ? usd(a.reduce((s, x) => s + x.res, 0) / a.length) : '―'} |\n`;
  }
  md += `\n「何倍よく入るか」が1より大きい形 = 松田さんが選んで入っている形。回数が少ないうちは参考。\n`;
  const g = T.map(x => x.gap).filter(x => x != null).sort((a, b) => a - b);
  if (g.length) md += `\n## 約定のずれ(参考)\nXS の約定値 − その分の PAXG の終値 − いつもの差: 中央 ${usd(g[g.length >> 1])} / 下から1割 ${usd(g[Math.floor(g.length * 0.1)])} / 上から1割 ${usd(g[Math.floor(g.length * 0.9)])} ドル(1分足の終値との比較なので、目安)\n`;
  if (OUT) fs.writeFileSync(OUT, md); else console.log(md);
}
main();
