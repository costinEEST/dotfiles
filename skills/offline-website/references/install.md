# Make the site installable

Offline and installable are two things. **Offline**: the files are saved. **Installable** (PWA): the site gets an icon and its own window. Installing saves no pages, so give each its own button, and say so.

Google's guide covers installing in detail, with the new Web Install API: [install-web-app](https://github.com/GoogleChrome/modern-web-guidance/blob/main/skills/modern-web-guidance/guides/pwa/install-web-app.md). Use it for anything beyond this page. If a site moves to another address, see [migrate-web-app-origin](https://github.com/GoogleChrome/modern-web-guidance/blob/main/skills/modern-web-guidance/guides/pwa/migrate-web-app-origin.md).

The minimum, as in [`examples/button`](../examples/button/):

1. `manifest.webmanifest` with `id`, `name`, `start_url`, `scope`, `display` and icons of 192 and 512 pixels. Link it on every page. Never change the `id` later.
2. `<link rel="apple-touch-icon">` with a PNG of 180 pixels, for iPhone and iPad.
3. `install.js` and the `[data-install]` section. The button appears only after the browser offers to install (Chrome and Edge). Don't show a button that can't work.

## On iPhone and iPad: install first, then save

Safari deletes the data of a site after 7 days of browsing without using that site. Sites on the Home Screen are exempt, but [their data is kept apart from Safari's](https://webkit.org/tracking-prevention/). So a copy saved in Safari isn't in the installed app. People must install first, open the site from its icon, and press the save button there. Tell them that next to the button if they use the site on a phone.
