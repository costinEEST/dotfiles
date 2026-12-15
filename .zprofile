# Homebrew (must be first): Apple Silicon, Intel Mac or Linux, whichever is installed
for brew in /opt/homebrew/bin/brew /usr/local/bin/brew /home/linuxbrew/.linuxbrew/bin/brew; do
  if [ -x "$brew" ]; then
    eval "$("$brew" shellenv)"
    break
  fi
done
unset brew

# Load environment variables
source ~/.zsh/env.zsh
