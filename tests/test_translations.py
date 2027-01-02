import json
from textwrap import dedent

import pytest

from sigdrift.cli import main
from sigdrift.translations import check_message, check_translations, kept, parse_po

SOURCE = dedent(
    """\
    .. module:: shapes

    .. function:: draw(shape, weights=None, *, colour='red')

       Draw *shape*. If *weights* is given, it sets the line weights.

       :param scale: The size.
    """
)

PO = dedent(
    '''\
    msgid ""
    msgstr ""
    "Content-Type: text/plain; charset=UTF-8\\n"

    #: ../../library/shapes.rst:5
    msgid "Draw *shape*. If *weights* is given, it sets the line weights."
    msgstr "Dessine *shape*. Si *poids* est donné, il fixe l'épaisseur des traits."

    msgid "Draw it with *colour* and *scale*."
    msgstr ""
    "Dessine avec ``colour`` "
    "et *scale*."

    msgid "The *shape* to draw."
    msgstr "La forme à dessiner."

    #, fuzzy
    msgid "Draw *shape* twice."
    msgstr "Dessine *forme* deux fois."

    msgid "Untranslated *shape*."
    msgstr ""

    msgid "A *mutable* object; *word* is not a parameter."
    msgstr "Un objet *mutable* ; *mot* n'est pas un paramètre."

    #~ msgid "Old *shape*."
    #~ msgstr "Ancienne *forme*."
    '''
)


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "Doc" / "library").mkdir(parents=True)
    (tmp_path / "Doc" / "library" / "shapes.rst").write_text(SOURCE, encoding="utf-8")
    (tmp_path / "fr" / "library").mkdir(parents=True)
    (tmp_path / "fr" / "library" / "shapes.po").write_text(PO, encoding="utf-8")
    return tmp_path


def test_parse_po_reads_entries_lines_and_flags():
    messages = parse_po(PO)
    by_id = {m.msgid: m for m in messages}
    assert "Old *shape*." not in by_id  # obsolete entries are skipped
    assert by_id["Draw it with *colour* and *scale*."].msgstrs == ["Dessine avec ``colour`` et *scale*."]
    assert by_id["Draw *shape* twice."].fuzzy
    assert not by_id["The *shape* to draw."].fuzzy
    assert by_id["The *shape* to draw."].line == PO.splitlines().index('msgstr "La forme à dessiner."') + 1


def test_parse_po_unescapes_and_reads_plurals():
    text = 'msgctxt "c"\nmsgid "a \\"*x*\\"\\n"\nmsgid_plural "*x*s"\nmsgstr[0] "un"\nmsgstr[1] "deux"\n'
    (message,) = parse_po(text)
    assert message.msgid == 'a "*x*"\n'
    assert message.msgid_plural == "*x*s"
    assert message.msgstrs == ["un", "deux"]


def test_kept_accepts_emphasis_and_code_literals():
    assert kept("*n*, ``m``, ``n2 = 4`` and ``self[key]``") == {"n", "m", "n2", "self", "key"}
    assert "x" not in kept("**x** and \\*x*")


def test_reports_translated_and_dropped_parameter_names(tree):
    report = check_translations(tree / "fr", tree / "Doc")
    assert report.files == 1 and not report.unmatched
    # Messages naming a parameter: weights/shape, colour/scale, shape (dropped).
    # Fuzzy, untranslated and obsolete ones are not checked, nor emphasis of
    # words that aren't parameters (*mutable*, *word*).
    assert report.checked == 3
    found = {(f.param, f.suggestion) for f in report.findings}
    assert found == {("weights", "poids"), ("shape", None)}
    weights = next(f for f in report.findings if f.param == "weights")
    assert weights.code == "SD005" and weights.message.startswith("*weights* (a parameter) is *poids*")
    assert weights.line == PO.splitlines().index(
        "msgstr \"Dessine *shape*. Si *poids* est donné, il fixe l'épaisseur des traits.\""
    ) + 1


def test_compact_po_files_cover_a_whole_folder(tree):
    # Sphinx's default gettext_compact puts library/*.rst into library.po.
    (tree / "fr" / "library" / "shapes.po").rename(tree / "fr" / "library.po")
    (tree / "fr" / "library").rmdir()
    report = check_translations(tree / "fr", tree / "Doc")
    assert report.files == 1
    assert {f.param for f in report.findings} == {"weights", "shape"}


def test_po_without_an_english_source_is_listed(tree):
    (tree / "fr" / "faq.po").write_text(PO, encoding="utf-8")
    report = check_translations(tree / "fr", tree / "Doc")
    assert [p.name for p in report.unmatched] == ["faq.po"]


def test_cli_reports_and_exits_1(tree, capsys):
    assert main(["translations", str(tree / "fr"), "--source", str(tree / "Doc")]) == 1
    out, err = capsys.readouterr()
    assert "SD005 *weights* (a parameter) is *poids* in the translation" in out
    assert "2 finding(s) in 3 translated message(s) naming a parameter, 1 file(s)" in err


def test_cli_json_and_github(tree, capsys):
    main(["translations", str(tree / "fr"), "--source", str(tree / "Doc"), "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert {f["param"] for f in data["findings"]} == {"weights", "shape"}
    assert data["files"] == 1 and data["checked"] == 3
    main(["translations", str(tree / "fr"), "--source", str(tree / "Doc"), "--format", "github"])
    assert capsys.readouterr().out.startswith("::error file=")


def test_cli_baseline_accepts_todays_findings(tree, capsys):
    args = ["translations", str(tree / "fr"), "--source", str(tree / "Doc"), "--baseline", str(tree / "b.json")]
    assert main([*args, "--update-baseline"]) == 0
    assert main(args) == 0
    assert "2 more accepted by the baseline" in capsys.readouterr().err
    # Entries name the message and the parameter: a new mistake in a message
    # that was clean still fails.
    po = tree / "fr" / "library" / "shapes.po"
    po.write_text(po.read_text(encoding="utf-8").replace("``colour``", "*couleur*"), encoding="utf-8")
    assert main(args) == 1


def test_cli_errors_when_no_po_file_has_a_source(tree, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["translations", str(tree / "fr"), "--source", str(tree)])
    assert exc.value.code == 2
    assert "has an English source" in capsys.readouterr().err


def test_main_cli_is_unchanged_for_a_docs_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "doc.rst").write_text(".. module:: sample_pkg\n\n.. function:: loads(value)\n")
    assert main(["doc.rst"]) == 0


HEADER = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'


def _po(path, msgid, msgstr, header=HEADER):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{header}msgid "{msgid}"\nmsgstr "{msgstr}"\n', encoding="utf-8")


def test_dotted_page_names_find_their_own_page(tmp_path):
    doc, po = tmp_path / "Doc", tmp_path / "po"
    (doc / "library").mkdir(parents=True)
    (doc / "whatsnew").mkdir()
    (doc / "library" / "os.rst").write_text(".. function:: walk(top)\n", encoding="utf-8")
    (doc / "library" / "os.path.rst").write_text(".. function:: join(path, *paths)\n", encoding="utf-8")
    (doc / "whatsnew" / "3.12.rst").write_text(".. function:: f(weights)\n", encoding="utf-8")
    _po(po / "library" / "os.path.po", "Join *path* and *paths*.", "Joint *path* et *chemins*.")
    _po(po / "whatsnew" / "3.12.po", "The *weights*.", "Les *poids*.")
    report = check_translations(po, doc)
    assert sorted((f.param, f.name.split("#")[0]) for f in report.findings) == [
        ("paths", "library/os.path"),
        ("weights", "whatsnew/3.12"),
    ]
    assert report.unmatched == []


def test_single_files_match_by_the_end_of_their_path(tree):
    po = tree / "fr" / "library" / "shapes.po"
    from_file = check_translations([po], tree / "Doc")
    from_folder = check_translations(tree / "fr", tree / "Doc")
    assert [f.name for f in from_file.findings] == [f.name for f in from_folder.findings]
    assert from_file.findings and from_file.findings[0].name.startswith("library/shapes#")


@pytest.mark.parametrize(
    "content",
    [
        HEADER + 'msgid "Draw *shape*."\nmsgstr Dessine\n',  # unquoted
        HEADER + 'msgid "Draw *shape*."\nmsgstr "caf\xe9"\n',  # not UTF-8 as declared (written as latin-1)
    ],
)
def test_unreadable_po_is_a_usage_error(tree, content, capsys):
    po = tree / "fr" / "library" / "shapes.po"
    po.write_bytes(content.encode("latin-1"))
    with pytest.raises(SystemExit) as exc:
        main(["translations", str(tree / "fr"), "--source", str(tree / "Doc")])
    assert exc.value.code == 2
    assert "shapes.po" in capsys.readouterr().err


def test_po_charset_is_honoured(tree):
    po = tree / "fr" / "library" / "shapes.po"
    header = HEADER.replace("UTF-8", "ISO-8859-1")
    po.write_bytes(f'{header}msgid "Draw *shape*."\nmsgstr "Dessine *forme* à main levée."\n'.encode("latin-1"))
    (finding,) = check_translations(tree / "fr", tree / "Doc").findings
    assert finding.suggestion == "forme"


def test_unparsable_english_signature_is_skipped(tmp_path):
    (tmp_path / "Doc").mkdir()
    (tmp_path / "Doc" / "m.rst").write_text('.. function:: g(a, b="x)\n\n.. function:: h(n)\n', encoding="utf-8")
    _po(tmp_path / "po" / "m.po", "Uses *n*.", "Utilise *m*.")
    (finding,) = check_translations(tmp_path / "po", tmp_path / "Doc").findings
    assert finding.param == "n"


def test_flags_of_an_obsolete_entry_do_not_leak():
    text = HEADER + '#, fuzzy\n#~ msgid "old"\n#~ msgstr "vieux"\n\nmsgid "Uses *top*."\nmsgstr "Utilise *haut*."\n'
    assert not parse_po(text)[-1].fuzzy


def test_update_baseline_keeps_entries_of_the_docs_check(tree):
    baseline = tree / "b.json"
    baseline.write_text(json.dumps({"version": 1, "findings": [{"name": "m.f", "param": "a", "code": "SD001"}]}))
    args = ["translations", str(tree / "fr"), "--source", str(tree / "Doc"), "--baseline", str(baseline)]
    assert main([*args, "--update-baseline"]) == 0
    codes = {f["code"] for f in json.loads(baseline.read_text())["findings"]}
    assert codes == {"SD001", "SD005"}


def test_github_annotation_has_no_message_key(tree, capsys):
    assert main(["translations", str(tree / "fr"), "--source", str(tree / "Doc"), "--format", "github"]) == 1
    out = capsys.readouterr().out
    assert "::*weights* (a parameter) is *poids*" in out and "#" not in out.split("::")[2]


def test_non_utf8_console_does_not_crash(tree):
    import os
    import subprocess
    import sys

    po = tree / "fr" / "library" / "shapes.po"
    _po(po, "Draw *shape*.", "Рисует *фигуру*.")
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    for fmt in ("text", "github"):
        result = subprocess.run(
            [sys.executable, "-m", "sigdrift", "translations", str(tree / "fr"), "--source", str(tree / "Doc"),
             "--format", fmt],
            capture_output=True, env=env,
        )
        assert result.returncode == 1, result.stderr
    assert "фигуру".encode() in result.stdout  # GitHub annotations are written as UTF-8


OTHER_SOURCE = ".. module:: other\n\n.. function:: f(weights)\n\n   Use *weights*.\n"
OTHER_PO = 'msgid ""\nmsgstr ""\n\nmsgid "Use *weights*."\nmsgstr "Utilise *poids*."\n'


@pytest.fixture
def two_pages(tree):
    (tree / "Doc" / "library" / "other.rst").write_text(OTHER_SOURCE, encoding="utf-8")
    (tree / "fr" / "library" / "other.po").write_text(OTHER_PO, encoding="utf-8")
    return tree


def test_cli_takes_several_po_paths(two_pages, capsys):
    pos = [str(two_pages / "fr" / "library" / name) for name in ("shapes.po", "other.po")]
    assert main(["translations", *pos, "--source", str(two_pages / "Doc")]) == 1
    assert "2 file(s)" in capsys.readouterr().err


def test_a_po_file_given_twice_is_checked_once(tree, capsys):
    po = tree / "fr" / "library" / "shapes.po"
    once = check_translations([po], tree / "Doc")
    twice = check_translations([tree / "fr", po], tree / "Doc")
    assert twice.files == once.files == 1
    assert len(twice.findings) == len(once.findings)


def test_a_broken_po_file_is_an_error_even_for_a_page_without_parameters(tree, capsys):
    (tree / "Doc" / "library" / "intro.rst").write_text("Intro\n=====\n", encoding="utf-8")
    (tree / "fr" / "library" / "intro.po").write_text("garbage line\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["translations", str(tree / "fr" / "library" / "intro.po"), "--source", str(tree / "Doc")])
    assert exc.value.code == 2 and "intro.po" in capsys.readouterr().err


def test_baseline_entries_of_pages_not_in_the_run_are_kept(two_pages, capsys):
    base = str(two_pages / "b.json")
    source = ["--source", str(two_pages / "Doc"), "--baseline", base]
    shapes = str(two_pages / "fr" / "library" / "shapes.po")
    assert main(["translations", str(two_pages / "fr"), *source, "--update-baseline"]) == 0
    count = len(json.loads((two_pages / "b.json").read_text())["findings"])
    capsys.readouterr()
    assert main(["translations", shapes, *source]) == 0
    assert "no longer occur" not in capsys.readouterr().err
    assert main(["translations", shapes, *source, "--update-baseline"]) == 0
    assert len(json.loads((two_pages / "b.json").read_text())["findings"]) == count
    assert main(["translations", str(two_pages / "fr"), *source]) == 0


def test_source_abbreviation_with_a_translations_folder(tree, monkeypatch, capsys):
    monkeypatch.chdir(tree)
    (tree / "translations").mkdir()
    assert main(["translations", "fr", "--sourc", "Doc"]) == 1
    assert "SD005" in capsys.readouterr().out


def test_a_string_may_hold_a_form_feed_or_a_unicode_line_separator(tree, capsys):
    # gettext ends a line only at a newline. Splitting at U+2028 too cut the
    # string in two: "expected a quoted string", and the whole run failed.
    po = tree / "fr" / "library" / "shapes.po"
    po.write_text(
        'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
        '#: a comment with a form feed \x0c in it\n'
        'msgid "Draw *shape*. If *weights* is given, it sets the line weights."\n'
        'msgstr "Dessine *shape*.\u2028Si *poids* est donné\x85 il fixe les traits."\n',
        encoding="utf-8",
    )
    assert main(["translations", str(tree / "fr"), "--source", str(tree / "Doc")]) == 1
    out, _ = capsys.readouterr()
    assert f"{po}:7: SD005 *weights* (a parameter) is *poids*" in out  # line 7, as an editor counts


@pytest.mark.parametrize("charset", ["undefined", "idna", "no-such-charset", "hex"])
def test_an_unusable_charset_is_an_input_error(tree, capsys, charset):
    po = tree / "fr" / "library" / "shapes.po"
    po.write_bytes(
        b'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=%s\\n"\n\nmsgid "a"\nmsgstr "\xe9"\n'
        % charset.encode()
    )
    with pytest.raises(SystemExit) as exc:
        main(["translations", str(tree / "fr"), "--source", str(tree / "Doc")])
    assert exc.value.code == 2  # "undefined" raised UnicodeError, which was a crash (exit 3)
    assert str(po) in capsys.readouterr().err


def test_a_folder_without_po_files_says_so(tree, capsys):
    empty = tree / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit) as exc:
        main(["translations", str(empty), "--source", str(tree / "Doc")])
    assert exc.value.code == 2
    assert f"no .po files in: {empty}" in capsys.readouterr().err


def test_a_po_file_named_alone_without_a_page_is_noted_not_an_error(tree, capsys):
    # python-docs-es runs its checks on the .po files a pull request changed,
    # and every repository has a sphinx.po, which translates no page.
    (tree / "fr" / "sphinx.po").write_text(PO, encoding="utf-8")
    assert main(["translations", str(tree / "fr" / "sphinx.po"), "--source", str(tree / "Doc")]) == 0
    assert "1 .po file(s) with no English source" in capsys.readouterr().err
    # A folder in which nothing matches is still a wrong --source.
    with pytest.raises(SystemExit) as exc:
        main(["translations", str(tree / "fr"), "--source", str(tree)])
    assert exc.value.code == 2


def test_exit_zero_lists_translation_findings_and_passes(tree, capsys):
    args = ["translations", str(tree / "fr"), "--source", str(tree / "Doc")]
    assert main(args) == 1
    capsys.readouterr()
    assert main([*args, "--exit-zero", "--format", "github"]) == 0
    assert capsys.readouterr().out.startswith("::warning file=")


def test_a_lone_po_file_without_a_page_still_prints_json(tree, capsys):
    (tree / "fr" / "sphinx.po").write_text(PO, encoding="utf-8")
    args = ["translations", str(tree / "fr" / "sphinx.po"), "--source", str(tree / "Doc"), "--format", "json"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["unmatched"] == [str(tree / "fr" / "sphinx.po")]


def test_names_of_an_unclosed_english_signature_still_count(tmp_path):
    from sigdrift.translations import parameter_names

    page = tmp_path / "p.rst"
    page.write_text(".. function:: draw(shape, weights\n", encoding="utf-8")
    assert parameter_names([page]) == {"shape", "weights"}


def test_no_new_name_is_given_when_another_emphasized_word_was_translated_too():
    # python-docs-es: "the *named* subgroups ... The *default* argument".
    message = parse_po(
        'msgid "All the *named* groups. The *default* argument is for the rest."\n'
        'msgstr "Los grupos *nombrados*. El argumento por defecto es para el resto."\n'
    )[0]
    assert list(check_message(message, {"default"})) == [("default", set())]
    message = parse_po('msgid "The *named* *default*."\nmsgstr "*named* *defecto*"\n')[0]
    assert list(check_message(message, {"default"})) == [("default", {"defecto"})]
    # A word spelled like the name is for it all the same.
    message = parse_po('msgid "The *heap* and the *item*."\nmsgstr "El *mont*, el *iem*."\n')[0]
    assert list(check_message(message, {"heap", "item"})) == [("heap", set()), ("item", {"iem"})]


def test_a_name_that_touches_the_text_around_it_is_said_so(tmp_path, capsys):
    # python-docs-zh-cn: docutils shows the asterisks of such a name.
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "shapes.rst").write_text(SOURCE)
    (tmp_path / "shapes.po").write_text(
        'msgid "Draw the *shape*."\nmsgstr "绘制*shape*的图"\n\n'
        'msgid "Draw a *shape* again."\nmsgstr "绘制\\\\ *shape*\\\\ 的图"\n',
        encoding="utf-8",
    )
    assert main(["translations", str(tmp_path / "shapes.po"), "--source", str(tmp_path / "en")]) == 1
    out = capsys.readouterr().out
    assert out.count("SD005") == 1 and "shapes.po:2: SD005 *shape* (a parameter) touches the text" in out


def test_a_value_in_a_signature_is_no_parameter_to_keep(tmp_path):
    from sigdrift.translations import parameter_names

    page = tmp_path / "p.rst"
    page.write_text(".. function:: f(None, key)\n")
    assert parameter_names([page]) == {"key"}
