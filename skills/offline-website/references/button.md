# Button mode

Example: [`examples/button`](../examples/button/). Try it on a copy:

```sh
cp -R examples/button /tmp/offline-demo
node scripts/build-offline-list.mjs /tmp/offline-demo
python3 -m http.server 8765 --bind 127.0.0.1 -d /tmp/offline-demo
```

## Add it to a site

1. Copy `sw.js`, `offline.js`, `offline.css` and `offline.html` to the **top folder** of the published site. A worker can only serve its own folder and what is below it.
2. Load `offline.js` with `defer` and `offline.css` on **every** page. Put `<div data-offline></div>` where the controls belong, usually on the start page, under a heading.
3. Translate the `TEXT` block in `offline.js`, and translate `offline.html`. Sizes follow the page's `lang`.
4. Set `--offline-accent` in `offline.css`. White text on it needs a contrast of 4.5:1, in both themes.
5. Copy `scripts/build-offline-list.mjs` into the repository. Run it before each publish, after formatters and builds, because it stores hashes. Run it with `--check` in CI. Look at the largest files it prints, and leave out what people don't need with `--exclude`.

The server must send the files unchanged. If it minifies or adds a script to pages, every hash is wrong and nothing can be saved.

## How it works

- **`offline-files.json`** has the size and hash of each file. So the bar shows real megabytes, an update downloads only what changed, and the wrong content is never saved, not by the button and not by a visit.
- **The page downloads, not the worker.** A browser may stop a worker that works for minutes. Each file is saved on its own, so the next page continues where the last one stopped.
- **The cache is the truth.** The state always comes from comparing the list with the cache. A stored note only says what the reader asked for.
- **The last complete copy stays until the next one is complete.** Each version of a file has its own place in the cache (`page.html?offline=HASH`). `offline-saved.json`, only in the cache, is the list of the complete copy, and the worker serves the files of that list without internet. When all new files are there, replacing that list switches to them in one write. Only then are old files deleted. Checking, switching and deleting happen in one function, `settle()`, under a short lock of its own.
- **One tab downloads** (Web Locks). The others show the same progress (BroadcastChannel) and take over if it is closed.

## What the reader sees

The order is always buttons, bar, message. So an error is under the bar, next to the button that solves it, and it stays there. No pop-ups that disappear.

| State                        | Main button                               | Message                                         |
| ---------------------------- | ----------------------------------------- | ----------------------------------------------- |
| Not saved                    | Save for offline use (22 MB)              | What the button does                            |
| Saving                       | Saving… (and Cancel)                      | You can keep reading, but keep the site open    |
| Saved                        | Check for updates (and Remove saved copy) | Everything is saved on this device              |
| Stopped                      | Continue (14 MB left)                     | What was saved is kept                          |
| No internet                  | Continue (14 MB left)                     | The connection was lost. It continues by itself |
| Storage full                 | Try again                                 | How much space to free                          |
| Some files failed            | Try again                                 | How many. The others are kept                   |
| Site changed                 | Update (1 MB)                             | The saved copy works until then                 |
| Files removed by the browser | Try again                                 | Not everything works offline                    |
| Not supported                | None                                      | This browser can't save the site                |

Except while saving, "Remove saved copy" is next to the main button in every state where something is saved, also after a failure.

Say what happened, what is still safe, and what to do. Never one message for all errors.

## Accessibility

- A native `<progress>` with a name. Don't focus it.
- `role="status"` for the message. During a download, announce the start, each quarter and the result, not each file.
- `aria-disabled`, not `disabled`, while saving. `disabled` drops the keyboard focus.
- Before a focused button disappears, move the focus to the main button.
- Buttons are at least 44 px high, wrap on small screens, and don't rely on colour: the size and the state are in the text.
- Without JavaScript, a `<noscript>` text explains it.

## Traps of a download button

1. **A cache name with a version loses everything on each update.** The new worker deletes the old cache, and the reader has to download 22 MB again, often without noticing. Keep one cache, and download only the files that changed.
2. **The worker sees the page's downloads too.** It saved them a second time, without checking the content. Mark them with a header, and let the worker ignore them.
3. **A second tab says "busy".** After opening the next page, the reader's own download looks like someone else's. Show its progress instead.
4. **Projects on one host share their storage**, for example on `github.io`. Put the path in the cache name, and never delete a cache that isn't yours.
5. **Audio needs partial answers (206).** Without them, seeking fails, and Safari doesn't play saved audio.
6. **An update appears when nobody can install it.** Without internet, say only that the saved copy works.
7. **"Saved" for the wrong version.** After the last file, compare the list with the cache once more. If the list is read again after that, it may be a newer one that nobody checked: say "update", not "saved".
8. **A visit replaces a good copy with a wrong page**, such as a Wi-Fi sign-in page that answers 200. Every way to write to the cache needs the same check, also the first files that the worker saves.
9. **Half an update breaks the saved site.** A visit saves the new version of a lesson, and its new link leads to a file that was never saved. Checking that the old addresses are still in the cache doesn't notice it. Never replace a file of the complete copy: save the new version next to it. Test it: change a page and add a link to a new file, visit the page, cut the connection, and follow every link.
10. **Two tabs, one cache.** Tab A checks that its files are there. Tab B switches to a newer copy and deletes old files. Then tab A switches back to a copy that is no longer whole, and deletes the new files. Check, switch and delete under one lock, also when a page only opens. Don't use the lock of the download for it, or every new page waits for minutes. Let the worker only add files. Test it by stopping one tab between its check and its switch.
11. **A tab waits for its own lock.** Code that runs under a lock calls something that asks for the same lock again, and "Saving…" stays forever. Finish the locked part first, then refresh the display.
12. **The delete button hides when it's needed most.** After a failed or stopped download, or with full storage, a copy is still there. Show the button whenever something is saved, not only in the good states.
13. **The worker reads a large download that it never saves.** `res.clone()` is enough: Chrome then reads the whole file into memory, also if the copy is cancelled at once. First look if the file is in the list, and only then copy the answer.

## Limits

- Don't let a CDN keep `offline-files.json`. While it sends an old list, a site can go back to that older version. That copy is still complete.
- Storage can still be cleared by the browser. The example asks for persistent storage after the click. [Firefox shows a question for that](https://developer.mozilla.org/en-US/docs/Web/API/Storage_API/Storage_quotas_and_eviction_criteria), other browsers decide alone.
- Safari [deletes the data of a site](https://webkit.org/tracking-prevention/) after 7 days of browsing without using that site, unless it is on the Home Screen. See [install.md](install.md).
- An update needs space for the old and the new version of the files that changed.
- Until the update is complete, a changed page that was already read online shows its old version without internet.
- It was tested in Chrome on macOS. Test Safari and Firefox by hand, on a phone too.
