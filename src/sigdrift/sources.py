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


def skipper(root: Path, suffixes: Iterable[str]) -> Callable[[Path], bool]:
    """A test for files under ``root`` that are in a folder not searched.

    A folder named ``build`` is usually output, but SQLAlchemy's docs are in
    ``doc/build``. Output keeps its files in folders of its own (``html``,
    ``lib``), so a ``build`` with pages right in it is a docs folder."""
    suffixes = tuple(suffixes)
    builds: dict[Path, bool] = {}

    def skipped_folder(folder: Path) -> bool:
        if folder.name.startswith(".") or folder.name in SKIP_DIRS - {"build"}:
            return True
        if folder.name != "build":
            return False
        if folder not in builds:
            builds[folder] = not any(p.suffix in suffixes and p.is_file() for p in folder.iterdir())
        return builds[folder]

    def skipped(path: Path) -> bool:
        folder = root
        for part in path.relative_to(root).parts[:-1]:
            folder = folder / part
            if skipped_folder(folder):
                return True
        return False

    return skipped


def iter_doc_files(paths: list[Path], extra_suffixes: Iterable[str] = ()) -> list[Path]:
    """Expand folders into their .rst and .md files, plus files with
    ``extra_suffixes`` (read as RST, like Django's ``.txt``); files given
    directly are kept.

    Hidden folders, build output and dependency folders are not searched
    (see :func:`skipper`).
    """
    suffixes = [*SUFFIX_TYPES, *(s if s.startswith(".") else f".{s}" for s in extra_suffixes)]
    files: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        if path.is_dir():
            found = (p for suffix in dict.fromkeys(suffixes) for p in path.rglob(f"*{suffix}"))
            skipped = skipper(path, SUFFIX_TYPES)
            candidates = sorted(p for p in found if p.is_file() and not skipped(p))
        else:
            candidates = [path]
        for p in candidates:
            # Overlapping paths (docs/ and docs/api.rst) list a file once.
            resolved = p.resolve()
            if resolved not in seen:
                seen.add(resolved)
                files.append(p)
    return files
