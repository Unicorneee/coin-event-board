// 화면 파일은 캐시 우선, 데이터(data/)는 네트워크 우선 → 오프라인이면 마지막 저장본
const V = "ceb-v1";
const SHELL = ["./", "index.html", "manifest.webmanifest", "icon-192.png", "icon-512.png"];
// 정상 응답만 저장 — 404·500 화면이 마지막 저장본을 덮어쓰지 않게
const keep = (k, r) => { if (r.ok) { const c = r.clone(); caches.open(V).then(x => x.put(k, c)); } return r; };
self.addEventListener("install", e => { e.waitUntil(caches.open(V).then(c => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  if (u.pathname.includes("/data/")) {
    const key = u.origin + u.pathname;  // 쿼리(?t=) 무시하고 한 벌만 저장
    e.respondWith(fetch(e.request).then(r => keep(key, r))
      .catch(() => caches.match(key)));
    return;
  }
  // 화면은 항상 서버에 새것이 있는지 물어본다 (브라우저가 10분 동안 옛 화면을 쓰지 않게)
  const q = e.request.mode === "navigate" ? new Request(u.href, { cache: "no-cache", credentials: "same-origin" }) : e.request;
  e.respondWith(fetch(q).then(r => keep(e.request, r))
    .catch(() => caches.match(e.request)));
});
