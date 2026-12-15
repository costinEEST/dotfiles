#!/usr/bin/env python3
"""Find and remove development leftovers from an accessible page in the browser.

  serve [--no-browser]   start the page's server in the background, open the page, print its address
  status                 is the server running, and where
  stop                   stop the server
  report [--all]         what the last session (or every session) removed
  scan [options]         read-only: print what a scan finds, as JSON or a table (for tests and timings)
  kinds                  list the kinds of leftovers

Nothing is removed from the command line: only a click on the page removes anything.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `python3 -I` leaves the script's folder out

import guard
import kinds
import scanner
import server

STATE = "server.json"


def human(n: int | None) -> str:
    if n is None:
        return "?"
    size = float(n)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{n} B"


def _state() -> dict | None:
    f = server.state_dir() / STATE
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _alive(state: dict | None) -> bool:
    if not state:
        return False
    try:
        with urllib.request.urlopen(state["url"] + "api/ping", timeout=3) as r:
            return r.status == 200
    except OSError:
        return False


SIZES = {"any": 0, "1MB": 1_000_000, "10MB": 10_000_000, "100MB": 100_000_000, "1GB": 1_000_000_000}
AGES = (0, 30, 90, 365)


def _absolute(text: str) -> str:
    """A path typed on the command line, made absolute from the folder serve runs in.

    Only the current folder is put in front: no symlink is resolved and no .. collapsed, because the form judges
    the name as typed and resolves it itself (alias/.. is the folder above alias's target, not the current folder).
    A blank stays blank, for the form to refuse or ignore as it does a blank line.
    On Windows, C:foo starts from the current folder of drive C:, which abspath("C:") gives.
    """
    raw = os.path.expanduser(text.strip())
    if not raw:
        return ""
    drive = os.path.splitdrive(raw)[0]
    base = os.path.abspath(drive) if drive and not os.path.isabs(raw) else os.getcwd()
    return os.path.join(base, raw)


def prefill(args) -> tuple[dict, str]:
    """serve's options as the form's choices, or an error.

    The form's own check (Session.parse) judges the folders and names, so serve never accepts what Scan refuses.
    """
    out: dict = {}
    if args.root:
        out["where"], out["folders"] = "folders", "\n".join(_absolute(r) for r in args.root)
    if args.skip:
        out["skip"] = "\n".join(_absolute(s) for s in args.skip)
    if args.kind:
        unknown = sorted(set(args.kind) - set(kinds.BY_ID))
        if unknown:
            return {}, f"unknown kind {', '.join(unknown)}; see `kinds`"
        out["kinds"] = args.kind
    if args.pattern:
        out["patterns"] = "\n".join(args.pattern)
    if args.min_size is not None:
        out["min_size"] = SIZES[args.min_size]
    if args.min_age is not None:
        out["min_age"] = args.min_age
    _, errors = server.Session().parse(out)
    # No kind chosen is fine here: the user picks them on the page.
    bad = [errors[k] for k in ("folders", "skip", "patterns") if k in errors]
    return ({}, " ".join(bad)) if bad else (out, "")


def cmd_run(args) -> int:
    """The server itself, in the foreground (serve starts this in the background)."""
    app = server.App(args.port, json.loads(args.prefill))
    f = server.state_dir() / STATE
    f.write_text(json.dumps({"pid": os.getpid(), "url": app.url, "started": time.time()}), encoding="utf-8")
    if os.name != "nt":
        os.chmod(f, 0o600)
    app.watch_idle()
    try:
        app.serve_forever(poll_interval=0.5)
    finally:
        st = _state()
        if st and st.get("pid") == os.getpid():
            f.unlink(missing_ok=True)
    return 0


def cmd_serve(args) -> int:
    choices, err = prefill(args)
    if err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    st = _state()
    if _alive(st):
        assert st is not None
        print(f"Already running: {st['url']}")
        if choices:
            print("Its form keeps its own choices: run `stop`, then `serve` with these options again.")
        if not args.no_browser:
            webbrowser.open(st["url"])
        return 0
    (server.state_dir() / STATE).unlink(missing_ok=True)
    out = open(server.state_dir() / "server.log", "a", encoding="utf-8")  # noqa: SIM115 (the child keeps it)
    cmd = [sys.executable, "-I", str(Path(__file__).resolve()), "_run", "--port", str(args.port)]
    cmd += ["--prefill", json.dumps(choices)]
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        subprocess.Popen(cmd, stdout=out, stderr=out, stdin=subprocess.DEVNULL, creationflags=flags)
    else:
        subprocess.Popen(cmd, stdout=out, stderr=out, stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(100):
        time.sleep(0.1)
        st = _state()
        if _alive(st):
            break
    else:
        print(f"The server didn't start. See {server.state_dir() / 'server.log'}", file=sys.stderr)
        return 1
    assert st is not None
    print(f"Leftover cleaner is open at {st['url']}")
    print("It stops when you press Finish on the page, or after 30 minutes without use.")
    if not args.no_browser and not webbrowser.open(st["url"]):
        print("Couldn't open a browser: open the address above yourself.")
    return 0


def cmd_status(args) -> int:
    st = _state()
    if _alive(st):
        assert st is not None
        print(f"Running (process {st['pid']}): {st['url']}")
        return 0
    print("Not running.")
    return 1


def cmd_stop(args) -> int:
    st = _state()
    if not _alive(st):
        print("Not running.")
        (server.state_dir() / STATE).unlink(missing_ok=True)
        return 0
    assert st is not None
    pid = int(st["pid"])
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False)
    else:
        os.kill(pid, signal.SIGTERM)
    (server.state_dir() / STATE).unlink(missing_ok=True)
    print("Stopped.")
    return 0


def cmd_report(args) -> int:
    f = server.state_dir() / "log.jsonl"
    if not f.exists():
        print("Nothing has been removed yet.")
        return 0
    rows = [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not args.all and rows:
        last = rows[-1]["session"]
        rows = [r for r in rows if r["session"] == last]
    done = [r for r in rows if r["status"] == "done"]
    for r in rows:
        print(f"{r['time']}  {r['status']:<8} {human(r['size']):>9}  {r['label']}  ({r['message']})")
    freed = sum(r["size"] or 0 for r in done)
    trashed = sum(r["size"] or 0 for r in done if r["mode"] == "trash")
    print(f"\n{len(done)} of {len(rows)} removed, {human(freed)}.", end="")
    if trashed:
        print(
            f" {human(trashed)} of it is in the {'Recycle Bin' if kinds.WIN else 'Trash'}: empty it to free the space."
        )
    else:
        print()
    print(f"Log: {f}")
    return 0


def cmd_scan(args) -> int:
    roots = []
    for r in args.root or [str(kinds.HOME)]:
        p, why = guard.check_root(r)
        if not p:
            print(f"error: {why}", file=sys.stderr)
            return 2
        roots.append(p)
    chosen = (
        set(args.kind) if args.kind else {k.id for k in kinds.KINDS if k.default and k.group in ("project", "library")}
    )
    unknown = chosen - set(kinds.BY_ID)
    if unknown:
        print(f"error: unknown kind {', '.join(sorted(unknown))}; see `kinds`", file=sys.stderr)
        return 2
    skip = []
    for text in args.skip or []:
        p = guard.norm(_absolute(text))  # as the page does: a relative folder counts from here
        if not p.exists():
            print(f"error: no such folder to skip: {text}", file=sys.stderr)
            return 2
        if not p.is_dir():
            print(f"error: not a folder, --skip takes folders only: {text}", file=sys.stderr)
            return 2
        skip.append(p)
    opts = scanner.Options(
        roots=roots,
        kinds=chosen,
        patterns=args.pattern or [],
        skip=skip,
        min_size=args.min_size,
        min_age_days=args.min_age,
    )
    t = time.time()
    prog = scanner.Progress()
    items = scanner.scan(opts, prog)
    seconds = time.time() - t
    if args.json:
        print(
            json.dumps(
                {
                    "seconds": round(seconds, 2),
                    "folders": prog.folders,
                    "notes": prog.notes,
                    "unread_count": prog.unread_count,
                    "unread": prog.unread,
                    "items": scanner.as_json(items),
                },
                indent=1,
            )
        )
        return 0
    for i in items:
        print(f"{human(i.size):>9}  {i.kind:<14} {i.label}" + (f"  [{i.note}]" if i.note else ""))
    for n in prog.notes:
        print(f"note: {n}")
    if prog.unread_count:
        print(f"note: couldn't read {prog.unread_count} folder(s), so what is in them wasn't looked at:")
        for u in prog.unread:
            print(f"  {u}")
        if prog.unread_count > len(prog.unread):
            print(f"  and {prog.unread_count - len(prog.unread)} more")
    total = sum(i.size or 0 for i in items)
    print(f"\n{len(items)} found, {human(total)}, {prog.folders} folders looked at in {seconds:.1f} s.")
    return 0


def cmd_kinds(args) -> int:
    for k in kinds.KINDS:
        print(f"{k.id:<15} {k.group:<8} {'on ' if k.default else 'off'}  {k.label}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="start the page")
    s.add_argument("--no-browser", action="store_true", help="print the address without opening a browser")
    s.add_argument("--port", type=int, default=0, help="port (default: a free one)")
    s.add_argument("--root", action="append", help="fill in a folder to scan (repeat); default: the home folder")
    s.add_argument("--skip", action="append", help="fill in a folder to skip (repeat)")
    s.add_argument("--kind", action="append", help="tick only these kinds (repeat); see `kinds`")
    s.add_argument("--pattern", action="append", help="fill in a folder or file name to look for (repeat)")
    s.add_argument("--min-size", choices=list(SIZES), help="minimum size to show")
    s.add_argument("--min-age", type=int, choices=AGES, help="days unchanged")
    s.set_defaults(func=cmd_serve)
    r = sub.add_parser("_run")
    r.add_argument("--port", type=int, default=0)
    r.add_argument("--prefill", default="{}")
    r.set_defaults(func=cmd_run)
    sub.add_parser("status").set_defaults(func=cmd_status)
    sub.add_parser("stop").set_defaults(func=cmd_stop)
    rp = sub.add_parser("report")
    rp.add_argument("--all", action="store_true", help="every session, not only the last")
    rp.set_defaults(func=cmd_report)
    sc = sub.add_parser("scan", help="read-only scan")
    sc.add_argument("--root", action="append", help="folder to scan (repeat; default: home folder)")
    sc.add_argument("--kind", action="append", help="kind id (repeat; default: the project kinds that are on)")
    sc.add_argument("--pattern", action="append", help="extra folder or file name, glob allowed (repeat)")
    sc.add_argument("--skip", action="append", help="folder to leave out, with all in it (repeat)")
    sc.add_argument("--min-size", type=int, default=0, help="bytes")
    sc.add_argument("--min-age", type=int, default=0, help="days unchanged")
    sc.add_argument("--json", action="store_true")
    sc.set_defaults(func=cmd_scan)
    sub.add_parser("kinds").set_defaults(func=cmd_kinds)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
