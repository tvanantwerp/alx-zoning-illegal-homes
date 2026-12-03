/**
 * Keeps the map's lot data in the visitor's browser between visits.
 *
 * GitHub Pages tells browsers to check every file again after 10 minutes, and a
 * site can't change that. The lot data only changes when the map is rebuilt, so
 * this worker saves it and reuses it without asking the network at all.
 *
 * It only handles lots.geojson and the files in lots/, and only when the page
 * asks for them with a data version (`?v=...`, from data-version.js, which
 * create-map writes). Each version gets its own cache. Once a file from a newer
 * version has been saved, every other cache is deleted. Everything else, such
 * as the page and its scripts, goes to the network as usual, so code changes
 * still reach visitors within GitHub's 10 minutes.
 *
 * To throw away every visitor's saved lot data at once, for example after
 * changing how this file saves things, change CACHE_PREFIX.
 */
const CACHE_PREFIX = "lot-data-";
const LOT_DATA = /^(lots\.geojson|lots\/[^/]+\.json)$/;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const version = lotDataVersion(event.request);
  if (version) event.respondWith(fromCache(event, version));
});

/** Returns the data version a request asks for, or null if it isn't for lot data. */
function lotDataVersion(request) {
  if (request.method !== "GET") return null;
  const url = new URL(request.url);
  const scope = new URL(self.registration.scope);
  if (url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return null;
  const path = url.pathname.slice(scope.pathname.length);
  return LOT_DATA.test(path) ? url.searchParams.get("v") || null : null;
}

/** Answers from this version's cache, or downloads the file and saves it there. */
async function fromCache(event, version) {
  const name = CACHE_PREFIX + version;
  let cache;
  try {
    cache = await caches.open(name);
    const saved = await cache.match(event.request);
    if (saved) return saved;
  } catch {
    // Some browsers refuse storage, such as in some private windows. Just use the network.
    return fetch(event.request);
  }
  const response = await fetch(event.request);
  if (response.ok) {
    event.waitUntil(save(cache, name, event.request, response.clone()).catch(() => {}));
  }
  return response;
}

/** Saves a downloaded file, then deletes every other cache, which only this worker makes. */
async function save(cache, name, request, response) {
  await cache.put(request, response);
  const names = await caches.keys();
  await Promise.all(names.filter((other) => other !== name).map((other) => caches.delete(other)));
}
