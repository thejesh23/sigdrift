"""Read ``[tool.sigdrift]`` from pyproject.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .check import ALL_CODES, DEFAULT_CODES, DEFAULT_SKIP_MODULES


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    paths: list[str] = field(default_factory=list)
    select: list[str] = field(default_factory=lambda: list(DEFAULT_CODES))
    #: fnmatch patterns over ``module.name`` or ``module.name:param``.
    ignore: list[str] = field(default_factory=list)
    include_brackets: bool = False
    skip_modules: list[str] = field(default_factory=lambda: list(DEFAULT_SKIP_MODULES))
    aliases: dict[str, str] = field(default_factory=dict)
    #: Baseline file of accepted findings, relative to the config file.
    baseline: str | None = None
    #: Module for docs pages that never declare one (no ``module`` directive).
    default_module: str | None = None
    #: Folder of the config file that was read (relative paths start here).
    root: Path = field(default_factory=Path)


_KEYS = {
    "paths": list,
    "select": list,
    "ignore": list,
    "include-brackets": bool,
    "skip-modules": list,
    "aliases": dict,
    "baseline": str,
    "default-module": str,
}


def load_config(path: Path | None) -> Config:
    """Load from ``path``, or from ./pyproject.toml when it exists."""
    config = Config()
    if path is None:
        path = Path("pyproject.toml")
        if not path.is_file():
            return config
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    table = data.get("tool", {}).get("sigdrift", {})
    config.root = path.parent
    for key, value in table.items():
        expected = _KEYS.get(key)
        if expected is None:
            raise ConfigError(f"{path}: unknown [tool.sigdrift] key {key!r}")
        if not isinstance(value, expected):
            raise ConfigError(f"{path}: [tool.sigdrift] {key} must be a {expected.__name__}")
        if key == "skip-modules":
            value = config.skip_modules + list(value)
        setattr(config, key.replace("-", "_"), value)
    unknown = set(config.select) - set(ALL_CODES)
    if unknown:
        raise ConfigError(f"{path}: unknown codes in select: {', '.join(sorted(unknown))}")
    return config
