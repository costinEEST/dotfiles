# Automatic mode

Everything is saved on the first visit. Example: [`examples/automatic`](../examples/automatic/).

1. Copy `sw.js` and `offline.js` to the top folder of the site, and load `offline.js` on every page. Each page needs a `<footer>`: the status line goes there.
2. In `sw.js`, change the cache name, the start files and the file types in `nameOf()`.

There is no file list. The worker starts at `index.html` and follows `href` links between files in one flat folder. It skips subfolders, images and links that a script puts together from parts, and **still says that everything is saved**. If your site has those, use button mode or add them to the start files.

It checks for changes once a day, and at once when a page links to one that isn't saved.

It has no hashes, so it trusts every answer with status 200. A server or network that answers with an error page and status 200 can replace a saved page until the next good visit. Over HTTPS, a Wi-Fi sign-in page can't do that. If it matters, use button mode.
