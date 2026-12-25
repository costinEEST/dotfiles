// Saves this site's own pages for offline use. With internet, you always get the newest page.
// There is no list of pages to maintain: it starts at index.html and follows the links to other pages.
const CACHE = "example-pages";
const START = ["index.html", "offline.js"];
const DAY = 24 * 60 * 60 * 1000;
const COMPLETE_AT = "saved-at"; // set only while the copy is complete: when that was last checked

// Only files next to this one, so never a large download folder.
const nameOf = (url) => {
  const { origin, pathname } = new URL(url),
    root = new URL("./", location);
  if (origin !== root.origin || !pathname.startsWith(root.pathname))
    return null;
  const name = pathname.slice(root.pathname.length) || "index.html";
  return /^[\w-]+\.(html|css|js|md)$/.test(name) ? name : null;
};

const ignore = () => {};
const readSaved = async (name) => (await caches.open(CACHE)).match(name);

// The site's own files that a page links to. Each link is resolved like the browser does it, and then checked with
// nameOf(), like a request. It reads scripts too, for links that they write, but not links put together from parts.
const HREF = /(?<![\w-])href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/gi;
const linksIn = (html, page) =>
  [...html.replace(/<!--[^]*?-->/g, "").matchAll(HREF)].flatMap((m) => {
    try {
      const link = (m[1] ?? m[2] ?? m[3]).replaceAll("&amp;", "&");
      return nameOf(new URL(link, new URL(page, location))) ?? [];
    } catch {
      return []; // not a valid address
    }
  });

// Remember if the copy is complete, and tell the open pages, so that offline.js can show it.
async function report(complete) {
  if (complete)
    await (
      await caches.open(CACHE)
    ).put(COMPLETE_AT, new Response(String(Date.now())));
  else
    await caches
      .open(CACHE)
      .then((cache) => cache.delete(COMPLETE_AT))
      .catch(ignore);
  for (const page of await self.clients.matchAll({ includeUncontrolled: true }))
    page.postMessage({ complete });
}

async function saveAll() {
  const cache = await caches.open(CACHE);
  const seen = new Set(START);
  let next = START,
    online = false,
    failed = false;
  while (next.length) {
    const found = await Promise.all(
      next.map(async (name) => {
        try {
          const res = await fetch(name, { cache: "no-cache" });
          online = true;
          if (!res.ok) throw new Error(res.status);
          await cache.put(name, res.clone());
          return name.endsWith(".html") ? linksIn(await res.text(), name) : [];
        } catch {
          failed = true;
          return [];
        }
      }),
    );
    next = [...new Set(found.flat())].filter((name) => !seen.has(name));
    next.forEach((name) => seen.add(name));
  }
  if (!online) return; // no internet: the copy is as good as it was
  if (!failed) {
    // Everything was saved, so pages that the site no longer has can go.
    for (const { url } of await cache.keys()) {
      const name = nameOf(url);
      if (name && !seen.has(name)) await cache.delete(url);
    }
  }
  await report(!failed);
}

let saving;
const refresh = () =>
  (saving ??= saveAll()
    .catch(() => report(false))
    .finally(() => {
      saving = undefined;
    }));

// Update the pages that you haven't opened too: once a day, or on the next page you open if something is missing.
async function refreshIfNeeded() {
  const complete = await readSaved(COMPLETE_AT);
  if (!complete || Date.now() - Number(await complete.text()) > DAY)
    await refresh();
}

// Save a page you opened. The copy is no longer complete if that fails, or if the page links to one that isn't saved.
async function save(name, res) {
  const html = name.endsWith(".html") ? await res.clone().text() : "";
  try {
    await (await caches.open(CACHE)).put(name, res);
    const saved = await Promise.all(linksIn(html, name).map(readSaved));
    if (!saved.includes(undefined)) return;
  } catch {}
  await report(false);
  await refresh();
}

// Saved copies are only a help: if the browser's storage is full or broken, the page still comes from the internet.
async function newestOrSaved(name, event) {
  const saved = await readSaved(name).catch(ignore);
  // Don't wait long for an answer when there is a saved copy. Once the answer starts, let it finish.
  const wait = new AbortController();
  const timer = saved && setTimeout(() => wait.abort(), 3000);
  try {
    const res = await fetch(event.request.url, {
      cache: "no-cache",
      signal: wait.signal,
    });
    if (res.ok) event.waitUntil(save(name, res.clone()).catch(ignore));
    return res.status >= 500 && saved ? saved : res;
  } catch (e) {
    if (saved) return saved;
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

// If a download fails, start anyway with the pages that were saved. The next page you open tries again.
self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(saveAll().catch(ignore));
});
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const name = e.request.method === "GET" && nameOf(e.request.url);
  if (!name) return;
  e.respondWith(newestOrSaved(name, e));
  if (e.request.mode === "navigate")
    e.waitUntil(refreshIfNeeded().catch(ignore));
});
