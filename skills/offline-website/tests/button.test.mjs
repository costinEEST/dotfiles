// Tests for ../examples/button and build-offline-list.mjs, in a real Chrome. From the skill's folder:
//   node --test tests/button.test.mjs
import assert from "node:assert/strict";
import { execFile, execFileSync, spawnSync } from "node:child_process";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { startChrome, startSite, until, wait } from "./browser.mjs";

// 20 files of 100 KB, so that a download takes a while.
const bigFiles = (folder) => {
  for (let i = 0; i < 20; i++)
    writeFileSync(
      join(folder, `media/big-${i}.png`),
      Buffer.alloc(100_000, i + 1),
    );
};
// What a person sees, and where the keyboard focus is.
const LOOK = `{
  const $ = (name) => document.querySelector(".offline-" + name);
  const text = (e) => e && e.checkVisibility() ? e.textContent : "";
  return {
    main: text($("main")), second: text($("second")), message: text($("message")), amount: text($("amount")),
    bar: $("bar").checkVisibility(), value: $("bar").value / $("bar").max,
    busy: $("main").getAttribute("aria-disabled") === "true",
    focus: document.activeElement === $("main") ? "main" : document.activeElement === $("second") ? "second" : document.activeElement.tagName,
  };
}`;
const look = (tab) => tab.run(LOOK);
const see = (tab, name, text, ms) =>
  until(
    () => look(tab).catch(() => ({})),
    (s) => s[name]?.includes(text),
    `"${text}" in ${name}`,
    ms,
  );
const click = (tab, name) =>
  tab.run(`document.querySelector(".offline-${name}").click()`);
const opens = (tab, url, title) =>
  tab
    .go(url)
    .then(() => tab.run("document.title"))
    .then((t) => assert.equal(t, title));
const SAVED = "Everything is saved";

const test = (name, change, body) =>
  it(name, { timeout: 90_000 }, async () => {
    const site = await startSite(change);
    const chrome = await startChrome().catch((e) => {
      site.close();
      throw e;
    });
    try {
      const tab = await chrome.openTab(site.url);
      await until(
        () => look(tab),
        (s) => s.message,
        "The first message",
      );
      await body({ site, chrome, tab });
    } finally {
      await chrome.close();
      site.close();
    }
  });

describe("examples/button", { concurrency: 4 }, () => {
  test(
    "saves the site with the keyboard, then works without internet",
    bigFiles,
    async ({ site, tab }) => {
      let s = await see(tab, "main", "Save for offline use (2");
      assert.equal(s.bar, false);
      assert.equal(s.second, "");
      await tab.run(`{
      window.said = [];
      for (const e of document.querySelectorAll("[data-offline] [role=status]"))
        new MutationObserver(() => e.textContent && said.push(e.textContent)).observe(e, { childList: true });
    }`);
      site.delay = 150;
      for (let i = 0; i < 5 && s.focus !== "main"; i++) {
        await tab.press("Tab");
        s = await look(tab);
      }
      assert.equal(s.focus, "main");
      await tab.press("Enter");
      await see(tab, "second", "Cancel");
      const values = [];
      s = await until(
        async () => {
          const now = await look(tab);
          values.push(now);
          return now;
        },
        (now) => now.message.includes(SAVED),
        "Saved",
      );
      const busy = values.filter((v) => v.busy);
      assert.ok(new Set(busy.map((v) => v.value)).size > 3, "the bar moves");
      assert.ok(
        busy.every((v, i) => !i || v.value >= busy[i - 1].value),
        "the bar never goes back",
      );
      assert.ok(busy.every((v) => v.bar && / of .* saved/.test(v.amount)));
      assert.ok(
        values.every((v) => v.focus === "main"),
        "the focus stays",
      );
      assert.equal(s.main, "Check for updates");
      assert.equal(s.second, "Remove saved copy");
      assert.equal(s.bar, false);
      const said = await tab.run("said");
      assert.ok(said.length >= 3 && said.length <= 5, `announcements: ${said}`);

      site.offline();
      await opens(tab, `${site.url}notes/first.html`, "First note");
      assert.ok(await tab.run("document.images[0].decode().then(() => true)"));
      await opens(tab, `${site.url}notes/second.html?x=1`, "Second note");
      await opens(tab, site.url, "Home");
      await see(tab, "message", SAVED);
    },
  );

  test(
    "plays and seeks saved audio without internet",
    undefined,
    async ({ site, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      site.offline();
      await tab.go(`${site.url}notes/second.html`);
      const seek = await tab.run(`{
      const audio = document.querySelector("audio");
      audio.preload = "auto"; audio.load();
      await new Promise((r, no) => { audio.oncanplay = r; audio.onerror = () => no(new Error("can't play")); });
      audio.currentTime = 2;
      await new Promise((r) => { audio.onseeked = r; });
      return [audio.duration, audio.currentTime];
    }`);
      assert.deepEqual(seek, [3, 2]);
      const ask = (range) =>
        tab.run(
          `fetch("../media/tone.wav", { headers: { range: ${JSON.stringify(range)} } }).then(async (r) => [r.status, r.headers.get("content-range"), (await r.arrayBuffer()).byteLength])`,
        );
      assert.deepEqual(await ask("bytes=0-1"), [206, "bytes 0-1/24044", 2]);
      assert.deepEqual(await ask("bytes=-10"), [
        206,
        "bytes 24034-24043/24044",
        10,
      ]);
      assert.deepEqual(await ask("bytes=24000-"), [
        206,
        "bytes 24000-24043/24044",
        44,
      ]);
      assert.deepEqual(await ask("bytes=99999-"), [416, "bytes */24044", 0]);
    },
  );

  test(
    "cancels, keeps the focus, and continues with the rest",
    bigFiles,
    async ({ site, tab }) => {
      site.delay = 300;
      await click(tab, "main");
      await until(
        () => look(tab),
        (s) => s.value > 0.1,
        "Progress",
      );
      await tab.run(`document.querySelector(".offline-second").focus()`);
      await tab.press("Space");
      const s = await see(tab, "main", "Continue (");
      assert.equal(s.focus, "main");
      assert.ok(s.bar && s.value > 0 && s.value < 1);
      assert.match(s.message, /^Stopped/);
      const before = site.requests.length;
      await wait(700);
      assert.equal(
        site.requests.length,
        before,
        "nothing is downloaded after Cancel",
      );

      await tab.go(site.url);
      await see(tab, "main", "Continue ("); // and it doesn't start again by itself
      site.requests.length = 0;
      await click(tab, "main");
      await see(tab, "message", SAVED);
      const asked = site.requests.filter((name) => name.includes("big-"));
      assert.ok(
        asked.length < 20 && new Set(asked).size === asked.length,
        `asked again: ${asked}`,
      );
    },
  );

  test(
    "says that the connection was lost, and continues when it is back",
    bigFiles,
    async ({ site, tab }) => {
      site.delay = 300;
      await click(tab, "main");
      await until(
        () => look(tab),
        (s) => s.value > 0.1,
        "Progress",
      );
      site.offline();
      const s = await see(tab, "message", "The connection was lost");
      assert.match(s.main, /^Continue \(/);
      assert.ok(s.bar);
      site.online = true;
      await tab.run(`dispatchEvent(new Event("online"))`);
      await see(tab, "message", SAVED);
    },
  );

  test(
    "says that there isn't enough space",
    bigFiles,
    async ({ site, tab }) => {
      const origin = new URL(site.url).origin;
      await tab.send("Storage.overrideQuotaForOrigin", {
        origin,
        quotaSize: 500_000,
      });
      await click(tab, "main");
      const s = await see(tab, "message", "There isn't enough space");
      assert.match(s.message, /about \d.* MB/);
      assert.equal(s.main, "Try again");
      await tab.send("Storage.overrideQuotaForOrigin", { origin });
      await click(tab, "main");
      await see(tab, "message", SAVED);
    },
  );

  test(
    "says that there isn't enough space when the browser's estimate was wrong",
    bigFiles,
    async ({ site, tab }) => {
      await tab.run(
        `{ navigator.storage.estimate = async () => ({ quota: 1e12, usage: 0 }); }`,
      );
      await tab.send("Storage.overrideQuotaForOrigin", {
        origin: new URL(site.url).origin,
        quotaSize: 500_000,
      });
      await click(tab, "main");
      await see(tab, "message", "There isn't enough space");
    },
  );

  test(
    "counts the files that fail, keeps the others, and tries again",
    undefined,
    async ({ site, tab }) => {
      site.status["notes/first.html"] = 503;
      site.status["media/icon-512.png"] = 404;
      await click(tab, "main");
      const s = await see(tab, "message", "Files that couldn't be saved: 2.");
      assert.equal(s.main, "Try again");
      await tab.go(site.url);
      await see(tab, "message", "Files that couldn't be saved: 2."); // it stays after a reload
      site.status = {};
      site.requests.length = 0;
      await click(tab, "main");
      await see(tab, "message", SAVED);
      assert.equal(site.count("media/tone.wav"), 0);
    },
  );

  test(
    "doesn't save the wrong content, such as a sign-in page of a Wi-Fi",
    undefined,
    async ({ site, tab }) => {
      site.content["notes/first.html"] = "<title>Sign in</title>";
      await click(tab, "main");
      await see(tab, "message", "Files that couldn't be saved: 1.");
      site.offline();
      await tab.go(`${site.url}notes/first.html`);
      assert.equal(await tab.run("document.title"), "No internet");
    },
  );

  test(
    "a wrong answer on a visit never replaces a good copy",
    undefined,
    async ({ site, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      for (const name of [
        "notes/first.html",
        "offline-files.json",
        "offline.js",
      ])
        site.content[name] = "<!DOCTYPE html><title>Sign in</title>";
      await opens(tab, `${site.url}notes/first.html`, "Sign in"); // online, people must see it
      await wait(500);
      site.offline();
      await opens(tab, `${site.url}notes/first.html`, "First note");
      await tab.go(site.url);
      await see(tab, "message", SAVED);
    },
  );

  it(
    "a wrong answer on the first visit isn't saved",
    { timeout: 60_000 },
    async () => {
      const site = await startSite();
      site.content["offline.html"] = "<!DOCTYPE html><title>Sign in</title>";
      const chrome = await startChrome().catch((e) => {
        site.close();
        throw e;
      });
      try {
        const tab = await chrome.openTab(site.url);
        await see(tab, "main", "Save for offline use");
        site.offline();
        await tab.go(`${site.url}notes/first.html`);
        assert.equal(await tab.run("document.title"), "No internet");
      } finally {
        await chrome.close();
        site.close();
      }
    },
  );

  test(
    "a visit saves the new version of a page, and only that one",
    undefined,
    async ({ site, tab }) => {
      await until(
        () => tab.run("!!navigator.serviceWorker.controller"),
        Boolean,
        "The worker",
      );
      const page = `${site.url}notes/first.html`;
      await opens(tab, page, "First note");
      await wait(300);
      writeFileSync(
        join(site.folder, "notes/first.html"),
        "<!DOCTYPE html><title>New first note</title>new",
      );
      site.build();
      await opens(tab, page, "New first note");
      await wait(500);
      site.offline();
      await opens(tab, page, "New first note");
      await tab.go(site.url); // a page with offline.js, which deletes old versions
      await until(
        () =>
          tab.run(
            `caches.open("offline:/").then((c) => c.keys("notes/first.html", { ignoreSearch: true })).then((k) => k.length)`,
          ),
        (n) => n === 1,
        "Deleting the old version",
      );
    },
  );

  // The site after a deployment: the first note has a link to a new page, and the style has changed.
  const deploy = (site) => {
    const edit = (name, change) =>
      writeFileSync(
        join(site.folder, name),
        change(readFileSync(join(site.folder, name), "utf8")),
      );
    const second = readFileSync(join(site.folder, "notes/second.html"), "utf8");
    writeFileSync(
      join(site.folder, "notes/third.html"),
      second.replaceAll("Second note", "Third note"),
    );
    edit("notes/first.html", (html) =>
      html
        .replaceAll("First note", "New first note")
        .replace("</main>", '<a href="third.html">Third</a></main>'),
    );
    edit("offline.css", (css) => `${css}\nbody { margin-top: 99px; }\n`);
    site.build();
  };
  // Opens every link of the start page and of the first note without internet. All must be saved pages.
  const allLinksOpen = async (site, tab, firstTitle) => {
    await opens(tab, `${site.url}notes/first.html`, firstTitle);
    const links = await tab.run("[...document.links].map((a) => a.href)");
    await tab.go(site.url);
    links.push(...(await tab.run("[...document.links].map((a) => a.href)")));
    for (const link of new Set(links)) {
      await tab.go(link);
      assert.notEqual(await tab.run("document.title"), "No internet", link);
    }
    return links;
  };

  test(
    "a visit during an update never breaks the complete copy",
    undefined,
    async ({ site, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      deploy(site);
      await opens(tab, `${site.url}notes/first.html`, "New first note"); // saved by the worker, but its link isn't
      await wait(500);
      site.offline();
      await tab.go(site.url);
      await see(tab, "message", SAVED);
      const links = await allLinksOpen(site, tab, "First note");
      assert.ok(!links.some((link) => link.includes("third")));
      assert.notEqual(
        await tab.run("getComputedStyle(document.body).marginTop"),
        "99px",
      );

      site.online = true;
      await tab.go(site.url);
      await see(tab, "message", "An update is available");
      site.requests.length = 0;
      await click(tab, "main");
      await see(tab, "message", SAVED);
      assert.equal(site.count("media/tone.wav"), 0);
      site.offline();
      await opens(tab, `${site.url}notes/first.html`, "New first note");
      await tab.run(
        `{ document.querySelector('a[href="third.html"]').click(); }`,
      ); // the new link, as a reader uses it
      await until(
        () => tab.run("document.title").catch(() => ""),
        (title) => title === "Third note",
        "The new page",
      );
      assert.equal(
        await tab.run("getComputedStyle(document.body).marginTop"),
        "99px",
      );
    },
  );

  // A second tab that has just found all files of the old list in the cache, and stops there until "go()".
  const slowTab = async (chrome, url, oldList) => {
    const tab = await chrome.openTab();
    await tab.send("Page.addScriptToEvaluateOnNewDocument", {
      source: `{
        const { keys } = Cache.prototype;
        const { fetch } = window;
        const free = new Promise((r) => (window.go = r));
        Cache.prototype.keys = async function (...args) {
          const found = await keys.apply(this, args);
          window.stopped = true;
          await free;
          return found;
        };
        let list = ${JSON.stringify(oldList)}; // read once, just before the deployment
        window.fetch = (url, ...rest) => {
          if (!list || !String(url).endsWith("offline-files.json")) return fetch(url, ...rest);
          const old = new Response(list);
          list = "";
          return Promise.resolve(old);
        };
      }`,
    });
    await tab.go(url);
    await until(() => tab.run("!!window.stopped"), Boolean, "The stop");
    return tab;
  };
  const listOf = (site) =>
    readFileSync(join(site.folder, "offline-files.json"), "utf8");

  test(
    "a tab that opened before an update doesn't break the new copy",
    undefined,
    async ({ site, chrome, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      const slow = await slowTab(
        chrome,
        `${site.url}notes/second.html`,
        listOf(site),
      );
      deploy(site);
      await click(tab, "main");
      // Without a lock, the whole update happens now, while the other tab is between its check and the switch.
      const update = (ms) => see(tab, "message", "An update is available", ms);
      const early = await update(2000).catch(() => null);
      if (early) {
        await click(tab, "main");
        await see(tab, "message", SAVED);
      }
      await slow.run("{ go(); }");
      if (!early) {
        await update();
        await click(tab, "main");
        await see(tab, "message", SAVED);
      }
      await wait(500);
      site.offline();
      await allLinksOpen(site, tab, "New first note");
    },
  );

  test(
    "a tab with an old list doesn't break a download in another tab",
    undefined,
    async ({ site, chrome, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      const old = listOf(site);
      deploy(site);
      await click(tab, "main");
      await see(tab, "message", "An update is available");
      site.delay = 5000;
      await click(tab, "main");
      await see(tab, "second", "Cancel");
      await until(
        () => site.count("notes/third.html"),
        Boolean,
        "The download",
      );
      const arrives = Date.now() + 5000;
      site.delay = 0; // for the other tab
      const slow = await slowTab(chrome, `${site.url}notes/second.html`, old);
      assert.ok(Date.now() < arrives, "the other tab was ready in time");
      await wait(arrives - Date.now() + 1000);
      await slow.run("{ go(); }");
      await see(tab, "message", SAVED);
      await wait(500);
      site.offline();
      await allLinksOpen(site, tab, "New first note");
    },
  );

  for (const [how, fail, text] of [
    [
      "one file fails",
      (site) => (site.status["notes/third.html"] = 503),
      "Files that couldn't be saved: 1.",
    ],
    [
      "the connection is lost",
      (site) =>
        (site.before = (name) => name === "notes/third.html" && site.offline()),
      "The connection was lost",
    ],
  ])
    test(
      `an update keeps the complete copy when ${how}`,
      undefined,
      async ({ site, tab }) => {
        await click(tab, "main");
        await see(tab, "message", SAVED);
        deploy(site);
        await click(tab, "main");
        await see(tab, "message", "An update is available");
        fail(site);
        await click(tab, "main");
        await see(tab, "message", text, 20_000);
        site.offline();
        await allLinksOpen(site, tab, "First note");
        site.online = true;
        site.status = {};
        site.before = () => {};
        await tab.go(site.url);
        if (how === "one file fails") await click(tab, "main");
        await see(tab, "message", SAVED, 20_000);
        site.offline();
        await allLinksOpen(site, tab, "New first note");
      },
    );

  test(
    "doesn't say saved for a version that appears during the last check",
    undefined,
    async ({ site, tab }) => {
      const files = JSON.parse(
        readFileSync(join(site.folder, "offline-files.json"), "utf8"),
      ).files;
      let changed = false;
      site.before = (name) => {
        // Every file was downloaded, and now the page asks for the list again.
        if (
          changed ||
          name !== "offline-files.json" ||
          !files.every(({ url }) => site.requests.includes(url))
        )
          return;
        changed = true;
        writeFileSync(
          join(site.folder, "notes/third.html"),
          "<!DOCTYPE html><title>Third note</title>third",
        );
        site.build();
      };
      await tab.run(`{
      window.said = [];
      new MutationObserver(() => said.push(document.querySelector(".offline-message").textContent))
        .observe(document.querySelector(".offline-message"), { childList: true });
    }`);
      await click(tab, "main");
      await until(() => changed, Boolean, "The change");
      const s = await see(tab, "message", "An update is available");
      assert.ok(
        changed &&
          !(await tab.run("said")).some((text) => text.includes(SAVED)),
      );
      assert.match(s.main, /^Update \(/);
      await click(tab, "main");
      await see(tab, "message", SAVED);
      site.offline();
      await opens(tab, `${site.url}notes/third.html`, "Third note");
    },
  );

  test(
    "without internet, notices removed files also when an update is waiting",
    undefined,
    async ({ site, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      writeFileSync(
        join(site.folder, "notes/third.html"),
        "<!DOCTYPE html><title>Third note</title>third",
      );
      site.build();
      await click(tab, "main");
      await see(tab, "message", "An update is available");
      await tab.run(
        `{ const c = await caches.open("offline:/"); await c.delete(new URL("media/tone.wav", location).href, { ignoreSearch: true }); }`,
      );
      site.offline();
      await tab.go(site.url);
      await see(tab, "message", "The browser removed some saved files");
    },
  );

  test(
    "uses the new list when the site changes during the download",
    bigFiles,
    async ({ site, tab }) => {
      site.delay = 200;
      await click(tab, "main");
      await until(
        () => look(tab),
        (s) => s.value > 0.1,
        "Progress",
      );
      writeFileSync(
        join(site.folder, "notes/second.html"),
        "<!DOCTYPE html><title>Newer note</title>newer",
      );
      writeFileSync(
        join(site.folder, "media/big-19.png"),
        Buffer.alloc(100_000, 99),
      );
      site.build();
      await see(tab, "message", SAVED);
      site.offline();
      await opens(tab, `${site.url}notes/second.html`, "Newer note");
    },
  );

  test(
    "updates only what changed, and the old copy works until then",
    bigFiles,
    async ({ site, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      writeFileSync(
        join(site.folder, "notes/first.html"),
        "<!DOCTYPE html><title>New first note</title>new",
      );
      writeFileSync(
        join(site.folder, "notes/third.html"),
        "<!DOCTYPE html><title>Third note</title>third",
      );
      rmSync(join(site.folder, "notes/second.html"));
      site.build();
      await click(tab, "main");
      let s = await see(tab, "message", "An update is available");
      assert.match(s.main, /^Update \(0\.\d kB\)/);
      site.offline();
      await opens(tab, `${site.url}notes/first.html`, "First note");
      await tab.go(site.url);
      s = await see(tab, "message", SAVED); // without internet, an update would only be noise
      site.online = true;
      await tab.go(site.url);
      await see(tab, "message", "An update is available");
      site.requests.length = 0;
      await click(tab, "main");
      await see(tab, "message", SAVED);
      assert.equal(
        site.requests.filter((name) => name.includes("big-")).length,
        0,
      );
      site.offline();
      await opens(tab, `${site.url}notes/first.html`, "New first note");
      await opens(tab, `${site.url}notes/third.html`, "Third note");
      await opens(tab, `${site.url}notes/second.html`, "No internet"); // the site no longer has it
    },
  );

  test("continues on the next page", bigFiles, async ({ site, tab }) => {
    site.delay = 200;
    await click(tab, "main");
    await until(
      () => look(tab),
      (s) => s.value > 0.1,
      "Progress",
    );
    await tab.go(`${site.url}notes/first.html`); // a page without the controls
    const before = site.requests.length;
    await until(
      () => site.requests.length,
      (n) => n > before + 3,
      "Downloading on the next page",
    );
    await tab.go(site.url);
    await see(tab, "message", SAVED);
  });

  test(
    "downloads in one tab, shows it in both, and hands over",
    bigFiles,
    async ({ site, chrome, tab }) => {
      site.delay = 300;
      await click(tab, "main");
      await until(
        () => look(tab),
        (s) => s.value > 0.1,
        "Progress",
      );
      const other = await chrome.openTab(site.url);
      await until(
        () => look(other),
        (s) => s.busy && s.value > 0.3,
        "Progress in the second tab",
      );
      await click(other, "second");
      await see(tab, "main", "Continue (");
      await see(other, "main", "Continue (");
      await click(tab, "main");
      await until(
        () => look(other),
        (s) => s.busy,
        "The second tab follows again",
      );
      await tab.close();
      await see(other, "message", SAVED);
      const asked = site.requests.filter((name) => name.includes("big-"));
      assert.ok(
        asked.length < 32,
        `each file once, except those that were interrupted: ${asked.length}`,
      );
    },
  );

  test(
    "cancel in one tab and continue at once in the other",
    bigFiles,
    async ({ site, chrome, tab }) => {
      site.delay = 300;
      await click(tab, "main");
      await see(tab, "second", "Cancel");
      const other = await chrome.openTab(site.url);
      await see(other, "second", "Cancel");
      // The other tab needs a while to find out what is saved. Continue is pressed in that time.
      await other.run(`{
      const { fetch } = window;
      window.fetch = async (...args) => {
        window.asked = true;
        await new Promise((r) => setTimeout(r, 1500));
        return fetch(...args);
      };
    }`);
      await click(other, "second");
      await see(tab, "main", "Continue (");
      await until(
        () => other.run("!!window.asked"),
        Boolean,
        "The other tab's turn",
      );
      await click(tab, "main");
      await see(tab, "message", SAVED);
      await see(other, "message", SAVED);
    },
  );

  test(
    "notices that the browser removed files",
    undefined,
    async ({ site, tab }) => {
      await click(tab, "main");
      await see(tab, "message", SAVED);
      await tab.run(
        `{ const c = await caches.open("offline:/"); await c.delete("media/tone.wav", { ignoreSearch: true }); }`,
      );
      await tab.go(site.url);
      const s = await see(
        tab,
        "message",
        "The browser removed some saved files",
      );
      assert.equal(s.main, "Try again");
      await click(tab, "main");
      await see(tab, "message", SAVED);
    },
  );

  test(
    "removes the saved copy, and nothing of another project",
    undefined,
    async ({ site, tab }) => {
      await tab.run(
        `{ const c = await caches.open("offline:/other/"); await c.put("/other/x", new Response("x")); }`,
      );
      await click(tab, "main");
      await see(tab, "message", SAVED);
      await tab.run(`document.querySelector(".offline-second").focus()`);
      await tab.press("Enter");
      const s = await see(tab, "message", "The saved copy was removed");
      assert.equal(s.focus, "main");
      assert.match(s.main, /^Save for offline use/);
      assert.ok(
        await tab.run(
          `caches.open("offline:/other/").then((c) => c.match("/other/x")).then(Boolean)`,
        ),
      );
      site.offline();
      await tab.go(`${site.url}notes/first.html`);
      assert.notEqual(await tab.run("document.title"), "First note");
    },
  );

  test(
    "saves visited pages by itself, but not files outside the list",
    (folder) => {
      mkdirSync(join(folder, "private"));
      writeFileSync(join(folder, "private/account.txt"), "secret");
    },
    async ({ site, tab }) => {
      await until(
        () => tab.run("!!navigator.serviceWorker.controller"),
        Boolean,
        "The worker",
      );
      await tab.go(`${site.url}notes/first.html`);
      await tab.go(`${site.url}private/account.txt`);
      await wait(300);
      site.offline();
      await opens(tab, `${site.url}notes/first.html`, "First note");
      await opens(tab, `${site.url}notes/second.html`, "No internet");
      assert.equal(
        await tab.run(`document.querySelector("a").href`),
        `${site.url}index.html`,
      );
      assert.equal(
        await tab.run(`caches.match("/private/account.txt").then(Boolean)`),
        false,
      );
    },
  );

  it(
    "explains that the browser can't save the site",
    { timeout: 60_000 },
    async () => {
      const site = await startSite();
      site.status["sw.js"] = 404;
      const chrome = await startChrome().catch((e) => {
        site.close();
        throw e;
      });
      try {
        const tab = await chrome.openTab(site.url);
        const s = await see(tab, "message", "This browser can't save the site");
        assert.equal(s.main + s.second, "");
      } finally {
        await chrome.close();
        site.close();
      }
    },
  );

  test(
    "the message is under the bar, and the controls fit a small screen",
    undefined,
    async ({ tab }) => {
      await tab.send("Emulation.setDeviceMetricsOverride", {
        width: 320,
        height: 640,
        deviceScaleFactor: 1,
        mobile: true,
      });
      await click(tab, "main");
      const boxes = await tab.run(`{
      document.querySelector(".offline-meter").hidden = false;
      const box = (name) => document.querySelector(".offline-" + name).getBoundingClientRect();
      return { order: [box("main").bottom, box("bar").top, box("bar").bottom, box("message").top], wide: document.documentElement.scrollWidth, height: box("main").height };
    }`);
      assert.deepEqual(
        boxes.order,
        [...boxes.order].sort((a, b) => a - b),
      );
      assert.ok(boxes.wide <= 320 && boxes.height >= 44, JSON.stringify(boxes));
    },
  );

  test("Chrome offers to install the site", undefined, async ({ tab }) => {
    await until(
      () =>
        tab.run(
          `document.querySelector("[data-install] button").checkVisibility()`,
        ),
      Boolean,
      "The install button",
    );
  });

  test(
    "the install button appears only when it works, and keeps the focus",
    (folder) => rmSync(join(folder, "manifest.webmanifest")),
    async ({ tab }) => {
      const install = (code) =>
        tab.run(
          `{ const s = document.querySelector("[data-install]"), b = s.querySelector("button"); ${code} }`,
        );
      assert.equal(await install("return s.checkVisibility()"), false);
      const offer = (outcome) =>
        install(`
      const e = new Event("beforeinstallprompt", { cancelable: true });
      e.prompt = async () => {}; e.userChoice = Promise.resolve({ outcome: "${outcome}" });
      dispatchEvent(e); return b.checkVisibility() && e.defaultPrevented`);
      assert.equal(await offer("dismissed"), true);
      await install(
        "b.focus(); b.click(); await new Promise((r) => setTimeout(r, 50))",
      );
      assert.deepEqual(
        await install(
          `return [b.checkVisibility(), document.activeElement.textContent.startsWith("Not installed")]`,
        ),
        [false, true],
      );
      assert.equal(await offer("accepted"), true);
      await install(
        `b.focus(); b.click(); dispatchEvent(new Event("appinstalled"))`,
      );
      assert.equal(
        await install("return document.activeElement.textContent"),
        "The site is installed.",
      );
    },
  );

  test(
    "doesn't read a download that it won't save",
    undefined,
    async ({ site, tab }) => {
      await until(
        () => tab.run("!!navigator.serviceWorker.controller"),
        Boolean,
        "The worker",
      );
      site.large["archive.bin"] = 200e6;
      // The page takes only the first part. Chrome itself reads about 60 MB ahead and then waits, unless someone reads on.
      await tab.run(
        `{ window.reader = (await fetch("archive.bin")).body.getReader(); await reader.read(); }`,
      );
      await wait(2000);
      assert.ok(
        site.sent > 0 && site.sent < 120e6,
        `${site.sent / 1e6} MB were read`,
      );
      const size = await tab.run(`{
      let n = 0;
      const res = await fetch("archive.bin");
      for await (const part of res.body) n += part.length;
      return n;
    }`);
      assert.equal(size, 200e6); // the reader still gets all of it
      assert.equal(
        await tab.run(
          `caches.match("archive.bin", { ignoreSearch: true }).then(Boolean)`,
        ),
        false,
      );
    },
  );

  for (const [how, make, text] of [
    [
      "fails",
      (site) => (site.status["notes/first.html"] = 404),
      "couldn't be saved: 1.",
    ],
    ["is stopped", (site) => (site.delay = 1500), "Stopped."],
    [
      "loses the connection",
      (site) =>
        (site.before = (name) => name === "notes/first.html" && site.offline()),
      "The connection was lost",
    ],
    [
      "has no space",
      async (site, tab) => {
        const usage = await tab.run(
          "navigator.storage.estimate().then((e) => e.usage)",
        );
        const origin = new URL(site.url).origin;
        await tab.send("Storage.overrideQuotaForOrigin", {
          origin,
          quotaSize: usage + 1,
        });
      },
      "enough space",
    ],
  ])
    test(
      `the saved copy can be removed when an update ${how}`,
      undefined,
      async ({ site, tab }) => {
        await click(tab, "main");
        await see(tab, "message", SAVED);
        writeFileSync(
          join(site.folder, "notes/first.html"),
          "<!DOCTYPE html><title>New first note</title>new",
        );
        site.build();
        await click(tab, "main");
        await see(tab, "message", "An update is available");
        await make(site, tab);
        await click(tab, "main");
        if (how === "is stopped") {
          await see(tab, "second", "Cancel");
          await click(tab, "second");
        }
        const s = await see(tab, "message", text);
        assert.equal(s.second, "Remove saved copy");
        site.offline();
        await opens(tab, `${site.url}notes/first.html`, "First note");
        await tab.go(site.url);
        await see(tab, "second", "Remove saved copy");
        await click(tab, "second");
        assert.equal(
          (await see(tab, "message", "The saved copy was removed")).second,
          "",
        );
        await tab.go(`${site.url}notes/first.html`);
        assert.equal(await tab.run("document.title"), "No internet");
      },
    );
});

describe("offline-check.mjs with --click", { concurrency: 4 }, () => {
  const CHECKER = fileURLToPath(
    new URL("../scripts/offline-check.mjs", import.meta.url),
  );
  const check = (name, args, code, expected, change, prepare = () => {}) =>
    it(name, { timeout: 100_000 }, async () => {
      const site = await startSite(change);
      prepare(site);
      try {
        const all = [
          CHECKER,
          "--ready",
          "Everything is saved",
          "--not-ready",
          "couldn't be saved",
          ...args,
          site.url,
          "notes/first.html",
        ];
        const [exit, out] = await new Promise((r) =>
          execFile(process.execPath, all, { timeout: 90_000 }, (e, out, err) =>
            r([e ? (e.code ?? "stopped after 90 seconds") : 0, out + err]),
          ),
        );
        assert.equal(exit, code, out);
        assert.match(out, expected);
      } finally {
        site.close();
      }
    });
  const button = ["--click", ".offline-main"];
  check(
    "passes: a download that takes longer than 20 seconds",
    button,
    0,
    /All checks passed/,
    bigFiles,
    (site) => (site.delay = 5000),
  );
  check(
    "finds: a download that stopped, on a page with a clock",
    button,
    1,
    /FAIL the page says that everything is saved: .* nothing changed for 20 seconds/,
    (folder) => {
      const page = join(folder, "index.html");
      const clock = `<p id="clock" role="status"></p><progress id="other"></progress>
        <script>setInterval(() => (clock.textContent = other.value = performance.now() / 1e6), 200)</script></main>`;
      writeFileSync(page, readFileSync(page, "utf8").replace("</main>", clock));
    },
    (site) => (site.silent = "media/icon-512.png"),
  );
  // Controls that aren't from the example: a plain text, no bar, not next to the button. And a clock.
  const plain = (save) => (folder) =>
    writeFileSync(
      join(folder, "index.html"),
      `<!DOCTYPE html><title>Home</title><main><p id="clock" role="status"></p>
      <div id="controls"><p><button>Save</button></p><p id="text"></p></div></main>
      <script>
        navigator.serviceWorker.register("sw.js");
        setInterval(() => (clock.textContent = performance.now()), 200);
        document.querySelector("button").onclick = async () => { ${save} };
      </script>`,
    );
  check(
    "finds: a stopped save with a plain text, on a page with a clock",
    ["--click", "button"],
    1,
    /FAIL the page says that everything is saved: .* nothing changed for 20 seconds.*--watch/,
    plain(`text.textContent = "Saving 1 of 2";`),
  );
  check(
    "finds: the same with --watch",
    ["--click", "button", "--watch", "#controls"],
    1,
    /FAIL the page says that everything is saved: .* nothing changed for 20 seconds\n/,
    plain(`text.textContent = "Saving 1 of 2";`),
  );
  check(
    "passes: a long save with a plain text and --watch",
    ["--click", "button", "--watch", "#controls"],
    0,
    /All checks passed/,
    plain(`await fetch("notes/first.html");
      for (let i = 1; i < 6; i++) {
        text.textContent = "Saving " + i + " of 5";
        await new Promise((r) => setTimeout(r, 6000));
      }
      text.textContent = "Everything is saved";`),
  );
  // Only the value of the bar changes, no text, and --watch names the bar itself.
  for (const [kind, set] of [
    [
      "<progress>",
      `const bar = document.createElement("progress"); const set = (n) => (bar.value = n / 5);`,
    ],
    [
      "role=progressbar",
      `const bar = document.createElement("div"); bar.role = "progressbar"; const set = (n) => (bar.ariaValueNow = n * 20);`,
    ],
  ])
    check(
      `passes: a long save where --watch names the bar itself, ${kind}`,
      ["--click", "button", "--watch", "#download"],
      0,
      /All checks passed/,
      plain(`${set}
        bar.id = "download";
        controls.append(bar);
        await fetch("notes/first.html");
        for (let i = 1; i < 6; i++) {
          set(i);
          await new Promise((r) => setTimeout(r, 6000));
        }
        text.textContent = "Everything is saved";`),
    );
  check(
    "passes: the bar appears just before the 5 seconds are over",
    ["--click", "button", "--watch", "#download"],
    0,
    /All checks passed/,
    plain(`await fetch("notes/first.html");
      await new Promise((r) => setTimeout(r, 4750));
      const bar = document.createElement("progress");
      bar.id = "download";
      controls.append(bar);
      await new Promise((r) => setTimeout(r, 2000));
      text.textContent = "Everything is saved";`),
  );
  check(
    "finds: --watch names something that isn't there",
    [...button, "--watch", ".nothing"],
    1,
    /FAIL the save controls \.nothing can be watched/,
  );
  check(
    "passes: saves everything",
    [...button, "--missing", "sw.js"],
    0,
    /All checks passed/,
  );
  check(
    "passes: a failed download, then a retry",
    [...button, "--fail", "notes/second.html"],
    0,
    /offline again: notes\/second\.html opens now/,
  );
  check(
    "finds: nobody pressed the button",
    [],
    1,
    /FAIL the page says that everything is saved/,
  );
  check(
    "finds: there is no such button",
    ["--click", ".nothing"],
    1,
    /FAIL the button \.nothing can be pressed/,
  );
});

describe("build-offline-list.mjs", () => {
  const BUILD = fileURLToPath(
    new URL("../scripts/build-offline-list.mjs", import.meta.url),
  );
  it("lists what the browser asks for, and finds a list that is out of date", async () => {
    const site = await startSite((folder) => {
      writeFileSync(join(folder, "ă b#1.html"), "x");
      writeFileSync(join(folder, ".secret.html"), "x");
      writeFileSync(join(folder, "archive.zip"), "x");
      mkdirSync(join(folder, "drafts"));
      writeFileSync(join(folder, "drafts/a.html"), "x");
    });
    try {
      const read = () =>
        JSON.parse(
          readFileSync(join(site.folder, "offline-files.json"), "utf8"),
        );
      const run = (...args) =>
        spawnSync(process.execPath, [BUILD, ...args, site.folder]).status;
      const urls = read().files.map((file) => file.url);
      assert.ok(
        urls.includes("%C4%83%20b%231.html") && urls.includes("drafts/a.html"),
      );
      for (const name of [
        "sw.js",
        "offline-files.json",
        "archive.zip",
        ".secret.html",
      ])
        assert.ok(!urls.includes(name), name);
      assert.equal(
        read().bytes,
        read().files.reduce((n, file) => n + file.bytes, 0),
      );
      assert.equal(run("--check"), 0);
      writeFileSync(join(site.folder, "drafts/a.html"), "changed");
      assert.equal(run("--dry-run"), 0);
      assert.equal(run("--check"), 1);
      execFileSync(process.execPath, [
        BUILD,
        "--exclude",
        "drafts/",
        site.folder,
      ]);
      assert.ok(!read().files.some((file) => file.url.startsWith("drafts")));
    } finally {
      site.close();
    }
  });
});

describe("browser.mjs", () => {
  // In a process of its own, with an empty folder for temporary files.
  const starts = (code, env) => {
    const folder = mkdtempSync(join(tmpdir(), "offline-start-"));
    try {
      const run = spawnSync(
        process.execPath,
        ["--input-type=module", "-e", code],
        {
          env: {
            ...process.env,
            TMPDIR: folder,
            TEMP: folder,
            TMP: folder,
            ...env,
          },
          encoding: "utf8",
          timeout: 60_000,
        },
      );
      return { ...run, left: readdirSync(folder) };
    } finally {
      rmSync(folder, { recursive: true, force: true });
    }
  };
  const DRIVER = JSON.stringify(new URL("./browser.mjs", import.meta.url).href);

  it("leaves no folder behind when the server can't start", () => {
    const { stdout, left } = starts(`
      import http from "node:http";
      http.Server.prototype.listen = function () {
        process.nextTick(() => this.emit("error", Object.assign(new Error("listen EPERM"), { code: "EPERM" })));
      };
      const { startSite } = await import(${DRIVER});
      await startSite().catch((e) => console.log(e.code));`);
    assert.equal(stdout.trim(), "EPERM"); // the real reason, not a time limit
    assert.deepEqual(left, []);
  });

  it("leaves no folder behind when Chrome can't start", () => {
    const { stdout, left } = starts(
      `const { startChrome } = await import(${DRIVER});
      await startChrome().catch((e) => console.log(e.code));`,
      { CHROME: fileURLToPath(new URL("./browser.mjs", import.meta.url)) }, // a file that isn't a program
    );
    assert.equal(stdout.trim(), "EACCES");
    assert.deepEqual(left, []);
  });
});
