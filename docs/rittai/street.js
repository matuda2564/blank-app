// 写真で歩く: Google のストリートビュー(地上で撮った本物の写真)を、鍵を入れた人の端末でだけ出す
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const status = (msg, ms, info) => { const s = $('status'); if (!msg) { s.style.display = 'none'; return; } s.textContent = msg; s.className = info ? 'info' : ''; s.style.display = 'block'; clearTimeout(status._t); if (ms) status._t = setTimeout(() => { s.style.display = 'none'; }, ms); };
  const KEY_NAME = 'rittai_gkey'; // 「本物の街を歩く」と同じ鍵
  const store = {
    get: () => { try { return sessionStorage.getItem(KEY_NAME) || localStorage.getItem(KEY_NAME) || ''; } catch (_) { return ''; } },
    set: (v, keep) => { try { (keep ? localStorage : sessionStorage).setItem(KEY_NAME, v); (keep ? sessionStorage : localStorage).removeItem(KEY_NAME); return true; } catch (_) { return false; } },
    del: () => { try { localStorage.removeItem(KEY_NAME); sessionStorage.removeItem(KEY_NAME); } catch (_) {} },
  };
  const PLACES = [
    { n: '東京ディズニーシー', lat: 35.6267, lon: 139.8851 },
    { n: '東京ディズニーランド', lat: 35.6329, lon: 139.8804 },
    { n: '新宿駅 東口', lat: 35.6913, lon: 139.7013 },
    { n: '歌舞伎町', lat: 35.6951, lon: 139.7016 },
    { n: '浅草・雷門', lat: 35.7111, lon: 139.7964 },
    { n: '渋谷 スクランブル交差点', lat: 35.6595, lon: 139.7005 },
  ];

  let apiKey = store.get(), loading = null, pano = null, sv = null, dead = false, enteredHere = false;

  function ready(on) {
    $('s1').classList.toggle('off', !on);
    walkReady(on && !!(pano && pano.getVisible()));
    $('s1why').style.display = on ? 'none' : 'block';
    $('setup').style.display = on ? 'none' : 'block';
  }
  function walkReady(on) { $('s2').classList.toggle('off', !on); $('s2why').style.display = on ? 'none' : 'block'; }
  function fold(f) { const p = $('panel'); p.classList.toggle('folded', f); $('fold').textContent = f ? 'メニュー' : 'たたむ'; }
  $('fold').onclick = () => fold(!$('panel').classList.contains('folded'));

  // 鍵が使えない(字が違う・Maps JavaScript API が無効・お支払い未設定・サイトの制限)ときに Google が呼ぶ
  window.gm_authFailure = function () {
    dead = true; seq++;
    if (pano) pano.setVisible(false);
    autoStop(); walkReady(false); $('empty').style.display = 'flex'; $('pano').style.visibility = 'hidden'; // Google の英語まじりのエラー画面より、こちらの説明を見せる
    // 「本物の街を歩く」から来た鍵は消さない(あちらでは使えている鍵で、Maps JavaScript API だけ有効になっていないことが多い)
    if (enteredHere) { store.del(); apiKey = ''; ready(false); fold(false); status('Google の鍵が使えませんでした。鍵の字・「Maps JavaScript API」が有効か・お支払いの設定・鍵のサイト制限を確かめて、もう一度入れてください。', 15000); return; }
    fold(false);
    status('この鍵では写真が出せません。Google Cloud で、この鍵の「Maps JavaScript API」を有効にしてください(鍵の API の制限にも足してください)。直したら、ページを開き直してください。立体の地図は、いまの鍵のまま使えます。', 20000);
  };

  function loadMaps() {
    if (loading) return loading;
    loading = new Promise((resolve, reject) => {
      // 部品の一部が届かないと、合図が来ないまま止まる。25秒で見切って知らせる(同じページで読み直すと Google の部品が壊れるので、開き直してもらう)
      const timer = setTimeout(() => reject(new Error('timeout')), 25000);
      window.__rittaiMapsReady = () => { clearTimeout(timer); resolve(); };
      const s = document.createElement('script');
      s.src = 'https://maps.googleapis.com/maps/api/js?key=' + encodeURIComponent(apiKey) + '&v=weekly&language=ja&region=JP&loading=async&callback=__rittaiMapsReady';
      s.async = true;
      s.onerror = () => { clearTimeout(timer); loading = null; s.remove(); reject(new Error('net')); };
      document.head.appendChild(s);
    });
    return loading;
  }

  let seq = 0; // 続けて押したときは、最後に押した行き先だけを出す
  async function go(lat, lon, name) {
    if (dead) { status('この鍵では写真が出せません。Google Cloud で「Maps JavaScript API」を有効にしてから、ページを開き直してください。', 10000); return; }
    if (!apiKey) return;
    const my = ++seq; autoStop();
    status((name || 'その場所') + ' の写真を探しています…', 0, true);
    try { await loadMaps(); } catch (e) { if (my !== seq) return; status(e && e.message === 'timeout' ? '読み込みが途中で止まりました。通信を確かめて、ページを開き直してください。' : '読み込めませんでした。通信を確かめて、もう一度行き先を選んでください。', 10000); return; }
    if (dead || my !== seq) return;
    const g = window.google && window.google.maps;
    if (!g) { status('読み込めませんでした。ページを開き直してください。', 7000); return; }
    if (!sv) sv = new g.StreetViewService();
    if (!pano) {
      pano = new g.StreetViewPanorama($('pano'), {
        addressControl: true, linksControl: true, clickToGo: true, showRoadLabels: true,
        fullscreenControl: false, motionTrackingControl: true, panControl: false, zoomControl: true,
        enableCloseButton: false, visible: false,
        // 左上は説明の枠が重なるので、住所(と投稿した人の名前)は右上に出す。左下の Google のロゴは空けておく
        addressControlOptions: { position: g.ControlPosition.TOP_RIGHT },
      });
    }
    const where = { lat, lng: lon };
    let found = null;
    for (const radius of [100, 400, 1500]) {
      try {
        if (my !== seq) return;
        const r = await sv.getPanorama({ location: where, radius, preference: g.StreetViewPreference.NEAREST, sources: [g.StreetViewSource.DEFAULT] });
        if (r && r.data && r.data.location && r.data.location.pano) { found = r.data; break; }
      } catch (e) {
        if (dead || my !== seq) return;
        // 見つからないときは「ZERO_RESULTS」。それ以外(使いすぎ・通信)は知らせて止める
        const m = String((e && (e.code || e.message)) || '');
        if (/OVER_QUERY_LIMIT|RESOURCE_EXHAUSTED|429/i.test(m)) { status('Google の1日に使える量を超えました。明日また開くか、Google Cloud の「割り当て」を見直してください。', 10000); return; }
        if (!/ZERO_RESULTS|NOT_FOUND/i.test(m)) { status('写真を探せませんでした。通信を確かめて、もう一度行き先を選んでください。', 7000); return; }
      }
    }
    if (my !== seq || dead) return;
    if (!found) { status('この近く(1.5km 以内)には、Google の地上の写真がありません。別の行き先を選んでください。', 9000); return; }
    pano.setPano(found.location.pano);
    pano.setPov({ heading: 0, pitch: 0 });
    pano.setVisible(true); walkReady(true);
    $('empty').style.display = 'none';
    status((found.location.description ? found.location.description + ' ' : '') + 'に着きました。道の矢印を押すと進めます', 5000, true);
    if (innerWidth < 700 || innerHeight < 600) fold(true);
  }

  // ---------- 自動で歩く・走る(向いている方に一番近い道へ、決まった間隔で進む) ----------
  let autoT = null;
  function autoStop(msg) { if (autoT) { clearInterval(autoT); autoT = null; } $('autoWalk').classList.remove('on'); $('autoRun').classList.remove('on'); if (msg) status(msg, 5000, true); }
  function step() {
    if (!pano || !pano.getVisible() || dead) { autoStop(); return; }
    const links = pano.getLinks() || [], h = pano.getPov().heading;
    let best = null, bd = 999;
    for (const l of links) { if (!l || !l.pano) continue; const d = Math.abs(((l.heading - h) % 360 + 540) % 360 - 180); if (d < bd) { bd = d; best = l; } }
    if (!best || bd > 70) { autoStop('行き止まりか曲がり角です。画面をなぞって向きを変えてから、もう一度押してください'); return; }
    pano.setPano(best.pano);
    // 道の向きに少しずつ合わせる(なぞって向けた方を大きくは変えない)
    pano.setPov({ heading: h + (((best.heading - h) % 360 + 540) % 360 - 180) * 0.5, pitch: pano.getPov().pitch });
  }
  function autoStart(ms, btn) { autoStop(); $(btn).classList.add('on'); step(); autoT = setInterval(step, ms); if (innerWidth < 700 || innerHeight < 600) fold(true); }
  $('autoWalk').onclick = () => autoStart(1600, 'autoWalk');
  $('autoRun').onclick = () => autoStart(650, 'autoRun');
  $('autoStop').onclick = () => autoStop();
  document.addEventListener('visibilitychange', () => { if (document.hidden) autoStop(); });

  PLACES.forEach((p, i) => {
    const b = document.createElement('button'); b.textContent = p.n;
    b.onclick = () => { [...$('places').children].forEach((c, k) => c.classList.toggle('on', k === i)); go(p.lat, p.lon, p.n); };
    $('places').appendChild(b);
  });
  const parseLL = (a, b) => { if (String(a).trim() === '' || String(b).trim() === '') return null; const la = +a, lo = +b; return (isFinite(la) && isFinite(lo) && Math.abs(la) <= 85 && Math.abs(lo) <= 180) ? { la, lo } : null; };
  $('llGo').onclick = () => {
    const m = String($('llIn').value).match(/^\s*(-?\d+(?:\.\d+)?)\s*[,、 ]\s*(-?\d+(?:\.\d+)?)\s*$/);
    const ll = m && parseLL(m[1], m[2]);
    if (!ll) { status('「35.6267, 139.8851」の形で入れてください', 5000); return; }
    go(ll.la, ll.lo, '指定した場所');
  };
  $('keySave').onclick = () => {
    const v = String($('keyIn').value || '').trim();
    if (!/^[A-Za-z0-9_\-]{20,80}$/.test(v)) { status('鍵の形が違うようです。Google Cloud の「認証情報」に出ている鍵をそのまま入れてください', 6000); return; }
    const kept = store.set(v, $('keyKeep').checked);
    // 一度読んだ Google の部品は鍵を入れ替えられないので、入れ直したときはページを開き直す
    if (dead) { if (kept) { location.reload(); return; } status('この端末に鍵を残せないため、入れ直しができません。ページを開き直してください', 8000); return; }
    apiKey = v; enteredHere = true; $('keyIn').value = '';
    if (!kept) status('この端末に鍵を残せませんでした。次に開いたときも、もう一度入れてください', 6000);
    ready(true); status('① で行き先を選ぶと、写真が出ます', 5000, true);
  };
  $('keyDel').onclick = () => {
    store.del(); apiKey = ''; ready(false); seq++; autoStop();
    // 読み込んだ Google の部品は前の鍵のまま動くので、出ている写真を消し、ページも開き直して部品ごと捨てる
    if (pano) pano.setVisible(false);
    walkReady(false);
    $('empty').style.display = 'flex';
    if (loading) { location.replace('street.html'); return; }
    status('この端末から鍵を消しました', 5000, true);
  };

  ready(!!apiKey);
  // 立体の地図の「📷 写真で歩く」を押して来たときだけ、その場所をすぐ探す(リンクを開いただけでは料金がかからないように)
  const q = new URLSearchParams(location.search), ll = q.has('lat') && q.has('lon') ? parseLL(q.get('lat'), q.get('lon')) : null;
  let fromReal = false; try { fromReal = sessionStorage.getItem('rittai_go') === '1'; sessionStorage.removeItem('rittai_go'); } catch (_) {}
  if (ll) $('llIn').value = ll.la + ', ' + ll.lo;
  if (apiKey && ll && fromReal) go(ll.la, ll.lo, '選んだ場所');
  else if (apiKey && ll) status('この場所を見るには、⚙ 管理の「行く」を押してください', 8000, true);
  else if (apiKey) status('① で行き先を選ぶと、写真が出ます', 5000, true);
})();
