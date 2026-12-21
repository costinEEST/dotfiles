#!/usr/bin/env python3
"""Exercise the three user-level Chrome DevTools MCP configurations concurrently."""

import concurrent.futures
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import tomllib


def load_configs():
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex") / "config.toml"
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home) / ".claude.json"
    kiro = Path(os.environ.get("KIRO_HOME") or home / ".kiro") / "settings/mcp.json"
    with codex.open("rb") as file:
        codex_server = tomllib.load(file)["mcp_servers"]["chrome-devtools"]
    configs = {"codex": codex_server}
    for name, path in (("claude", claude), ("kiro", kiro)):
        configs[name] = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["chrome-devtools"]
    for name, server in configs.items():
        args = server["args"]
        if "--isolated" not in args or any(
            arg.split("=")[0] in ("--userDataDir", "--browserUrl", "--wsEndpoint", "--autoConnect") for arg in args
        ):
            raise RuntimeError(f"{name}: configuration must launch its own isolated browser")
    return configs


class Client:
    def __init__(self, name, config, log_path):
        self.name = name
        self.messages = queue.Queue()
        self.request_id = 0
        self.log = log_path.open("w+", encoding="utf-8")
        try:
            self.process = subprocess.Popen(
                [config["command"], *config["args"]],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self.log,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except BaseException:
            self.log.close()
            raise
        assert self.process.stdin is not None and self.process.stdout is not None
        self.stdin = self.process.stdin
        self.stdout = self.process.stdout
        threading.Thread(target=self.read_messages, daemon=True).start()

    def read_messages(self):
        for line in self.stdout:
            try:
                self.messages.put(json.loads(line))
            except json.JSONDecodeError:
                continue
        self.messages.put(None)

    def send(self, message):
        self.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.stdin.flush()

    def request(self, method, params):
        self.request_id += 1
        self.send({"id": self.request_id, "method": method, "params": params})
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                message = self.messages.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if message is None:
                raise RuntimeError(f"{self.name}: MCP server exited")
            if message.get("id") != self.request_id:
                continue
            if "error" in message:
                raise RuntimeError(f"{self.name}: {message['error']}")
            result = message["result"]
            if result.get("isError"):
                raise RuntimeError(f"{self.name}: {result}")
            return result
        raise TimeoutError(f"{self.name}: {method} timed out")

    def tool(self, name, **arguments):
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def test(self, marker, names):
        initial = self.request(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "isolation-smoke-test", "version": "1.0"},
            },
        )
        self.send({"method": "notifications/initialized"})
        self.tool("list_pages")
        self.tool("new_page", url=f"about:blank#{marker}-{self.name}")
        pages = json.dumps(self.tool("list_pages"))
        if f"{marker}-{self.name}" not in pages or any(
            f"{marker}-{name}" in pages for name in names if name != self.name
        ):
            raise RuntimeError(f"{self.name}: unexpected page list: {pages}")
        print(f"{self.name}: {initial['serverInfo']['version']}, private page verified", flush=True)

    def close(self):
        try:
            self.stdin.close()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired as error:
                self.process.terminate()
                self.process.wait(timeout=10)
                raise RuntimeError(f"{self.name}: MCP needed termination after stdin closed") from error
            if self.process.returncode != 0:
                raise RuntimeError(f"{self.name}: server exit {self.process.returncode}")
        finally:
            self.log.close()


def process_rows():
    """Return PID, parent PID and command line from the local process table."""
    if os.name == "nt":
        command = (
            "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,CommandLine "
            "| ConvertTo-Json -Compress"
        )
        rows = json.loads(
            subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", command], text=True, timeout=30)
        )
        return [(r["ProcessId"], r["ParentProcessId"], r["CommandLine"] or "") for r in rows]
    output = subprocess.check_output(["ps", "-axo", "pid=,ppid=,command="], text=True, timeout=30)
    return [
        (int(pid), int(parent), command)
        for pid, parent, command in (line.strip().split(maxsplit=2) for line in output.splitlines())
    ]


def profiles(rows, root_pids):
    """Find launcher-owned browser main processes and their user-data directories."""
    parents = {pid: parent for pid, parent, _ in rows}
    found = {}
    for pid, parent, command in rows:
        ancestor = parent
        while ancestor in parents and ancestor not in root_pids and ancestor > 1:
            ancestor = parents[ancestor]
        if ancestor not in root_pids or "--type=" in command or "--remote-debugging-pipe" not in command:
            continue
        match = re.search(r'--user-data-dir=(?:"([^"]+)"|([^"]+?))(?="(?:\s|$)|\s+--|$)', command)
        if match:
            found[pid] = Path(match.group(1) or match.group(2))
    return found


def main():
    configs = load_configs()
    marker = uuid.uuid4().hex
    clients = []
    owned_profiles = {}
    failed = False
    with tempfile.TemporaryDirectory(prefix="chrome-mcp-smoke-") as directory:
        try:
            for name, config in configs.items():
                clients.append(Client(name, config, Path(directory) / f"{name}.log"))
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as executor:
                futures = [executor.submit(client.test, marker, configs) for client in clients]
                for future in futures:
                    future.result()
            owned_profiles = profiles(process_rows(), {c.process.pid for c in clients})
            if len(owned_profiles) != len(clients) or len(set(owned_profiles.values())) != len(clients):
                raise RuntimeError(f"Expected {len(clients)} distinct browser profiles, found {owned_profiles}")
            print(f"{len(owned_profiles)} distinct browser profiles verified", flush=True)
        except BaseException:
            failed = True
            raise
        finally:
            # Close only the servers launched by this script, even after a failed test.
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(clients))) as executor:
                closing = [executor.submit(client.close) for client in clients]
            errors = [error for future in closing if (error := future.exception()) is not None]
            # After a failed test, report shutdown errors without hiding the error that caused the failure.
            for error in errors if failed else errors[1:]:
                print(f"shutdown: {error}", file=sys.stderr, flush=True)
            if errors and not failed:
                raise errors[0]
        remaining = {pid for pid, _, _ in process_rows()}
        if remaining.intersection(owned_profiles):
            raise RuntimeError("An owned test browser is still running")
        if any(path.exists() for path in owned_profiles.values()):
            raise RuntimeError("An owned temporary browser profile still exists")
    print("PASS: concurrent MCP sessions, distinct profiles and clean shutdown")


if __name__ == "__main__":
    main()
