// 画面の殻だけを保存する。取引所のデータは、毎回ネットから直接取る(保存しない)。
// v2: ネットを先に見るが、3秒で返事が無ければ、保存してある画面を出す(回線が細いときに、起動で待たされない)。新しい版が取れたら、保存を入れ替える。
const C='ita-v5';
const SHELL=['./','ladder.html','radar.html','long.html','ea.html','ea_core.js','manifest.webmanifest','icon-192.png'];
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(C).then(c=>c.addAll(SHELL)).catch(()=>{}))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(u.origin!==location.origin||e.request.method!=='GET')return; // 取引所など外部は、触らない
  e.respondWith((async()=>{
    const cache=await caches.open(C),hit=await cache.match(e.request);
    const net=fetch(e.request).then(r=>{if(r&&r.ok)cache.put(e.request,r.clone());return r});
    if(!hit)return net;
    const late=new Promise(res=>setTimeout(()=>res(null),3000));
    return (await Promise.race([net.catch(()=>null),late]))||hit;
  })());
});
