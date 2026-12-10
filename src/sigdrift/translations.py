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
from pathlib import Path

from .check import Finding
from .params import parse_params
from .sources import SKIP_DIRS, SUFFIX_TYPES, iter_doc_files, parse_doc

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

    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            if current is not None and current.startswith("msgstr"):
                flush()
            if stripped.startswith("#,") and "fuzzy" in stripped:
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
                    names.update(p.name.lstrip("*") for p in parse_params(text))
            names.update(f.name for f in sig.fields)
    return {n for n in names if n and n.isidentifier()}


def source_files(rel: Path, source_root: Path) -> list[Path]:
    """The English source of a ``.po`` file: ``library/os.po`` translates
    ``library/os.rst`` (or ``.md``). With Sphinx's default
    ``gettext_compact``, ``library.po`` translates every page in ``library/``."""
    for suffix in SUFFIX_TYPES:
        candidate = source_root / rel.with_suffix(suffix)
        if candidate.is_file():
            return [candidate]
    folder = source_root / rel
    if folder.is_dir():
        return iter_doc_files([folder])
    return []


def _message_key(rel: Path, msgid: str) -> str:
    """A name for a finding that survives line changes: the page and the
    English text, so a baseline entry covers one message."""
    digest = hashlib.sha1(msgid.encode("utf-8")).hexdigest()[:8]
    return f"{rel.as_posix()}#{digest}"


def check_message(message: Message, names: set[str]) -> Iterator[tuple[str, set[str]]]:
    """Yield each parameter the English text emphasizes and a translation
    loses, with the names that translation emphasizes instead."""
    if message.fuzzy or not any(message.msgstrs):
        return
    english = emphasized(message.msgid) | emphasized(message.msgid_plural)
    wanted = english & names
    for translation in message.msgstrs:
        if not translation:
            continue
        lost = wanted - kept(translation)
        extra = emphasized(translation) - english
        for name in sorted(lost):
            yield name, extra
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


def iter_po_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(
        p
        for p in root.rglob("*.po")
        if not any(part.startswith(".") or part in SKIP_DIRS for part in p.relative_to(root).parts[:-1])
    )


def check_translations(po_root: Path, source_root: Path) -> TranslationReport:
    """Check every ``.po`` file under ``po_root`` against the English pages
    under ``source_root``, which has the same layout."""
    report = TranslationReport()
    base = po_root.parent if po_root.is_file() else po_root
    for po in iter_po_files(po_root):
        rel = po.relative_to(base).with_suffix("")
        sources = source_files(rel, source_root)
        names = parameter_names(sources)
        if not sources:
            report.unmatched.append(po)
            continue
        report.files += 1
        if not names:
            continue
        for message in parse_po(po.read_text(encoding="utf-8-sig")):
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
                else:
                    text = f"*{name}* (a parameter) is missing from the translation"
                    suggestion = None
                report.findings.append(
                    Finding(po, message.line, TRANSLATED, _message_key(rel, message.msgid), name, text, suggestion)
                )
    return report
