// Button mode: the button, the progress bar and the download. Load it on every page, with "defer", from the top folder
// of the site. The controls appear in <div data-offline></div>. Pages without it still continue a download.
(() => {
  const TEXT = {
    save: (size) => `Save for offline use (${size})`,
    saving: "Saving…",
    next: (size) => `Continue (${size} left)`,
    again: "Try again",
    update: (size) => `Update (${size})`,
    check: "Check for updates",
    cancel: "Cancel",
    remove: "Remove saved copy",
    bar: "Saved for offline use",
    amount: (saved, total) => `${saved} of ${total} saved`,
    percent: (n) => `${n}% saved.`,
    messages: {
      idle: "Save the whole site to use it without internet. Pages you visit are saved automatically.",
      saving: "Saving. You can keep reading, but keep the site open.",
      saved: "Everything is saved on this device.",
      paused: "Stopped. What was saved so far is kept.",
      offline:
        "The connection was lost. What was saved so far is kept. It continues when you are back online.",
      storage: (size) =>
        `There isn't enough space for the site. Free up about ${size} on this device, then try again.`,
      failed: (n) => `Files that couldn't be saved: ${n}. The others are kept.`,
      missing:
        "The browser removed some saved files, so not everything works offline.",
      update: "An update is available. The saved copy works until you update.",
      removed: "The saved copy was removed.",
      nolist: "The site can't be saved right now. Check your connection.",
      unsupported: "This browser can't save the site for offline use.",
    },
  };

  const root = new URL("./", document.currentScript.src);
  const NAME = `offline:${root.pathname}`; // the same name as in sw.js
  const LIST = new URL("offline-files.json", root).href;
  const DONE = new URL("offline-saved.json", root).href; // only in the cache: the list of the last complete copy
  const address = (file) => new URL(file.url, root).href;
  // Each version of a file has its own place in the cache. sw.js uses the same names.
  const place = (file) => `${address(file)}?offline=${file.hash}`;
  const sum = (files) => files.reduce((total, { bytes }) => total + bytes, 0);
  const pause = (ms) => new Promise((r) => setTimeout(r, ms));

  const size = (bytes) => {
    const [n, unit] =
      bytes < 1e6 ? [bytes / 1e3, "kilobyte"] : [bytes / 1e6, "megabyte"];
    return new Intl.NumberFormat(document.documentElement.lang || undefined, {
      style: "unit",
      unit,
      maximumFractionDigits: n < 10 ? 1 : 0,
    }).format(n);
  };

  // What the person asked for: "saving", "paused", "offline", "storage", "failed" or "saved".
  // Whether the files are really there always comes from the cache itself, never from this note.
  const note = {
    get: () => {
      try {
        return localStorage.getItem(NAME) ?? "";
      } catch {
        return "";
      }
    },
    set: (value) => {
      try {
        localStorage.setItem(NAME, value);
      } catch {}
    },
  };

  // ---- The controls ----

  const panel = document.querySelector("[data-offline]");
  const add = (tag, className) => {
    const element = document.createElement(tag);
    element.className = className;
    return element;
  };
  const buttons = add("div", "offline-buttons");
  const main = add("button", "offline-main");
  const second = add("button", "offline-second");
  const meter = add("div", "offline-meter");
  const bar = add("progress", "offline-bar");
  const amount = add("span", "offline-amount");
  const message = add("p", "offline-message");
  const steps = add("span", "offline-steps"); // only for screen readers: the bar already shows it
  main.type = second.type = "button";
  main.hidden = second.hidden = meter.hidden = true;
  bar.setAttribute("aria-label", TEXT.bar);
  steps.setAttribute("role", "status");
  message.setAttribute("role", "status"); // read aloud when it changes, without moving the focus
  buttons.append(main, second);
  meter.append(bar, amount);
  panel?.append(buttons, meter, message, steps);

  let state;
  let quarter; // the last quarter that was read aloud
  const say = (text) => {
    if (message.textContent !== text) message.textContent = text;
  };

  // The only place that changes the controls. "left", "saved" and "total" are in bytes.
  function show(next, { left = 0, saved = 0, total = 0, count = 0 } = {}) {
    const started = next === "saving" && state !== "saving";
    state = next;
    const label = {
      idle: TEXT.save(size(left)),
      removed: TEXT.save(size(left)),
      saving: TEXT.saving,
      saved: TEXT.check,
      paused: TEXT.next(size(left)),
      offline: TEXT.next(size(left)),
      update: TEXT.update(size(left)),
    }[state];
    main.textContent = label ?? TEXT.again;
    main.hidden = state === "unsupported";
    // Not "disabled", because that would drop the keyboard focus.
    if (state === "saving") main.setAttribute("aria-disabled", "true");
    else main.removeAttribute("aria-disabled");

    // Also after a failed or stopped download: an older complete copy or a part of the site can still take space.
    const canRemove = !["idle", "removed", "nolist", "unsupported"].includes(
      state,
    );
    // The second button is about to go away or to change its meaning, so don't leave the focus on it.
    if (document.activeElement === second && state !== "saving") main.focus();
    second.textContent = state === "saving" ? TEXT.cancel : TEXT.remove;
    second.hidden = state !== "saving" && !canRemove;

    meter.hidden = ![
      "saving",
      "paused",
      "offline",
      "storage",
      "failed",
    ].includes(state);
    bar.max = total || 1;
    bar.value = saved;
    amount.textContent = TEXT.amount(size(saved), size(total));

    if (state === "saving") {
      const now = Math.floor((4 * saved) / (total || 1));
      if (started) say(TEXT.messages.saving);
      else if (now > quarter && now < 4)
        steps.textContent = TEXT.percent(now * 25);
      quarter = now;
      return;
    }
    steps.textContent = "";
    const text = TEXT.messages[state];
    say(
      typeof text === "function"
        ? text(state === "failed" ? count : size(Math.max(left, 1e6)))
        : text,
    );
  }

  // The tab that downloads tells the other tabs.
  const others = new BroadcastChannel(NAME);
  const showAll = (next, data) => {
    show(next, data);
    others.postMessage({ next, data });
  };

  // ---- What is saved ----

  // The newest list, or the saved one without internet.
  async function readList() {
    const cache = await caches.open(NAME);
    try {
      const res = await fetch(LIST, { cache: "no-cache" });
      if (!res.ok) throw new Error(`offline-files.json: ${res.status}`);
      const list = await res.clone().json();
      await cache.put(LIST, res).catch(() => {});
      return { list, online: true };
    } catch (e) {
      console.warn("Offline list:", e.message);
      return { list: await (await cache.match(LIST))?.json(), online: false };
    }
  }

  // Which files of a list are missing. Asks the cache each time, because the browser can remove files.
  async function look(list) {
    const cache = await caches.open(NAME);
    const have = new Set((await cache.keys()).map(({ url }) => url));
    const todo = list.files.filter((file) => !have.has(place(file)));
    const left = sum(todo);
    return { todo, left, saved: list.bytes - left, total: list.bytes };
  }

  // Checks a list, makes it the complete copy that sw.js serves without internet if no file is missing, and deletes old
  // files. All of it under one lock: otherwise another tab could delete a file between the check and the switch. The
  // lock of the download isn't enough, because every page that opens comes here, and must not wait for a download.
  // Returns what is missing, and as state:
  //   "saved": this list is the complete copy    "storage": it could be, but there is no space to write that
  //   "older": the complete copy is another list, and nothing of it is missing    "missing": there is none
  const settle = (list) =>
    navigator.locks.request(`${NAME} switch`, async () => {
      const cache = await caches.open(NAME);
      const read = async (name) => (await cache.match(name))?.json();
      const now = await look(list);
      const { held } = await navigator.locks.query();
      const busy = !job && held.some(({ name }) => name === NAME); // another tab downloads
      let done = await read(DONE);
      if (now.todo.length) {
        const whole = done && !(await look(done)).todo.length;
        now.state = whole ? "older" : "missing";
      } else {
        now.state = "saved";
        if (done?.version !== list.version)
          try {
            // One write, so readers get all of the old copy or all of the new one.
            await cache.put(DONE, new Response(JSON.stringify(list)));
            done = list;
          } catch {
            now.state = "storage";
          }
        if (now.state === "saved" && !busy) note.set("saved");
      }
      if (!busy) await tidy(cache, await read(LIST), done);
      return now;
    });

  // Deletes the files that neither the newest list nor the complete copy needs. Only settle() may call this.
  async function tidy(cache, newest, done) {
    if (!newest) return;
    const have = new Set((await cache.keys()).map(({ url }) => url));
    const keep = new Set([LIST, DONE]);
    for (const file of [...newest.files, ...(done?.files ?? [])])
      keep.add(place(file));
    // An old version of a visited page is better than none, until the new one is there.
    const waiting = new Set(
      newest.files.filter((file) => !have.has(place(file))).map(address),
    );
    for (const url of have)
      if (!keep.has(url) && !waiting.has(url.split("?offline=")[0]))
        await cache.delete(url);
  }

  // Shows the state after loading, or after something changed.
  async function refresh() {
    const { list, online } = await readList();
    if (!list) return show("nolist");
    const now = await settle(list);
    if (["saved", "storage"].includes(now.state)) return show(now.state, now);
    const asked = note.get();
    // The site has changed, or the browser removed files.
    if (asked === "saved" && now.state === "missing")
      return show("missing", now);
    if (asked === "saved") return show(online ? "update" : "saved", now);
    if (asked === "saving" || (asked === "offline" && online)) return start();
    if (["paused", "offline", "storage"].includes(asked))
      return show(asked, now);
    if (asked === "failed")
      return show("failed", { ...now, count: now.todo.length });
    show("idle", now);
  }

  // ---- The download ----

  class Stop extends Error {} // ends the whole download. The message is the next state

  // Returns false if the content isn't the one in the list.
  async function store(cache, file, res, bytes) {
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    const parts = Array.from(digest, (b) => b.toString(16).padStart(2, "0"));
    const hash = parts.join("");
    if (hash !== file.hash) return false;
    const headers = new Headers(res.headers);
    for (const name of ["content-encoding", "content-length"])
      headers.delete(name);
    await cache.put(place(file), new Response(bytes, { headers })).catch(() => {
      throw new Stop("storage");
    });
    return true;
  }

  // Returns the response and its content. Gives up when nothing arrives for 20 seconds.
  async function get(url, signal, onBytes) {
    const quiet = new AbortController();
    let timer;
    const alive = () => {
      clearTimeout(timer);
      timer = setTimeout(() => quiet.abort(), 20_000);
    };
    try {
      alive();
      const res = await fetch(url, {
        cache: "no-cache",
        headers: { "x-offline-download": "1" }, // sw.js leaves these alone
        signal: AbortSignal.any([signal, quiet.signal]),
      });
      if (!res.ok) return { res };
      const parts = [];
      const reader = res.body.getReader();
      for (let r = await reader.read(); !r.done; r = await reader.read()) {
        alive();
        parts.push(r.value);
        onBytes(r.value.length);
      }
      return { res, bytes: await new Blob(parts).arrayBuffer() };
    } finally {
      clearTimeout(timer);
    }
  }

  // Saves one file. Returns false if the server doesn't have the right one. Tries 3 times.
  async function saveFile(cache, file, signal, onBytes) {
    for (let attempt = 1; ; attempt++) {
      let got = 0;
      const count = (n) => onBytes((got += n) && n);
      let lost = false;
      try {
        const { res, bytes } = await get(address(file), signal, count);
        if (res.ok && (await store(cache, file, res, bytes))) return true;
        if (res.status < 500 || attempt === 3) {
          onBytes(-got);
          return false;
        }
      } catch (e) {
        if (e instanceof Stop || signal.aborted) throw e;
        lost = true;
      }
      onBytes(-got);
      if (lost && attempt === 3) throw new Stop("offline");
      await pause(attempt * 1000);
      signal.throwIfAborted();
    }
  }

  let job; // set while this tab downloads

  async function download() {
    const { list, online } = await readList();
    if (!list || !online) throw new Stop(list ? "offline" : "nolist");
    const { todo, left, saved, total } = await look(list);
    const { quota = Infinity, usage = 0 } =
      (await navigator.storage.estimate?.().catch(() => {})) ?? {};
    if (quota - usage < left) throw new Stop("storage");

    let now = saved;
    let told = 0;
    const onBytes = (n) => {
      now += n;
      if (Date.now() - told < 200) return;
      told = Date.now();
      showAll("saving", { saved: Math.min(now, total), total });
    };
    showAll("saving", { saved, total });

    const cache = await caches.open(NAME);
    const queue = [...todo];
    const failed = [];
    let stop;
    const { signal } = job;
    const worker = async () => {
      while (queue.length && !signal.aborted) {
        const file = queue.shift();
        try {
          if (!(await saveFile(cache, file, signal, onBytes)))
            failed.push(file.url);
        } catch (e) {
          if (!signal.aborted) stop = e;
          job.abort();
        }
      }
    };
    await Promise.all([worker(), worker(), worker(), worker()]);
    if (stop) throw stop;
    signal.throwIfAborted();
    return { list, failed };
  }

  // Downloads, then checks what is really in the cache before it says "saved".
  async function run() {
    job = new AbortController();
    let next;
    try {
      let { list, failed } = await download();
      const newest = failed.length && (await readList()).list;
      // The site changed during the download, so the list was too old. Try once more with the new one.
      if (newest && newest.version !== list.version)
        ({ list, failed } = await download());
      if (failed.length) console.warn("Not saved:", failed);
      const { state } = await settle(list);
      if (state === "storage") throw new Stop("storage");
      next = state === "saved" ? "saved" : "failed";
    } catch (e) {
      if (e instanceof Stop) next = e.message;
      else if (job.signal.aborted)
        next = note.get() === "saving" ? "paused" : note.get();
      else {
        console.error(e);
        next = "failed";
      }
    }
    job = undefined;
    if (!next) return; // removed meanwhile

    // A newer list may have appeared since. "Saved" is only true for a list that was checked itself.
    const { list } = await readList();
    if (!list) return showAll("nolist");
    const now = await settle(list);
    if (now.state === "saved") next = "saved";
    note.set(next);
    if (next === "saved")
      return showAll(now.state === "saved" ? "saved" : "update", now);
    showAll(next, { ...now, count: now.todo.length });
  }

  async function start() {
    note.set("saving");
    const { list } = await readList();
    show("saving", list && (await look(list)));
    await takeTurn();
  }

  // Only one tab downloads. The others wait here, and take over if it is closed.
  let waiting = false;
  async function takeTurn() {
    if (waiting) return;
    waiting = true;
    let stopped;
    await navigator.locks.request(NAME, async () => {
      waiting = false;
      stopped = note.get() !== "saving";
      if (!stopped) await run();
    });
    // Not inside the lock: refresh() can start a download, which would then wait for its own lock forever.
    if (stopped) await refresh();
  }

  function cancel() {
    note.set("paused");
    if (job) job.abort();
    else others.postMessage({ cancel: true });
  }

  async function remove() {
    await navigator.locks.request(`${NAME} switch`, async () => {
      note.set("");
      const cache = await caches.open(NAME);
      for (const { url } of await cache.keys())
        if (url !== LIST) await cache.delete(url);
    });
    const { list } = await readList();
    if (list) showAll("removed", await look(list));
    else showAll("nolist");
  }

  // ---- Start ----

  main.addEventListener("click", () => {
    if (state === "saving") return;
    if (["saved", "nolist"].includes(state)) return refresh();
    // Ask the browser not to remove the files later. Firefox asks the person, so only do this after a click.
    navigator.storage?.persist?.().catch(() => {});
    start();
  });
  second.addEventListener("click", () =>
    state === "saving" ? cancel() : remove(),
  );
  others.addEventListener("message", ({ data }) => {
    if (data.cancel) job?.abort();
    else if (!job) {
      show(data.next, data.data);
      if (data.next === "saving") takeTurn();
    }
  });
  addEventListener("online", () => note.get() === "offline" && start());
  addEventListener("pageshow", (e) => e.persisted && refresh());

  const unsupported = (e) => {
    console.warn("No offline copy:", e?.message ?? "not supported");
    show("unsupported");
  };
  if (!("serviceWorker" in navigator) || !("caches" in window)) unsupported();
  else
    navigator.serviceWorker
      .register(new URL("sw.js", root), { updateViaCache: "none" })
      .then(() => navigator.serviceWorker.ready)
      .then(refresh)
      .catch(unsupported);
})();
