// Keep a copy of the site in the browser, so that it also opens without internet. Files opened from disk don't need this.
if ("serviceWorker" in navigator && location.protocol.startsWith("http")) {
  const status = document.createElement("p");
  status.setAttribute("role", "status");
  document.querySelector("footer").append(status);
  const show = (complete) => {
    status.textContent = complete
      ? "All pages are saved in this browser for offline use."
      : "Not all pages are saved for offline use yet. If this stays, open another page to try again.";
  };
  // sw.js sends a message after each update
  navigator.serviceWorker.addEventListener("message", (e) =>
    show(e.data.complete),
  );
  navigator.serviceWorker.startMessages();
  navigator.serviceWorker
    .register("sw.js")
    .then(() => caches.match("saved-at"))
    .then((saved) => {
      if (!status.textContent) show(Boolean(saved));
    })
    .catch((e) => {
      status.remove();
      console.warn("No offline copy:", e.message);
    });
}
