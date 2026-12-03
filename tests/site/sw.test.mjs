import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const SCOPE = "https://zoning.example/";
const source = readFileSync(new URL("../../site/sw.js", import.meta.url), "utf8");

/**
 * Runs sw.js against a stand-in browser: a network that counts its requests and
 * a cache store held in memory. Returns a function that sends one request
 * through the worker and resolves to what the page would get back.
 */
function worker({ online = true } = {}) {
  const handlers = {};
  const stores = new Map();
  const network = [];
  const cacheFor = (name) => {
    if (!stores.has(name)) stores.set(name, new Map());
    const store = stores.get(name);
    return {
      match: async (request) => store.get(request.url),
      put: async (request, response) => { store.set(request.url, response); },
    };
  };
  const context = {
    URL,
    Promise,
    self: {
      registration: { scope: SCOPE },
      addEventListener: (type, handler) => { handlers[type] = handler; },
      skipWaiting: () => {},
      clients: { claim: async () => {} },
    },
    caches: {
      open: async (name) => cacheFor(name),
      keys: async () => [...stores.keys()],
      delete: async (name) => stores.delete(name),
    },
    fetch: async (request) => {
      network.push(request.url);
      if (!online) throw new TypeError("offline");
      return { ok: true, body: `${request.url} #${network.length}`, clone() { return { ...this }; } };
    },
  };
  vm.runInNewContext(source, context);

  const send = async (path, method = "GET") => {
    let answer = null;
    const waits = [];
    handlers.fetch({
      request: { url: new URL(path, SCOPE).href, method },
      respondWith: (promise) => { answer = promise; },
      waitUntil: (promise) => { waits.push(promise); },
    });
    const response = answer ? await answer : await context.fetch({ url: new URL(path, SCOPE).href });
    await Promise.all(waits);
    return response;
  };
  return { send, network, stores };
}

test("lot data with a version is fetched once, then served from the browser", async () => {
  const { send, network } = worker();
  const first = await send("lots.geojson?v=abc");
  const again = await send("lots.geojson?v=abc");
  assert.equal(again.body, first.body);
  assert.deepEqual(network, [`${SCOPE}lots.geojson?v=abc`]);
});

test("a lot's own file is kept the same way", async () => {
  const { send, network } = worker();
  await send("lots/1000.json?v=abc");
  await send("lots/1000.json?v=abc");
  assert.equal(network.length, 1);
});

test("a new data version fetches fresh copies and drops the old ones", async () => {
  const { send, network, stores } = worker();
  await send("lots.geojson?v=old");
  const fresh = await send("lots.geojson?v=new");
  assert.match(fresh.body, /v=new/);
  assert.equal(network.length, 2);
  assert.deepEqual([...stores.keys()], ["lot-data-new"]);
});

test("caches under an old name are dropped too, so renaming the cache clears every browser", async () => {
  const { send, stores } = worker();
  stores.set("lot-data-before-a-rename", new Map());
  await send("lots.geojson?v=abc");
  assert.deepEqual([...stores.keys()], ["lot-data-abc"]);
});

test("everything else goes to the network every time", async () => {
  const { send, network, stores } = worker();
  for (const path of ["", "index.html", "data-version.js", "search.js", "lots.geojson",
                      "lots/1000.json", "lots.geojson?v=", "other/lots.geojson?v=abc"]) {
    await send(path);
    await send(path);
  }
  await send("lots.geojson?v=abc", "POST");
  await send("lots.geojson?v=abc", "POST");
  assert.equal(network.length, 18);
  assert.equal(stores.size, 0);
});

test("a failed download is not kept", async () => {
  const { send, stores } = worker({ online: false });
  await assert.rejects(send("lots.geojson?v=abc"));
  assert.equal([...stores.values()].every((store) => store.size === 0), true);
});
