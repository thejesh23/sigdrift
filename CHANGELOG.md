# Changelog

## 0.1.0 (2026-12-06)

First release.

- Reads callable directives (`function`, `method`, `class`, `exception`,
  `classmethod`, `staticmethod`, coroutine variants) from Sphinx `.rst` files,
  following `module` / `currentmodule` and nested classes.
- Tests each documented keyword with `inspect.signature().bind_partial()`;
  nothing documented is called.
- Codes: SD001 renamed parameter, SD003 unknown parameter (both default),
  SD002 positional-only without `/` (opt-in).
- `[tool.sigdrift]` config: `paths`, `select`, `ignore`, `include-brackets`,
  `skip-modules`, `aliases`.
- Text, JSON and GitHub annotation output; pre-commit hook.
