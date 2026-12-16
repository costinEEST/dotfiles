# Load interactive modules
for module in completions functions secrets aliases prompt tools; do
  [ -f ~/.zsh/$module.zsh ] && source ~/.zsh/$module.zsh
done
unset module

# This machine's own lines (nvm, acme.sh, Kiro...), kept out of the repo.
# Installers append to ~/.zshrc, which is a link to the repo: move what they add here.
[ -f ~/.zshrc.local ] && source ~/.zshrc.local
