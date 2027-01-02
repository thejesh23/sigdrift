"""Parse the parameter list of a documented signature.

Docs write signatures loosely: CPython still uses the old bracket notation
``foo(a[, b[, c]])`` for optional arguments, defaults can contain commas
and brackets, and ``...`` stands for "more of the same". This module turns
that text into a list of :class:`DocParam` with the kind each parameter has
*as the reader sees it*.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass


class Kind(enum.Enum):
    POSITIONAL_ONLY = "positional-only"
    POSITIONAL_OR_KEYWORD = "positional-or-keyword"
    VAR_POSITIONAL = "var-positional"
    KEYWORD_ONLY = "keyword-only"
    VAR_KEYWORD = "var-keyword"


@dataclass(frozen=True)
class DocParam:
    name: str
    kind: Kind
    #: Written inside the old ``[...]`` optional-argument brackets.
    bracketed: bool = False

    @property
    def keyword_passable(self) -> bool:
        """Would a reader believe ``f(name=...)`` works?"""
        return self.kind in (Kind.POSITIONAL_OR_KEYWORD, Kind.KEYWORD_ONLY)


#: Values the docs may show in place of a parameter.
CONSTANTS = frozenset({"None", "True", "False"})


class ParseError(ValueError):
    pass


def _in_lambda_params(default: str) -> bool:
    """True inside ``lambda a, b`` before its ``:``, where commas aren't separators."""
    default = default.lstrip()
    return re.match(r"lambda\b", default) is not None and ":" not in default


def _split_params(text: str) -> list[tuple[str, bool]]:
    """Split on top-level commas; return (raw param, inside brackets) pairs.

    A ``[`` is a bracket-notation marker unless it starts or sits inside a
    default value (``x=[]``, ``x=[1, 2]``) or an annotation
    (``x: dict[str, int]``); ``a: int[, b]`` is still the old notation.
    """
    out: list[tuple[str, bool]] = []
    cur: list[str] = []
    cur_bracketed: bool | None = None  # bracket level when the name began
    level = 0  # bracket-notation nesting
    depth = 0  # nesting inside a default value
    quote: str | None = None
    escaped = False  # the previous character in a string was a backslash
    in_default = False
    in_annotation = False
    default_text: list[str] = []

    def flush() -> None:
        nonlocal cur, cur_bracketed, in_default, in_annotation, default_text
        raw = "".join(cur).strip()
        if raw:
            out.append((raw, bool(cur_bracketed)))
        cur, cur_bracketed, in_default, in_annotation, default_text = [], None, False, False, []

    skip_to = 0  # past a tuple parameter, taken whole
    closing = _closing(text)
    for i, ch in enumerate(text):
        if i < skip_to:
            continue
        if ch == "(" and not quote and not in_default and not in_annotation and cur_bracketed is None:
            end = closing.get(i)
            if end:
                # ``(host, port)``, as Python 2 could unpack a tuple: one parameter.
                cur_bracketed = level > 0
                cur.append(text[i:end])
                skip_to = end
                continue
        if quote:
            cur.append(ch)
            if in_default:
                default_text.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif in_default and ch in "([{" and (depth or ch != "[" or not "".join(default_text).strip()):
            depth += 1
        elif in_annotation and ch in "([{" and (depth or ch != "[" or not text[i + 1 :].lstrip().startswith(",")):
            depth += 1
        elif (in_default or in_annotation) and ch in ")]}" and depth:
            depth -= 1
        elif ch == ":" and not depth and not in_default and not in_annotation:
            in_annotation = True
        elif ch == "[":
            level += 1
            continue
        elif ch == "]":
            level = max(level - 1, 0)
            continue
        elif ch == "," and not depth and not _in_lambda_params("".join(default_text)):
            flush()
            continue
        elif ch == "=" and not depth and not in_default:
            in_default = True
            in_annotation = False
            cur.append(ch)
            continue

        if cur_bracketed is None and not ch.isspace():
            cur_bracketed = level > 0
        cur.append(ch)
        if in_default:
            default_text.append(ch)
    if quote or depth:
        raise ParseError(f"unbalanced signature: {text!r}")
    flush()
    return out


def _closing(text: str) -> dict[int, int]:
    """For each parenthesis that is closed, the index after the one that closes it."""
    open_at: list[int] = []
    closed: dict[int, int] = {}
    for i, ch in enumerate(text):
        if ch == "(":
            open_at.append(i)
        elif ch == ")" and open_at:
            closed[open_at.pop()] = i + 1
    return closed


def parse_params(text: str) -> list[DocParam]:
    """Parse ``a, b=1, /, *args, c, **kw`` into DocParams.

    Entries that are not plain parameters (``...``, prose) are skipped.
    """
    if "\x00" in text:  # rst.UNCLOSED: the signature has no closing parenthesis
        raise ParseError(f"no closing parenthesis: {text.rstrip(chr(0))!r}")
    params: list[DocParam] = []
    keyword_only = False
    after_dots = False
    for raw, bracketed in _split_params(text):
        # RST source often escapes stars: ``\*args``, ``\*\*kwargs``.
        raw = raw.replace("\\*", "*")
        if raw in ("...", "…"):
            after_dots = after_dots or not bracketed  # ``[value1, ...]`` is a list
            continue
        if raw == "/":
            params = [
                DocParam(p.name, Kind.POSITIONAL_ONLY, p.bracketed)
                if p.kind is Kind.POSITIONAL_OR_KEYWORD
                else p
                for p in params
            ]
            continue
        if raw == "*":
            keyword_only = True
            continue
        if raw.startswith("**"):
            name, kind = raw[2:], Kind.VAR_KEYWORD
        elif raw.startswith("*"):
            name, kind = raw[1:], Kind.VAR_POSITIONAL
            keyword_only = True
        else:
            name = raw
            # ``Regular(..., circular=True)``: what the dots leave out may hold
            # the ``*``, so nothing says that this one has a position.
            by_name = keyword_only or (after_dots and "=" in raw)
            kind = Kind.KEYWORD_ONLY if by_name else Kind.POSITIONAL_OR_KEYWORD
            if raw.startswith("(") and raw.endswith(")"):
                # A tuple keeps its place, like a constant (below).
                params.append(DocParam(raw, Kind.POSITIONAL_ONLY, bracketed))
                continue
        name = name.split("=", 1)[0].split(":", 1)[0].strip()
        # RST also needs a backslash after a name's last underscore: ``class\_``.
        name = name.replace("\\_", "_")
        if not name.isidentifier():
            continue  # prose such as "iterable1, iterable2, ..." variants
        if name in CONSTANTS:
            # ``f(None, key)``: a value, which no parameter can be named. It
            # keeps its place, so that ``key`` is still the second one.
            kind = Kind.POSITIONAL_ONLY
        params.append(DocParam(name, kind, bracketed))
    return params
