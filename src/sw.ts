/// <reference types="vite-plugin-pwa/client" />
/// <reference types="workbox-sw" />

import { precacheAndRoute, cleanupOutdatedCaches, createHandlerBoundToURL } from 'workbox-precaching';
import { registerRoute, NavigationRoute } from 'workbox-routing';
import { NetworkFirst, CacheFirst, StaleWhileRevalidate } from 'workbox-strategies';
import { ExpirationPlugin } from 'workbox-expiration';

// ExtendableEvent is not exported from workbox-core, define it locally
interface ExtendableEvent extends Event {
  waitUntil(promise: Promise<unknown>): void;
}

// TypeScript doesn't know about self in SW context, but it's available at runtime
declare const self: ServiceWorkerGlobalScope & {
  skipWaiting: () => void;
  clients: {
    claim: () => Promise<void>;
  };
  __WB_MANIFEST: unknown;
  addEventListener: (type: string, listener: EventListener) => void;
};

self.skipWaiting();
// `clients.claim()` must run from inside a lifecycle event, not at top level:
// at module scope the worker is still installing, and claiming clients from a
// non-active worker throws `InvalidStateError: Only the active worker can claim
// clients`. The dev service worker registers on every HMR change, so this race
// fires constantly in development. Production only surfaced it rarely.
self.addEventListener('activate', (event: ExtendableEvent) => {
  event.waitUntil(self.clients.claim());
});

cleanupOutdatedCaches();

// Precache manifest is injected by vite-plugin-pwa.
// In `injectManifest` mode under `devOptions.enabled`, `__WB_MANIFEST` is an
// empty array — the dev worker is generated before the build's precache list
// exists. `createHandlerBoundToURL('index.html')` against an empty precache
// throws `non-precached-url` on the first navigation match, which fails the
// worker's evaluation entirely and cascades into a failed registration. Guard
// both on a non-empty manifest.
const precacheManifest = self.__WB_MANIFEST;
if (Array.isArray(precacheManifest) && precacheManifest.length > 0) {
  precacheAndRoute(precacheManifest);

  // Navigation fallback for SPA (denylist privacy/terms/support)
  registerRoute(
    new NavigationRoute(
      createHandlerBoundToURL('index.html'),
      {
        denylist: [/^\/(?:privacy|terms|support)\.html$/],
      }
    ));
}

// API calls: network-first with 10s timeout, fallback to cache.
// Auth routes are excluded: a cached login/verify response is a cached session,
// it outlives the credentials it was issued for, and NetworkFirst would still
// serve the stale copy if the network came back 500.
registerRoute(
  ({ url }) =>
    url.pathname.startsWith('/api/') &&
    !url.pathname.startsWith('/api/auth/'),
  new NetworkFirst({
    cacheName: 'api-cache',
    networkTimeoutSeconds: 10,
    plugins: [
      new ExpirationPlugin({
        maxEntries: 100,
        maxAgeSeconds: 300, // 5 minutes
      }),
    ],
  })
);

// Images: cache-first with 1-day expiration
registerRoute(
  ({ request }) => request.destination === 'image',
  new CacheFirst({
    cacheName: 'image-cache',
    plugins: [
      new ExpirationPlugin({
        maxEntries: 50,
        maxAgeSeconds: 86400, // 1 day
      }),
    ],
  })
);

// Fonts: cache-first, long expiration
registerRoute(
  ({ request }) => request.destination === 'font',
  new CacheFirst({
    cacheName: 'font-cache',
    plugins: [
      new ExpirationPlugin({
        maxEntries: 20,
        maxAgeSeconds: 31536000, // 1 year
      }),
    ],
  })
);

// Static assets (CSS, JS): stale-while-revalidate
registerRoute(
  ({ request }) =>
    request.destination === 'script' ||
    request.destination === 'style' ||
    request.destination === 'worker',
  new StaleWhileRevalidate({
    cacheName: 'static-resource-cache',
    plugins: [
      new ExpirationPlugin({
        maxEntries: 100,
        maxAgeSeconds: 86400, // 1 day
      }),
    ],
  })
);

// Cleanup outdated caches on activation
self.addEventListener('activate', (event: ExtendableEvent) => {
  event.waitUntil(
    caches.keys().then((cacheNames) => {
      const allowedCaches = [
        'api-cache',
        'image-cache',
        'font-cache',
        'static-resource-cache',
        'workbox-precache',
      ];
      return Promise.all(
        cacheNames
          .filter((cacheName) => !allowedCaches.includes(cacheName))
          .map((cacheName) => caches.delete(cacheName))
      );
    })
  );
});