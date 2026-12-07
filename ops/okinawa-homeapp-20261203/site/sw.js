/* 沖縄サーファーOS service worker.
 * 波予報は常にネットワークから取得する（古い予報をキャッシュから見せない）。
 * ページ遷移が通信エラーになったときだけ、オフライン案内ページを返す。 */
'use strict';
const CACHE = 'os-offline-v1';
const OFFLINE_URL = '/offline.html';

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.add(new Request(OFFLINE_URL, { cache: 'reload' })))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k.startsWith('os-') && k !== CACHE).map((k) => caches.delete(k)));
    if (self.registration.navigationPreload) await self.registration.navigationPreload.enable();
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  if (event.request.mode !== 'navigate') return; // assets and forecast JSON: browser default
  event.respondWith((async () => {
    try {
      const preloaded = await event.preloadResponse;
      if (preloaded) return preloaded;
      return await fetch(event.request);
    } catch (e) {
      const cached = await caches.match(OFFLINE_URL);
      return cached || Response.error();
    }
  })());
});
