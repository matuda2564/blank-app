// EAの合図(note の無料EAの上位3本を、確定した15分足だけで計算する)。売買はしない。画面と、試験の両方から使う。
// 足: [{t(開始の時刻ms), o, h, l, c}] 古い順。まだ確定していない最後の足は、渡さないこと。
(function (root) {
  function sma(c, n, i) { if (i + 1 < n) return null; let s = 0; for (let k = i - n + 1; k <= i; k++) s += c[k]; return s / n; }
  // 1位 GMMA: 短期6本と長期6本を、同じ順番どうしで比べる(10>45, 15>45, 20>50, 25>55, 30>60, 40>95 が全部そろえば買い。全部 逆なら売り)
  const GS = [10, 15, 20, 25, 30, 40], GL = [45, 45, 50, 55, 60, 95];
  function sigGmma(B) { const c = B.map(b => b.c); return B.map((_, i) => { if (i < 95) return 0; let up = true, dn = true; for (let k = 0; k < 6; k++) { const s = sma(c, GS[k], i), l = sma(c, GL[k], i); if (s <= l) up = false; if (s >= l) dn = false; } return up ? 1 : dn ? -1 : 0; }); }
  // 2位 ATR: 足の真ん中 ± ATR(14) を、その足の終値が超えたか(= ふだんの2倍をこえる大きな足が、端で終わった)
  function sigAtr(B, n, mult) { n = n || 14; mult = mult || 1; const tr = B.map((b, i) => i ? Math.max(b.h - b.l, Math.abs(b.h - B[i - 1].c), Math.abs(b.l - B[i - 1].c)) : b.h - b.l);
    return B.map((b, i) => { if (i < n) return 0; let a = 0; for (let k = i - n + 1; k <= i; k++) a += tr[k]; a /= n; const mid = (b.h + b.l) / 2; return b.c > mid + mult * a ? 1 : b.c < mid - mult * a ? -1 : 0; }); }
  // パラボリックSAR(ふつうの計算)。→ 各足の SAR の値
  function sar(B, step, max) { const out = new Array(B.length).fill(null); if (B.length < 3) return out; let up = B[1].c >= B[0].c, ep = up ? Math.max(B[0].h, B[1].h) : Math.min(B[0].l, B[1].l), s = up ? Math.min(B[0].l, B[1].l) : Math.max(B[0].h, B[1].h), af = step; out[1] = s;
    for (let i = 2; i < B.length; i++) { s = s + af * (ep - s);
      if (up) { s = Math.min(s, B[i - 1].l, B[i - 2].l); if (B[i].l < s) { up = false; s = ep; ep = B[i].l; af = step; } else if (B[i].h > ep) { ep = B[i].h; af = Math.min(max, af + step); } }
      else { s = Math.max(s, B[i - 1].h, B[i - 2].h); if (B[i].h > s) { up = true; s = ep; ep = B[i].h; af = step; } else if (B[i].l < ep) { ep = B[i].l; af = Math.min(max, af + step); } }
      out[i] = s; } return out; }
  // 3位 SAR 3本: 同じ15分足の上で、効き方の違う SAR を3本(0.001 / 0.01 / 0.035)。終値が3本とも上なら買い、3本とも下なら売り
  function sigSar(B) { const a = sar(B, 0.001, 0.2), b = sar(B, 0.01, 0.2), d = sar(B, 0.035, 0.2); return B.map((x, i) => { if (i < 100 || a[i] == null) return 0; return x.c > a[i] && x.c > b[i] && x.c > d[i] ? 1 : x.c < a[i] && x.c < b[i] && x.c < d[i] ? -1 : 0; }); }
  const EAS = [
    { id: 'gmma', name: 'GMMA(移動平均12本)', rank: 1, pf: '1.26 / 1.33', what: '短い移動平均6本が、長い6本をそれぞれ上回ったら買い(全部 下回ったら売り)。流れに乗る型', f: sigGmma },
    { id: 'atr', name: 'ATR(大きな足の抜け)', rank: 2, pf: '1.48 / 1.30', what: 'ふだんの2倍をこえる大きな足が、端で終わったら、その向きへ。出るのは まれ', f: B => sigAtr(B, 14, 1) },
    { id: 'sar', name: 'SAR 3本', rank: 3, pf: '1.17 / 1.25', what: '効き方の違う SAR 3本の、全部の上なら買い・全部の下なら売り。流れに乗る型', f: sigSar },
  ];
  // 合図 → 取引の列。記事と同じ「ドテン」: 買いの合図で買い、売りの合図が出るまで持つ(合図なしの間は、持ったまま)。入るのは、合図が出た足の次の足の始値
  function trades(B, sig, cost) { const T = []; let pos = 0, ent = 0, et = 0, ei = 0;
    for (let i = 0; i < B.length - 1; i++) { const s = sig[i]; if (s && s !== pos) { const px = B[i + 1].o, t = B[i + 1].t; if (pos) T.push({ dir: pos, t0: et, p0: ent, t1: t, p1: px, pl: pos * (px - ent) - cost, bars: i + 1 - ei }); pos = s; ent = px; et = t; ei = i + 1; } }
    const last = B[B.length - 1]; return { closed: T, open: pos ? { dir: pos, t0: et, p0: ent, now: last.c, pl: pos * (last.c - ent) - cost, bars: B.length - 1 - ei } : null }; }
  function stats(T) { const n = T.length, w = T.filter(x => x.pl > 0), gp = w.reduce((a, x) => a + x.pl, 0), gl = -T.filter(x => x.pl <= 0).reduce((a, x) => a + x.pl, 0);
    let eq = 0, pk = 0, dd = 0; const curve = T.map(x => { eq += x.pl; pk = Math.max(pk, eq); dd = Math.max(dd, pk - eq); return eq; });
    return { n, win: n ? w.length / n : null, sum: gp - gl, pf: gl > 0 ? gp / gl : (gp > 0 ? Infinity : null), dd, curve }; }
  function run(B, cost) { return EAS.map(e => { const sig = e.f(B), tr = trades(B, sig, cost || 0); return { ea: e, sig, last: sig[sig.length - 1], trades: tr, stats: stats(tr.closed) }; }); }
  const api = { EAS, run, trades, stats, sigGmma, sigAtr, sigSar, sar, sma };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.EACore = api;
})(typeof window !== 'undefined' ? window : globalThis);
