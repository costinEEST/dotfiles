# Rust environment (required for all shells), once rustup has made it
[ -f "$HOME/.cargo/env" ] && . "$HOME/.cargo/env"

# Opt out of telemetry (modern-web-guidance CLI, Claude Code) - https://github.com/GoogleChrome/modern-web-guidance#-telemetry--privacy
export DISABLE_TELEMETRY=1

# User-level tools: uv, uv-managed Python (python, python3), Claude Code.
# Login shells reorder PATH after this file (path_helper, brew shellenv), so
# ~/.zsh/env.zsh prepends it again. typeset -U drops the duplicate entries.
typeset -U path PATH
export PATH="$HOME/.local/bin:$PATH"
