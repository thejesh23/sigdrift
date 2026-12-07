"""Choose a parser per file and find documentation files in folders."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

from .myst import parse_myst
from .rst import DocSignature, parse_rst

Parser = Callable[..., list[DocSignature]]

#: Parser per file type, as Sphinx's ``source_suffix`` names them.
PARSERS_BY_TYPE: dict[str, Parser] = {"restructuredtext": parse_rst, "markdown": parse_myst}
#: File suffixes searched for in folders, and the file type each one holds.
SUFFIX_TYPES = {".rst": "restructuredtext", ".md": "markdown"}
#: Folders never searched: build output, environments, dependencies.
SKIP_DIRS = frozenset({"_build", "build", "node_modules", "site-packages", "__pycache__"})


def parse_doc(path: Path, text: str | None = None, filetype: str | None = None) -> list[DocSignature]:
    """Parse one documentation file; unknown suffixes are read as RST."""
    filetype = filetype or SUFFIX_TYPES.get(path.suffix.lower(), "restructuredtext")
    parser = PARSERS_BY_TYPE.get(filetype)
    return parser(path, text) if parser else []


def _skipped(path: Path, root: Path) -> bool:
    parts = path.relative_to(root).parts[:-1]
    return any(part.startswith(".") or part in SKIP_DIRS for part in parts)


def iter_doc_files(paths: list[Path], extra_suffixes: Iterable[str] = ()) -> list[Path]:
    """Expand folders into their .rst and .md files, plus files with
    ``extra_suffixes`` (read as RST, like Django's ``.txt``); files given
    directly are kept.

    Hidden folders, build output and dependency folders are not searched.
    """
    suffixes = [*SUFFIX_TYPES, *(s if s.startswith(".") else f".{s}" for s in extra_suffixes)]
    files: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        if path.is_dir():
            found = (p for suffix in dict.fromkeys(suffixes) for p in path.rglob(f"*{suffix}"))
            candidates = sorted(p for p in found if p.is_file() and not _skipped(p, path))
        else:
            candidates = [path]
        for p in candidates:
            # Overlapping paths (docs/ and docs/api.rst) list a file once.
            resolved = p.resolve()
            if resolved not in seen:
                seen.add(resolved)
                files.append(p)
    return files
