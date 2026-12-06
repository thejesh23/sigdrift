"""Pull callable signatures out of hand-written Sphinx reStructuredText.

Only the Python domain directives that document something callable are read
(``function``, ``method``, ``class`` and friends). The parser tracks
``module`` / ``currentmodule`` and the class a nested ``method`` belongs to,
so each signature comes back with the dotted name needed to import it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# Directives whose arguments are call signatures we can check.
CALLABLE_DIRECTIVES = frozenset(
    {
        "function",
        "method",
        "class",
        "exception",
        "classmethod",
        "staticmethod",
        "coroutinefunction",
        "coroutinemethod",
        "awaitablefunction",
        "awaitablemethod",
        "abstractmethod",
    }
)
# Directives that open a scope for nested methods.
CLASS_DIRECTIVES = frozenset({"class", "exception"})
# autodoc directives that set the module or open a class scope for any
# hand-written directives nested inside them.
AUTO_CLASS_DIRECTIVES = frozenset({"autoclass", "autoexception"})
# Directives whose content is literal text (examples), never real directives.
LITERAL_DIRECTIVES = frozenset(
    {
        "code-block", "code", "sourcecode", "parsed-literal", "doctest", "testcode",
        "testoutput", "testsetup", "testcleanup", "ipython", "jupyter-execute",
        "productionlist", "math", "raw", "csv-table", "graphviz", "mermaid", "prompt",
    }
)

_DIRECTIVE = re.compile(r"^(?P<indent>\s*)\.\.\s+(?:py:)?(?P<name>[a-z][a-z-]*)::\s*(?P<arg>.*)$")
_OPTION = re.compile(r"^\s*:[\w-]+:")
# An RST comment (Sphinx never renders it) placed just above a directive:
#   .. sigdrift: ignore                  -> skip the whole signature
#   .. sigdrift: ignore urlstring, parts -> skip only these parameters
_IGNORE = re.compile(r"^\s*\.\.\s+sigdrift:\s*ignore\b(?P<params>.*)$")

#: Marker in DocSignature.ignored meaning "every parameter".
IGNORE_ALL = "*"


@dataclass(frozen=True)
class DocSignature:
    """One documented signature, e.g. ``urlsplit(urlstring, scheme='')``."""

    path: Path
    line: int
    directive: str
    module: str | None
    #: Dotted name relative to ``module``, e.g. ``Path.match``.
    qualname: str
    #: Text between the outer parentheses, or None when no parentheses were written.
    params: str | None
    #: Parameters silenced by a ``.. sigdrift: ignore`` comment; IGNORE_ALL for all.
    ignored: frozenset[str] = frozenset()

    @property
    def fullname(self) -> str:
        """The name Sphinx registers: module plus qualname, as Sphinx joins them.

        A dotted name whose prefix is a submodule of the current module is
        already complete (``asyncio.subprocess.Process`` under ``asyncio``);
        otherwise the module is prefixed (``datetime.now`` under ``datetime``
        is ``datetime.datetime.now``, the class's method).
        """
        if not self.module:
            return self.qualname
        prefix = self.qualname.rpartition(".")[0]
        if prefix.startswith(self.module + "."):
            return self.qualname
        return f"{self.module}.{self.qualname}"


def _split_signature(text: str) -> tuple[str, str | None] | None:
    """Split ``name(params) -> ret`` into ``(name, params)``."""
    text = text.strip()
    match = re.match(r"^(?P<name>[A-Za-z_][\w.]*)\s*(?P<rest>.*)$", text)
    if not match:
        return None
    name, rest = match["name"], match["rest"].strip()
    if not rest:
        return name, None
    if not rest.startswith("("):
        return None
    depth = 0
    quote: str | None = None
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote and rest[i - 1] != "\\":
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return name, rest[1:i]
    return None  # unbalanced parentheses


def _directive_arguments(lines: list[str], start: int, first: str) -> list[tuple[int, str]]:
    """Collect the signature lines of a directive starting at ``lines[start]``.

    Sphinx treats each following indented, non-option line as another
    signature, and a trailing backslash as a line continuation.
    """
    sigs: list[tuple[int, str]] = []
    current, current_line = first, start + 1
    i = start + 1
    while True:
        if current.rstrip().endswith("\\") and i < len(lines):
            current = current.rstrip()[:-1] + " " + lines[i].strip()
            i += 1
            continue
        if current.strip():
            sigs.append((current_line, current.strip()))
        if i >= len(lines):
            break
        nxt = lines[i]
        if not nxt.strip() or _OPTION.match(nxt) or not nxt[:1].isspace():
            break
        current, current_line = nxt, i + 1
        i += 1
    return sigs


def parse_rst(
    path: Path, text: str | None = None, *, module: str | None = None, line_offset: int = 0
) -> list[DocSignature]:
    """Return every callable signature documented in one ``.rst`` file.

    ``module`` and ``line_offset`` let a caller parse an RST fragment embedded
    in another file (a MyST ``{eval-rst}`` block) with that file's context.
    """
    if text is None:
        text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    # Stack of (indent, class qualname, module override) for nested directives.
    scopes: list[tuple[int, str, str | None]] = []
    found: list[DocSignature] = []
    # Set by a `.. sigdrift: ignore` comment; applies to the next directive only.
    pending_ignore: frozenset[str] = frozenset()
    # Indent of the line that opened a literal block (``Example::`` or a
    # code-block); more-indented lines after it are example text.
    literal_indent: int | None = None

    for idx, line in enumerate(lines):
        line_indent = len(line) - len(line.lstrip())
        if literal_indent is not None:
            if not line.strip() or line_indent > literal_indent:
                continue
            literal_indent = None
        ignore = _IGNORE.match(line)
        if ignore:
            names = [n for n in re.split(r"[\s,]+", ignore["params"]) if n]
            pending_ignore = frozenset(names or [IGNORE_ALL])
            continue
        match = _DIRECTIVE.match(line)
        if not match:
            if line.strip():
                pending_ignore = frozenset()
                # A paragraph ending in "::" introduces a literal block.
                if line.rstrip().endswith("::") and not line.lstrip().startswith(".."):
                    literal_indent = line_indent
            continue
        ignored, pending_ignore = pending_ignore, frozenset()
        indent = len(match["indent"].expandtabs())
        name, arg = match["name"], match["arg"]
        while scopes and scopes[-1][0] >= indent:
            scopes.pop()

        if name in ("module", "currentmodule", "automodule"):
            arg = arg.strip()
            module = None if arg in ("", "None") else arg
            scopes.clear()
            continue
        if name in LITERAL_DIRECTIVES:
            literal_indent = indent
            continue
        if name in AUTO_CLASS_DIRECTIVES:
            split = _split_signature(arg)
            if split is not None:
                target = split[0]
                # A dotted target (scrapy.Request) is fully qualified: its own
                # module, then the class.
                owner, _, cls = target.rpartition(".")
                scopes.append((indent, cls, owner or None))
            continue
        if name not in CALLABLE_DIRECTIVES:
            continue

        class_name = None
        sig_module = scopes[-1][2] or module if scopes else module
        for lineno, sig in _directive_arguments(lines, idx, arg):
            split = _split_signature(sig)
            if split is None:
                continue
            qualname, params = split
            if scopes and "." not in qualname:
                qualname = f"{scopes[-1][1]}.{qualname}"
            class_name = class_name or qualname
            found.append(
                DocSignature(path, lineno + line_offset, name, sig_module, qualname, params, ignored)
            )

        if name in CLASS_DIRECTIVES and class_name:
            scopes.append((indent, class_name, scopes[-1][2] if scopes else None))
    return found


def iter_rst_files(paths: list[Path]) -> list[Path]:
    """Expand directories into their ``.rst`` files, sorted for stable output."""
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(path.rglob("*.rst")))
        else:
            files.append(path)
    return files
