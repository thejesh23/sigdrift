"""Find the fenced blocks of a Markdown page where MyST finds them.

MyST parses a page with markdown-it-py. Whether a line opens a fence depends
on every block around it and before it: a fence in a block quote or in a
list item is one, a fence inside an HTML block or an indented code block is
not, and a line of a paragraph can be either, depending on what the line
could start. No pattern on the line itself says which.

So this module is markdown-it's block parser again: the same rules, tried in
the same order, each a port of the function of the same name in
markdown-it-py 4.4 and mdit-py-plugins 0.8 (which MyST 5 uses), with MyST's
own rules among them and its ``colon_fence``, ``deflist`` and ``fieldlist``
extensions switched on. Where the original builds tokens this only moves on,
and it keeps what sigdrift reads: the fences, and what decides whose a field
is and whether MyST shows a footnote (the field lists and the headings at
the top of the page, the footnote definitions and the targets).

The names of the state and of its fields follow the original (``bMarks`` is
``b_marks``), so that the two can be read side by side.
"""

from __future__ import annotations

import html.entities
import re
from typing import NamedTuple

#: markdown-it reads nothing nested deeper than this (its ``maxNesting``).
MAX_NESTING = 20
#: The most characters the label of a link definition can have.
MAX_LABEL_LENGTH = 999


class Fence(NamedTuple):
    """A fenced block: ``` or ~~~, or the ::: of MyST's colon fences."""

    line: int  # index of the opening line
    end: int  # index of the first line after the block
    char: str  # "`", "~" or ":"
    info: str  # the text after the opening marker
    content: list[str]  # the lines inside, without the fence's indent
    footnote: int  # the footnote definition the fence is in, or 0
    level: int  # how many blocks the fence is nested in: 0 at the top of the page


class Field(NamedTuple):
    """One item of a field list (``:name: body``) at the top of the page."""

    line: int
    name: str


class Heading(NamedTuple):
    """A heading at the top of the page (``# Title``, or text over a line of
    ``=`` or ``-``). In the content of an object directive MyST starts a
    section of the document at one, and what follows is in that section,
    not in the directive."""

    line: int


class Footnote(NamedTuple):
    """A footnote definition (``[^label]: text``). MyST shows only the first
    one with a given label, and nothing of the others."""

    number: int  # what the fences inside refer to (from 1)
    parent: int  # the footnote definition this one is in, or 0
    label: str


class Target(NamedTuple):
    """A MyST target, ``(name)=``: a footnote with the same label is not shown."""

    name: str
    footnote: int


Block = Fence | Field | Heading | Footnote | Target

# The characters markdown-it trims from a line of text (its MD_TRIM_CHARS).
_MD_TRIM = "\t\n\x0b\x0c\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
_TABLE_ALIGN = re.compile(r"^:?-+:?$")

# The tags that start an HTML block of CommonMark's sixth kind.
_HTML_BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|"
    "fieldset|figcaption|figure|footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|legend|li|"
    "link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|"
    "thead|title|tr|track|ul"
)
# The white space a tag may have inside: not all that `\s` takes. A no-break
# space or a form feed in a tag makes it text (it did not up to markdown-it-py 4.3).
_TAG_SPACE = r"[ \t\n\r]"
_ATTRIBUTE = (
    "(?:" + _TAG_SPACE + "+[a-zA-Z_:][a-zA-Z0-9:._-]*"
    "(?:" + _TAG_SPACE + "*=" + _TAG_SPACE + r"""*(?:[^"'=<>`\x00-\x20]+|'[^']*'|"[^"]*"))?)"""
)
_OPEN_TAG = r"<[A-Za-z][A-Za-z0-9\-]*" + _ATTRIBUTE + "*" + _TAG_SPACE + r"*\/?>"
_CLOSE_TAG = r"<\/[A-Za-z][A-Za-z0-9\-]*" + _TAG_SPACE + "*>"
# How each kind of HTML block starts and ends, and whether it can interrupt
# a paragraph. The last two end at a blank line.
_HTML_SEQUENCES: list[tuple[re.Pattern[str], re.Pattern[str] | None, bool]] = [
    (
        re.compile(r"^<(?a:(script|pre|style|textarea))(?=(\s|>|$))", re.IGNORECASE),
        re.compile(r"<\/(?a:(script|pre|style|textarea))>", re.IGNORECASE),
        True,
    ),
    (re.compile(r"^<!--"), re.compile(r"-->"), True),
    (re.compile(r"^<\?"), re.compile(r"\?>"), True),
    (re.compile(r"^<![A-Za-z]"), re.compile(r">"), True),
    (re.compile(r"^<!\[CDATA\["), re.compile(r"\]\]>"), True),
    (re.compile(r"^</?(?a:(" + _HTML_BLOCK_NAMES + r"))(?=(\s|/?>|$))", re.IGNORECASE), None, True),
    (re.compile(r"^(?:" + _OPEN_TAG + "|" + _CLOSE_TAG + r")\s*$"), None, False),
]
# A link that markdown-it refuses, which makes its definition plain text.
_BAD_LINK = re.compile(r"^(vbscript|javascript|file|data):")
_GOOD_DATA_LINK = re.compile(r"^data:image\/(gif|png|jpeg|webp);")
# What markdown-it puts back in a link before it looks at it: a character
# after a backslash, and one written as an entity (`&colon;`, `&#58;`).
_ESCAPE_OR_ENTITY = re.compile(
    r"""\\([!"#$%&'()*+,\-.\/:;<=>?@[\\\]^_`{|}~])|&([a-z#][a-z0-9]{1,31});""", re.IGNORECASE
)
_ENTITIES = {name.rstrip(";"): chars for name, chars in html.entities.html5.items()}
_ENTITY_NUMBER = re.compile(r"#([0-9]{1,8})|#x([a-f0-9]{1,8})", re.IGNORECASE)


def _unescape(match: re.Match[str]) -> str:
    if match[1]:
        return match[1]
    name = match[2]
    if name in _ENTITIES:
        return _ENTITIES[name]
    number = _ENTITY_NUMBER.fullmatch(name)
    if number:
        code = int(number[1], 10) if number[1] else int(number[2], 16)
        refused = (
            0xD800 <= code <= 0xDFFF or 0xFDD0 <= code <= 0xFDEF or code & 0xFFFF in (0xFFFE, 0xFFFF)
            or code <= 0x08 or code == 0x0B or 0x0E <= code <= 0x1F or 0x7F <= code <= 0x9F or code > 0x10FFFF
        )
        if not refused:
            return chr(code)
    return match[0]


class _State:
    """markdown-it's ``StateBlock``, with each line kept as its own string
    (ending in a newline, so that a position past the text still has a
    character). Positions are counted from the start of the line."""

    def __init__(self, text: str) -> None:
        if "\r" in text:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        if "\0" in text:
            text = text.replace("\0", "\ufffd")
        pieces = text.split("\n")
        # The last line, if no newline ends it: -1 if one does.
        self.unended_line = len(pieces) - 1
        if not pieces[-1].strip(" \t"):
            pieces.pop()  # the end of the last line, or spaces after it: not a line
            self.unended_line = -1
        self.text = [piece + "\n" for piece in pieces]
        self.b_marks = [0] * len(pieces)  # where the line begins, after the markers of what it is in
        self.e_marks = [len(piece) for piece in pieces]  # where it ends
        # How many characters of indent follow b_marks, and how many columns
        # they are: a tab goes on to the next column that is a multiple of 4.
        self.t_shift = [len(piece) - len(piece.lstrip(" \t")) for piece in pieces]
        self.s_count = self.t_shift.copy()
        for line, shift in enumerate(self.t_shift):
            if shift and "\t" in pieces[line][:shift]:
                offset = 0
                for char in pieces[line][:shift]:
                    offset += 4 - offset % 4 if char == "\t" else 1
                self.s_count[line] = offset
        # One more line, empty, that the rules may look at past the last one.
        self.text.append("\n")
        self.b_marks.append(0)
        self.e_marks.append(0)
        self.t_shift.append(0)
        self.s_count.append(0)
        self.bs_count = [0] * len(self.text)  # the column b_marks is in, for tabs
        self.line_max = len(pieces)
        self.blk_indent = 0  # the indent a line needs to belong to the block being read
        self.line = 0
        self.dd_indent = -1  # the indent of the definition being read, if any
        self.list_indent = -1  # the indent of the list being read, if any
        self.level = 0
        self.footnote = 0
        self.footnotes = 0
        self.out: list[Block] = []
        #: Whether the page has a line that markdown-it itself reads wrongly
        #: (see _fieldlist): tools/compare_blocks.py leaves such pages out.
        self.misread_by_markdown_it = False

    def is_empty(self, line: int) -> bool:
        return self.b_marks[line] + self.t_shift[line] >= self.e_marks[line]

    def is_code_block(self, line: int) -> bool:
        return self.s_count[line] - self.blk_indent >= 4

    def first(self, line: int) -> str:
        """The first character of the line's own text (a newline if it has none)."""
        return self.text[line][self.b_marks[line] + self.t_shift[line]]

    def get_lines(self, begin: int, end: int, indent: int) -> list[str]:
        """The lines from ``begin`` to ``end`` without their first ``indent``
        columns of white space."""
        out = []
        for line in range(begin, end):
            text = self.text[line]
            first = start = self.b_marks[line]
            last = self.e_marks[line]
            line_indent = 0
            while first < last and line_indent < indent:
                char = text[first]
                if char == " ":
                    line_indent += 1
                elif char == "\t":
                    line_indent += 4 - (line_indent + self.bs_count[line]) % 4
                elif first - start < self.t_shift[line]:
                    line_indent += 1
                else:
                    break
                first += 1
            if line_indent > indent:
                out.append(" " * (line_indent - indent) + text[first:last])  # part of a tab
            else:
                out.append(text[first:last])
        return out

    # ------------------------------------------------------------ the loop
    def tokenize(self, start_line: int, end_line: int) -> None:
        """Read the blocks from ``start_line`` up to ``end_line``, or up to a
        line that is indented less than the block being read."""
        b_marks, e_marks, t_shift, s_count, text = self.b_marks, self.e_marks, self.t_shift, self.s_count, self.text
        line = start_line
        while line < end_line:
            while line < self.line_max and b_marks[line] + t_shift[line] >= e_marks[line]:
                line += 1
            self.line = line
            if line >= end_line:
                break
            if s_count[line] < self.blk_indent:
                break
            if self.level >= MAX_NESTING:
                self.line = end_line
                break
            string = text[line]
            char = string[b_marks[line] + t_shift[line]]
            if line == 0 and _front_matter(self, line, end_line, False):
                pass
            elif "|" in string and _table(self, line, end_line, False):
                pass
            elif s_count[line] - self.blk_indent >= 4:
                _code(self, line, end_line, False)
            else:
                for rule in _RULES.get(char) or (_AFTER_SPACE if char.isspace() else _ANY_LINE):
                    if rule(self, line, end_line, False):
                        break
            if self.line <= line:
                self.line = line + 1  # every rule moves on; this is for safety only
            line = self.line
            if line < end_line and b_marks[line] + t_shift[line] >= e_marks[line]:
                line += 1
                self.line = line

    def terminated(self, line: int, end_line: int, rules: dict[str, tuple], in_paragraph: bool = False) -> bool:
        """Whether a block that could go on in ``line`` ends there, because
        the line starts one of ``rules``: those that may interrupt it."""
        string = self.text[line]
        char = string[self.b_marks[line] + self.t_shift[line]]
        if rules is not _ENDS_LIST:
            if rules is not _ENDS_QUOTE and "|" in string and _table(self, line, end_line, True):
                return True
            if char in "~:" and self.dd_indent >= 0 and _deflist(self, line, end_line, True):
                return True
        for rule in rules.get(char) or (_ENDS_AFTER_SPACE if char.isspace() else ()):
            if rule is _list:
                if _list(self, line, end_line, True, in_paragraph):
                    return True
            elif rule(self, line, end_line, True):
                return True
        return False

    def skip_spaces(self, line: int, pos: int) -> int:
        text = self.text[line]
        while text[pos] in " \t":
            pos += 1
        return pos

    def skip_chars(self, line: int, pos: int, char: str) -> int:
        text = self.text[line]
        while text[pos] == char:
            pos += 1
        return pos


# ---------------------------------------------------------------- the rules
# Each takes the state, the line to start on, the line to stop before, and
# ``silent``: whether only to say if the rule would start here. It returns
# whether it did, with ``state.line`` on the first line after the block.
def _front_matter(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    # As in the original, this looks at the first character of the page, not
    # of the line, and counts the line's first character as a dash.
    if start_line != 0 or st.text[0][0] != "-":
        return False
    text = st.text[0]
    start = st.b_marks[0] + st.t_shift[0]
    pos = start + 1
    while text[pos] == "-":
        pos += 1
    marker_count = pos - start
    if marker_count < 3:
        return False
    if silent:
        return True
    next_line = start_line
    auto_closed = False
    while True:
        next_line += 1
        if next_line >= end_line:
            return False
        text = st.text[next_line]
        start = st.b_marks[next_line] + st.t_shift[next_line]
        maximum = st.e_marks[next_line]
        if st.s_count[next_line] == 0 and text.startswith("...", start) and st.skip_spaces(next_line, start + 3) >= maximum:
            auto_closed = True
            break
        if start < maximum and st.s_count[next_line] < st.blk_indent:
            break
        if text[start] != "-":
            continue
        if st.is_code_block(next_line):
            continue
        pos = start + 1
        while pos < maximum and text[pos] == "-":
            pos += 1
        if pos - start < marker_count:
            continue
        if st.skip_spaces(next_line, pos) < maximum:
            continue
        auto_closed = True
        break
    st.line = next_line + (1 if auto_closed else 0)
    return True


def _table_columns(string: str) -> int:
    """How many cells a row of a table has: it is split at each ``|`` with
    no backslash before it, and an empty first or last cell does not count."""
    cells = 1
    first_empty = last_empty = False
    last_pos = 0
    escaped = False
    current = False  # whether the cell so far has text from before an escaped pipe
    for pos, char in enumerate(string):
        if char == "|":
            if not escaped:
                if cells == 1:
                    first_empty = not current and pos == last_pos
                cells += 1
                current = False
                last_pos = pos + 1
            else:
                current = current or pos - 1 > last_pos
                last_pos = pos
        escaped = char == "\\"
    last_empty = not current and last_pos == len(string)
    if cells == 1:
        return 0 if last_empty else 1
    return cells - first_empty - last_empty


def _table(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    if start_line + 2 > end_line:
        return False
    next_line = start_line + 1
    if st.s_count[next_line] < st.blk_indent:
        return False
    if st.is_code_block(next_line):
        return False
    text = st.text[next_line]
    pos = st.b_marks[next_line] + st.t_shift[next_line]
    maximum = st.e_marks[next_line]
    if pos >= maximum:
        return False
    first = text[pos]
    if first not in "|-:":
        return False
    if pos + 1 >= maximum:
        return False
    second = text[pos + 1]
    if second not in "|-: \t":
        return False
    if first == "-" and second in " \t":
        return False
    delimiters = text[pos:maximum]
    if delimiters.strip("|-: \t"):
        return False
    columns = delimiters.split("|")
    aligns = 0
    for i, column in enumerate(columns):
        column = column.strip(_MD_TRIM)
        if not column:
            if i == 0 or i == len(columns) - 1:
                continue
            return False
        if not _TABLE_ALIGN.search(column):
            return False
        aligns += 1
    header = st.text[start_line][st.b_marks[start_line] + st.t_shift[start_line] : st.e_marks[start_line]]
    header = header.strip(_MD_TRIM)
    if "|" not in header:
        return False
    if st.is_code_block(start_line):
        return False
    column_count = _table_columns(header)
    if column_count == 0 or column_count != aligns:
        return False
    if silent:
        return True
    autocompleted = 0
    next_line = start_line + 2
    while next_line < end_line:
        if st.s_count[next_line] < st.blk_indent:
            break
        if st.terminated(next_line, end_line, _ENDS_QUOTE):
            break
        row = st.text[next_line][st.b_marks[next_line] + st.t_shift[next_line] : st.e_marks[next_line]]
        row = row.strip(_MD_TRIM)
        if not row:
            break
        if st.is_code_block(next_line):
            break
        autocompleted += column_count - _table_columns(row)
        if autocompleted > 0x10000:
            break
        next_line += 1
    st.line = next_line
    return True


def _code(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    if not st.is_code_block(start_line):
        return False
    last = next_line = start_line + 1
    while next_line < end_line:
        if st.is_empty(next_line):
            next_line += 1
            continue
        if st.is_code_block(next_line):
            next_line += 1
            last = next_line
            continue
        break
    st.line = last
    return True


def _fence(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    text = st.text[start_line]
    pos = st.b_marks[start_line] + st.t_shift[start_line]
    maximum = st.e_marks[start_line]
    if st.is_code_block(start_line):
        return False
    if pos + 3 > maximum:
        return False
    marker = text[pos]
    if marker not in "~`:":
        return False
    mem = pos
    pos = st.skip_chars(start_line, pos, marker)
    length = pos - mem
    if length < 3:
        return False
    info = text[pos:maximum]
    if marker == "`" and "`" in info:
        return False
    if silent:
        return True
    b_marks, e_marks, t_shift, s_count, blk_indent = st.b_marks, st.e_marks, st.t_shift, st.s_count, st.blk_indent
    next_line = start_line
    have_end_marker = False
    while True:
        next_line += 1
        if next_line >= end_line:
            break
        pos = mem = b_marks[next_line] + t_shift[next_line]
        maximum = e_marks[next_line]
        if pos < maximum and s_count[next_line] < blk_indent:
            break  # the block the fence is in ends here
        text = st.text[next_line]
        if text[pos] != marker:
            continue  # an empty line too: the character there is its newline
        if s_count[next_line] - blk_indent >= 4:
            continue
        pos = st.skip_chars(next_line, pos, marker)
        if pos - mem < length:
            continue
        if st.skip_spaces(next_line, pos) < maximum:
            continue
        have_end_marker = True
        break
    st.line = next_line + (1 if have_end_marker else 0)
    content = st.get_lines(start_line + 1, next_line, s_count[start_line])
    if next_line - 1 == st.unended_line and content and not content[-1]:
        # The page's last line, with no newline after it, and empty once the
        # markers of a quote are off it (`>`): the fence goes on over it, as
        # over any empty line, but markdown-it has no line of content for it.
        content.pop()
    st.out.append(Fence(start_line, st.line, marker, info, content, st.footnote, st.level))
    return True


def _line_comment(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    if st.is_code_block(start_line):
        return False
    if st.first(start_line) != "%":
        return False
    if silent:
        return True
    next_line = start_line + 1
    while next_line < end_line and st.first(next_line) == "%":
        next_line += 1
    st.line = next_line
    return True


def _quote_marker(st: _State, line: int, pos: int) -> bool:
    """Take the ``>`` before ``pos`` and the space after it off the line.
    Returns whether nothing is left of it."""
    text = st.text[line]
    maximum = st.e_marks[line]
    initial = offset = st.s_count[line] + 1
    adjust_tab = False
    space_after_marker = True
    if text[pos] == " ":
        pos += 1
        initial += 1
        offset += 1
    elif text[pos] == "\t":
        if (st.bs_count[line] + offset) % 4 == 3:
            pos += 1
            initial += 1
            offset += 1
        else:
            adjust_tab = True
    else:
        space_after_marker = False
    st.b_marks[line] = pos
    while pos < maximum:
        char = text[pos]
        if char == "\t":
            offset += 4 - (offset + st.bs_count[line] + adjust_tab) % 4
        elif char == " ":
            offset += 1
        else:
            break
        pos += 1
    st.bs_count[line] = st.s_count[line] + 1 + space_after_marker
    st.s_count[line] = offset - initial
    st.t_shift[line] = pos - st.b_marks[line]
    return pos >= maximum


def _blockquote(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    b_marks, e_marks, t_shift, s_count, bs_count = st.b_marks, st.e_marks, st.t_shift, st.s_count, st.bs_count
    old_line_max = st.line_max
    pos = b_marks[start_line] + t_shift[start_line]
    if st.is_code_block(start_line):
        return False
    if st.text[start_line][pos] != ">":
        return False
    if silent:
        return True
    # What the lines of the quote were, to put back when it has been read.
    old = [(b_marks[start_line], t_shift[start_line], s_count[start_line], bs_count[start_line])]
    last_line_empty = _quote_marker(st, start_line, pos + 1)
    next_line = start_line + 1
    while next_line < end_line:
        is_outdented = s_count[next_line] < st.blk_indent
        pos = b_marks[next_line] + t_shift[next_line]
        if pos >= e_marks[next_line]:
            break
        if st.text[next_line][pos] == ">" and not is_outdented:
            old.append((b_marks[next_line], t_shift[next_line], s_count[next_line], bs_count[next_line]))
            last_line_empty = _quote_marker(st, next_line, pos + 1)
            next_line += 1
            continue
        if last_line_empty:
            break
        old.append((b_marks[next_line], t_shift[next_line], s_count[next_line], bs_count[next_line]))
        if st.terminated(next_line, end_line, _ENDS_QUOTE):
            # The quote ends: a paragraph in it must not run on into this line.
            st.line_max = next_line
            if st.blk_indent != 0:
                s_count[next_line] -= st.blk_indent
            else:
                old.pop()
            break
        # A line with no marker goes on with the paragraph the quote ends with.
        s_count[next_line] = -1
        next_line += 1
    old_indent = st.blk_indent
    st.blk_indent = 0
    st.level += 1
    st.tokenize(start_line, next_line)
    st.level -= 1
    st.line_max = old_line_max
    for line, marks in enumerate(old, start_line):
        b_marks[line], t_shift[line], s_count[line], bs_count[line] = marks
    st.blk_indent = old_indent
    return True


def _block_break(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    if st.is_code_block(start_line):
        return False
    text = st.text[start_line]
    pos = st.b_marks[start_line] + st.t_shift[start_line]
    if text[pos] != "+":
        return False
    count = 0
    while text[pos] in "+ \t":
        count += text[pos] == "+"
        pos += 1
    if count < 3:
        return False
    if silent:
        return True
    st.line = start_line + 1
    return True


def _target(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    if st.is_code_block(start_line):
        return False
    text = st.text[start_line][st.b_marks[start_line] + st.t_shift[start_line] : st.e_marks[start_line]].strip()
    if not text.startswith("(") or not text.endswith(")=") or not text[1:-2]:
        return False
    if silent:
        return True
    st.line = start_line + 1
    st.out.append(Target(text[1:-2], st.footnote))
    return True


def _hr(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    text = st.text[start_line]
    pos = st.b_marks[start_line] + st.t_shift[start_line]
    maximum = st.e_marks[start_line]
    if st.is_code_block(start_line):
        return False
    marker = text[pos]
    if marker not in "*-_":
        return False
    rest = text[pos:maximum]
    if rest.strip(marker + " \t") or rest.count(marker) < 3:
        return False
    if silent:
        return True
    st.line = start_line + 1
    return True


def _skip_bullet_list_marker(st: _State, line: int) -> int:
    text = st.text[line]
    pos = st.b_marks[line] + st.t_shift[line]
    if text[pos] not in "*-+":
        return -1
    pos += 1
    if pos < st.e_marks[line] and text[pos] not in " \t":
        return -1
    return pos


def _skip_ordered_list_marker(st: _State, line: int) -> int:
    text = st.text[line]
    start = pos = st.b_marks[line] + st.t_shift[line]
    maximum = st.e_marks[line]
    if pos + 1 >= maximum:
        return -1
    if not "0" <= text[pos] <= "9":
        return -1
    pos += 1
    while True:
        if pos >= maximum:
            return -1
        char = text[pos]
        pos += 1
        if "0" <= char <= "9":
            if pos - start >= 10:
                return -1
            continue
        if char in ").":
            break
        return -1
    if pos < maximum and text[pos] not in " \t":
        return -1
    return pos


def _list(st: _State, start_line: int, end_line: int, silent: bool, in_paragraph: bool = False) -> bool:
    b_marks, e_marks, t_shift, s_count = st.b_marks, st.e_marks, st.t_shift, st.s_count
    if st.is_code_block(start_line):
        return False
    # A marker indented as much as the text of the list item around it, or
    # more, but less than this block: it is text of a paragraph there.
    if st.list_indent >= 0 and s_count[start_line] - st.list_indent >= 4 and s_count[start_line] < st.blk_indent:
        return False
    # A list can interrupt a paragraph only with a first item that has text,
    # and a numbered one only if it starts at 1.
    is_terminating_paragraph = silent and in_paragraph and s_count[start_line] >= st.blk_indent
    pos_after_marker = _skip_ordered_list_marker(st, start_line)
    if pos_after_marker >= 0:
        is_ordered = True
        start = b_marks[start_line] + t_shift[start_line]
        if is_terminating_paragraph and int(st.text[start_line][start : pos_after_marker - 1]) != 1:
            return False
    else:
        pos_after_marker = _skip_bullet_list_marker(st, start_line)
        if pos_after_marker < 0:
            return False
        is_ordered = False
    if is_terminating_paragraph and st.skip_spaces(start_line, pos_after_marker) >= e_marks[start_line]:
        return False
    marker_char = st.text[start_line][pos_after_marker - 1]
    if silent:
        return True
    next_line = start_line
    st.level += 1
    while next_line < end_line:
        text = st.text[next_line]
        pos = pos_after_marker
        maximum = e_marks[next_line]
        initial = offset = s_count[next_line] + pos_after_marker - (b_marks[start_line] + t_shift[start_line])
        while pos < maximum:
            char = text[pos]
            if char == "\t":
                offset += 4 - (offset + st.bs_count[next_line]) % 4
            elif char == " ":
                offset += 1
            else:
                break
            pos += 1
        content_start = pos
        # The item's text starts in the column after the marker and its
        # spaces; after five spaces or more, in the column after one.
        indent_after_marker = 1 if content_start >= maximum else offset - initial
        if indent_after_marker > 4:
            indent_after_marker = 1
        old_t_shift = t_shift[start_line]
        old_s_count = s_count[start_line]
        old_list_indent = st.list_indent
        st.list_indent = st.blk_indent
        st.blk_indent = initial + indent_after_marker
        t_shift[start_line] = content_start - b_marks[start_line]
        s_count[start_line] = offset
        st.level += 1
        if content_start >= maximum and st.is_empty(start_line + 1):
            st.line = min(st.line + 2, end_line)  # an item with no text, then a blank line
        else:
            st.tokenize(start_line, end_line)
        st.level -= 1
        st.blk_indent = st.list_indent
        st.list_indent = old_list_indent
        t_shift[start_line] = old_t_shift
        s_count[start_line] = old_s_count
        next_line = start_line = st.line
        if next_line >= end_line:
            break
        if s_count[next_line] < st.blk_indent:
            break
        if st.is_code_block(start_line):
            break
        if st.terminated(next_line, end_line, _ENDS_LIST):
            break
        if is_ordered:
            pos_after_marker = _skip_ordered_list_marker(st, next_line)
        else:
            pos_after_marker = _skip_bullet_list_marker(st, next_line)
        if pos_after_marker < 0:
            break
        if marker_char != st.text[next_line][pos_after_marker - 1]:
            break
    st.level -= 1
    st.line = next_line
    return True


def _footnote_def(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    if st.is_code_block(start_line):
        return False
    text = st.text[start_line]
    start = st.b_marks[start_line] + st.t_shift[start_line]
    maximum = st.e_marks[start_line]
    if start + 4 > maximum:
        return False
    if text[start] != "[" or text[start + 1] != "^":
        return False
    pos = start + 2
    while pos < maximum:
        if text[pos] == " ":
            return False
        if text[pos] == "]":
            break
        pos += 1
    if pos == start + 2:
        return False  # no label
    pos += 1
    if pos >= maximum or text[pos] != ":":
        return False
    if silent:
        return True
    pos += 1
    old = (st.b_marks[start_line], st.t_shift[start_line], st.s_count[start_line])
    pos_after_colon = pos
    initial = offset = st.s_count[start_line] + pos - (st.b_marks[start_line] + st.t_shift[start_line])
    while pos < maximum:
        char = text[pos]
        if char == "\t":
            offset += 4 - offset % 4
        elif char == " ":
            offset += 1
        else:
            break
        pos += 1
    st.t_shift[start_line] = pos - pos_after_colon
    st.s_count[start_line] = offset - initial
    st.b_marks[start_line] = pos_after_colon
    st.blk_indent += 4
    if st.s_count[start_line] < st.blk_indent:
        st.s_count[start_line] += st.blk_indent
    old_footnote = st.footnote
    st.footnotes += 1
    st.footnote = st.footnotes
    st.out.append(Footnote(st.footnote, old_footnote, text[start + 2 : pos_after_colon - 2]))
    st.level += 1
    st.tokenize(start_line, end_line)
    st.level -= 1
    st.footnote = old_footnote
    st.blk_indent -= 4
    st.b_marks[start_line], st.t_shift[start_line], st.s_count[start_line] = old
    return True


class _Title(NamedTuple):
    ok: bool  # the title is complete
    can_continue: bool  # it may go on in the next line
    pos: int  # if complete: the position after it
    marker: str  # the character that ends it
    has_text: bool


def _link_title(string: list[str], start: int, maximum: int, previous: _Title | None) -> _Title:
    """The title of a link definition from ``start``, or more of the one in
    ``previous`` (markdown-it's ``parseLinkTitle``)."""
    pos = start
    if previous is not None:
        marker, has_text = previous.marker, previous.has_text
    else:
        if pos >= maximum or string[pos] not in "\"'(":
            return _Title(False, False, 0, "", False)
        marker = ")" if string[pos] == "(" else string[pos]
        has_text = False
        start += 1
        pos += 1
    while pos < maximum:
        char = string[pos]
        if char == marker:
            return _Title(True, False, pos + 1, marker, has_text or pos > start)
        if char == "(" and marker == ")":
            return _Title(False, False, 0, marker, has_text)
        if char == "\\" and pos + 1 < maximum:
            pos += 1
        pos += 1
    return _Title(False, True, 0, marker, has_text or pos > start)


def _next_reference_line(st: _State, next_line: int) -> str | None:
    """The next line of a link definition, or None if it ends before it."""
    end_line = st.line_max
    if next_line >= end_line or st.is_empty(next_line):
        return None
    if not st.is_code_block(next_line) and st.s_count[next_line] >= 0 and st.terminated(next_line, end_line, _ENDS_PARAGRAPH):
        return None
    return st.text[next_line][st.b_marks[next_line] + st.t_shift[next_line] :]


def _reference(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    """A link definition, ``[label]: destination "title"``, over one line or
    several. What matters here is only whether these lines are one: if they
    are not, they start a paragraph, which the next line can go on with."""
    pos = st.b_marks[start_line] + st.t_shift[start_line]
    next_line = start_line + 1
    if st.is_code_block(start_line):
        return False
    if st.text[start_line][pos] != "[":
        return False
    # The characters of the definition so far: a list, so that taking one
    # more line costs no more than the line.
    string = list(st.text[start_line][pos:])
    maximum = len(string)

    def more() -> None:
        nonlocal maximum, next_line
        line = _next_reference_line(st, next_line)
        if line is not None:
            string.extend(line)
            maximum = len(string)
            next_line += 1

    label_end = -1
    pos = 1
    # The string starts with the `[`: a label of the most characters ends
    # with the `]` at MAX_LABEL_LENGTH + 1.
    while pos < maximum and pos <= MAX_LABEL_LENGTH + 1:
        char = string[pos]
        if char == "[":
            return False
        if char == "]":
            label_end = pos
            break
        if char == "\n":
            more()
        elif char == "\\":
            pos += 1
            if pos < maximum and string[pos] == "\n":
                more()
        pos += 1
    if label_end < 0 or label_end + 1 >= maximum or string[label_end + 1] != ":":
        return False
    pos = label_end + 2
    while pos < maximum:
        char = string[pos]
        if char == "\n":
            more()
        elif char not in " \t":
            break
        pos += 1
    # The destination: <...> on one line, or text with no space in it and
    # with its parentheses in pairs.
    start = pos
    if pos < maximum and string[pos] == "<":
        pos += 1
        while True:
            if pos >= maximum or string[pos] in "\n<":
                return False
            if string[pos] == ">":
                break
            pos += 2 if string[pos] == "\\" and pos + 1 < maximum else 1
        destination = "".join(string[start + 1 : pos])
        pos += 1
    else:
        level = 0
        while pos < maximum:
            char = string[pos]
            if char <= " " or char == "\x7f":
                break
            if char == "\\" and pos + 1 < maximum:
                if string[pos + 1] == " ":
                    break
                pos += 2
                continue
            if char == "(":
                level += 1
                if level > 32:
                    return False
            if char == ")":
                if level == 0:
                    break
                level -= 1
            pos += 1
        if start == pos or level != 0:
            return False
        destination = "".join(string[start:pos])
    link = _ESCAPE_OR_ENTITY.sub(_unescape, destination).strip().lower()
    if _BAD_LINK.search(link) and not _GOOD_DATA_LINK.search(link):
        return False
    destination_end, destination_end_line = pos, next_line
    while pos < maximum:
        char = string[pos]
        if char == "\n":
            more()
        elif char not in " \t":
            break
        pos += 1
    # The title, in quotes or parentheses, which may go on over several
    # lines. A space or a new line has to come before it.
    title_start = pos
    title = _link_title(string, pos, maximum, None)
    while title.can_continue:
        before = maximum
        more()
        if maximum == before:
            break
        pos = before
        title = _link_title(string, pos, maximum, title)
    has_title = False
    if pos < maximum and title_start != destination_end and title.ok:
        has_title = title.has_text
        pos = title.pos
    else:
        pos = destination_end
        next_line = destination_end_line
    while pos < maximum and string[pos] in " \t":
        pos += 1
    if pos < maximum and string[pos] != "\n" and has_title:
        # Text after the title: the definition may still end before the title.
        pos = destination_end
        next_line = destination_end_line
        while pos < maximum and string[pos] in " \t":
            pos += 1
    if pos < maximum and string[pos] != "\n":
        return False
    if not "".join(string[1:label_end]).strip(_MD_TRIM):
        return False
    if silent:
        return True
    st.line = next_line
    return True


def _html_block(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    pos = st.b_marks[start_line] + st.t_shift[start_line]
    if st.is_code_block(start_line):
        return False
    if st.text[start_line][pos] != "<":
        return False
    line_text = st.text[start_line][pos : st.e_marks[start_line]]
    for starts, ends, interrupts in _HTML_SEQUENCES:
        if starts.search(line_text):
            break
    else:
        return False
    if silent:
        return interrupts
    next_line = start_line + 1
    if ends is None:
        # Up to a blank line, or to the end of the block this one is in.
        while next_line < end_line and st.s_count[next_line] >= st.blk_indent and not st.is_empty(next_line):
            next_line += 1
    elif not ends.search(line_text):
        # Up to the line with the end of the tag, or of the comment.
        while next_line < end_line:
            if st.s_count[next_line] < st.blk_indent and not st.is_empty(next_line):
                break
            line_text = st.text[next_line][st.b_marks[next_line] + st.t_shift[next_line] : st.e_marks[next_line]]
            next_line += 1
            if ends.search(line_text):
                break
    st.line = next_line
    return True


def _heading(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    text = st.text[start_line]
    pos = st.b_marks[start_line] + st.t_shift[start_line]
    if st.is_code_block(start_line):
        return False
    if text[pos] != "#":
        return False
    end = st.skip_chars(start_line, pos, "#")
    if end - pos > 6 or text[end] not in " \t\n":
        return False
    if silent:
        return True
    st.line = start_line + 1
    if st.level == 0:
        st.out.append(Heading(start_line))
    return True


def _lheading(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    """A heading that is a paragraph with a line of ``=`` or ``-`` under it."""
    if st.is_code_block(start_line):
        return False
    next_line = start_line + 1
    found = False
    while next_line < end_line and not st.is_empty(next_line):
        if st.s_count[next_line] - st.blk_indent > 3:
            next_line += 1
            continue
        if st.s_count[next_line] >= st.blk_indent:
            text = st.text[next_line]
            pos = st.b_marks[next_line] + st.t_shift[next_line]
            marker = text[pos]
            if marker in "-=":
                pos = st.skip_chars(next_line, pos, marker)
                if st.skip_spaces(next_line, pos) >= st.e_marks[next_line]:
                    found = True
                    break
        if st.s_count[next_line] < 0:
            next_line += 1
            continue
        if st.terminated(next_line, end_line, _ENDS_PARAGRAPH, True):
            break
        next_line += 1
    if not found:
        return False
    st.line = next_line + 1
    if st.level == 0:
        st.out.append(Heading(start_line))
    return True


def _definition_marker(st: _State, line: int) -> int:
    """The position after the ``:`` or ``~`` that starts a definition, or -1."""
    text = st.text[line]
    start = st.b_marks[line] + st.t_shift[line]
    maximum = st.e_marks[line]
    if start >= maximum:
        return -1
    if text[start] not in "~:":
        return -1
    start += 1
    pos = st.skip_spaces(line, start)
    if start == pos or pos >= maximum:
        return -1
    return start


def _deflist(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    """A definition list: a line with a term, then lines that start with
    ``: `` or ``~ ``, each a definition."""
    if st.is_code_block(start_line):
        return False
    if silent:
        # Only a new definition can interrupt a paragraph, in a definition,
        # and only with its marker to the left of the block the paragraph
        # is in: one indented as far as that block's lines (two columns
        # past the marker, for the definition itself) goes on with it.
        if st.dd_indent < 0:
            return False
        return _definition_marker(st, start_line) >= 0 and st.s_count[start_line] < st.blk_indent
    next_line = start_line + 1
    if next_line >= end_line:
        return False
    if st.is_empty(next_line):
        next_line += 1
        if next_line >= end_line:
            return False
    if st.s_count[next_line] < st.blk_indent:
        return False
    content_start = _definition_marker(st, next_line)
    if content_start < 0:
        return False
    st.level += 1
    dd_line = next_line
    while True:
        end_of_list = False
        while True:
            text = st.text[dd_line]
            pos = content_start
            maximum = st.e_marks[dd_line]
            offset = st.s_count[dd_line] + content_start - (st.b_marks[dd_line] + st.t_shift[dd_line])
            while pos < maximum:
                if text[pos] == "\t":
                    offset += 4 - offset % 4
                elif text[pos] == " ":
                    offset += 1
                else:
                    break
                pos += 1
            content_start = pos
            old = (st.dd_indent, st.blk_indent, st.t_shift[dd_line], st.s_count[dd_line])
            st.blk_indent = st.dd_indent = st.s_count[dd_line] + 2
            st.t_shift[dd_line] = content_start - st.b_marks[dd_line]
            st.s_count[dd_line] = offset
            st.level += 1
            st.tokenize(dd_line, end_line)
            st.level -= 1
            st.dd_indent, st.blk_indent, st.t_shift[dd_line], st.s_count[dd_line] = old
            next_line = st.line
            if next_line >= end_line or st.s_count[next_line] < st.blk_indent:
                end_of_list = True
                break
            content_start = _definition_marker(st, next_line)
            if content_start < 0:
                break
            dd_line = next_line
        if end_of_list:
            break
        # The next term, and the first definition under it.
        dt_line = next_line
        if st.is_empty(dt_line) or st.s_count[dt_line] < st.blk_indent:
            break
        dd_line = dt_line + 1
        if dd_line >= end_line:
            break
        if st.is_empty(dd_line):
            dd_line += 1
        if dd_line >= end_line or st.s_count[dd_line] < st.blk_indent:
            break
        content_start = _definition_marker(st, dd_line)
        if content_start < 0:
            break
    st.level -= 1
    st.line = next_line
    return True


def _field_marker(st: _State, line: int) -> tuple[int, str]:
    """The position after ``:name:`` at the start of the line, and the name
    as it is written. A colon after a backslash is part of the name."""
    text = st.text[line]
    start = pos = st.b_marks[line] + st.t_shift[line]
    maximum = st.e_marks[line]
    if pos + 2 >= maximum:
        return -1, ""
    if text[pos] != ":":
        return -1, ""
    pos += 1
    while pos < maximum:
        char = text[pos]
        if char == ":":
            name = text[start + 1 : pos]
            if name.strip():
                return pos + 1, name
            break
        pos += 2 if char == "\\" else 1  # a backslash, and what it escapes
    return -1, ""


def _fieldlist(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    b_marks, e_marks, t_shift, s_count = st.b_marks, st.e_marks, st.t_shift, st.s_count
    if st.is_code_block(start_line):
        return False
    pos_after_name, name = _field_marker(st, start_line)
    if pos_after_name < 0:
        return False
    if silent:
        return True
    at_top = st.level == 0
    st.level += 1
    next_line = start_line
    while next_line < end_line:
        if at_top:
            st.out.append(Field(start_line, name))
        text = st.text[next_line]
        pos = pos_after_name
        maximum = e_marks[next_line]
        first_line_body_indent = s_count[next_line] + pos_after_name - (b_marks[start_line] + t_shift[start_line])
        while pos < maximum:
            char = text[pos]
            if char == "\t":
                first_line_body_indent += 4 - (first_line_body_indent + st.bs_count[next_line]) % 4
            elif char == " ":
                first_line_body_indent += 1
            else:
                break
            pos += 1
        content_start = pos
        # The body is indented as much as its least indented line below the
        # first, or as much as the text of the first line.
        block_indent = None
        line = start_line + 1
        while line < end_line:
            if b_marks[line] + t_shift[line] < e_marks[line]:
                if t_shift[line] <= st.blk_indent:
                    break
                block_indent = t_shift[line] if block_indent is None else min(block_indent, t_shift[line])
            line += 1
        has_first_line = content_start < maximum
        if block_indent is None:
            block_indent = first_line_body_indent if has_first_line else 2
        else:
            block_indent = min(block_indent, first_line_body_indent)
        old = (t_shift[start_line], s_count[start_line], st.blk_indent, text)
        diff = 0
        body_start = content_start
        if has_first_line and block_indent < first_line_body_indent:
            # The first line's text starts to the right of the body: what is
            # before it, part of the marker included, counts as spaces. (The
            # original counts columns as characters here, and so can go back
            # past the start of the line when there are tabs: no further.
            # Past the start of the page it reads characters from the end
            # of the page instead, which nothing here follows.)
            diff = first_line_body_indent - block_indent
            body_start = max(content_start - diff, 0)
            before, line = content_start - diff, start_line
            while before < 0 and line > 0:
                line -= 1
                before += len(st.text[line])
            if before < 0:
                st.misread_by_markdown_it = True
            st.text[start_line] = text[:body_start] + " " * (content_start - body_start) + text[content_start:]
        t_shift[start_line] = body_start - b_marks[start_line]
        s_count[start_line] = first_line_body_indent - diff
        st.blk_indent = block_indent
        st.level += 1
        st.tokenize(start_line, end_line)
        st.level -= 1
        t_shift[start_line], s_count[start_line], st.blk_indent, st.text[start_line] = old
        next_line = start_line = st.line
        if next_line >= end_line:
            break
        if s_count[next_line] < st.blk_indent:
            break
        if st.is_code_block(start_line):
            break
        pos_after_name, name = _field_marker(st, start_line)
        if pos_after_name < 0:
            break
    st.level -= 1
    st.line = next_line
    return True


def _paragraph(st: _State, start_line: int, end_line: int, silent: bool) -> bool:
    b_marks, e_marks, t_shift, s_count, blk_indent = st.b_marks, st.e_marks, st.t_shift, st.s_count, st.blk_indent
    next_line = start_line + 1
    end_line = st.line_max  # a paragraph may run on past the block it is in
    while next_line < end_line:
        if b_marks[next_line] + t_shift[next_line] >= e_marks[next_line]:
            break
        indent = s_count[next_line]
        # A line indented four columns or more, or one in a quote that has
        # no marker, goes on with the paragraph whatever it holds.
        if 0 <= indent <= blk_indent + 3 and st.terminated(next_line, end_line, _ENDS_PARAGRAPH, True):
            break
        next_line += 1
    st.line = next_line
    return True


# The rules that can start on a line, by its first character, in the order
# markdown-it tries them. (The front matter, a table and an indented code
# block, which no first character tells, are tried first, in tokenize.)
_ANY_LINE = (_lheading, _deflist, _paragraph)
_AFTER_SPACE = (_target, *_ANY_LINE)  # MyST strips any white space before a target
_RULES: dict[str, tuple] = {
    ":": (_fence, _lheading, _deflist, _fieldlist, _paragraph),
    "`": (_fence, *_ANY_LINE),
    "~": (_fence, *_ANY_LINE),
    "%": (_line_comment, *_ANY_LINE),
    ">": (_blockquote, *_ANY_LINE),
    "+": (_block_break, _list, *_ANY_LINE),
    "(": (_target, *_ANY_LINE),
    "*": (_hr, _list, *_ANY_LINE),
    "-": (_hr, _list, *_ANY_LINE),
    "_": (_hr, *_ANY_LINE),
    "[": (_footnote_def, _reference, *_ANY_LINE),
    "<": (_html_block, *_ANY_LINE),
    "#": (_heading, *_ANY_LINE),
    **{digit: (_list, *_ANY_LINE) for digit in "0123456789"},
}
# The rules that end a paragraph (or a link definition), a block quote and a
# list when a line with no marker of theirs starts one. A table and a new
# definition can too: see _State.terminated.
_ENDS_AFTER_SPACE = (_target,)
_ENDS_PARAGRAPH: dict[str, tuple] = {
    ":": (_fence, _fieldlist),
    "`": (_fence,),
    "~": (_fence,),
    "%": (_line_comment,),
    ">": (_blockquote,),
    "+": (_block_break, _list),
    "(": (_target,),
    "*": (_hr, _list),
    "-": (_hr, _list),
    "_": (_hr,),
    "[": (_footnote_def,),
    "<": (_html_block,),
    "#": (_heading,),
    **{digit: (_list,) for digit in "0123456789"},
}
_ENDS_QUOTE = {**_ENDS_PARAGRAPH, "[": ()}
_ENDS_LIST: dict[str, tuple] = {
    ":": (_fence,),
    "`": (_fence,),
    "~": (_fence,),
    "%": (_line_comment,),
    ">": (_blockquote,),
    "+": (_block_break,),
    "(": (_target,),
    "*": (_hr,),
    "-": (_hr,),
    "_": (_hr,),
}


def blocks(text: str) -> list[Block]:
    """The fences of a Markdown page, wherever they are nested, in the order
    they are written, with the footnote definitions and the targets that
    decide whether MyST shows a footnote, and the field lists and the
    headings at the top."""
    state = _State(text)
    state.tokenize(0, state.line_max)
    return state.out
