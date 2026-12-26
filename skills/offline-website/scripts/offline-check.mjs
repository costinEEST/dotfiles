#!/usr/bin/env node
// Checks that a site opens without internet. It starts its own headless Chrome behind a small proxy, visits the
// site, then closes the proxy. That cuts off the service worker too, which an "Offline" switch may not do.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseArgs } from "node:util";

const USAGE = `Usage: offline-check.mjs [options] URL [PAGE ...]

  URL                the first page to visit, such as http://127.0.0.1:8000/
  PAGE               pages to open offline, relative to URL. Name some that the first visit doesn't open.
  --ready TEXT       text that every page shows when everything is saved
  --not-ready TEXT   text that every page shows when something isn't saved (needed with --ready and --fail or --full)
  --click SELECTOR   a button that saves the site, such as ".offline-main". It is pressed on the first page.
  --watch SELECTOR   the part of the page that shows the progress of the save, for --click. The check waits while it
                     changes. Default: the [data-offline] around the button, or else the button's parent.
  --missing NAME     a file that the browser can show, but that isn't saved. It must open online and not offline.
  --fail NAME        answer 503 for this file during the first visit, then let it work again (http only)
  --full             also fill the storage: pages must still open online and show the --not-ready text

A page opens if the answer is a success and has the same content as on the server. So a "you are offline" page
doesn't count, and a page that changes on every request can't be checked.

Needs Node.js 22+ and Chrome. Set CHROME to the browser's path if it isn't found.`;

const { values: opt, positionals } = (() => {
  try {
    return parseArgs({
      allowPositionals: true,
      options: {
        ready: { type: "string" },
        "not-ready": { type: "string" },
        click: { type: "string" },
        watch: { type: "string" },
        missing: { type: "string" },
        fail: { type: "string" },
        full: { type: "boolean" },
        help: { type: "boolean" },
      },
    });
  } catch (e) {
    console.error(`${e.message}\n\n${USAGE}`);
    process.exit(2);
  }
})();
const [site, ...pages] = positionals;
if (opt.help || !site) {
  console.log(USAGE);
  process.exit(opt.help ? 0 : 2);
}
if (opt.fail && !site.startsWith("http:")) {
  console.error("--fail needs an http URL, such as a local server.");
  process.exit(2);
}
if (opt.watch && !opt.click) {
  console.error("--watch also needs --click.");
  process.exit(2);
}
const notReady = opt["not-ready"];
if (opt.ready && (opt.fail || opt.full) && !notReady) {
  console.error("--ready with --fail or --full also needs --not-ready.");
  process.exit(2);
}

const chromePath = [
  process.env.CHROME,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/microsoft-edge",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
].find((p) => p && existsSync(p));
if (!chromePath) {
  console.error("Chrome not found. Set CHROME to its path.");
  process.exit(2);
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let online = true,
  failing = opt.fail && new URL(opt.fail, site),
  injected = 0, // how often the proxy answered 503 for that file
  bad = 0;
const sockets = new Set();
// "problem" says what went wrong. It is empty if the check passed.
const check = (problem, text) => {
  if (problem) bad++;
  console.log(problem ? `FAIL ${text}: ${problem}` : `ok   ${text}`);
};

// The proxy: plain requests for http, CONNECT tunnels for https.
const proxy = http.createServer((req, res) => {
  if (!online) return req.socket.destroy();
  const { host, pathname, search } = new URL(req.url);
  if (
    failing &&
    host === failing.host &&
    pathname + search === failing.pathname + failing.search
  ) {
    injected++;
    return res.writeHead(503).end();
  }
  const up = http.request(
    req.url,
    { method: req.method, headers: req.headers },
    (r) => {
      res.writeHead(r.statusCode, r.headers);
      r.pipe(res);
    },
  );
  up.on("error", () => res.destroy());
  req.pipe(up);
});
proxy.on("connection", (s) => {
  sockets.add(s);
  s.on("close", () => sockets.delete(s));
});
proxy.on("connect", (req, client) => {
  client.on("error", () => {});
  if (!online) return client.destroy();
  const [host, port] = req.url.split(":");
  const up = net.connect(port, host, () => {
    client.write("HTTP/1.1 200 OK\r\n\r\n");
    up.pipe(client);
    client.pipe(up);
  });
  up.on("error", () => client.destroy());
  client.on("close", () => up.destroy());
});
await new Promise((r) => proxy.listen(0, "127.0.0.1", r));
const goOffline = async () => {
  online = false;
  sockets.forEach((s) => s.destroy());
  // The browser's ordinary cache can also open a page offline, for a while. That says nothing about the site.
  await must("Network.clearBrowserCache");
};

const profile = mkdtempSync(join(tmpdir(), "offline-check-"));
const chrome = spawn(
  chromePath,
  [
    "--headless=new",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
    "--no-first-run",
    // Both leave files in the temporary folder that Chrome doesn't remove when it is stopped:
    "--disable-features=MacAppCodeSignClone", // on macOS, a copy of the whole app
    "--disable-default-apps", // the downloads of its preinstalled extensions
    "--disable-quic",
    `--proxy-server=http://127.0.0.1:${proxy.address().port}`,
    "--proxy-bypass-list=<-loopback>", // Chrome skips the proxy for localhost unless told not to
    "about:blank",
  ],
  { stdio: "ignore" },
);
const finish = async (code) => {
  const gone = new Promise((r) => chrome.once("exit", r));
  chrome.kill();
  await Promise.race([gone, wait(5000)]);
  chrome.kill("SIGKILL"); // does nothing if it has already closed
  // A Chrome that is stopped while it starts can leave a process behind. Only ours has this folder in its command.
  // Without pkill (Windows), this does nothing.
  spawnSync("pkill", ["-KILL", "-f", profile]);
  rmSync(profile, {
    recursive: true,
    force: true,
    maxRetries: 5,
    retryDelay: 200,
  });
  process.exit(code);
};
let limit;
const keepGoing = () => {
  clearTimeout(limit);
  limit = setTimeout(() => {
    console.error("FAIL stopped after 90 seconds");
    finish(1);
  }, 90_000);
};
keepGoing();
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => finish(1)); // Ctrl+C must not leave the browser running
process.on("uncaughtException", (e) => {
  console.error(`FAIL the check itself stopped: ${e.message}`);
  finish(1);
});

const portFile = join(profile, "DevToolsActivePort");
for (let i = 0; i < 300 && !existsSync(portFile); i++) await wait(100);
await wait(200);
const port = readFileSync(portFile, "utf8").split("\n")[0];
const tab = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(
  (t) => t.type === "page",
);
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((r) => {
  ws.onopen = r;
});
let id = 0;
const waiting = new Map();
const answers = new Map(); // the response of each page load, by loader
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  const { type, loaderId, requestId, response } = d.params ?? {};
  if (d.method === "Network.responseReceived" && type === "Document")
    answers.set(loaderId, { requestId, status: response.status });
  if (d.method === "Network.loadingFinished")
    for (const a of answers.values())
      if (a.requestId === requestId) a.done = true;
  waiting.get(d.id)?.(d.result ?? d);
};
const send = (method, params = {}) =>
  new Promise((r) => {
    waiting.set(++id, r);
    ws.send(JSON.stringify({ id, method, params }));
  });
// For commands that set up the test. If Chrome refuses one, the results would mean nothing.
const must = async (method, params) => {
  const { error } = await send(method, params);
  if (error) throw new Error(`${method}: ${error.message}`);
};
await must("Network.enable");
await must("Network.setCacheDisabled", { cacheDisabled: true });
const run = async (code) => {
  const { result, exceptionDetails, error } = await send("Runtime.evaluate", {
    expression: `(async () => ${code})()`,
    awaitPromise: true,
    returnByValue: true,
  });
  if (error || exceptionDetails)
    throw new Error(
      error?.message ??
        exceptionDetails.exception?.description ??
        exceptionDetails.text,
    );
  return result.value;
};

// What the server has, read without the browser, so that the site can't save it.
const names = [
  ...new Set(["", ...pages, opt.fail, opt.missing].filter((p) => p != null)),
];
const expected = new Map();
for (const page of names) {
  const res = await fetch(new URL(page, site));
  if (!res.ok) check(`the server answers ${res.status}`, `${page} exists`);
  expected.set(page, await res.text());
}

// Opens a page. "opened" is true if it is the page from the server, and false if the browser or the site said no.
// It is undefined if we can't tell, such as after a timeout. That must never count as proof of anything.
const visit = async (page) => {
  const unclear = (problem) => ({ problem: `can't tell: ${problem}` });
  const refused = (problem) => ({ opened: false, problem });
  await send("Page.navigate", { url: "about:blank" });
  const started = await Promise.race([
    send("Page.navigate", { url: new URL(page, site).href }),
    wait(10_000),
  ]);
  if (!started) return unclear("no answer in 10 seconds");
  const { errorText, loaderId, error } = started;
  if (error) return unclear(error.message);
  if (/ABORTED|TIMED_OUT/.test(errorText)) return unclear(errorText);
  if (errorText) return refused(errorText);
  for (let i = 0; i < 100 && !answers.get(loaderId)?.done; i++) await wait(100);
  const answer = answers.get(loaderId);
  if (!answer?.done) return unclear("it didn't finish loading");
  if (answer.status < 200 || answer.status > 299)
    return refused(`the answer is ${answer.status}`);
  const content = await send("Network.getResponseBody", {
    requestId: answer.requestId,
  });
  if (content.body === undefined)
    return unclear(`its content can't be read (${content.error?.message})`);
  const text = content.base64Encoded
    ? Buffer.from(content.body, "base64").toString()
    : content.body;
  if (text.replace(/^\uFEFF/, "") !== expected.get(page))
    return refused("the content isn't the same as on the server");
  return { opened: true, problem: "" };
};
const open = async (page) => (await visit(page)).problem;
// The opposite. An "offline" page or a 503 from the worker is fine here, but an unclear result is not.
const staysClosed = async (page) => {
  const { opened, problem } = await visit(page);
  return opened === false ? "" : problem || "it opened";
};

// Waits until the code gives something true. Looks once more at the deadline, not only half a second before it.
const becomes = async (code, ms) => {
  const end = Date.now() + ms;
  for (;;) {
    if (await run(code)) return true;
    const left = end - Date.now();
    if (left <= 0) return false;
    await wait(Math.min(500, left));
  }
};

// Presses the button of a site that only saves after a click.
const press = async () => {
  if (!opt.click) return;
  const find = `document.querySelector(${JSON.stringify(opt.click)})`;
  const ready = await becomes(
    `{ const b = ${find}; return !!b?.checkVisibility() && !b.disabled && b.getAttribute("aria-disabled") !== "true"; }`,
    10_000,
  );
  check(
    ready ? "" : "it isn't there after 10 seconds",
    `the button ${opt.click} can be pressed`,
  );
  if (!ready) return;
  await run(`{ ${find}.click(); }`);
  // Some sites add the bar only after the click.
  if (opt.watch && !(await becomes(`!!${CONTROLS}`, 5000)))
    check(
      "it isn't on the page 5 seconds after the click",
      `the save controls ${opt.watch} can be watched`,
    );
};

const shows = (text) =>
  run(`document.body.innerText.includes(${JSON.stringify(text)})`);
// The save controls. Never guess a larger part of the page: a clock in it would hide that a download has stopped.
const CONTROLS = opt.watch
  ? `document.querySelector(${JSON.stringify(opt.watch)})`
  : `((button) => button?.closest("[data-offline]") ?? button?.parentElement)(document.querySelector(${JSON.stringify(opt.click ?? "")} || null))`;
// What they show: their text and bars.
const HINT =
  opt.click && !opt.watch
    ? ". If the progress is shown elsewhere, name that part with --watch"
    : "";
const progress = () =>
  opt.click
    ? run(`{
        const part = ${CONTROLS};
        const BAR = "progress, [role=progressbar]";
        const bars = part ? [part, ...part.querySelectorAll(BAR)].filter((e) => e.matches(BAR)) : [];
        return part && part.innerText + bars.map((bar) => bar.value ?? bar.getAttribute("aria-valuenow"));
      }`)
    : "";

// Waits for a text. With --click, a large site needs minutes, so this goes on while the save controls still change.
const appears = async (text, quiet) => {
  const end = Date.now() + 600_000;
  let last;
  let since = Date.now();
  while (Date.now() < end) {
    if (await shows(text)) return "";
    const now = await progress();
    if (now !== last) {
      last = now;
      since = Date.now();
      keepGoing();
    } else if (Date.now() - since > quiet)
      return `"${text}" never appeared, and nothing changed for ${quiet / 1000} seconds${HINT}`;
    await wait(500);
  }
  return `"${text}" never appeared in 10 minutes`;
};
const saysReady = () => appears(opt.ready, 20_000);
// The text must appear, so a page without any message fails. A wrong message can come late, so keep watching.
const saysNotReady = async () => {
  const problem = await appears(notReady, 5000);
  if (problem) return problem;
  for (let i = 0; i < 4; i++) {
    await wait(500);
    if (await shows(opt.ready)) return `it says "${opt.ready}"`;
    if (!(await shows(notReady))) return `"${notReady}" disappeared`;
  }
  return "";
};

check(await open(""), "first visit opens");
check(
  (await run(
    `Promise.race([navigator.serviceWorker?.ready.then(() => true), new Promise(r => setTimeout(r, 15000, false))])`,
  ))
    ? ""
    : "it isn't active after 15 seconds",
  "the service worker starts",
);
await press();
if (opt.ready && !failing)
  check(await saysReady(), "the page says that everything is saved");
else if (opt.ready)
  check(
    await saysNotReady(),
    `the page says that something is missing while ${opt.fail} fails`,
  );
else await wait(3000);

if (failing) {
  // The site may ask for the file a bit later. If it never does, nothing was tested.
  for (let i = 0; i < 20 && !injected; i++) await wait(500);
  check(
    injected ? "" : "the site never asked for it",
    `the first visit got a 503 for ${opt.fail}`,
  );
}

await goOffline();
const same = (a, b) => new URL(a, site).href === new URL(b, site).href;
for (const page of ["", ...pages])
  if (!failing || !same(page, opt.fail))
    check(await open(page), `offline: ${page || "first page"} opens`);
if (failing)
  check(
    await staysClosed(opt.fail),
    `offline: ${opt.fail} doesn't open, because it was never saved`,
  );
if (opt.missing)
  check(await staysClosed(opt.missing), `offline: ${opt.missing} doesn't open`);

if (failing) {
  online = true;
  failing = undefined;
  check(await open(""), "back online: first page opens");
  await press();
  if (opt.ready)
    check(
      await saysReady(),
      "back online: the next page tries again and finishes",
    );
  else await wait(3000);
  await goOffline();
  check(await open(opt.fail), `offline again: ${opt.fail} opens now`);
}

online = true;
// Without this, a file that never opens would look like proof that the test was offline.
if (opt.missing)
  check(await open(opt.missing), `back online: ${opt.missing} opens`);

if (opt.full) {
  await must("Storage.overrideQuotaForOrigin", {
    origin: new URL(site).origin,
    quotaSize: 1,
  });
  const error = await run(`{
    try {
      await (await caches.open("offline-check")).put("/offline-check", new Response("x"));
      return "";
    } catch (e) {
      return e.name;
    } finally {
      await caches.delete("offline-check").catch(() => {});
    }
  }`);
  check(
    error === "QuotaExceededError"
      ? ""
      : `saving a test file gave ${error || "no error"}`,
    "the storage is really full",
  );
  for (const page of ["", ...pages]) {
    const name = page || "first page";
    check(await open(page), `storage full, online: ${name} opens`);
    if (opt.ready)
      check(
        await saysNotReady(),
        `storage full: ${name} says that something is missing`,
      );
  }
}

console.log(bad ? `${bad} failed` : "All checks passed");
await finish(bad ? 1 : 0);
