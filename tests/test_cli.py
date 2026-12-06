import json
from textwrap import dedent

import pytest

from sigdrift.cli import main

DOC = dedent(
    """\
    .. module:: sample_pkg

    .. function:: loads(data, *, fmt=None)

    .. function:: only_positional(data)
    """
)


@pytest.fixture
def doc(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no stray pyproject.toml
    path = tmp_path / "doc.rst"
    path.write_text(DOC)
    return path


def test_reports_and_exits_1(doc, capsys):
    assert main([str(doc)]) == 1
    out, err = capsys.readouterr()
    assert f"{doc}:3: SD001 sample_pkg.loads: 'data' is not accepted as a keyword; the real name is 'value'" in out
    assert "SD002" not in out
    assert "1 finding(s) in 2 checked signature(s)" in err


def test_select_and_ignore(doc, capsys):
    assert main([str(doc), "--select", "SD002", "--ignore", "*.loads"]) == 1
    out, _ = capsys.readouterr()
    assert "SD002 sample_pkg.only_positional" in out and "SD001" not in out


def test_clean_exit_0(doc, capsys):
    assert main([str(doc), "--ignore", "sample_pkg.loads:data"]) == 0


def test_json_output(doc, capsys):
    main([str(doc), "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert [f["suggestion"] for f in data["findings"]] == ["value"]
    assert data["checked"] == 2


def test_github_output(doc, capsys):
    main([str(doc), "--format", "github"])
    assert capsys.readouterr().out.startswith(f"::error file={doc},line=3,title=sigdrift SD001::")


def test_pyproject_config(doc, capsys):
    (doc.parent / "pyproject.toml").write_text(
        dedent(
            """\
            [tool.sigdrift]
            paths = ["doc.rst"]
            select = ["SD001", "SD002"]
            ignore = ["sample_pkg.loads:data"]
            """
        )
    )
    assert main([]) == 1
    out, _ = capsys.readouterr()
    assert "SD002" in out and "SD001" not in out


def test_bad_config_key(doc, capsys):
    (doc.parent / "pyproject.toml").write_text("[tool.sigdrift]\nnope = 1\n")
    with pytest.raises(SystemExit) as exc:
        main([str(doc)])
    assert exc.value.code == 2
    assert "unknown [tool.sigdrift] key 'nope'" in capsys.readouterr().err


def test_unknown_code_rejected(doc):
    with pytest.raises(SystemExit):
        main([str(doc), "--select", "SD999"])


def test_missing_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        main(["nope.rst"])


def test_myst_markdown_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "api.md").write_text("```{module} sample_pkg\n```\n\n```{function} loads(data)\n```\n")
    assert main([str(tmp_path)]) == 1
    out, _ = capsys.readouterr()
    assert "api.md:4: SD001 sample_pkg.loads" in out


def test_builtins_note_and_default_module_option(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "api.rst").write_text(".. function:: all(pred, seq)\n")
    main([str(tmp_path / "api.rst")])
    err = capsys.readouterr().err
    assert "1 signature(s) with no module were checked against Python's builtins" in err

    assert main([str(tmp_path / "api.rst"), "--default-module", "sample_pkg"]) == 0
    assert "builtins" not in capsys.readouterr().err


def test_default_module_from_config(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "api.rst").write_text(".. function:: loads(data)\n")
    (tmp_path / "pyproject.toml").write_text('[tool.sigdrift]\ndefault-module = "sample_pkg"\n')
    assert main([str(tmp_path / "api.rst")]) == 1
    assert "SD001 sample_pkg.loads: 'data'" in capsys.readouterr().out


def test_sd004_is_on_by_default(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)  # no stray pyproject.toml
    doc = tmp_path / "api.rst"
    doc.write_text(
        ".. module:: sample_pkg\n\n.. function:: loads(value, *, fmt=None)\n\n   :param bytes data: The input.\n"
    )
    assert main([str(doc)]) == 1
    out = capsys.readouterr().out
    assert f"{doc}:5: SD004 sample_pkg.loads: ':param data:' names no parameter; the real name is 'value'" in out
