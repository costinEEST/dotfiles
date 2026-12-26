// Button mode. Serves the saved files when there is no internet, and saves each page you visit.
// The page (offline.js) downloads the whole site, because a browser may stop a worker during a long download.
const ROOT = new URL("./", location);
const CACHE = `offline:${ROOT.pathname}`; // projects on the same host, such as github.io, share their storage
const LIST = new URL("offline-files.json", ROOT).href; // the newest list
const DONE = new URL("offline-saved.json", ROOT).href; // only in the cache: the list of the last complete copy
const FIRST = ["index.html", "offline.html", "offline.js", "offline.css"];
const ignore = () => {};

// The address of a file in the list, or null for requests that aren't ours.
const fileOf = ({ method, url }) => {
  const { origin, pathname } = new URL(url);
  if (method !== "GET" || origin !== ROOT.origin) return null;
  if (!pathname.startsWith(ROOT.pathname)) return null;
  const file = origin + pathname + (pathname.endsWith("/") ? "index.html" : "");
  return file === LIST ? null : file;
};

// Each version of a file has its own place in the cache, so a new version never replaces a part of a complete copy.
// offline.js uses the same names.
const place = (file, hash) => `${file}?offline=${hash}`;
const hashIn = (list, file) =>
  list?.files.find(({ url }) => new URL(url, ROOT).href === file)?.hash;
const readList = async (cache, name) => (await cache.match(name))?.json();

// Finds the saved version of a file: first the one of the complete copy, so that all pages fit together.
// "current" is false if the site has a newer one. "listed" is false for a file that isn't in the newest saved list.
async function find(file) {
  const cache = await caches.open(CACHE);
  const newest = hashIn(await readList(cache, LIST), file);
  const done = hashIn(await readList(cache, DONE), file);
  const saved =
    (await cache.match(place(file, done))) ??
    (await cache.match(place(file, newest))) ??
    (await cache.match(file, { ignoreSearch: true }));
  return { saved, current: !done || done === newest, listed: !!newest };
}
const readSaved = async (file) => (await find(file)).saved;

// The newest file list, or undefined. A sign-in page of a Wi-Fi isn't valid JSON, so it never replaces the list.
async function newestList(cache) {
  const res = await fetch(LIST, { cache: "no-cache" });
  if (!res.ok) return undefined;
  const list = await res.clone().json();
  await cache.put(LIST, res);
  return list;
}

// Saves a file only if its content is the one in the list. So a wrong answer never replaces a good copy, and private
// pages and API answers, which aren't in the list, are never saved. It only adds files: offline.js deletes the old ones,
// under a lock, so that nobody deletes a file that a complete copy needs.
async function save(cache, file, res) {
  const bytes = await res.arrayBuffer();
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const parts = Array.from(digest, (b) => b.toString(16).padStart(2, "0"));
  const hash = parts.join("");
  const known = hashIn(await readList(cache, LIST), file);
  // Another content can mean that the site has changed. Only the newest list can tell.
  if (known !== hash && hashIn(await newestList(cache), file) !== hash) return;
  const headers = new Headers(res.headers);
  for (const name of ["content-encoding", "content-length"])
    headers.delete(name);
  await cache.put(place(file, hash), new Response(bytes, { headers }));
}

async function saveVisited(file, res) {
  await save(await caches.open(CACHE), file, res);
}

// With internet you get the newest file. The saved copy is for errors, and for when nothing answers for 3 seconds.
// A storage problem never blocks a file that comes from the internet.
async function newestOrSaved(request, file, event) {
  const { saved, listed } = (await find(file).catch(ignore)) ?? {};
  const wait = new AbortController();
  const timer = saved && setTimeout(() => wait.abort(), 3000);
  try {
    const res = await fetch(request.url, {
      cache: "no-cache",
      credentials: request.credentials,
      signal: wait.signal,
    });
    // Don't even copy other files, such as a large download: with a copy, the browser reads all of it into memory, also
    // if the copy is cancelled. A page that isn't listed can be new, so save() looks at the newest list.
    const isPage = /^text\/html/i.test(res.headers.get("content-type"));
    if (res.status === 200 && !res.redirected && (listed || isPage))
      event.waitUntil(saveVisited(file, res.clone()).catch(ignore));
    return res.status >= 500 && saved ? saved : res;
  } catch (e) {
    if (saved) return saved;
    if (request.mode === "navigate") return notSaved();
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

// The page for "you are offline, and this page isn't saved". Status 503, so nobody takes it for the real page.
async function notSaved() {
  const page = await readSaved(new URL("offline.html", ROOT).href).catch(
    ignore,
  );
  const html = page
    ? (await page.text()).replace("<head>", `<head><base href="${ROOT}">`)
    : "<!DOCTYPE html><title>No internet</title><p>This page isn't saved.";
  const headers = { "content-type": "text/html; charset=utf-8" };
  return new Response(html, { status: 503, headers });
}

// Audio and video ask for a part of the file. Without this answer, seeking fails, and Safari doesn't play at all.
async function part(request, file) {
  const { saved, current } = (await find(file).catch(ignore)) ?? {};
  if (!saved) return fetch(request);
  if (!current) {
    const newest = await fetch(request).catch(ignore);
    if (newest?.ok) return newest;
  }
  const [, from, to] =
    /^bytes=(\d*)-(\d*)$/.exec(request.headers.get("range")) ?? [];
  if (!from && !to) return saved;
  const bytes = await saved.blob();
  const start = from ? Number(from) : Math.max(0, bytes.size - Number(to));
  const end = Math.min(from && to ? Number(to) : Infinity, bytes.size - 1);
  const headers = new Headers(saved.headers);
  if (start > end) {
    headers.set("content-range", `bytes */${bytes.size}`);
    return new Response(null, { status: 416, headers });
  }
  headers.set("content-range", `bytes ${start}-${end}/${bytes.size}`);
  headers.set("accept-ranges", "bytes");
  const body = bytes.slice(start, end + 1);
  return new Response(body, { status: 206, headers });
}

// Save the start of the site. If that fails, start anyway: the pages you visit are saved later.
async function saveFirst() {
  const cache = await caches.open(CACHE);
  await newestList(cache);
  await Promise.all(
    FIRST.map(async (name) => {
      const file = new URL(name, ROOT).href;
      const res = await fetch(file, { cache: "no-cache" });
      if (res.ok) await save(cache, file, res);
    }),
  );
}

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(saveFirst().catch(ignore));
});
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const file = fileOf(e.request);
  // The download in offline.js checks and saves its own files.
  if (!file || e.request.headers.has("x-offline-download")) return;
  e.respondWith(
    e.request.headers.has("range")
      ? part(e.request, file)
      : newestOrSaved(e.request, file, e),
  );
});
