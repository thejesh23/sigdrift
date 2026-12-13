"""Find the cells of the tables written in reStructuredText.

docutils parses every cell of a grid table or a simple table as a small
page of its own, so a directive written in one is real::

    +----------------------------+--------+      ===========================  =====
    | .. function:: loads(data)  | text   |      .. function:: loads(data)    text
    +----------------------------+--------+      ===========================  =====

The two functions here take the lines of a page and the place where a table
starts, and return its cells as text, each with the line it starts on. They
follow docutils step by step (``Body.isolate_grid_table``,
``Body.isolate_simple_table`` and ``tableparser``, as of docutils 0.23), so
that a table docutils rejects has no cells here either, and one it accepts
is cut into the same cells.

Only cells that could hold a directive are returned: those with ``..`` in
them. Most tables have none, and are not cut into cells at all.
"""

from __future__ import annotations

import heapq
import re
import unicodedata

#: The top (and bottom) border of a grid table, and of a simple one.
GRID_TABLE_TOP = re.compile(r"\+-[-+]+-\+ *$")
SIMPLE_TABLE_TOP = re.compile(r"=+( +=+)+ *$")

_GRID_HEAD_SEPARATOR = re.compile(r"\+=[=+]+=\+ *$")
_SIMPLE_BORDER = re.compile(r"=+[ =]*$")
_SIMPLE_HEAD_SEPARATOR = re.compile(r"=[ =]*$")
_SIMPLE_SPAN = re.compile(r"-[ -]*$")
# docutils puts this after every character that is two columns wide, so that
# a position in the text is a column of the table.
_PAD = "\x00"

Cells = list[tuple[int, str]]


class _Malformed(Exception):
    """The table is one docutils reports as malformed and shows as text."""


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _may_hold_directive(cell: list[str]) -> bool:
    """Every directive starts with two dots, a nested table's cells included."""
    return any(".." in line for line in cell)


def _pad_wide(line: str) -> str:
    if line.isascii():
        return line
    return "".join(c + _PAD if unicodedata.east_asian_width(c) in "WF" else c for c in line)


def _without_combining(line: str) -> str:
    if line.isascii():
        return line
    return "".join(c for c in line if not unicodedata.combining(c))


def _cell_lines(rows: list[str], left: int, right: int) -> list[str]:
    """The text of ``rows`` between columns ``left`` and ``right``, without
    the margin the lines share (``StringList.get_2D_block``)."""
    out = []
    indent = right
    for line in rows:
        left_i, right_i = left, right
        if not line.isascii():
            # A combining character takes no column of its own.
            columns = [i for i, c in enumerate(line) if not unicodedata.combining(c)]
            left_i = columns[left] if left < len(columns) else left
            right_i = columns[right] if right < len(columns) else len(line)
        text = line[left_i:right_i].rstrip()
        out.append(text)
        if text:
            indent = min(indent, len(text) - len(text.lstrip()))
    if 0 < indent < right:
        out = [text[indent:] for text in out]
    return [text.replace(_PAD, "") for text in out]


# ------------------------------------------------------------- grid tables
def grid_table(lines: list[str], start: int, indent: int) -> tuple[int, Cells]:
    """The grid table whose top border is in ``lines[start]``, ``indent``
    columns in (after a list marker, if the table starts a list item): the
    index of the first line after it, and its cells that hold text, in the
    order docutils reads them, each as ``(index of its first line, text)``.
    No cells if docutils calls the table malformed."""
    # The block docutils takes: the lines up to a blank one, as long as they
    # start in the table's own column.
    end = start + 1
    while end < len(lines):
        line = lines[end].expandtabs()
        if not line.strip() or _indent(line) != indent:
            break
        end += 1
    if not any(".." in lines[i] for i in range(start + 1, end)):
        return end, []  # nothing in the block could be a directive
    block = [_pad_wide(lines[i].expandtabs()[indent:].strip()) for i in range(start, end)]
    for i, line in enumerate(block):
        if line[0] not in "+|":  # the table ends where its left edge does
            del block[i:]
            break
    if not GRID_TABLE_TOP.match(block[-1]):
        # The bottom border is the last line that looks like one, the first
        # three lines apart.
        for i in range(len(block) - 2, 1, -1):
            if GRID_TABLE_TOP.match(block[i]):
                del block[i + 1 :]
                break
        else:
            return start + len(block), []
    after = start + len(block)
    width = len(block[0])
    if any(len(_without_combining(line)) != width or line[-1] not in "+|" for line in block):
        return after, []  # the right edge is not straight
    try:
        cells = _grid_cells(block)
    except _Malformed:
        return after, []
    return after, [(start + top + 1, "\n".join(text)) for top, _, text in sorted(cells) if _may_hold_directive(text)]


def _grid_cells(block: list[str]) -> list[tuple[int, int, list[str]]]:
    """``GridTableParser``: every cell as ``(row of its top border, column
    of its left border, its lines)``."""
    block = list(block)
    head_separator = None
    for i, line in enumerate(block):
        if _GRID_HEAD_SEPARATOR.match(line):
            if head_separator:
                raise _Malformed("more than one head/body separator")
            head_separator = i
            block[i] = line.replace("=", "-")
    if head_separator in (0, len(block) - 1):
        raise _Malformed("the head/body separator is the first or the last line")
    grid = [_without_combining(line) for line in block]
    bottom, right = len(block) - 1, len(block[0]) - 1
    # Tracing a cell looks at its border, and a little further at each
    # corner on it: a few looks for every character of a real table. On
    # text made to look like corners everywhere it would look at every
    # character again and again, so past that many looks it is no table.
    budget = [20 * len(block) * len(block[0]) + 10_000]
    # How far down each column of text has been given to a cell.
    done = [-1] * len(block[0])
    cells = []
    # The corners where a cell may start, taken from the top down and from
    # the left (docutils sorts a list; a heap gives the same order).
    corners = [(0, 0)]
    while corners:
        top, left = heapq.heappop(corners)
        if top == bottom or left == right or top <= done[left]:
            continue
        found = _scan_cell(grid, top, left, bottom, right, budget)
        if found is None:
            continue
        cell_bottom, cell_right = found
        for column in range(left, cell_right):
            if done[column] != top - 1:
                raise _Malformed("cells overlap")
            done[column] = cell_bottom - 1
        cells.append((top, left, _cell_lines(block[top + 1 : cell_bottom], left + 1, cell_right)))
        heapq.heappush(corners, (top, cell_right))
        heapq.heappush(corners, (cell_bottom, left))
    if any(done[column] != bottom - 1 for column in range(right)):
        raise _Malformed("not every part of the table is in a cell")
    return cells


def _scan_cell(
    grid: list[str], top: int, left: int, bottom: int, right: int, budget: list[int]
) -> tuple[int, int] | None:
    """From the corner at ``(top, left)``, trace the border of the cell that
    starts there: right, down, left and back up. Returns the row of its
    bottom border and the column of its right border, or None. Every
    character looked at is taken off ``budget``."""
    line = grid[top]
    looks = 0
    try:
        for column in range(left + 1, right + 1):
            looks += 1
            if line[column] == "+":
                # Down the right edge, to a corner from which the bottom
                # border runs back to the left edge, and that edge back up.
                for row in range(top + 1, bottom + 1):
                    looks += 1
                    edge = grid[row][column]
                    if edge == "+":
                        below = grid[row]
                        if below[left] != "+":
                            continue
                        for i in range(column - 1, left, -1):
                            looks += 1
                            if below[i] not in "+-":
                                break
                        else:
                            for i in range(row - 1, top, -1):
                                looks += 1
                                if grid[i][left] not in "+|":
                                    break
                            else:
                                return row, column
                    elif edge != "|":
                        break
                if looks > budget[0]:
                    raise _Malformed("too much to trace")
            elif line[column] != "-":
                return None
        return None
    finally:
        budget[0] -= looks


# ----------------------------------------------------------- simple tables
def simple_table(lines: list[str], start: int, indent: int) -> tuple[int, Cells]:
    """As :func:`grid_table`, for the simple table whose top border is in
    ``lines[start]``. A table with no bottom border takes the rest of the
    block it is in with it, as it does in docutils."""
    def in_block(i: int) -> str | None:
        # A line of the block the table is in, without the block's indent:
        # None once a line starts left of the table, or the page ends.
        if i >= len(lines):
            return None
        line = lines[i].expandtabs()
        if line.strip() and _indent(line) < indent:
            return None
        return line[indent:].rstrip()

    block = [lines[start].expandtabs()[indent:].rstrip()]
    top_length = len(block[0])
    borders = 0
    last_border = None
    while True:
        line = in_block(start + len(block))
        if line is None:
            # No bottom border. What was a table so far is shown as text; with
            # no border at all, that is the rest of the block.
            return start + (last_border + 1 if borders else len(block)), []
        block.append(line)
        if not _SIMPLE_BORDER.match(line):
            continue
        if len(line) != top_length:
            return start + len(block), []  # a border that does not match the top one
        borders += 1
        last_border = len(block) - 1
        # The second border ends the table, and so does one before a blank line.
        if borders == 2 or not (in_block(start + len(block)) or "").strip():
            break
    after = start + last_border + 1
    if not any(".." in line for line in block):
        return after, []
    try:
        cells = _simple_cells([_pad_wide(line) for line in block])
    except _Malformed:
        return after, []
    return after, [(start + row, "\n".join(text)) for row, text in cells if _may_hold_directive(text)]


def _simple_cells(block: list[str]) -> list[tuple[int, list[str]]]:
    """``SimpleTableParser``: every cell as ``(row of its first line, its
    lines)``, in reading order."""
    block = list(block)
    # The top and bottom borders say where the columns are, as a span line does.
    block[0] = block[0].replace("=", "-")
    block[-1] = block[-1].replace("=", "-")
    head_separator = None
    for i, line in enumerate(block):
        if _SIMPLE_HEAD_SEPARATOR.match(line):
            if head_separator:
                raise _Malformed("more than one head/body separator")
            head_separator = i
            block[i] = line.replace("=", "-")
    columns = _span_columns(block[0])
    border_end = columns[-1][1]
    first_start, first_end = columns[0]
    cells: list[tuple[int, list[str]]] = []

    def read_row(rows: list[str], row: int, span: tuple[str, int] | None = None) -> None:
        if not rows and span is None:
            return
        if span is not None:
            spans = _span_columns(span[0])
            if spans[-1][1] != border_end:
                raise _Malformed("a column span is incomplete")
            spans[-1] = (spans[-1][0], columns[-1][1])  # the last column has no right edge
        else:
            spans = list(columns)
        _check_margins(rows, spans, columns)
        # Each span starts where a column does and ends where one does.
        i = 0
        for begin, end in spans:
            if i >= len(columns) or begin != columns[i][0]:
                raise _Malformed("a column span is not aligned")
            while end != columns[i][1]:
                i += 1
                if i >= len(columns):
                    raise _Malformed("a column span is not aligned")
            i += 1
        for begin, end in spans:
            cells.append((row, _cell_lines(rows, begin, end)))

    # A row is the lines from one with text in the first column to the next
    # such line, or to a span line.
    row_start = 1
    text_found = False
    for offset in range(1, len(block)):
        line = block[offset]
        if _SIMPLE_SPAN.match(line):
            read_row(block[row_start:offset], row_start, (line.rstrip(), offset))
            row_start = offset + 1
            text_found = False
        elif line[first_start:first_end].strip():
            if text_found and offset != row_start:
                read_row(block[row_start:offset], row_start)
            row_start = offset
            text_found = True
        elif not text_found:
            row_start = offset + 1
    return cells


def _span_columns(line: str) -> list[tuple[int, int]]:
    """Where the runs of ``-`` in a border or a span line begin and end."""
    columns = []
    end = 0
    while True:
        begin = line.find("-", end)
        if begin < 0:
            return columns
        end = line.find(" ", begin)
        if end < 0:
            end = len(line)
        columns.append((begin, end))


def _check_margins(rows: list[str], spans: list[tuple[int, int]], columns: list[tuple[int, int]]) -> None:
    """Text between two columns makes the table malformed. Text past the end
    of the last column is allowed, and widens that column."""
    rows = [_without_combining(line) for line in rows]
    last = len(spans) - 1
    for i, (begin, end) in enumerate(spans):
        for line in rows:
            if i == last:
                if line[end:].strip():
                    new_end = begin + len(line[begin:].rstrip())
                    main_begin, main_end = columns[-1]
                    spans[i] = (begin, max(main_end, new_end))
                    if new_end > main_end:
                        columns[-1] = (main_begin, new_end)
            elif line[end : spans[i + 1][0]].strip():
                raise _Malformed("text in a column margin")
