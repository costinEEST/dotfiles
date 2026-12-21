# Check Python changes

Whenever you create or edit a Python (`.py`) file, run the project's applicable lint, formatting and type checks before handing off or committing the change. Include Astral's `ty` type checker for the Python files changed. Run checks from the project's root and use its configured Python version, environment, dependencies and tool settings.

Prefer the project's existing commands. Where it has no lint or formatting command, use Ruff. Where it has no ty command, use the installed executable or `uvx` (when available), for example with the actual changed paths:

```sh
uvx ruff check path/to/changed.py
uvx ruff format --check path/to/changed.py
uvx ty check path/to/changed.py
```

This works in PowerShell, Bash and zsh wherever `uvx` is installed. If ty cannot resolve project dependencies, use the project's interpreter or environment (for example `uvx ty check --python .venv path/to/changed.py`). Honor the project's Python version, using `--python-version` when needed. Run its relevant regression tests as well. Fix diagnostics introduced by the change, rerun the checks, and report any remaining pre-existing diagnostics or checks you could not run. Do not suppress errors or reformat unrelated files to make a check pass.
