// Optional: a button that installs the site. Installing doesn't save the pages, so it is separate from the offline
// button. It stays hidden when the browser can't install from a page, such as Safari and Firefox.
(() => {
  const section = document.querySelector("[data-install]");
  if (!section) return;
  const button = section.querySelector("button");
  const status = section.querySelector("[role=status]");
  let prompt;

  // Once the button has been used, it goes away. Move the focus first, so that keyboard users don't lose their place.
  const finish = (text) => {
    status.textContent = text;
    if (document.activeElement === button) status.focus();
    button.hidden = true;
  };
  addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    prompt = e;
    status.textContent = "";
    section.hidden = button.hidden = false;
  });
  addEventListener("appinstalled", () => finish("The site is installed."));
  button.addEventListener("click", async () => {
    const event = prompt;
    prompt = undefined; // it works only once
    if (!event) return;
    try {
      await event.prompt();
      const { outcome } = await event.userChoice;
      if (outcome !== "accepted")
        finish("Not installed. You can still do it from the browser's menu.");
    } catch (e) {
      console.warn("Install:", e.message);
      finish("Installing didn't work. Try the browser's menu.");
    }
  });
})();
