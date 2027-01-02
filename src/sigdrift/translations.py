"""Check translations (gettext ``.po`` files) for parameter names that changed.

Sphinx docs name a parameter in running text as ``*name*``. A translation
must keep that name: ``*weights*`` translated to ``*poids*`` no longer
tells the reader which argument is meant, and ``*flag*`` for ``flags`` names
one that doesn't exist. Translation teams usually write this rule down
(python-docs-fr: parameter names are not translated and stay between
asterisks), but spell checkers and markup linters can't enforce it, because
they don't know which words are parameters.

sigdrift does: it reads the English source page each ``.po`` file
translates, takes the parameter names of its documented signatures and
``:param:`` fields, and reports a translated message (code SD005) whose
English text emphasizes one of them when the translation doesn't keep it,
either as ``*name*`` or as ``name`` in double backquotes.

Nothing is imported, so the documented package needn't be installed.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import Path

from .check import Finding
from .params import CONSTANTS, ParseError, parse_params
from .rst import source_lines
from .sources import SUFFIX_TYPES, iter_doc_files, parse_doc, skipper

#: A parameter name changed or dropped in a translation.
TRANSLATED = "SD005"

# *name*, not **bold**, not part of *args*-style text or a \* escape.
_EMPHASIS = re.compile(r"(?<![\w*\\])\*([^\W\d]\w*)\*(?![\w*])")
_LITERAL = re.compile(r"``(.+?)``")
_WORD = re.compile(r"[^\W\d]\w*")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


@dataclass
class Message:
    """One entry of a ``.po`` file."""

    msgid: str
    #: The translation, one per plural form.
    msgstrs: list[str]
    #: Line of the ``msgstr``, where a finding is reported.
    line: int
    fuzzy: bool = False
    msgid_plural: str = ""


def _unquote(line: str) -> str:
    text = line.strip()
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        raise ValueError(f"expected a quoted string: {line.strip()!r}")
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), text[1:-1])


def parse_po(text: str) -> list[Message]:
    """Parse the entries of a ``.po`` file; obsolete (``#~``) entries are skipped."""
    messages: list[Message] = []
    fuzzy = False
    fields: dict[str, str] = {}
    current: str | None = None
    msgstr_line = 0

    def flush() -> None:
        nonlocal fields, fuzzy, current
        if "msgid" in fields:
            forms = sorted(k for k in fields if k.startswith("msgstr"))
            messages.append(
                Message(
                    msgid=fields["msgid"],
                    msgstrs=[fields[k] for k in forms],
                    line=msgstr_line,
                    fuzzy=fuzzy,
                    msgid_plural=fields.get("msgid_plural", ""),
                )
            )
        fields, fuzzy, current = {}, False, None

    # gettext ends a line only at a newline: a string may hold a form feed or
    # a Unicode line separator.
    for number, line in enumerate(source_lines(text), 1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            if current is not None and current.startswith("msgstr"):
                flush()
            if stripped.startswith("#~"):
                fuzzy = False  # its flags belonged to the obsolete entry
            elif stripped.startswith("#,") and "fuzzy" in stripped:
                fuzzy = True
            continue
        if stripped.startswith('"'):
            if current is not None:
                fields[current] += _unquote(stripped)
            continue
        keyword, _, rest = stripped.partition(" ")
        if keyword in ("msgctxt", "msgid") and current is not None and current.startswith("msgstr"):
            flush()
        if keyword.startswith("msgstr") and not any(k.startswith("msgstr") for k in fields):
            msgstr_line = number
        current = keyword
        fields[keyword] = _unquote(rest)
    if current is not None:
        flush()
    return messages


def emphasized(text: str) -> set[str]:
    """Names written as ``*name*`` in RST text."""
    return set(_EMPHASIS.findall(text))


def kept(text: str) -> set[str]:
    """Names a translation keeps: emphasized, or inside double backquotes
    (``n``, ``n = 4``, ``self[key]``)."""
    return emphasized(text) | {w for literal in _LITERAL.findall(text) for w in _WORD.findall(literal)}


def parameter_names(paths: Iterable[Path]) -> set[str]:
    """Parameter names documented in these source files: signatures and fields."""
    names: set[str] = set()
    for path in paths:
        for sig in parse_doc(path):
            for text in (sig.params, *sig.overloads):
                if text:
                    try:
                        # Unclosed (rst.UNCLOSED), its names still count here.
                        names.update(p.name.lstrip("*") for p in parse_params(text.rstrip("\x00")) if p.name not in CONSTANTS)
                    except ParseError:
                        continue  # the docs check reports it as unparsable
            names.update(f.name for f in sig.fields)
    return {n for n in names if n and n.isidentifier()}


def source_files(rel: Path, source_root: Path) -> list[Path]:
    """The English source of a ``.po`` file: ``library/os.po`` translates
    ``library/os.rst`` (or ``.md``). With Sphinx's default
    ``gettext_compact``, ``library.po`` translates every page in ``library/``."""
    # rel has no suffix to replace: "os.path" is a page name, not os + ".path".
    for suffix in SUFFIX_TYPES:
        candidate = source_root / rel.parent / (rel.name + suffix)
        if candidate.is_file():
            return [candidate]
    folder = source_root / rel
    if folder.is_dir():
        return iter_doc_files([folder])
    return []


def _message_key(rel: Path, msgid: str) -> str:
    """A name for a finding that survives line changes: the page and the
    English text, so a baseline entry covers one message."""
    digest = hashlib.sha1(msgid.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]
    return f"{rel.as_posix()}#{digest}"


def check_message(message: Message, names: set[str]) -> Iterator[tuple[str, set[str]]]:
    """Yield each parameter the English text emphasizes and a translation
    loses, with the names that translation emphasizes instead (none when
    that is not clear)."""
    if message.fuzzy or not any(message.msgstrs):
        return
    english = emphasized(message.msgid) | emphasized(message.msgid_plural)
    wanted = english & names
    for translation in message.msgstrs:
        if not translation:
            continue
        lost = wanted - kept(translation)
        extra = emphasized(translation) - english
        # Another emphasized word may be translated too, rightly so ("the
        # *named* groups"): then only a word spelled like the name is for it.
        sure = len(english - kept(translation)) == 1
        for name in sorted(lost):
            yield name, extra if sure else set(get_close_matches(name, extra))
        if lost:
            return


@dataclass
class TranslationReport:
    findings: list[Finding] = field(default_factory=list)
    #: .po files checked against an English source.
    files: int = 0
    #: .po files with no English source found.
    unmatched: list[Path] = field(default_factory=list)
    #: Translated messages whose English text names a parameter.
    checked: int = 0
    #: Pages checked (``library/os``): baseline entries of other pages were
    #: not part of this run.
    pages: set[str] = field(default_factory=set)


def iter_po_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    skipped = skipper(root, [".po"])
    return sorted(p for p in root.rglob("*.po") if not skipped(p))


class TranslationError(ValueError):
    """A .po file that can't be read or parsed."""


def _page(path: Path) -> Path:
    """``library/os.path.po`` -> ``library/os.path``: only ``.po`` comes off."""
    return path.with_name(path.name[: -len(".po")] if path.name.endswith(".po") else path.name)


def _match_file(po: Path, source_root: Path) -> tuple[Path, list[Path]]:
    """For a single ``.po`` file, the page it translates: the longest ending
    of its path (``library/os.po``, then ``os.po``) with an English source."""
    parts = _page(po.resolve()).parts[1:]
    for start in range(len(parts)):
        rel = Path(*parts[start:])
        sources = source_files(rel, source_root)
        if sources:
            return rel, sources
    return _page(Path(po.name)), []


def read_po(path: Path) -> list[Message]:
    """Parse a ``.po`` file in the charset its header declares (UTF-8 by default)."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise TranslationError(f"{path}: {exc.strerror or exc}") from exc
    found = re.search(rb"charset=([A-Za-z0-9_.:-]+)", data[:4096])
    charset = found.group(1).decode("ascii") if found else "utf-8"
    if charset.upper() in ("CHARSET", "UTF-8", "UTF8"):  # CHARSET: an unfilled template
        charset = "utf-8-sig"
    try:
        text = data.decode(charset)
    except LookupError:
        raise TranslationError(f"{path}: unknown charset {charset!r}") from None
    except UnicodeError as exc:  # a few codecs raise it without a position
        where = f" (byte {exc.start})" if isinstance(exc, UnicodeDecodeError) else ""
        raise TranslationError(f"{path}: not valid {charset} text{where}") from None
    try:
        return parse_po(text)
    except ValueError as exc:
        raise TranslationError(f"{path}: {exc}") from None


def check_translations(po_paths: Path | Iterable[Path], source_root: Path) -> TranslationReport:
    """Check ``.po`` files against the English pages under ``source_root``.
    A folder of ``.po`` files has the same layout as ``source_root``; a single
    file is matched by the end of its path."""
    report = TranslationReport()
    roots = [po_paths] if isinstance(po_paths, Path) else list(po_paths)
    seen: set[Path] = set()
    for root in roots:
        if root.is_file():
            pairs = [(root, *_match_file(root, source_root))]
        else:
            pairs = []
            for po in iter_po_files(root):
                rel = _page(po.relative_to(root))
                pairs.append((po, rel, source_files(rel, source_root)))
        for po, rel, sources in pairs:
            if po.resolve() in seen:  # given twice: checked once
                continue
            seen.add(po.resolve())
            _check_po(report, po, rel, sources)
    return report


def _check_po(report: TranslationReport, po: Path, rel: Path, sources: list[Path]) -> None:
    if not sources:
        report.unmatched.append(po)
        return
    report.files += 1
    report.pages.add(rel.as_posix())
    messages = read_po(po)  # read even when the page has no parameters: a broken file is an error
    try:
        names = parameter_names(sources)
    except (OSError, UnicodeDecodeError) as exc:
        reason = "not UTF-8 text" if isinstance(exc, UnicodeDecodeError) else exc.strerror or str(exc)
        raise TranslationError(f"cannot read the English source of {po} ({reason})") from None
    if not names:
        return
    for message in messages:
        if message.fuzzy or not any(message.msgstrs):
            continue
        if not (emphasized(message.msgid) | emphasized(message.msgid_plural)) & names:
            continue
        report.checked += 1
        for name, extra in check_message(message, names):
            if len(extra) == 1:
                (other,) = extra
                text = (
                    f"*{name}* (a parameter) is *{other}* in the translation; "
                    "parameter names are kept as they are"
                )
                suggestion: str | None = other
            elif any(f"*{name}*" in t and name not in kept(t) for t in message.msgstrs):
                # Written, but docutils takes no ``*`` right next to a letter
                # for markup; where words have no spaces, "\\ " separates them.
                text = (
                    f"*{name}* (a parameter) touches the text next to it in the translation, "
                    "so its asterisks are shown; separate them with a space, or with a backslash and a space"
                )
                suggestion = None
            else:
                text = f"*{name}* (a parameter) is missing from the translation"
                suggestion = None
            report.findings.append(
                Finding(po, message.line, TRANSLATED, _message_key(rel, message.msgid), name, text, suggestion)
            )
