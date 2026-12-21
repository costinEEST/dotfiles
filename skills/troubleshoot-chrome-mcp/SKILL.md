---
name: troubleshoot-chrome-mcp
description: Use when configuring Chrome DevTools MCP or recovering from connection failures, a locked browser profile, stale Chrome or Edge processes, or failed local browser operations. Covers macOS, Linux and Windows.
---

# Troubleshoot Chrome DevTools MCP

## Configure the server

Install an LTS release of Node.js with npm and a current Chrome or Chromium-based browser. Check `node --version` and `npx --version` in the environment that launches the MCP client.

This JSON reproduces the macOS Microsoft Edge configuration used in the Codex desktop app:

```json
{
  "mcpServers": {
    "chrome-devtools": {
      "command": "npx",
      "args": [
        "-y",
        "chrome-devtools-mcp@latest",
        "--executablePath=/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "--isolated",
        "--no-usage-statistics"
      ]
    }
  }
}
```

For Chrome in its standard installation, omit `--executablePath`. For Edge on Linux, find the actual executable with
`command -v microsoft-edge-stable || command -v microsoft-edge`, then use that absolute path. Keep the executable
path and the flag together as one argument.

On Windows, some MCP clients need `cmd /c` to invoke npm's command wrapper:

```json
{
  "mcpServers": {
    "chrome-devtools": {
      "command": "cmd",
      "args": [
        "/c",
        "npx",
        "-y",
        "chrome-devtools-mcp@latest",
        "--no-usage-statistics"
      ]
    }
  }
}
```

For Edge on Windows, check the installed executable location in PowerShell, for example:

```powershell
Test-Path -LiteralPath 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
Test-Path -LiteralPath 'C:\Program Files\Microsoft\Edge\Application\msedge.exe'
```

If found, add a single argument with the actual path (using escaped backslashes in JSON, for example
`"--executablePath=C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"`). If the shell wrapper
misquotes a path with spaces, follow the upstream Windows troubleshooting guide for selecting the absolute
`npx.cmd` path or the client's supported invocation method.

Configure the MCP at user scope so it applies to your local projects:

- **Codex:** in desktop MCP settings, enter the command and each argument separately. For the CLI or IDE, merge the server table into `~/.codex/config.toml` (or `CODEX_HOME`); use the equivalent TOML:

  ```toml
  [mcp_servers.chrome-devtools]
  command = "npx"
  args = ["-y", "chrome-devtools-mcp@latest", "--executablePath=/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "--isolated", "--no-usage-statistics"]
  ```

  On Windows use `command = "cmd"` and the Windows arguments above. If startup is slow, increase `startup_timeout_sec`.
- **Claude Code:** `claude mcp add --scope user chrome-devtools -- npx -y chrome-devtools-mcp@latest --no-usage-statistics` for standard Chrome on macOS/Linux. Add the executable flag for Edge; Windows uses the equivalent `cmd /c npx ...` invocation. Add `--isolated` if Codex or another client already uses the default profile. Check with `claude mcp get chrome-devtools`; remove it with `claude mcp remove chrome-devtools -s user`.
- **Kiro:** merge the JSON entry into `~/.kiro/settings/mcp.json` using the user MCP configuration editor.

For concurrent independent agent sessions, add `"--isolated"` to the server's arguments if each can use a fresh,
temporary browser profile. Otherwise use a dedicated `--userDataDir` for each instance, or coordinate access to
the persistent MCP profile. Apply config changes only when requested. Restart/reconnect the MCP server, then
call `list_pages` and open a known page with `new_page` to confirm that the connection works.

Configuration references: [Chrome DevTools MCP setup](https://github.com/ChromeDevTools/chrome-devtools-mcp),
[client configurations](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/client-configurations.md),
[advanced usage](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/advanced-usage.md),
[Windows troubleshooting](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/troubleshooting.md).

## Browser profile already in use

Typical error: `The browser is already running for .../chrome-devtools-mcp/chrome-profile`.

1. Call the MCP `list_pages` tool. If it succeeds, reuse that browser with `new_page` or `navigate_page`. If it fails, note the error and actual profile path. The default profile is `~/.cache/chrome-devtools-mcp/chrome-profile` on macOS/Linux and `%USERPROFILE%\.cache\chrome-devtools-mcp\chrome-profile` on Windows. Custom profiles and release channels can differ.
2. Inspect processes from any directory. On **macOS/Linux**, run:

   ```sh
   ps aux | rg 'chrome-devtools-mcp|chrome-profile'
   ps -axo pid,ppid,lstart,command | rg 'chrome-devtools-mcp|chrome-profile'
   ```

   Use the second command when parentage or start time is ambiguous. If ripgrep is unavailable, substitute `grep -E`.

   On macOS/Linux the profile's `SingletonLock` is a symlink to `<hostname>-<PID>`: `readlink ~/.cache/chrome-devtools-mcp/chrome-profile/SingletonLock` names the browser main process that holds the lock. Check that PID in the listing; a PID that no longer exists means the lock is stale (step 5).

   On **Windows**, use PowerShell (including Windows PowerShell 5.1):

   ```powershell
   Get-CimInstance Win32_Process |
     Where-Object { $_.CommandLine -match 'chrome-devtools-mcp|chrome-profile' } |
     Select-Object ProcessId, ParentProcessId, CreationDate, Name, CommandLine |
     Format-List
   ```

   If the sandbox denies inspection, request permission for the read-only command. With a custom profile, also search for its actual path. A process listing can include the search command itself.
3. Identify the older MCP launcher (`npm exec`, a Node.js process or Windows command wrapper), its MCP server, and the dedicated browser's main process using the locked `--user-data-dir`. Renderer, GPU and utility processes are browser children. Compare PID, PPID, start time and command lines with the current MCP processes. The browser may be Microsoft Edge.

   Determine whether the older instance is orphaned or serving another session. Older start time alone does not establish that it is stale. If another session may be using it, coordinate with the user before closing it. Never target ordinary Chrome or Edge profiles or unrelated Node/npm processes.
4. Once the stale processes are identified, request approval to close those specific processes. Prefer the owning client's normal stop/restart action if available. Recheck the process identities before terminating them.

   On **macOS/Linux**, send SIGTERM to the inspected PIDs. Example only, replace 12345, 12346 and 12347 with the actual PIDs:

   ```sh
   kill 12345 12346 12347
   ```

   On **Windows**, try terminating the specific confirmed processes without force first:

   ```powershell
   taskkill /PID 12345 /PID 12346 /PID 12347
   ```

   If Windows reports that forced termination is required, recheck the PIDs and ask permission before retrying with `/F`. Avoid `/IM`, `/T`, broad `pkill`, PID substitution, and `kill -9`; never reuse PIDs from a previous incident. Retry `list_pages`. Recovery is complete when it lists pages successfully. If the older instance is legitimately active, a separate isolated instance or profile is another option.
5. If the profile remains locked, inspect the processes again. Only when no process is using the reported profile, inspect the corresponding singleton artifacts. On **macOS/Linux**, for the default profile:

   ```sh
   ls -ld ~/.cache/chrome-devtools-mcp/chrome-profile/SingletonLock \
     ~/.cache/chrome-devtools-mcp/chrome-profile/SingletonSocket \
     ~/.cache/chrome-devtools-mcp/chrome-profile/SingletonCookie
   ```

   On **Windows**, inspect the profile directory:

   ```powershell
   $profilePath = Join-Path ([Environment]::GetFolderPath("UserProfile")) '.cache\chrome-devtools-mcp\chrome-profile'
   Get-ChildItem -LiteralPath $profilePath -Force |
     Where-Object { $_.Name -in 'SingletonLock', 'SingletonSocket', 'SingletonCookie' }
   ```

   Use the actual profile path if different. Lock implementation differs across platforms; Windows may have none of these files and a leftover running process may be the cause. If confirmed stale singleton artifacts are all that remain, request approval to remove only their exact paths (`rm -- <path>` on macOS/Linux or `Remove-Item -LiteralPath <path>` on Windows, replacing the placeholder). Retry `list_pages`. Never delete the profile or its cache wholesale.

Report which recovery steps were needed and whether the retry worked. If the lock persists or permission is denied, report the specific blocker and use an available browser fallback if the task supports one.

Windows command references: [Win32_Process](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-process)
and [taskkill](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/taskkill).

## Other observed MCP failures

- **Script path denied.** If `evaluate_script` rejects a local `sourcePath` outside its configured workspace (for example a temporary directory), read the generated JavaScript with the local file tool and pass the full function text as the `function` argument.
- **Local server cannot bind.** If a development HTTP server cannot bind a port due to sandbox restrictions, request permission to run its normal startup command outside the sandbox. For a static site, start from the site root with `python3 -m http.server 8765 --bind 127.0.0.1` on macOS/Linux or `py -3 -m http.server 8765 --bind 127.0.0.1` on Windows. Navigate MCP to the reported loopback URL and check that the expected page loads.
- **Network or media timeout.** If pages load but media requests stall, inspect failed network requests and browser console messages. A bounded HTTP probe can distinguish unreachable URLs from reachable media endpoints. A successful response or accepted play request does not prove playback; check advancing audio time before reporting that a stream played.

Resume the original task using MCP as soon as the relevant operation works.

## Smoke check on a new machine

The reusable [smoke-test.py](scripts/smoke-test.py) launches three independent MCP servers with the saved user-level
Codex, Claude Code and Kiro configurations. It requires Python 3.11+ (for TOML), Node.js/npm, the configured browser,
and all three server entries with `--isolated`. Run from the dotfiles root:

```sh
python3 skills/troubleshoot-chrome-mcp/scripts/smoke-test.py
```

On Windows, run from the dotfiles root in PowerShell:

```powershell
py -3 skills/troubleshoot-chrome-mcp/scripts/smoke-test.py
```

The test launches browsers and may download the configured npm package. Obtain any required sandbox permissions.
It calls `list_pages` and `new_page` via MCP, checks that each server sees its own uniquely marked page, verifies
three distinct browser profile directories through the process table, and closes its own servers via stdin.
A successful exit requires the test browser processes and temporary profiles to disappear. It does not terminate
pre-existing browser processes or edit agent configuration. This checks the configured MCP server commands directly;
the agents' own MCP connection and permission settings are checked separately in their UI.

When editing the script, check it from the dotfiles root with the repository's Ruff configuration and the standalone
ty type checker (Python 3.11 target):

```sh
uvx ruff check skills/troubleshoot-chrome-mcp/scripts/smoke-test.py
uvx ruff format --check skills/troubleshoot-chrome-mcp/scripts/smoke-test.py
uvx ty check --python-version 3.11 skills/troubleshoot-chrome-mcp/scripts/smoke-test.py
```

Tested on macOS with Edge and Chrome DevTools MCP 1.17.0, using the three installed configurations while an existing
Codex browser was running. Linux and Windows process inspection code has yet to be exercised on those platforms.

Check the Node/npm versions, browser executable and client configuration. Open a browser through `list_pages` and
`new_page`. Run the platform's read-only process inspection and confirm the server/browser processes and profile
match the observed session. For an isolated/concurrent setup, start two independent MCP sessions and check that both
can list pages. Only exercise termination against a disposable, deliberately identified test instance with approval.

The original profile-lock recovery was verified on macOS with Edge; the Linux and Windows alternatives follow
platform commands and upstream documentation. Verify them on those platforms before claiming live recovery there.
