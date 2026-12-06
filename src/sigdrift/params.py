"""Parse the parameter list of a documented signature.

Docs write signatures loosely: CPython still uses the old bracket notation
``foo(a[, b[, c]])`` for optional arguments, defaults can contain commas
and brackets, and ``...`` stands for "more of the same". This module turns
that text into a list of :class:`DocParam` with the kind each parameter has
*as the reader sees it*.
"""

from __future__ import annotations

import enum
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


class ParseError(ValueError):
    pass


def _in_lambda_params(default: str) -> bool:
    """True inside ``lambda a, b`` before its ``:``, where commas aren't separators."""
    default = default.lstrip()
    return default.startswith("lambda") and ":" not in default


def _split_params(text: str) -> list[tuple[str, bool]]:
    """Split on top-level commas; return (raw param, inside brackets) pairs.

    A ``[`` is a bracket-notation marker unless it starts or sits inside a
    default value (``x=[]``, ``x=[1, 2]``).
    """
    out: list[tuple[str, bool]] = []
    cur: list[str] = []
    cur_bracketed: bool | None = None  # bracket level when the name began
    level = 0  # bracket-notation nesting
    depth = 0  # nesting inside a default value
    quote: str | None = None
    in_default = False
    default_text: list[str] = []

    def flush() -> None:
        nonlocal cur, cur_bracketed, in_default, default_text
        raw = "".join(cur).strip()
        if raw:
            out.append((raw, bool(cur_bracketed)))
        cur, cur_bracketed, in_default, default_text = [], None, False, []

    for i, ch in enumerate(text):
        if quote:
            cur.append(ch)
            if in_default:
                default_text.append(ch)
            if ch == quote and text[i - 1] != "\\":
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif in_default and ch in "([{" and (depth or ch != "[" or not "".join(default_text).strip()):
            depth += 1
        elif in_default and ch in ")]}" and depth:
            depth -= 1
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


def parse_params(text: str) -> list[DocParam]:
    """Parse ``a, b=1, /, *args, c, **kw`` into DocParams.

    Entries that are not plain parameters (``...``, prose) are skipped.
    """
    params: list[DocParam] = []
    keyword_only = False
    for raw, bracketed in _split_params(text):
        if raw in ("...", "…"):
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
            kind = Kind.KEYWORD_ONLY if keyword_only else Kind.POSITIONAL_OR_KEYWORD
        name = name.split("=", 1)[0].split(":", 1)[0].strip()
        if not name.isidentifier():
            continue  # prose such as "iterable1, iterable2, ..." variants
        params.append(DocParam(name, kind, bracketed))
    return params
