# LLVM / C++ (Homebrew's llvm, when installed)
LLVM_HOME="${HOMEBREW_PREFIX:-/usr/local}/opt/llvm"
if [ -d "$LLVM_HOME" ]; then
  export LLVM_HOME
  export PATH="$LLVM_HOME/bin:$PATH"
  export CC="$LLVM_HOME/bin/clang"
  export CXX="$LLVM_HOME/bin/clang++"
else
  unset LLVM_HOME
fi

# Java 25, when installed (macOS)
if [ -x /usr/libexec/java_home ] && java=$(/usr/libexec/java_home -v 25 2>/dev/null); then
  export JAVA_HOME="$java"
fi
unset java

# labctl
export PATH="$PATH:$HOME/.iximiuz/labctl/bin"

# User-level tools: uv, uv-managed Python (python, python3), Claude Code.
# Must come after `brew shellenv` so it wins over Homebrew's python3.
export PATH="$HOME/.local/bin:$PATH"
