"""Read ``[tool.sigdrift]`` from pyproject.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .check import ALL_CODES, DEFAULT_CODES, DEFAULT_SKIP_MODULES
from .rst import KNOWN_KINDS


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    paths: list[str] = field(default_factory=list)
    select: list[str] = field(default_factory=lambda: list(DEFAULT_CODES))
    #: fnmatch patterns over ``module.name`` or ``module.name:param``.
    ignore: list[str] = field(default_factory=list)
    include_brackets: bool = False
    #: List findings but exit 0 (warnings, not errors, in GitHub annotations).
    exit_zero: bool = False
    skip_modules: list[str] = field(default_factory=lambda: list(DEFAULT_SKIP_MODULES))
    aliases: dict[str, str] = field(default_factory=dict)
    #: A project's own directive names, read as these kinds (``function``...).
    directives: dict[str, str] = field(default_factory=dict)
    #: Baseline file of accepted findings, relative to the config file.
    baseline: str | None = None
    #: Module for docs pages that never declare one (no ``module`` directive).
    default_module: str | None = None
    #: More file suffixes to search folders for, read as RST (``.txt``).
    suffixes: list[str] = field(default_factory=list)
    #: Folder of the config file that was read (relative paths start here).
    root: Path = field(default_factory=Path)
    #: What the user should know about the file: it was named, and has no settings.
    note: str | None = None


#: Each key's type: list keys hold strings, ``aliases`` maps strings to strings.
_KEYS = {
    "paths": list,
    "select": list,
    "ignore": list,
    "include-brackets": bool,
    "exit-zero": bool,
    "skip-modules": list,
    "aliases": dict,
    "directives": dict,
    "baseline": str,
    "default-module": str,
    "suffixes": list,
}
_DESCRIBE = {list: "a list of strings", dict: "a table of strings", bool: "true or false", str: "a string"}


def _read_table(path: Path) -> dict | None:
    """``[tool.sigdrift]`` from ``path``, or None if it has no such table."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))  # some Windows editors add a BOM
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    tool = data.get("tool", {})
    if not isinstance(tool, dict) or "sigdrift" not in tool:
        return None
    if not isinstance(tool["sigdrift"], dict):
        raise ConfigError(f"{path}: [tool.sigdrift] must be a table")
    return tool["sigdrift"]


def find_config(start: Path | None = None) -> Path | None:
    """The nearest pyproject.toml with a ``[tool.sigdrift]`` table, looking in
    ``start`` (default: the current folder) and then each parent folder."""
    folder = (start or Path.cwd()).resolve()
    for candidate in (folder, *folder.parents):
        path = candidate / "pyproject.toml"
        if path.is_file() and _read_table(path) is not None:
            return path
    return None


def _valid(value: object, expected: type) -> bool:
    if not isinstance(value, expected):
        return False
    if expected is list:
        return all(isinstance(v, str) for v in value)  # type: ignore[union-attr]
    if expected is dict:
        return all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())  # type: ignore[union-attr]
    return True


def load_config(path: Path | None) -> Config:
    """Load from ``path``, or from the nearest pyproject.toml with a
    ``[tool.sigdrift]`` table (see :func:`find_config`). Relative paths in it
    (``paths``, ``baseline``) are relative to that file's folder."""
    config = Config()
    if path is None:
        path = find_config()
        if path is None:
            return config
    table = _read_table(path)
    config.root = path.parent
    if table is None:
        config.note = f"note: {path} has no [tool.sigdrift] table, so no setting was read from it"
        return config
    for key, value in table.items():
        expected = _KEYS.get(key)
        if expected is None:
            raise ConfigError(f"{path}: unknown [tool.sigdrift] key {key!r}")
        if not _valid(value, expected):
            raise ConfigError(f"{path}: [tool.sigdrift] {key} must be {_DESCRIBE[expected]}")
        if key == "skip-modules":
            value = config.skip_modules + list(value)
        if key == "select":
            if not value:
                raise ConfigError(f"{path}: [tool.sigdrift] select is empty (leave it out for the default codes)")
            value = [code.upper() for code in value]
        setattr(config, key.replace("-", "_"), value)
    bad = sorted(kind for kind in config.directives.values() if kind not in KNOWN_KINDS)
    if bad:
        raise ConfigError(
            f"{path}: [tool.sigdrift] directives: unknown kind(s) {', '.join(bad)} "
            f"(choose from {', '.join(sorted(KNOWN_KINDS))})"
        )
    unknown = set(config.select) - set(ALL_CODES)
    if unknown:
        raise ConfigError(f"{path}: unknown codes in select: {', '.join(sorted(unknown))}")
    return config
