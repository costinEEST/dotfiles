"""The page's server: 127.0.0.1 only, a random token in every URL, and same-origin checks on every change.

The page sends the ID of an item the scan found, never a path: nothing else can be deleted.
"""

from __future__ import annotations

import json
import os
import secrets
import shlex
import sys
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import guard
import kinds
import remove
import scanner

PAGE = Path(__file__).resolve().parent / "page"
STATIC = {"": "index.html", "index.html": "index.html", "page.css": "page.css", "page.js": "page.js"}
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}
IDLE_SECONDS = 30 * 60
MAX_BODY = 1_000_000


def state_dir() -> Path:
    """Where the log and the running server's address are kept. LEFTOVER_CLEANER_STATE moves it (the tests do)."""
    override = os.environ.get("LEFTOVER_CLEANER_STATE")
    if override:
        d = Path(override)
    elif kinds.MAC:
        d = Path.home() / "Library" / "Logs" / "leftover-cleaner"
    elif kinds.WIN:
        d = kinds.LOCALAPPDATA / "leftover-cleaner"
    else:
        d = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "leftover-cleaner"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log(entry: dict) -> None:
    with open(state_dir() / "log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def suggested_folders() -> list[str]:
    """Folders under the home folder that hold Git projects, as hints for the 'These folders' box."""
    found = []
    for base in (
        "Desktop/github",
        "Desktop/projects",
        "Projects",
        "projects",
        "code",
        "Code",
        "src",
        "dev",
        "Developer",
        "repos",
        "git",
        "github",
        "work",
    ):
        p = kinds.HOME / base
        if p.is_dir() and not p.is_symlink():
            found.append("~/" + base)
    return found


class Session:
    def __init__(self) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.lock = threading.Lock()
        self.claimed: set[str] = set()  # items being removed right now: one request each
        self.progress: scanner.Progress | None = None
        self.thread: threading.Thread | None = None
        self.items: dict[str, scanner.Item] = {}
        self.order: list[str] = []
        self.opts: scanner.Options | None = None
        self.places: list[Path] = []
        self.error = ""
        self.started = 0.0
        self.finished = 0.0

    def parse(self, body: dict) -> tuple[scanner.Options | None, dict]:
        errors: dict[str, str] = {}
        chosen = set(body.get("kinds") or []) & (set(kinds.BY_ID) | {"pattern"})
        roots: list[Path] = []
        if body.get("where") == "folders":
            lines = [ln for ln in str(body.get("folders", "")).splitlines() if ln.strip()]
            if not lines:
                errors["folders"] = "Type at least one folder, one per line, or choose My home folder."
            example = (suggested_folders() or ["~/Desktop/github"])[0]
            bad = []
            for ln in lines:
                hint = guard.folder_hint(ln, example)
                if hint:
                    bad.append(hint)
                    continue
                p, why = guard.check_root(ln)
                if p:
                    roots.append(p)
                else:
                    bad.append(f"Can't scan {why}.")
            if bad:
                errors["folders"] = " ".join(bad)
        else:
            roots = [guard.norm(kinds.HOME)]
        skip = []
        for ln in str(body.get("skip", "")).splitlines():
            if ln.strip():
                p = guard.norm(ln.strip())
                if not p.exists():
                    errors["skip"] = f"No such folder: {ln.strip()}."
                elif not p.is_dir():
                    errors["skip"] = f"Not a folder: {ln.strip()}. Skip folders takes folders only."
                skip.append(p)
        patterns = [ln.strip() for ln in str(body.get("patterns", "")).splitlines() if ln.strip()]
        for pat in patterns:
            if "/" in pat or "\\" in pat:
                errors["patterns"] = (
                    f"“{pat}” is a path. Type a name such as coverage or *.egg-info; add the folder above it to Where to look."
                )
            elif pat.strip("*?.") == "":
                errors["patterns"] = f"“{pat}” would match everything. Type a name such as coverage or *.egg-info."
        if not chosen and not patterns:
            errors["kinds"] = "Choose at least one kind of leftover, or type a name to look for."
        try:
            min_size = max(0, int(body.get("min_size", 0)))
            min_age = max(0, int(body.get("min_age", 0)))
        except (TypeError, ValueError):
            min_size, min_age = 0, 0
        if errors:
            return None, errors
        return scanner.Options(
            roots=roots, kinds=chosen, patterns=patterns, skip=skip, min_size=min_size, min_age_days=min_age
        ), {}

    def start(self, opts: scanner.Options) -> None:
        self.opts = opts
        self.progress = scanner.Progress()
        self.items, self.order, self.error = {}, [], ""
        self.started, self.finished = time.time(), 0.0

        def run() -> None:
            try:
                items = scanner.scan(opts, self.progress)
            except Exception as e:  # shown on the page, which is better than a silent thread
                self.error = f"The scan stopped: {e}"
                items = []
            with self.lock:
                self.items = {i.id: i for i in items}
                self.order = [i.id for i in items]
                self.places = [Path(i.root) for i in items if i.kind in kinds.BY_ID and kinds.BY_ID[i.kind].places]
                self.finished = time.time()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def status(self) -> dict:
        running = bool(self.thread and self.thread.is_alive())
        out: dict = {
            "running": running,
            "progress": self.progress.snapshot() if self.progress else None,
            "error": self.error,
            "seconds": round((self.finished or time.time()) - self.started, 1),
        }
        if not running and self.progress:
            with self.lock:
                out["items"] = [self.public(self.items[i]) for i in self.order]
        return out

    @staticmethod
    def public(item: scanner.Item) -> dict:
        return {
            "id": item.id,
            "kind": item.kind,
            "label": item.label,
            "size": item.size,
            "files": item.files,
            "newest": item.newest,
            "how": item.how,
            "command": " ".join([Path(item.command[0]).name, *item.command[1:]]) if item.command else "",
            "selectable": item.selectable,
            "note": item.note,
            "path": item.path,
            "alone": item.alone,
            "scope": scanner.PRUNE_SCOPE if item.alone else "",
        }

    def delete(self, item_id: str, mode: str, scope_confirmed: bool = False) -> dict:
        # Look up and claim the item in one step, so two requests (two tabs, a double click) can't both remove it:
        # for system prune, a second run would remove what became unused after the first.
        with self.lock:
            item = self.items.get(item_id)
            if not item or not self.opts:
                return {"status": "refused", "message": "Not removed: that item isn't in this scan. Scan again."}
            if not item.selectable:
                return {"status": "refused", "message": f"Not removed: {item.note}."}
            if item.alone and not scope_confirmed:
                return {"status": "refused", "message": "Not run: system prune needs its own confirmation."}
            if item.id in self.claimed:
                return {"status": "refused", "message": "Not removed: another request is removing it already."}
            self.claimed.add(item.id)
        mode = "permanent" if mode == "permanent" else "trash"
        status, message = "failed", "Not removed: something went wrong."
        try:
            status, message = remove.remove(item, mode, self.opts, self.places)
        except Exception as e:  # reported on the page and in the log, not lost in the server's output
            status, message = "failed", f"Not removed: {e}"
        finally:
            with self.lock:
                self.claimed.discard(item.id)
                # Done, or a prune that ran and failed: either way it isn't offered again in this scan.
                if status == "done" or item.alone:
                    item.selectable, item.note = False, message
        entry = {
            "session": self.id,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "kind": item.kind,
            "label": item.label,
            "size": item.size,
            "mode": "command" if item.how != "trash" else mode,
            "status": status,
            "message": message,
        }
        result = {"status": status, "message": message}
        try:
            log(entry)
        except OSError as e:
            # The removal already happened: report it as it is, and the missing record separately.
            result["log_error"] = f"Couldn't write this to the log ({e.strerror or e}), so report won't list it."
        return result


def start_command() -> str:
    """The command that starts the cleaner again, for the page to show after Finish."""
    script = Path(__file__).resolve().parent / "leftovers.py"
    if kinds.WIN:
        return f'py -3 -I "{script}" serve'
    return f"python3 -I {shlex.quote(str(script))} serve"


def config(prefill: dict | None = None) -> dict:
    return {
        "prefill": prefill or {},
        "kinds": kinds.describe(),
        "groups": [{"id": g, "label": label, "hint": hint} for g, (label, hint) in kinds.GROUPS.items()],
        "home": str(kinds.HOME),
        "platform": sys.platform,
        "trash": "Recycle Bin" if kinds.WIN else "Trash",
        "suggested": suggested_folders(),
        "start_command": start_command(),
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def app(self) -> App:
        return cast("App", self.server)

    def log_message(self, format, *args) -> None:  # keep the terminal quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        if code >= 400:
            self.close_connection = True  # a refused request's body may be unread: don't reuse the connection
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def _route(self) -> str | None:
        """The path after the token, or None (and a 404 sent) when the request isn't for this page."""
        app = self.app
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{app.port}", f"localhost:{app.port}"):
            self._send(HTTPStatus.FORBIDDEN, b"wrong host", "text/plain")
            return None
        prefix = f"/{app.token}/"
        path = self.path.split("?", 1)[0]
        if not path.startswith(prefix):
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            return None
        app.touch()
        return path[len(prefix) :]

    def do_GET(self) -> None:
        rest = self._route()
        if rest is None:
            return
        if rest in STATIC:
            f = PAGE / STATIC[rest]
            self._send(HTTPStatus.OK, f.read_bytes(), TYPES[f.suffix])
        elif rest == "api/config":
            self._json(HTTPStatus.OK, config(self.app.prefill))
        elif rest == "api/scan":
            self._json(HTTPStatus.OK, self.app.session.status())
        elif rest == "api/ping":
            self._json(HTTPStatus.OK, {"ok": True})
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

    def do_POST(self) -> None:
        rest = self._route()
        if rest is None:
            return
        host = self.headers.get("Host", "")
        # Only the page itself may change anything: a request from another site, or from a script, is refused.
        if self.headers.get("Origin") != f"http://{host}" or self.headers.get("Sec-Fetch-Site") != "same-origin":
            self._send(HTTPStatus.FORBIDDEN, b"only the page can do this", "text/plain")
            return
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self._send(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, b"json only", "text/plain")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, b"too large", "text/plain")
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(HTTPStatus.BAD_REQUEST, b"bad json", "text/plain")
            return
        session = self.app.session
        if rest == "api/scan":
            if session.thread and session.thread.is_alive():
                self._json(HTTPStatus.CONFLICT, {"errors": {"form": "A scan is already running."}})
                return
            opts, errors = session.parse(body)
            if errors:
                self._json(HTTPStatus.BAD_REQUEST, {"errors": errors})
                return
            assert opts is not None
            session.start(opts)
            self._json(HTTPStatus.ACCEPTED, {"roots": [str(r) for r in opts.roots]})
        elif rest == "api/scan/stop":
            if session.progress:
                session.progress.cancel.set()
            self._json(HTTPStatus.OK, {"ok": True})
        elif rest == "api/delete":
            self._json(
                HTTPStatus.OK,
                session.delete(
                    str(body.get("id", "")), str(body.get("mode", "trash")), body.get("scope_confirmed") is True
                ),
            )
        elif rest == "api/finish":
            self._json(HTTPStatus.OK, {"ok": True})
            threading.Thread(target=self.app.shutdown, daemon=True).start()
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")


class App(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, prefill: dict | None = None) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.prefill = prefill or {}  # choices from serve's options, filled into the form (never scanned by itself)
        self.port = self.server_address[1]
        self.token = secrets.token_urlsafe(24)
        self.session = Session()
        self.last = time.time()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/{self.token}/"

    def touch(self) -> None:
        self.last = time.time()

    def watch_idle(self) -> None:
        def loop() -> None:
            while True:
                time.sleep(30)
                busy = self.session.thread and self.session.thread.is_alive()
                if not busy and time.time() - self.last > IDLE_SECONDS:
                    self.shutdown()
                    return

        threading.Thread(target=loop, daemon=True).start()
