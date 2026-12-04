// EAの合図: note の記事「無料EAランキング」の11本を、確定した足だけで計算する。売買はしない。画面と、試験の両方から使う。
// 足: [{t(開始の時刻ms), o, h, l, c}] 古い順。まだ確定していない最後の足は、渡さないこと。
(function (root) {
  // ---------- 指標 ----------
  function smaS(v, n) { const out = new Array(v.length).fill(null); let s = 0; for (let i = 0; i < v.length; i++) { s += v[i]; if (i >= n) s -= v[i - n]; if (i >= n - 1) out[i] = s / n; } return out; }
  function emaS(v, n) { const out = new Array(v.length).fill(null), k = 2 / (n + 1); let e = null; for (let i = 0; i < v.length; i++) { e = e == null ? v[i] : v[i] * k + e * (1 - k); if (i >= n - 1) out[i] = e; } return out; }
  function rsiS(c, n) { const out = new Array(c.length).fill(null); let g = 0, l = 0; for (let i = 1; i < c.length; i++) { const d = c[i] - c[i - 1], u = Math.max(d, 0), dn = Math.max(-d, 0); if (i <= n) { g += u; l += dn; if (i === n) { g /= n; l /= n; out[i] = l === 0 ? 100 : 100 - 100 / (1 + g / l); } } else { g = (g * (n - 1) + u) / n; l = (l * (n - 1) + dn) / n; out[i] = l === 0 ? 100 : 100 - 100 / (1 + g / l); } } return out; }
  function bbS(c, n, dev) { const m = smaS(c, n), up = new Array(c.length).fill(null), lo = new Array(c.length).fill(null); let s2 = 0; for (let i = 0; i < c.length; i++) { s2 += c[i] * c[i]; if (i >= n) s2 -= c[i - n] * c[i - n]; if (i >= n - 1) { const sd = Math.sqrt(Math.max(0, s2 / n - m[i] * m[i])); up[i] = m[i] + dev * sd; lo[i] = m[i] - dev * sd; } } return { mid: m, up, lo }; }
  function hiS(v, n) { const out = new Array(v.length).fill(null); for (let i = n - 1; i < v.length; i++) { let x = -Infinity; for (let k = i - n + 1; k <= i; k++) if (v[k] > x) x = v[k]; out[i] = x; } return out; }
  function loS(v, n) { const out = new Array(v.length).fill(null); for (let i = n - 1; i < v.length; i++) { let x = Infinity; for (let k = i - n + 1; k <= i; k++) if (v[k] < x) x = v[k]; out[i] = x; } return out; }
  function cciS(c, n) { const m = smaS(c, n), out = new Array(c.length).fill(null); for (let i = n - 1; i < c.length; i++) { let d = 0; for (let k = i - n + 1; k <= i; k++) d += Math.abs(c[k] - m[i]); d /= n; out[i] = d === 0 ? 0 : (c[i] - m[i]) / (0.015 * d); } return out; }
  function sar(B, step, max) { const out = new Array(B.length).fill(null); if (B.length < 3) return out; let up = B[1].c >= B[0].c, ep = up ? Math.max(B[0].h, B[1].h) : Math.min(B[0].l, B[1].l), s = up ? Math.min(B[0].l, B[1].l) : Math.max(B[0].h, B[1].h), af = step; out[1] = s;
    for (let i = 2; i < B.length; i++) { s = s + af * (ep - s);
      if (up) { s = Math.min(s, B[i - 1].l, B[i - 2].l); if (B[i].l < s) { up = false; s = ep; ep = B[i].l; af = step; } else if (B[i].h > ep) { ep = B[i].h; af = Math.min(max, af + step); } }
      else { s = Math.max(s, B[i - 1].h, B[i - 2].h); if (B[i].h > s) { up = true; s = ep; ep = B[i].h; af = step; } else if (B[i].l < ep) { ep = B[i].l; af = Math.min(max, af + step); } }
      out[i] = s; } return out; }
  // MT4 の Hour() は、業者のサーバーの時刻。記事は業者を書いていないので、よくある「冬 GMT+2 / 夏 GMT+3」と見なす(日本時間 − 7時間 / − 6時間)
  function srvHour(t) { const d = new Date(t), m = d.getUTCMonth() + 1, off = (m >= 4 && m <= 10) ? 3 : 2; return (d.getUTCHours() + off) % 24; }
  const cl = B => B.map(b => b.c), ok = (...a) => a.every(x => x != null);

  // ---------- 11本 ----------
  const EAS = [
    { id: 'gmma', rank: 1, name: 'GMMA', full: 'GMMA EA Trade', sym: 'JPY', tf: '15m', pf: '1.26 / 1.33', kind: '流れに乗る', need: 96,
      what: '移動平均を12本ならべ、短い6本が長い6本をそれぞれ上回ったら買い・全部 下回ったら売り。',
      how: ['短い方: 10・15・20・25・30・40本の平均', '長い方: 45・45・50・55・60・95本の平均', '10>45、15>45、20>50、25>55、30>60、40>95 が全部そろうと「買い」。全部 逆なら「売り」'],
      good: '一方向に長く動いているとき。合図が出ている間、ずっとその向きを持ち続ける型', bad: '行ったり来たりの相場。そろった直後に崩れて、小さな負けが続く',
      note: '記事は、まだ確定していない足の値も使います。ここでは確定した足だけなので、記事より少し遅れて合図が出ます',
      f(B) { const c = cl(B), S = [10, 15, 20, 25, 30, 40].map(n => smaS(c, n)), L = [45, 45, 50, 55, 60, 95].map(n => smaS(c, n));
        return { sig: B.map((_, i) => { if (L[5][i] == null) return 0; let up = true, dn = true; for (let k = 0; k < 6; k++) { if (S[k][i] <= L[k][i]) up = false; if (S[k][i] >= L[k][i]) dn = false; } return up ? 1 : dn ? -1 : 0; }), lines: [{ n: '平均10', v: S[0], c: 1 }, { n: '平均40', v: S[5], c: 2 }, { n: '平均95', v: L[5], c: 3 }] }; } },
    { id: 'atr', rank: 2, name: 'ATR', full: 'ATR EA Trade', sym: 'JPY', tf: '15m', pf: '1.48 / 1.30', kind: '大きな足の抜け', need: 15,
      what: 'ふだんの値幅(ATR)とくらべて、とびぬけて大きな足が、端で終わったら、その向きへ。',
      how: ['足の真ん中(高値と安値の中間)に、ATR(14本の平均の値幅)を足した線・引いた線を作る', '終値が、上の線を超えたら「買い」・下の線を割ったら「売り」', '計算すると「ふだんの2倍をこえる大きな足が、端で終わったとき」だけ条件を満たす'],
      good: '指標の発表や急な動きのあと、そのまま走るとき', bad: '大きく動いたあと、すぐ戻るとき(行って来い)。急な動きの直後はスプレッドも広がりやすい',
      note: '記事は「スーパートレンド」と呼んでいますが、実際の計算は上のとおりで、スーパートレンドではありません',
      f(B) { const tr = B.map((b, i) => i ? Math.max(b.h - b.l, Math.abs(b.h - B[i - 1].c), Math.abs(b.l - B[i - 1].c)) : b.h - b.l), a = smaS(tr, 14);
        return { sig: B.map((b, i) => { if (a[i] == null) return 0; const mid = (b.h + b.l) / 2; return b.c > mid + a[i] ? 1 : b.c < mid - a[i] ? -1 : 0; }), lines: [] }; } },
    { id: 'sar', rank: 3, name: 'SAR 3本', full: '372 SAR Trade', sym: 'JPY', tf: '15m', pf: '1.17 / 1.25', kind: '流れに乗る', need: 100,
      what: '効き方の違うパラボリックSARを3本。終値が3本とも上なら買い・3本とも下なら売り。',
      how: ['SAR は、値段を追いかけてくる点線。値段が点線の上にあれば上向き', '追いかける速さを 0.001(とても遅い)・0.01・0.035(速い)の3通りにして、3本を出す', '終値が3本ぜんぶの上 →「買い」/ ぜんぶの下 →「売り」'],
      good: '大きな流れと小さな流れが、同じ向きにそろっているとき', bad: '方向感の無いとき。遅い1本がなかなか向きを変えないので、合図が出ない時間も長い',
      note: '記事は「15分・1時間・4時間のSAR」と書いていますが、実際は3本とも同じ足で、速さが違うだけです',
      f(B) { const a = sar(B, 0.001, 0.2), b = sar(B, 0.01, 0.2), d = sar(B, 0.035, 0.2);
        return { sig: B.map((x, i) => { if (i < 100 || a[i] == null) return 0; return x.c > a[i] && x.c > b[i] && x.c > d[i] ? 1 : x.c < a[i] && x.c < b[i] && x.c < d[i] ? -1 : 0; }), lines: [{ n: 'SAR 遅い', v: a, c: 3, dot: 1 }, { n: 'SAR 中', v: b, c: 2, dot: 1 }, { n: 'SAR 速い', v: d, c: 1, dot: 1 }] }; } },
    { id: 'fib', rank: 4, name: 'フィボ+BB+RSI', full: 'Fibonacci Retracement', sym: 'JPY', tf: '1m', pf: '1.31 / 1.24', kind: '逆張り', need: 500,
      what: '売られすぎ(RSI 30以下・ボリンジャーの下の線の外)で、しかも直近500本の値幅の半分より上にいるなら買い。売りはその逆。',
      how: ['直近500本の高値と安値の、ちょうど真ん中(50%)の線を引く', 'RSI(14)が30以下、終値がボリンジャーバンド(30本・2σ)の下の線以下、かつ真ん中の線より上 →「買い」', 'RSI が70以上、上の線以上、かつ真ん中の線より下 →「売り」'],
      good: '上の方で推移している中の、短い押し目(下の方での、短い戻り)', bad: '流れが変わる場面。売られすぎのまま、さらに下がる',
      note: '記事ではこの1本だけ、損切り・利確が100pips です(ほかは400/500)。ここでは損切り・利確は入れていません。1分足は、スプレッドの影響がとても大きい',
      f(B) { const c = cl(B), r = rsiS(c, 14), bb = bbS(c, 30, 2), hh = hiS(B.map(b => b.h), 500), ll = loS(B.map(b => b.l), 500), fib = hh.map((h, i) => h == null ? null : h - (h - ll[i]) * 0.5);
        return { sig: B.map((b, i) => { if (!ok(r[i], bb.lo[i], fib[i])) return 0; return r[i] <= 30 && b.c <= bb.lo[i] && b.c >= fib[i] ? 1 : r[i] >= 70 && b.c >= bb.up[i] && b.c <= fib[i] ? -1 : 0; }), lines: [{ n: 'BB 上', v: bb.up, c: 2 }, { n: 'BB 下', v: bb.lo, c: 2 }, { n: '500本の真ん中', v: fib, c: 3 }] }; } },
    { id: 'cci', rank: 5, name: 'CCI+一目の雲', full: 'CCI Ichimoku Trade', sym: 'JPY', tf: '5m', pf: '1.69 / 1.22', kind: '押し目買い・戻り売り', need: 90,
      what: '値段が一目の雲の上にあるのに、CCI が −150 より下(短く売られすぎ)なら買い。雲の下で +150 より上なら売り。',
      how: ['一目均衡表の雲(先行スパンA・B。転換9・基準36・先行52)を出す', '終値が雲の上で、CCI(14)と CCI(12)が両方 −150 より下 →「買い」', '終値が雲の下で、CCI が両方 +150 より上 →「売り」'],
      good: '上向きの流れの中の、深めの押し目', bad: '雲を割っていく最初の下げ(押し目に見えて、実は流れが変わっている)',
      note: '記事の成績は、始値だけの試験で 1.69、全部の値動きで 1.22。差が大きい = 確定前の足で判定している影響が大きいEAです。ここでは確定した足だけ',
      f(B) { const hi = B.map(b => b.h), lo = B.map(b => b.l), c = cl(B), K = 36, t9h = hiS(hi, 9), t9l = loS(lo, 9), khh = hiS(hi, K), kll = loS(lo, K), shh = hiS(hi, 52), sll = loS(lo, 52);
        const A = B.map((_, i) => i - K >= 0 && ok(t9h[i - K], khh[i - K]) ? ((t9h[i - K] + t9l[i - K]) / 2 + (khh[i - K] + kll[i - K]) / 2) / 2 : null), Bs = B.map((_, i) => i - K >= 0 && shh[i - K] != null ? (shh[i - K] + sll[i - K]) / 2 : null), c1 = cciS(c, 14), c2 = cciS(c, 12);
        return { sig: B.map((b, i) => { if (!ok(A[i], Bs[i], c1[i], c2[i])) return 0; const up = b.c > A[i] && b.c > Bs[i], dn = b.c < A[i] && b.c < Bs[i]; return up && c1[i] < -150 && c2[i] < -150 ? 1 : dn && c1[i] > 150 && c2[i] > 150 ? -1 : 0; }), lines: [{ n: '雲 A', v: A, c: 1 }, { n: '雲 B', v: Bs, c: 3 }] }; } },
    { id: 'wpr', rank: 6, name: 'Williams%R', full: 'Williams%R', sym: 'JPY', tf: '1m', pf: '1.17 / 1.19', kind: '流れに乗る', need: 1200,
      what: '直近1000本の値幅の、いちばん上の方(上から10%以内)にいて、ほかの指標も上向きなら買い。下から30%以内で下向きなら売り。',
      how: ['Williams%R(1000本): 直近1000本の高値と安値の中で、いまどの高さにいるか', '−10 より上(= ほぼ天井)で、次のどれか: 平均線が 375>750>1200 の順 / MACD がシグナルより上 / RSI が70より上 →「買い」', '−70 より下で、その逆 →「売り」'],
      good: '高値を更新し続けるような、強い流れ', bad: '高値を付けたあとの反落。「天井で買う」形になる',
      note: '名前は逆張りの指標ですが、使い方は順張りです(高いところで買う)。買いは上から10%・売りは下から30%で、条件が左右で違います',
      f(B) { const c = cl(B), hh = hiS(B.map(b => b.h), 1000), ll = loS(B.map(b => b.l), 1000), s1 = smaS(c, 375), s2 = smaS(c, 750), s3 = smaS(c, 1200), e12 = emaS(c, 12), e26 = emaS(c, 26), mac = c.map((_, i) => ok(e12[i], e26[i]) ? e12[i] - e26[i] : 0), ms = smaS(mac, 9), r = rsiS(c, 14);
        return { sig: B.map((b, i) => { if (!ok(hh[i], s3[i], ms[i], r[i])) return 0; const w = hh[i] === ll[i] ? -50 : -100 * (hh[i] - b.c) / (hh[i] - ll[i]), L = w > -10, S = w < -70;
          if (L && ((s1[i] > s2[i] && s2[i] > s3[i]) || mac[i] > ms[i] || r[i] > 70)) return 1; if (S && ((s1[i] < s2[i] && s2[i] < s3[i]) || mac[i] < ms[i] || r[i] < 30)) return -1; return 0; }), lines: [{ n: '1000本の高値', v: hh, c: 2 }, { n: '1000本の安値', v: ll, c: 2 }, { n: '平均375', v: s1, c: 1 }] }; } },
    { id: 'macd', rank: 7, name: 'MACD+平均線', full: 'MACD Signal Trade', sym: 'GBPJPY', tf: '1h', pf: '1.20 / 1.18', kind: '流れに乗る', need: 76,
      what: 'MACD が0より上で、2本の平均線(20と75)の開きが広がっていれば買い。0より下で、下向きに広がっていれば売り。',
      how: ['MACD(9と50の指数平均の差)が、1本前に0以上', '20本平均 − 75本平均 が、1本前より大きくなった →「買い」', 'MACD が0以下で、差が小さくなった(下向きに広がった)→「売り」'],
      good: '流れが加速しているとき', bad: '流れが弱まって横ばいになるとき。条件がゆるいので、ほとんどいつも どちらかの向きを持つ',
      note: '記事のおすすめは ポンド円の1時間足。ここのポンド円は、ポンドドル × ドル円 から作った値です(高値・安値は近似)',
      f(B) { const c = cl(B), e9 = emaS(c, 9), e50 = emaS(c, 50), s20 = smaS(c, 20), s75 = smaS(c, 75);
        return { sig: B.map((_, i) => { if (i < 1 || !ok(e50[i - 1], s75[i - 1])) return 0; const mp = e9[i - 1] - e50[i - 1], d = s20[i] - s75[i], dp = s20[i - 1] - s75[i - 1]; return mp >= 0 && d > dp ? 1 : mp <= 0 && d < dp ? -1 : 0; }), lines: [{ n: '平均20', v: s20, c: 1 }, { n: '平均75', v: s75, c: 3 }] }; } },
    { id: 'spike', rank: 8, name: 'スパイク', full: 'Spike EA Trade', sym: 'JPY', tf: '15m', pf: '1.15 / 1.16', kind: '大きな足の抜け', need: 2,
      what: '1本の足の値幅が、決まった大きさ(ドル円で50銭)以上なら、その足の向きへ。',
      how: ['確定した足の、高値 − 安値 を見る', 'ドル円・ポンド円で 0.5円(50pips)以上なら、陽線は「買い」・陰線は「売り」', 'ほかの銘柄は、同じ割合(値段の約0.32%)に直しています'],
      good: '急な動きのあと、同じ向きに続くとき', bad: '急に動いて、すぐ戻るとき。合図が出る回数はとても少ない',
      note: '値幅のしきい値は固定です。相場が静かな時期は、何日も合図が出ません',
      f(B, ctx) { const fixed = ctx && (ctx.sym === 'JPY' || ctx.sym === 'GBPJPY');
        return { sig: B.map(b => { const th = fixed ? 0.5 : b.c * 0.0032; return b.h - b.l >= th ? (b.c > b.o ? 1 : -1) : 0; }), lines: [] }; } },
    { id: 'bbrsi', rank: 9, name: 'BB+RSI(時間で切替)', full: 'Bollinger RSI Average', sym: 'JPY', tf: '5m', pf: '1.19 / 1.15', kind: '時間で切り替え', need: 203,
      what: '早朝の時間帯だけ逆張り(行きすぎたら戻りを取る)。それ以外の時間は、平均線の交差で順張り。',
      how: ['サーバーの23時〜5時(日本時間の朝6時〜正午ごろ・冬): 終値がボリンジャー(70本・1σ)の上の線の外で RSI が70より上 →「売り」/ 下の線の外で30より下 →「買い」', 'それ以外の時間: 50本平均が200本平均を、下から上へ抜けた →「買い」/ 上から下へ →「売り」'],
      good: '動きの小さい時間帯の、行きすぎの戻り', bad: '東京の朝に、材料が出て一方向に走るとき(逆張りが捕まる)',
      note: '時間は、記事の業者のサーバー時刻です。業者が書かれていないので、よくある「冬 GMT+2」と見なしています。違う業者だと、1〜2時間ずれます',
      f(B) { const c = cl(B), bb = bbS(c, 70, 1), r = rsiS(c, 14), s50 = smaS(c, 50), s200 = smaS(c, 200);
        return { sig: B.map((b, i) => { if (i < 3 || !ok(bb.up[i], r[i], s200[i - 3])) return 0; const h = srvHour(b.t + 1);
          if (h >= 23 || h < 5) return b.c > bb.up[i] && r[i] > 70 ? -1 : b.c < bb.lo[i] && r[i] < 30 ? 1 : 0;
          return s50[i - 3] <= s200[i - 3] && s50[i] > s200[i] ? 1 : s50[i - 3] >= s200[i - 3] && s50[i] < s200[i] ? -1 : 0; }), lines: [{ n: 'BB 上', v: bb.up, c: 2 }, { n: 'BB 下', v: bb.lo, c: 2 }, { n: '平均50', v: s50, c: 1 }, { n: '平均200', v: s200, c: 3 }] }; } },
    { id: 'dow', rank: 10, name: 'ダウ+グランビル', full: "Dow & Granville's", sym: 'JPY', tf: '1m', pf: '1.08 / 1.14', kind: '流れに乗る', need: 951,
      what: '長い平均線(950本)より上にいて、短い平均線(30本)を下から上へ抜けたら買い。その逆で売り。日中だけ。',
      how: ['終値が950本平均より上 = 大きな流れは上', 'その中で、1本前は30本平均より下・いまは上 →「買い」', '売りは、その逆', 'サーバーの7時〜18時(日本時間の14時〜翌1時ごろ・冬)だけ入る'],
      good: '大きな流れがはっきりしていて、その中の小さな押し目から再び伸びるとき', bad: '30本平均のまわりで行ったり来たりするとき(合図が何度も出る)',
      note: '1分足は、スプレッドの影響がとても大きい。記事でも10位(PF 1.08〜1.14)です',
      f(B) { const c = cl(B), lt = smaS(c, 950), st = smaS(c, 30);
        return { sig: B.map((b, i) => { if (i < 1 || !ok(lt[i], st[i - 1])) return 0; const h = srvHour(b.t + 1); if (h < 7 || h > 18) return 0;
          return b.c > lt[i] && b.c > st[i] && c[i - 1] < st[i - 1] ? 1 : b.c < lt[i] && b.c < st[i] && c[i - 1] > st[i - 1] ? -1 : 0; }), lines: [{ n: '平均30', v: st, c: 1 }, { n: '平均950', v: lt, c: 3 }] }; } },
    { id: 'asa', rank: 0, name: '一目の逆(夜だけ)', full: 'Ichimoku Asasukya EA', sym: 'GBPJPY', tf: '15m', pf: '1.17 / 1.53', kind: '逆張り(時間限定)', need: 28,
      what: '夜の時間帯だけ、一目の転換線と基準線の交差に「逆らう」。上に交差したのに陰線なら売り、下に交差したのに陽線なら買い。',
      how: ['転換線(9本)が基準線(26本)を、下から上へ抜けた足が陰線 →「売り」', '上から下へ抜けた足が陽線 →「買い」', 'サーバーの21時〜3時(日本時間の朝4時〜10時ごろ・冬)だけ'],
      good: '動きの鈍い時間帯の、だましの交差', bad: '本当に流れが変わるときの交差(素直に乗るべき場面で、逆を向く)',
      note: '番外編。記事でも「取引の回数が少ない」と書かれています(PF 1.53 は、少ない回数の数字)。ここのポンド円は、ポンドドル × ドル円 から作った値です',
      f(B) { const hi = B.map(b => b.h), lo = B.map(b => b.l), th = hiS(hi, 9), tl = loS(lo, 9), kh = hiS(hi, 26), kl = loS(lo, 26), T = th.map((h, i) => h == null ? null : (h + tl[i]) / 2), K = kh.map((h, i) => h == null ? null : (h + kl[i]) / 2);
        return { sig: B.map((b, i) => { if (i < 1 || !ok(T[i], K[i], T[i - 1], K[i - 1])) return 0; const h = srvHour(b.t + 1); if (!(h >= 21 || h < 3)) return 0;
          const g = T[i - 1] <= K[i - 1] && T[i] > K[i] && b.c < b.o, d = T[i - 1] >= K[i - 1] && T[i] < K[i] && b.c > b.o; return g ? -1 : d ? 1 : 0; }), lines: [{ n: '転換線', v: T, c: 1 }, { n: '基準線', v: K, c: 3 }] }; } },
  ];

  // 合図 → 取引の列。記事と同じ「ドテン」: 買いの合図で買い、売りの合図が出るまで持つ(合図なしの間は、持ったまま)。入るのは、合図が出た足の次の足の始値
  function trades(B, sig, cost) { const T = []; let pos = 0, ent = 0, et = 0, ei = 0;
    for (let i = 0; i < B.length - 1; i++) { const s = sig[i]; if (s && s !== pos) { const px = B[i + 1].o, t = B[i + 1].t; if (pos) T.push({ dir: pos, t0: et, p0: ent, i0: ei, t1: t, p1: px, i1: i + 1, pl: pos * (px - ent) - cost, bars: i + 1 - ei }); pos = s; ent = px; et = t; ei = i + 1; } }
    const last = B[B.length - 1]; return { closed: T, open: pos ? { dir: pos, t0: et, p0: ent, i0: ei, now: last.c, pl: pos * (last.c - ent) - cost, bars: B.length - 1 - ei } : null }; }
  function stats(T) { const n = T.length, w = T.filter(x => x.pl > 0), gp = w.reduce((a, x) => a + x.pl, 0), gl = -T.filter(x => x.pl <= 0).reduce((a, x) => a + x.pl, 0);
    let eq = 0, pk = 0, dd = 0; const curve = T.map(x => { eq += x.pl; pk = Math.max(pk, eq); dd = Math.max(dd, pk - eq); return eq; });
    return { n, win: n ? w.length / n : null, sum: gp - gl, pf: gl > 0 ? gp / gl : (gp > 0 ? Infinity : null), dd, curve }; }
  function calc(ea, B, ctx, cost) { const r = ea.f(B, ctx || {}), tr = trades(B, r.sig, cost || 0); return { ea, sig: r.sig, lines: r.lines || [], last: r.sig[r.sig.length - 1] || 0, trades: tr, stats: stats(tr.closed), enough: B.length >= ea.need + 5 }; }
  const byId = id => EAS.find(e => e.id === id);
  const api = { EAS, byId, calc, trades, stats, srvHour, sar, smaS, emaS, rsiS, bbS, hiS, loS, cciS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.EACore = api;
})(typeof window !== 'undefined' ? window : globalThis);
