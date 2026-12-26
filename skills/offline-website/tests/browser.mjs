// A small driver for the button tests: a copy of ../examples/button on a server that can fail, and a real Chrome.
import { execFileSync, spawn, spawnSync } from "node:child_process";
import {
  cpSync,
  existsSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
} from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = (path) => fileURLToPath(new URL(path, import.meta.url));
const BUILD = here("../scripts/build-offline-list.mjs");
const CHROME = [
  process.env.CHROME,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/microsoft-edge",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
].find((path) => path && existsSync(path));
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".webmanifest": "application/manifest+json",
  ".png": "image/png",
  ".wav": "audio/wav",
  ".txt": "text/plain",
};
export const wait = (ms) => new Promise((r) => setTimeout(r, ms));

export async function until(read, ok, what, ms = 15_000) {
  const end = Date.now() + ms;
  let value;
  do {
    value = await read();
    if (ok(value)) return value;
    await wait(50);
  } while (Date.now() < end);
  throw new Error(`${what} didn't happen. Last: ${JSON.stringify(value)}`);
}

// The site. EXAMPLE=/path/to/other/folder tests another version of it. "change(folder)" can edit the copy before it is published.
export async function startSite(change = () => {}) {
  const base = mkdtempSync(join(tmpdir(), "offline-site-"));
  const clean = () => rmSync(base, { recursive: true, force: true });
  try {
    return await serve(base, clean, change);
  } catch (e) {
    clean(); // the caller gets no site, so nobody else can do it
    throw e;
  }
}

async function serve(base, clean, change) {
  const folder = join(base, "site");
  cpSync(process.env.EXAMPLE ?? here("../examples/button"), folder, {
    recursive: true,
  });
  change(folder);
  const site = {
    folder,
    online: true,
    delay: 0, // before each file of notes/ and media/
    status: {}, // file: status code
    silent: "", // a file that never gets an answer
    content: {}, // file: wrong content
    large: {}, // file: size in bytes of a download that isn't in the folder
    sent: 0, // how much of it has left
    before: () => {}, // called with the name, before each answer
    requests: [],
    build: () => execFileSync(process.execPath, [BUILD, folder]),
    count: (name) => site.requests.filter((r) => r === name).length,
  };
  site.build();
  const server = http.createServer(async (req, res) => {
    const name =
      decodeURIComponent(new URL(req.url, "http://x").pathname.slice(1)) ||
      "index.html";
    if (!site.online) return req.socket.destroy();
    site.requests.push(name);
    site.before(name);
    if (site.delay && /^(notes|media)\//.test(name)) await wait(site.delay);
    if (!site.online) return req.socket.destroy();
    if (site.silent === name) return;
    if (site.status[name]) return res.writeHead(site.status[name]).end();
    if (site.large[name]) {
      const part = Buffer.alloc(1e6);
      res.setMaxListeners(0);
      res.writeHead(200, { "content-type": "application/octet-stream" });
      for (
        let n = 0;
        n < site.large[name] && !res.destroyed;
        n += part.length
      ) {
        site.sent += part.length;
        if (!res.write(part))
          await new Promise((r) => {
            res.once("drain", r);
            res.once("close", r);
          });
      }
      return res.end();
    }
    const path = join(folder, name);
    if (!existsSync(path) || !statSync(path).isFile())
      return res.writeHead(404).end();
    res.writeHead(200, {
      "content-type": TYPES[extname(path)] ?? "application/octet-stream",
    });
    res.end(site.content[name] ?? readFileSync(path));
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  site.url = `http://127.0.0.1:${server.address().port}/`;
  site.offline = () => {
    site.online = false;
    server.closeAllConnections();
  };
  site.close = () => {
    server.close();
    server.closeAllConnections();
    clean();
  };
  return site;
}

// Chrome sometimes doesn't start on a busy computer, so try twice.
export const startChrome = () => launch().catch(launch);

async function launch() {
  if (!CHROME) throw new Error("Chrome not found. Set CHROME to its path.");
  const profile = mkdtempSync(join(tmpdir(), "offline-test-"));
  const chrome = spawn(
    CHROME,
    [
      "--headless=new",
      "--remote-debugging-port=0",
      `--user-data-dir=${profile}`,
      "--no-first-run",
      // Both leave files in the temporary folder that Chrome doesn't remove when it is stopped:
      "--disable-features=MacAppCodeSignClone", // on macOS, a copy of the whole app
      "--disable-default-apps", // the downloads of its preinstalled extensions
      "about:blank",
    ],
    { stdio: "ignore" },
  );
  let broken; // it couldn't be started at all
  chrome.once("error", (e) => (broken = e));
  const close = async () => {
    const gone = new Promise((r) => chrome.once("exit", r));
    chrome.kill();
    const stuck = setTimeout(() => chrome.kill("SIGKILL"), 5000);
    if (chrome.pid && chrome.exitCode === null && chrome.signalCode === null)
      await gone;
    clearTimeout(stuck);
    // A Chrome that is stopped while it starts can leave a process behind. Only ours has this folder in its command.
    // Without pkill (Windows), this does nothing.
    spawnSync("pkill", ["-KILL", "-f", profile]);
    rmSync(profile, {
      recursive: true,
      force: true,
      maxRetries: 5,
      retryDelay: 200,
    });
  };
  try {
    return { openTab: await connect(profile, () => broken), close };
  } catch (e) {
    await close();
    throw e;
  }
}

async function connect(profile, broken) {
  const portFile = join(profile, "DevToolsActivePort");
  const [port, path] = await until(
    () => {
      if (broken()) throw broken();
      return existsSync(portFile)
        ? readFileSync(portFile, "utf8").split("\n")
        : [];
    },
    (lines) => lines.length > 1,
    "Chrome's start",
  );
  const ws = new WebSocket(`ws://127.0.0.1:${port}${path}`);
  await new Promise((r, reject) => {
    ws.onopen = r;
    ws.onerror = reject;
  });
  let id = 0;
  const waiting = new Map();
  ws.onmessage = ({ data }) => {
    const { id, result, error } = JSON.parse(data);
    const answer = waiting.get(id);
    waiting.delete(id);
    if (error) answer?.reject(new Error(error.message));
    else answer?.resolve(result);
  };
  const send = (method, params = {}, sessionId) =>
    new Promise((resolve, reject) => {
      waiting.set(++id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params, sessionId }));
    });

  return async (url) => {
    const { targetId } = await send("Target.createTarget", {
      url: "about:blank",
    });
    const { sessionId } = await send("Target.attachToTarget", {
      targetId,
      flatten: true,
    });
    const tab = {
      send: (method, params) => send(method, params, sessionId),
      async run(code) {
        const { result, exceptionDetails } = await tab.send(
          "Runtime.evaluate",
          {
            expression: `(async () => ${code})()`,
            awaitPromise: true,
            returnByValue: true,
          },
        );
        if (exceptionDetails)
          throw new Error(
            exceptionDetails.exception?.description ?? exceptionDetails.text,
          );
        return result.value;
      },
      async go(to) {
        await tab.send("Page.navigate", { url: to });
        await until(
          () =>
            tab
              .run(
                `location.href === ${JSON.stringify(to)} && document.readyState`,
              )
              .catch(() => ""),
          (s) => s === "complete",
          `Loading ${to}`,
        );
      },
      async press(key) {
        const codes = { Tab: 9, Enter: 13, Space: 32 };
        const event = {
          key: key === "Space" ? " " : key,
          code: key,
          windowsVirtualKeyCode: codes[key],
        };
        const text = { Enter: "\r", Space: " " }[key];
        await tab.send("Input.dispatchKeyEvent", {
          type: "keyDown",
          ...event,
          text,
        });
        await tab.send("Input.dispatchKeyEvent", { type: "keyUp", ...event });
      },
      close: () => send("Target.closeTarget", { targetId }),
    };
    await tab.send("Page.enable");
    // Tabs in the background must behave like the one in front.
    await tab.send("Emulation.setFocusEmulationEnabled", { enabled: true });
    if (url) await tab.go(url);
    return tab;
  };
}
