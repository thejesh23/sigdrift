import json
from textwrap import dedent

import pytest

from sigdrift.cli import main
from sigdrift.translations import check_translations, kept, parse_po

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
