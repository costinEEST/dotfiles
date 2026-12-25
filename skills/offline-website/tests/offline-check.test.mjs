// Tests for offline-check.mjs and ../examples/automatic. Each case starts from a copy of that example. The broken ones
// put one bug in, and the checker must find it. They start real browsers and take about a minute. From the skill's folder:
//   node --test tests/offline-check.test.mjs
// CHECKER=/path/to/other.mjs tests another version of the checker.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { readFileSync, readdirSync } from "node:fs";
import http from "node:http";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const path = (p) => fileURLToPath(new URL(p, import.meta.url));
const CHECKER = process.env.CHECKER ?? path("../scripts/offline-check.mjs");
const example = Object.fromEntries(
  readdirSync(path("../examples/automatic")).map((name) => [
    name,
    readFileSync(path(`../examples/automatic/${name}`), "utf8"),
  ]),
);
const READY = ["--ready", "All pages are saved"];
const NOT_READY = ["--not-ready", "Not all pages are saved"];

// Spaces and line breaks don't matter, so that a formatter can't break these tests.
const change = (file, from, to) => (files) => {
  const pattern = from
    .trim()
    .split(/\s+/)
    .map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("\\s*");
  const parts = files[file].split(new RegExp(pattern));
  assert.equal(
    parts.length,
    2,
    `${file} has changed, update the test: ${from}`,
  );
  files[file] = parts.join(to);
};
const add = (file, text) => (files) => {
  files[file] = text;
};
const inBody = (file, html) => change(file, "</main>", `${html}</main>`);

const TYPES = { html: "text/html", js: "text/javascript", txt: "text/plain" };
async function check(
  changes,
  args,
  pages = ["first.html", "second.html"],
  nodeArgs = [],
) {
  const files = { ...example };
  for (const apply of changes) apply(files);
  const server = http.createServer((req, res) => {
    const name = new URL(req.url, "http://x").pathname.slice(1) || "index.html";
    if (!Object.hasOwn(files, name)) return res.writeHead(404).end();
    const type = TYPES[name.split(".").pop()] ?? "application/octet-stream";
    res.writeHead(200, { "content-type": `${type}; charset=utf-8` });
    res.end(files[name]);
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${server.address().port}/`;
  return new Promise((r) =>
    execFile(
      process.execPath,
      [...nodeArgs, CHECKER, ...args, url, ...pages],
      (e, out, err) => {
        server.close();
        server.closeAllConnections();
        r({ code: e?.code ?? 0, out: out + err });
      },
    ),
  );
}
const passes = (name, changes, args, pages) =>
  it(`passes: ${name}`, async () => {
    const { code, out } = await check(changes, args, pages);
    assert.equal(code, 0, out);
    assert.match(out, /All checks passed/);
  });
const finds = (name, changes, args, expected, pages, nodeArgs) =>
  it(`finds: ${name}`, async () => {
    const { code, out } = await check(changes, args, pages, nodeArgs);
    assert.equal(code, 1, out);
    assert.match(out, expected);
  });

// The worker's answer when a page is neither saved nor reachable.
const fallback = (answer) => change("sw.js", "throw e;", `return ${answer};`);
// The worker never saves second.html, but says that everything is saved.
const forgetsSecond = [
  change(
    "sw.js",
    "const readSaved = async (name) =>",
    'const readSaved = async (name) => name === "second.html" ? new Response("") :',
  ),
  change(
    "sw.js",
    "const saved = await readSaved(name).catch(ignore);",
    'const saved = name === "second.html" ? undefined : await readSaved(name).catch(ignore);',
  ),
];
const savesExtra = [
  add("extra.txt", "extra"),
  change("sw.js", "(html|css|js|md)$/", "(html|css|js|md|txt)$/"),
];
const second = example["second.html"];
const moreLinks = [
  add("third.html", second.replace("Second", "Third – ă")),
  add("fourth.html", second.replace("Second", "Fourth")),
  add("fifth.html", second.replace("Second", "Fifth")),
  inBody(
    "index.html",
    `<a href='./third.html'>3</a> <a HREF = fourth.html#x>4</a> <a href="fifth.html?a=1&amp;b=2">5</a>
     <a href="gone.html.zip">zip</a> <!-- <a href="old.html">old</a> --> <a href="https://example.com/away.html">away</a>`,
  ),
];
const linkPages = ["third.html", "fourth.html", "fifth.html"];

// Changes the commands that the checker sends to Chrome.
const rewrite = (from, to) => [
  "--import",
  `data:text/javascript,${encodeURIComponent(`
    const { send } = WebSocket.prototype;
    WebSocket.prototype.send = function (text) {
      send.call(this, text.replace(${from}, ${JSON.stringify(to)}));
    };`)}`,
];

// The first visit asks for late.html?v=1. Later visits save late.html.
const savesLate = [
  add("late.html", "<title>Late</title>late"),
  inBody(
    "index.html",
    '<script>if (localStorage.seen) caches.open("example-pages").then((c) => c.add("late.html")).catch(() => {}); else fetch("late.html?v=1"); localStorage.seen = 1;</script>',
  ),
];

describe("offline-check.mjs", { concurrency: 4 }, () => {
  passes("the example", [], [...READY, "--missing", "sw.js"]);
  passes(
    "a failed download, then full storage",
    [],
    [...READY, ...NOT_READY, "--fail", "second.html", "--full"],
  );
  passes(
    "a failed download, without a message to look for",
    [],
    ["--fail", "second.html"],
    [],
  );
  passes(
    "a worker with an offline page",
    [...savesExtra, fallback('new Response("Unavailable", { status: 503 })')],
    [...READY, "--missing", "extra.txt"],
  );
  passes("links written in different ways", moreLinks, READY, linkPages);

  passes("--fail with a query", savesLate, ["--fail", "late.html?v=1"], []);
  finds(
    "--fail when only another version is requested",
    savesLate,
    ["--fail", "late.html?v=2"],
    /FAIL the first visit got a 503 for late\.html\?v=2/,
    [],
  );
  finds(
    "the first page fails when the site is back online",
    [
      change(
        "sw.js",
        "return res.status >= 500 && saved ? saved : res;",
        'return saved ? new Response("Busy", { status: 503 }) : res;',
      ),
    ],
    ["--fail", "second.html"],
    /FAIL back online: first page opens: the answer is 503/,
    [],
  );

  for (const command of [
    "Network.setCacheDisabled",
    "Network.clearBrowserCache",
    "Storage.overrideQuotaForOrigin",
  ])
    finds(
      `Chrome refuses ${command}`,
      [],
      ["--full"],
      new RegExp(`FAIL the check itself stopped: ${command}`),
      [],
      rewrite(`/"${command}"/`, '"Storage.unknown"'),
    );
  finds(
    "the storage limit has no effect",
    [],
    ["--full"],
    /FAIL the storage is really full: saving a test file gave no error/,
    [],
    rewrite(/"quotaSize":1\b/, '"quotaSize":1000000000'),
  );

  finds(
    "one failed download stops the worker",
    [
      change(
        "sw.js",
        "e.waitUntil(saveAll().catch(ignore));",
        'e.waitUntil(saveAll().then(() => readSaved(COMPLETE_AT)).then((m) => { if (!m) throw new Error("incomplete"); }));',
      ),
    ],
    ["--fail", "second.html"],
    /FAIL the service worker starts[^]*FAIL offline: first page opens/,
  );
  finds(
    "a failed update keeps the old message",
    [
      change("sw.js", "cache.delete(COMPLETE_AT)", "undefined"),
      change(
        "sw.js",
        "page.postMessage({ complete });",
        "complete && page.postMessage({ complete });",
      ),
    ],
    [...READY, ...NOT_READY, "--full"],
    /FAIL storage full: first\.html says/,
  );
  finds(
    "a failed save is ignored",
    [
      change(
        "sw.js",
        "} catch {} await report(false);",
        "} catch { return; } await report(false);",
      ),
    ],
    [...READY, ...NOT_READY, "--full"],
    /FAIL storage full: first\.html says/,
  );
  finds(
    "a failed save blocks the page",
    [
      change(
        "sw.js",
        "if (res.ok) event.waitUntil(save(name, res.clone()).catch(ignore));",
        "if (res.ok) { try { await (await caches.open(CACHE)).put(name, res.clone()); } catch { return Response.error(); } }",
      ),
    ],
    ["--full"],
    /FAIL storage full, online: first\.html opens/,
  );
  finds(
    "a 503 instead of the page",
    [
      ...forgetsSecond,
      fallback('new Response("Unavailable", { status: 503 })'),
    ],
    READY,
    /FAIL offline: second\.html opens: the answer is 503/,
  );
  finds(
    "another page instead of the page",
    [...forgetsSecond, fallback('new Response("Unavailable")')],
    READY,
    /FAIL offline: second\.html opens: the content isn't the same/,
  );
  finds(
    "no message when something is missing",
    [
      change(
        "offline.js",
        '"Not all pages are saved for offline use yet. If this stays, open another page to try again."',
        '""',
      ),
    ],
    [...READY, ...NOT_READY, "--full"],
    /FAIL storage full: first page says/,
  );
  finds(
    "one page without a message",
    [change("first.html", '<script src="offline.js"></script>', "")],
    [...READY, ...NOT_READY, "--full"],
    /FAIL storage full: first\.html says/,
  );
  finds(
    "a page that can't be inspected",
    [
      change(
        "first.html",
        "</body>",
        '<script>addEventListener("load", () => setTimeout(() => document.body.remove(), 300))</script></body>',
      ),
    ],
    [...READY, ...NOT_READY, "--full"],
    /FAIL the check itself stopped/,
  );
  finds(
    "links that the worker can't read",
    [
      ...moreLinks,
      change(
        "sw.js",
        "matchAll(HREF)",
        'matchAll(/href="(first|second)\\.html"()()/g)',
      ),
    ],
    READY,
    /FAIL offline: third\.html opens/,
    linkPages,
  );
  finds(
    "--missing names a file that doesn't exist",
    [],
    ["--missing", "nothing.txt"],
    /FAIL nothing\.txt exists/,
  );
  finds(
    "--missing names a download",
    [add("LICENSE", "text")],
    ["--missing", "LICENSE"],
    /FAIL back online: LICENSE opens/,
  );
  finds(
    "--missing never gets an answer offline",
    [...savesExtra, fallback("new Promise(() => {})")],
    ["--missing", "extra.txt"],
    /FAIL offline: extra\.txt doesn't open: can't tell/,
  );
  finds(
    "--missing never finishes loading offline",
    [
      ...savesExtra,
      fallback(
        'new Response(new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode("ex")); } }), { headers: { "content-type": "text/html" } })',
      ),
    ],
    ["--missing", "extra.txt"],
    /FAIL offline: extra\.txt doesn't open: can't tell/,
  );
  finds(
    "--fail names a file that the site saves only later",
    [
      add("late.html", "<title>Late</title>late"),
      inBody(
        "index.html",
        '<script>if (localStorage.seen) caches.open("example-pages").then((c) => c.add("late.html")).catch(() => {}); localStorage.seen = 1;</script>',
      ),
    ],
    ["--fail", "late.html"],
    /FAIL the first visit got a 503 for late\.html/,
  );
  finds(
    "--fail names a page that is saved in spite of the 503",
    [
      change("sw.js", "if (!res.ok) throw new Error(res.status);", ""),
      change(
        "sw.js",
        "await cache.put(name, res.clone());",
        `await cache.put(name, name === "second.html" ? new Response(${JSON.stringify(second)}, { headers: { "content-type": "text/html" } }) : res.clone());`,
      ),
    ],
    ["--fail", "second.html"],
    /FAIL offline: second\.html doesn't open[^\n]*it opened/,
    [],
  );
});

// The example's worker in Node, with a cache that is a Map.
describe("examples/automatic/sw.js", () => {
  const saved = new Map();
  const site = {
    "index.html": "<a href='./new.html'>new</a>",
    "new.html": "new",
    "offline.js": "",
  };
  const key = (name) => new URL(name.url ?? name, "https://x.test/r/").href;
  const cache = {
    put: async (name, res) => void saved.set(key(name), await res.text()),
    match: async (name) =>
      saved.has(key(name)) ? new Response(saved.get(key(name))) : undefined,
    delete: async (name) => saved.delete(key(name)),
    keys: async () => [...saved.keys()].map((url) => ({ url })),
  };
  const context = vm.createContext({
    URL,
    Response,
    AbortController,
    setTimeout,
    clearTimeout,
    location: new URL("https://x.test/r/sw.js"),
    caches: { open: async () => cache },
    fetch: async (name) =>
      new Response(site[name] ?? "", { status: name in site ? 200 : 404 }),
    self: { addEventListener() {}, clients: { matchAll: async () => [] } },
  });
  vm.runInContext(
    `${example["sw.js"]}; self.linksIn = linksIn; self.save = save;`,
    context,
  );

  for (const [html, expected] of [
    ["<a href='./a.html'>", "a.html"],
    ["<a href=a.html>", "a.html"],
    ['<a href="a.html.zip">', ""],
    ['<a href="a.html?x=1&amp;y=2#z">', "a.html"],
    ['<a href="https://x.test/r/b.md">', "b.md"],
    ['<a href="https://other.test/r/b.md">', ""],
    ['<a href="sub/a.html">', ""],
    ['<a href="../a.html">', ""],
    ['<a data-href="a.html">', ""],
    ['<!-- <a href="a.html"> -->', ""],
    ['<a href="#top">', "index.html"],
    ['<a href="http://[bad">', ""],
    [`<script>s = '<a href="a.html">'</script>`, "a.html"],
  ])
    it(`reads ${html}`, () =>
      assert.equal(context.self.linksIn(html, "index.html").join(), expected));

  it("saves a new page that is added on the same day", async () => {
    for (const name of ["index.html", "offline.js"]) saved.set(key(name), "");
    saved.set(key("saved-at"), String(Date.now()));
    await context.self.save("index.html", new Response(site["index.html"]));
    assert.ok(saved.has(key("new.html")));
    assert.ok(saved.has(key("saved-at")));
  });
});
