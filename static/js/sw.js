/* Fix My City Faridpur — Offline PWA Service Worker */
const CACHE_NAME = 'fix-my-city-v3';
const DB_NAME = 'fmc_offline_db';
const DB_STORE = 'outbox';

const APP_SHELL_ASSETS = [
    '/',
    '/static/site.webmanifest',
    '/static/vendor/tailwind/tailwind.min.css',
    '/static/vendor/leaflet/leaflet.css',
    '/static/vendor/leaflet/leaflet.js',
    '/static/vendor/exif/exif.min.js',
    '/static/css/style.css',
    '/static/js/main.js',
    '/static/fonts/plus-jakarta-sans-var.woff2',
    '/static/fonts/noto-sans-bengali-var.woff2',
    '/static/fonts/jetbrains-mono-var.woff2',
    '/static/img/logo.png',
    '/static/img/hero_bg.jpg'
];

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => {
            return Promise.allSettled(
                APP_SHELL_ASSETS.map((url) => cache.add(url))
            );
        }).then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(
                keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
            )
        ).then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (event) => {
    const req = event.request;
    if (req.method !== 'GET') return;

    const url = new URL(req.url);
    if (url.origin !== self.location.origin) return;

    // Cache-first for static assets
    if (url.pathname.startsWith('/static/')) {
        event.respondWith(
            caches.match(req).then((cached) => {
                if (cached) return cached;
                return fetch(req).then((res) => {
                    if (res && res.status === 200) {
                        const clone = res.clone();
                        caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
                    }
                    return res;
                });
            })
        );
        return;
    }

    // Network-first with cached app-shell fallback for HTML navigation (so report form opens offline)
    if (req.mode === 'navigate' || (req.headers.get('accept') || '').includes('text/html')) {
        event.respondWith(
            fetch(req)
                .then((res) => {
                    if (res && res.status === 200 && url.pathname === '/') {
                        const clone = res.clone();
                        caches.open(CACHE_NAME).then((cache) => cache.put('/', clone));
                    }
                    return res;
                })
                .catch(() => caches.match(req).then((hit) => hit || caches.match('/')))
        );
    }
});

function openOutboxDB() {
    return new Promise((resolve, reject) => {
        const req = indexedDB.open(DB_NAME, 1);
        req.onupgradeneeded = () => {
            const db = req.result;
            if (!db.objectStoreNames.contains(DB_STORE)) {
                db.createObjectStore(DB_STORE, { keyPath: 'id', autoIncrement: true });
            }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
    });
}

function getAllOutboxItems(db) {
    return new Promise((resolve, reject) => {
        const tx = db.transaction(DB_STORE, 'readonly');
        const req = tx.objectStore(DB_STORE).getAll();
        req.onsuccess = () => resolve(req.result || []);
        req.onerror = () => reject(req.error);
    });
}

function deleteOutboxItem(db, id) {
    return new Promise((resolve, reject) => {
        const tx = db.transaction(DB_STORE, 'readwrite');
        const req = tx.objectStore(DB_STORE).delete(id);
        req.onsuccess = () => resolve();
        req.onerror = () => reject(req.error);
    });
}

async function replayOutboxInSW() {
    const db = await openOutboxDB();
    const items = await getAllOutboxItems(db);
    for (const item of items) {
        const fd = new FormData();
        Object.entries(item.fields || {}).forEach(([k, v]) => fd.append(k, v));
        if (Array.isArray(item.photoBlobs) && item.photoBlobs.length > 0) {
            item.photoBlobs.slice(0, 5).forEach((entry) => {
                if (entry && entry.blob) {
                    fd.append('photos', entry.blob, entry.name || 'offline_report.jpg');
                }
            });
        } else if (item.photoBlob) {
            fd.append('photos', item.photoBlob, item.photoName || 'offline_report.jpg');
        }
        try {
            const res = await fetch(item.actionUrl || '/create/', {
                method: 'POST',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRFToken': (item.fields && item.fields.csrfmiddlewaretoken) || ''
                },
                body: fd,
                credentials: 'same-origin'
            });
            if (res.ok) {
                await deleteOutboxItem(db, item.id);
            }
        } catch (_err) {
            break;
        }
    }
    const clients = await self.clients.matchAll({ includeUncontrolled: true });
    clients.forEach((client) => client.postMessage({ type: 'OFFLINE_SYNC_CHECK' }));
}

self.addEventListener('sync', (event) => {
    if (event.tag === 'fmc-sync-reports') {
        event.waitUntil(replayOutboxInSW());
    }
});
