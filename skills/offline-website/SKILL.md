---
name: offline-website
description: Use when making a website work without internet, adding a "save for offline use" button with a progress bar, making a site installable (PWA) for offline reading, or writing, reviewing or testing a service worker, its cache or an offline message. Has tested examples, accessible error messages, the failures that reviews keep finding, and tests with the connection really cut.
---

# Make a website work offline

A service worker is easy to write for the good case. The bugs are in the failures: one file returns 503, the storage is full, the site changes during a download.

## 1. Choose the mode

First measure the site, from this skill's folder. This changes nothing, and prints the number of files, the size and the largest files:

```sh
node scripts/build-offline-list.mjs --dry-run /path/to/published/folder
```

Then ask the developer one question, with your recommendation first. Skip it if they already said what they want. If nobody can answer, use the button.

| Mode                 | For                                                                                   | What happens                                                                                                                                        |
| -------------------- | ------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Button** (default) | Audio, images, many pages, or any site where a download should be the reader's choice | Visited pages are saved by themselves. A button saves the rest, with progress, cancel and update. Read [references/button.md](references/button.md) |
| **Automatic**        | Small text sites, up to about 2 MB                                                    | Everything is saved on the first visit, with one line of status. Read [references/automatic.md](references/automatic.md)                            |

In the same question, ask if the site should also be **installable** (an icon on the device). That is a separate step: installing saves no pages. Read [references/install.md](references/install.md).

Also check:

- **Opened from disk (`file://`)?** Service workers don't run there, and aren't needed. Check only that the pages load nothing from other websites.
- **A build tool with hashed file names?** Its precache plugin (Workbox) can replace the worker of automatic mode. For a button, run the file list script on the build output. The traps still apply.
- **Links to files of the same repository** on GitHub need internet. Link to the local file, and save it.
- **Keep out** large downloads, private pages and API answers.

## 2. Build it

Copy the example of the mode, change it as its reference says, and keep the comments that explain a failure. Go through the seven traps for every change.

## 3. Seven traps

In the examples, `cache` is an open cache, and `ignore` is `() => { }`.

### 1. A failed save blocks a page that loaded

```js
// Bad: with full storage, put() throws, and the reader gets an old page or none
const res = await fetch(request);
await cache.put(request, res.clone());
return res;

// Good: the answer doesn't depend on the save
const res = await fetch(request);
if (res.ok) event.waitUntil(save(request, res.clone()).catch(ignore));
return res;
```

Reading can fail too. Catch it separately, so that the request still goes to the internet: `const saved = await readSaved(name).catch(ignore)`.

### 2. One failed download removes all offline use

```js
// Bad: one 503 rejects, and the browser throws the new worker away
event.waitUntil(cache.addAll(files));

// Good: start with what was saved, and try again on the next page
event.waitUntil(saveAll().catch(ignore)); // saveAll() catches errors for each file
```

Do this when each page is useful alone. If the files only work together, such as the parts of an app, all or nothing is right.

### 3. "Ready for offline use" stays after a failed update

```js
// Bad: the mark from last week survives today's failure
if (!failed) await cache.put(MARK, new Response(String(Date.now())));

// Good: every update sets or removes it, and tells the open pages
if (failed) await cache.delete(MARK);
else await cache.put(MARK, new Response(String(Date.now())));
for (const page of await clients.matchAll({ includeUncontrolled: true }))
  page.postMessage({ complete: !failed });
```

Use the same mark for the message and for "try again?", so that they can't disagree.

**The exception:** if nothing answered, the reader is offline. That says nothing about the copy, so keep the mark. Otherwise a complete copy is called incomplete exactly when it's needed.

### 4. An early exit skips the check that matters

```js
// Bad: if put() throws, the new link is never seen, and the mark stays
await cache.put(name, res);
if (await linksToUnsavedPage(html)) await markIncomplete();

// Good: a failed save also means "incomplete"
try {
  await cache.put(name, res);
  if (!(await linksToUnsavedPage(html))) return;
} catch {}
await markIncomplete();
await refresh();
```

For each `catch(ignore)`, ask: which state is now wrong, and who corrects it?

### 5. New pages wait for the next daily update

A daily update misses a page that was added an hour ago. When a page is opened online, compare its links with the cache. If one is missing, remove the mark and update now.

A link that the code can't read is never saved, and the site still says "ready":

```js
// Bad: misses href='./a.html' and href=a.html, and reads "a.html.zip" as "a.html"
html.matchAll(/href="([\w-]+\.html)/g);

// Good: take the whole value, resolve it like the browser, then use the same filter as the fetch handler
nameOf(new URL(value, pageUrl));
```

### 6. The time limit cuts a slow page in half

```js
// Bad: the limit also covers the body, so a slow page breaks after 3 seconds
const res = await fetch(url, { signal: AbortSignal.timeout(3000) });

// Good: limit only the wait for the first answer, and only if there is a saved copy
const wait = new AbortController();
const timer = saved && setTimeout(() => wait.abort(), 3000);
try {
  return await fetch(url, { signal: wait.signal });
} catch (e) {
  if (saved) return saved;
  throw e;
} finally {
  clearTimeout(timer);
}
```

### 7. The test can't fail

Chrome DevTools' "Offline" setting, set through its MCP server, blocked the page but not the service worker. The pages came from the internet, and the test looked green. Stop the server, or use the script below, which closes the only way out.

Other ways to pass without proof:

- **Any page counts as success.** An "unavailable offline" page or a 503 from the worker also has text. Compare the status and the content with the server's.
- **"It doesn't open" proves nothing alone.** The file may be missing, or a download that never opens. Check that it opens online too.
- **"Doesn't say ready" passes on an empty page.** Require the "not everything is saved" message, on every page.
- **The failure never happened.** A simulated 503 tests nothing if the site never asked for that file. Count the 503 answers, and require at least one.
- **The setup failed.** Chrome can refuse a command, such as the storage limit, and the test goes on without it. Check the answer, then try to save a file and see it fail.
- **A timeout counts as "it doesn't open".** Treat "can't tell" as a failed check.
- **Looking too early.** After a failed save, the wrong "ready" message came a second later.
- **The browser's ordinary cache.** It opened pages offline on a site whose worker never started. Clear it when you cut the connection.

**Put the bug back once and see the test fail** before you trust it.

An embedded browser may not run service workers at all. If registration fails there, try real Chrome before you change the code.

## 4. Test the failures

The script needs Node.js 22+ and Chrome. It starts its own browser and removes the profile afterwards. Run it from this skill's folder:

```sh
node scripts/offline-check.mjs --ready "All pages are saved" --missing sw.js https://example.com/docs/ page.html other.html
```

- It gives up on the `--ready` text after 20 seconds. With `--click`, it waits as long as the save controls still change, and gives up after 20 quiet seconds. It looks at the `[data-offline]` around the button, or else at the button's parent. If your progress is shown elsewhere, name that part with `--watch SELECTOR`. Other changes on the page, such as a clock, don't count.
- Name pages that the first visit doesn't open. For `--missing`, name a file that the browser can show but the site doesn't save, often `sw.js`. It must open online and not offline.
- A page must be the same as on the server. A page that changes on every request can't be checked.
- `--click SELECTOR` presses the button of button mode, for example `--click .offline-main --ready "Everything is saved" --not-ready "couldn't be saved"`.
- `--fail page.html` answers 503 for that file on the first visit (trap 2). The site must ask for it by itself on that visit, and it must not open offline until a retry saves it. It needs an `http://` address, such as a local server.
- `--full` fills the storage (traps 1, 3 and 4). With `--ready`, both `--fail` and `--full` also need `--not-ready TEXT`, the message for an incomplete copy. Then name only pages that show it, not a text file. In button mode, use `--full` without `--ready`: a copy that is already complete stays complete. `--full` checks that pages open, but can't tell if a worker gives an older copy that hasn't changed since.

Test these by hand or with a small local server that you can switch:

| Start with                             | Then                                           | Expect                                  |
| -------------------------------------- | ---------------------------------------------- | --------------------------------------- |
| A complete copy, last checked long ago | Add a linked page that returns 503             | "Not complete", until a retry works (3) |
| A complete copy, last checked long ago | Go offline and open a page                     | Still "complete" (3)                    |
| A complete copy, checked today         | Add a page, open one that links to it          | The new page is saved (5)               |
| The same, but every `put()` fails      | Open the page that links to it                 | It opens; "not complete" (4)            |
| A saved page                           | Send half of it, wait 5 seconds, send the rest | The whole page (6)                      |
| A saved page                           | The server accepts, but never answers          | The saved copy after the time limit (6) |

After publishing, run the script against the live address too. Say which browsers you didn't test: Safari and Firefox have their own storage rules.

## Testing a change to the skill

After a change to a script or an example, run the tests from this skill's folder. They put bugs into the examples, cut connections, fill the storage and use the keyboard, in real browsers. They take about four minutes:

```sh
node --test --test-concurrency=1 tests/*.test.mjs
```

## Moving a page

- Leave a small page at the old address that keeps the section: `location.replace('index.html' + location.hash)`.
- After `git mv`, a new file at the old path isn't staged. Read `git diff --cached --stat` before you commit: a partly staged rename can delete the old page and leave out the new worker.
