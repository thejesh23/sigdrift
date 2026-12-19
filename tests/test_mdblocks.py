"""The block reader against markdown-it: each page here was given to
markdown-it-py 4.4 as MyST 5.2 sets it up (tools/compare_blocks.py), and what
is expected is what it found. The tool does the same for random pages."""

from sigdrift.mdblocks import Fence, Field, Footnote, Heading, Target, blocks


def test_blocks_as_markdown_it_finds_them():
    cases = {
        # A fence in a block quote loses the quote's markers.
        '> ```{function} f(x)\n> body\n>   more\n> ```\n': [
            Fence(line=0, end=4, char='`', info='{function} f(x)', content=['body', '  more'], footnote=0, level=1),
        ],
        # A line with no marker ends a fence in a quote.
        '> ```{note}\n> in\nout\n> ```\n': [
            Fence(line=0, end=2, char='`', info='{note}', content=['in'], footnote=0, level=1),
            Fence(line=3, end=4, char='`', info='', content=[], footnote=0, level=1),
        ],
        # A fence in a quote ends with the quote.
        '> ```{note}\n> in\n\n```{function} f()\n```\n': [
            Fence(line=0, end=2, char='`', info='{note}', content=['in'], footnote=0, level=1),
            Fence(line=3, end=5, char='`', info='{function} f()', content=[], footnote=0, level=0),
        ],
        # The content of a fence in a list item starts in the item's column.
        '1.  ```{class} A\n    :module: m\n\n      indented\n   short\n    ```\n': [
            Fence(line=0, end=4, char='`', info='{class} A', content=[':module: m', '', '  indented'], footnote=0, level=2),
        ],
        # Five spaces after a list marker make code.
        '-     ```{function} f()\n      ```\n': [
        ],
        # A list item ends at a line that starts further left.
        '- item\n\n  ```{function} in_item()\n  ```\n ```{function} after()\n ```\n': [
            Fence(line=2, end=4, char='`', info='{function} in_item()', content=[], footnote=0, level=2),
            Fence(line=4, end=6, char='`', info='{function} after()', content=[], footnote=0, level=0),
        ],
        # A fence can interrupt a paragraph, a numbered item other than 1 cannot.
        'text\n```a\n```\ntext\n2. ```b\n   ```\ntext\n1. ```c\n   ```\n': [
            Fence(line=1, end=3, char='`', info='a', content=[], footnote=0, level=0),
            Fence(line=5, end=9, char='`', info='', content=['text', '1. ```c'], footnote=0, level=0),
        ],
        # An indented fence is code, after a paragraph it is text.
        '    ```a\n    ```\n\ntext\n    ```b\n': [
        ],
        # A tab is four columns.
        '\t```a\n\n-\t```b\n\t```\n': [
            Fence(line=2, end=4, char='`', info='b', content=[], footnote=0, level=2),
        ],
        # Part of a tab is kept as spaces.
        '  ```a\n\tx\n  ```\n': [
            Fence(line=0, end=3, char='`', info='a', content=['  x'], footnote=0, level=0),
        ],
        # A closing fence is as long as the opening one, with nothing after it.
        '````a\n```\n```` x\n`````  \n~~~b\n```\n~~~\n': [
            Fence(line=0, end=4, char='`', info='a', content=['```', '```` x'], footnote=0, level=0),
            Fence(line=4, end=7, char='~', info='b', content=['```'], footnote=0, level=0),
        ],
        # Backticks in the text after a backtick fence make it code in a line.
        '```a`b\n\n~~~a`b\n~~~\n\n:::a`b\n:::\n': [
            Fence(line=2, end=4, char='~', info='a`b', content=[], footnote=0, level=0),
            Fence(line=5, end=7, char=':', info='a`b', content=[], footnote=0, level=0),
        ],
        # An html comment hides fences up to its end.
        '<!--\n```a\n```\n\n```b\n```\n-->\n```c\n```\n': [
            Fence(line=7, end=9, char='`', info='c', content=[], footnote=0, level=0),
        ],
        # An html block ends at a blank line.
        '<div>\n```a\n```\n\n```b\n```\n': [
            Fence(line=4, end=6, char='`', info='b', content=[], footnote=0, level=0),
        ],
        # An inline tag starts a block, but not after text.
        '<span>\n```a\n```\n\ntext\n<span>\n```b\n```\n': [
            Fence(line=6, end=8, char='`', info='b', content=[], footnote=0, level=0),
        ],
        # In a tag only a space or a tab is white space: with a no-break space
        # or a form feed in it, it is text (a tag up to markdown-it-py 4.3).
        '<a\xa0b>\n```a\n```\n': [
            Fence(line=1, end=3, char='`', info='a', content=[], footnote=0, level=0),
        ],
        '<a b\xa0=\xa0c>\n```a\n```\n': [
            Fence(line=1, end=3, char='`', info='a', content=[], footnote=0, level=0),
        ],
        '</a\x0c>\n```a\n```\n': [
            Fence(line=1, end=3, char='`', info='a', content=[], footnote=0, level=0),
        ],
        # In a value without quotes, and after the tag, any space still goes.
        '<a b=\xa0c>\u3000\n```a\n```\n': [
        ],
        # A tag that starts a block by its name does, whatever follows the name.
        '<div\xa0b>\n```a\n```\n': [
        ],
        # A footnote holds what is indented four columns.
        '[^n]: text\n\n    ```a\n    ```\n\n  ```b\n  ```\n': [
            Footnote(number=1, parent=0, label='n'),
            Fence(line=2, end=4, char='`', info='a', content=[], footnote=1, level=1),
            Fence(line=5, end=7, char='`', info='b', content=[], footnote=0, level=0),
        ],
        # Footnotes in footnotes, and a target.
        '[^a]: x\n\n    [^b]: ```in_b\n        ```\n\n    (t)=\n\n(u)=\n```top\n```\n': [
            Footnote(number=1, parent=0, label='a'),
            Footnote(number=2, parent=1, label='b'),
            Fence(line=2, end=4, char='`', info='in_b', content=[], footnote=2, level=2),
            Target(name='t', footnote=1),
            Target(name='u', footnote=0),
            Fence(line=8, end=10, char='`', info='top', content=[], footnote=0, level=0),
        ],
        # A definition holds what is indented two columns.
        'Term\n: ```a\n  ```\n\n  ```b\n  ```\n\n```c\n```\n': [
            Fence(line=1, end=3, char='`', info='a', content=[], footnote=0, level=2),
            Fence(line=4, end=6, char='`', info='b', content=[], footnote=0, level=2),
            Fence(line=7, end=9, char='`', info='c', content=[], footnote=0, level=0),
        ],
        # A definition needs a term right above it.
        ': ```a\n  ```\n\nTerm\n\n\n: ```b\n  ```\n': [
            Fence(line=1, end=8, char='`', info='', content=['', 'Term', '', '', ': ```b'], footnote=0, level=0),
        ],
        # In a definition, a line with a marker that is indented as far as
        # the definition's lines, two columns, goes on with the paragraph of
        # a quote there, and so does the line after it (the marker ended the
        # quote up to mdit-py-plugins 0.7, and the footnote was one).
        'Term\n: > quote\n  : x\n[^a]: ```a\n': [
        ],
        # Two columns from the marker, wherever the first line's text starts.
        'Term\n:   > quote\n  : x\n[^a]: ```a\n': [
        ],
        # A marker further left starts the next definition.
        'Term\n: > quote\n : x\n[^a]: ```a\n': [
            Footnote(number=1, parent=0, label='a'),
            Fence(line=3, end=4, char='`', info='a', content=[], footnote=1, level=1),
        ],
        # Fields at the top of the page, and their bodies.
        ':one: text\n:two:\n  ```a\n  ```\n\n> :in a quote: x\n\n- :in a list: x\n': [
            Field(line=0, name='one'),
            Field(line=1, name='two'),
            Fence(line=2, end=4, char='`', info='a', content=[], footnote=0, level=2),
        ],
        # The first line of a field is a fence only if its body is under it.
        ':name: ```a\n       ```\n\n:name: ```b\n  ```\n': [
            Field(line=0, name='name'),
            Fence(line=0, end=2, char='`', info='a', content=[], footnote=0, level=2),
            Field(line=3, name='name'),
            Fence(line=4, end=5, char='`', info='', content=[], footnote=0, level=2),
        ],
        # A backslash takes the character after it into the name of a field,
        # a colon too: the name ends at the first colon with none before it
        # (at the first colon, up to mdit-py-plugins 0.7).
        ':a\\:b: c\n:d\\: e\n:f: g\n': [
            Field(line=0, name='a\\:b'),
            Field(line=2, name='f'),
        ],
        ':a\\: b: ```x\n         ```\n': [
            Field(line=0, name='a\\: b'),
            Fence(line=0, end=2, char='`', info='x', content=[], footnote=0, level=2),
        ],
        # A name with no such colon after it is no field.
        ':a\\: b\n```x\n```\n': [
            Fence(line=1, end=3, char='`', info='x', content=[], footnote=0, level=0),
        ],
        # Other escapes stay in the name as they are written.
        ':param \\*args: x\n:a\\\\: y\n': [
            Field(line=0, name='param \\*args'),
            Field(line=1, name='a\\\\'),
        ],
        # A table ends at a fence, and can start with one.
        '| a |\n|---|\n```a\n```\n\n```b | c\n---|---\n': [
            Fence(line=2, end=4, char='`', info='a', content=[], footnote=0, level=0),
        ],
        # Front matter is skipped.
        '---\na: |\n  ```a\n---\n```b\n```\n': [
            Fence(line=4, end=6, char='`', info='b', content=[], footnote=0, level=0),
        ],
        # A comment line, a break and a target each end a paragraph.
        'text\n% ```a\ntext\n+++ ```b\ntext\n(t)=\n```c\n```\n': [
            Target(name='t', footnote=0),
            Fence(line=6, end=8, char='`', info='c', content=[], footnote=0, level=0),
        ],
        # A link definition is no paragraph.
        '[a]: /url\n2. ```a\n   ```\n\n[b\n2. ```b\n   ```\n': [
            Fence(line=1, end=3, char='`', info='a', content=[], footnote=0, level=2),
            Fence(line=6, end=7, char='`', info='', content=[], footnote=0, level=0),
        ],
        # The label of a link definition has 999 characters at most: with one
        # more, the line starts a paragraph (not so up to markdown-it-py 4.3).
        '[' + 'a' * 999 + ']: /url\n2. ```a\n   ```\n': [
            Fence(line=1, end=3, char='`', info='a', content=[], footnote=0, level=2),
        ],
        '[' + 'a' * 1000 + ']: /url\n2. ```a\n   ```\n': [
            Fence(line=2, end=3, char='`', info='', content=[], footnote=0, level=0),
        ],
        # Its title needs a space or a new line before it, also when it goes
        # on in the next line (there it needed none up to markdown-it-py 4.3).
        '[a]: <url> "title\nmore"\n2. ```a\n   ```\n': [
            Fence(line=2, end=4, char='`', info='a', content=[], footnote=0, level=2),
        ],
        '[a]: <url>"title\nmore"\n2. ```a\n   ```\n': [
            Fence(line=3, end=4, char='`', info='', content=[], footnote=0, level=0),
        ],
        # A setext underline and a break.
        'text\n===\n```a\n```\ntext\n---\n- - -\n```b\n```\n': [
            Heading(line=0),
            Fence(line=2, end=4, char='`', info='a', content=[], footnote=0, level=0),
            Heading(line=4),
            Fence(line=7, end=9, char='`', info='b', content=[], footnote=0, level=0),
        ],
        # Headings at the top of the page, not those in a quote or a list.
        '# one\n\n> # in a quote\n\n- two\n  ---\n\nthree\n===\n####### seven\n': [
            Heading(line=0),
            Heading(line=7),
        ],
        # Nothing is read past twenty levels.
        '> > > > > > > > > > > > > > > > > > > ```a\n> > > > > > > > > > > > > > > > > > > > ```b\n': [
            Fence(line=0, end=2, char='`', info='a', content=['> ```b'], footnote=0, level=19),
        ],
        # A page with no newline at its end: a fence goes on over an empty
        # last line of a quote (markdown-it-py 4.3 ended it before that line).
        '> ```a\n> x\n>': [
            Fence(line=0, end=3, char='`', info='a', content=['x'], footnote=0, level=1),
        ],
        '> - :::{note}\n>   x\n>': [
            Fence(line=0, end=3, char=':', info='{note}', content=['x'], footnote=0, level=3),
        ],
        # What is left of that line after the marker and one space is content.
        '> ```a\n> x\n>  ': [
            Fence(line=0, end=3, char='`', info='a', content=['x', ' '], footnote=0, level=1),
        ],
        '> ```a\n> x\n>\n>': [
            Fence(line=0, end=4, char='`', info='a', content=['x', ''], footnote=0, level=1),
        ],
        # A quote in a quote ends where its own markers do.
        '> > ~~~a\n> > x\n>': [
            Fence(line=0, end=2, char='~', info='a', content=['x'], footnote=0, level=2),
        ],
        # Line endings of every kind, and a NUL.
        '```a\r\nx\ry\x00\r\n```\r\n': [
            Fence(line=0, end=4, char='`', info='a', content=['x', 'y�'], footnote=0, level=0),
        ],
        # Form feeds and line separators are text.
        '```a\nx\x0cy\u2028z\n```\n': [
            Fence(line=0, end=3, char='`', info='a', content=['x\x0cy\u2028z'], footnote=0, level=0),
        ],
    }
    for text, expected in cases.items():
        assert blocks(text) == expected, text


def test_blocks_never_fail_or_hang_on_odd_pages():
    for text in ("", "\n", " ", "\t\n\t", ">", "> ", "-", "- ", "[", "[^", "[^a]:", ":", ":a:", "```", "`" * 2000,
                 "<", "<!--", "|", "|\n-", "---", "---\n", "- ---\n", "- a--\n---\n", "> %\n> ", "\x00", "\r"):
        blocks(text)
    assert blocks("> " * 5000 + "```a\n") == []
    assert blocks("- " * 5000 + "```a\n") == []
    assert len(blocks("```a\n" * 20000)) == 1
