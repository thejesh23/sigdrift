import io
import json
import os
import sys
from pathlib import Path
from textwrap import dedent

import pytest

from sigdrift.cli import _escape_property, main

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
    # SD001 is selected, so only --ignore can silence loads.
    assert main([str(doc), "--select", "SD001,SD002", "--ignore", "*.loads"]) == 1
    out, _ = capsys.readouterr()
    assert "SD002 sample_pkg.only_positional" in out and "sample_pkg.loads" not in out


def test_clean_exit_0(doc, capsys):
    assert main([str(doc), "--ignore", "sample_pkg.loads:data"]) == 0


def test_json_output(doc, capsys):
    assert main([str(doc), "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert [f["suggestion"] for f in data["findings"]] == ["value"]
    assert data["checked"] == 2


def test_github_output(doc, capsys):
    assert main([str(doc), "--format", "github"]) == 1
    file = str(doc).replace(":", "%3A")  # a Windows drive letter is escaped
    assert capsys.readouterr().out.startswith(f"::error file={file},line=3,title=sigdrift SD001::")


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


def run_doc(tmp_path, monkeypatch, text, *args, name="doc.rst"):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / name
    path.write_text(text)
    return main([str(path), *args])


def test_nothing_checked_is_an_error_not_a_pass(tmp_path, monkeypatch, capsys):
    text = ".. module:: sample_pkg.broken\n\n.. function:: loads(data)\n"
    assert run_doc(tmp_path, monkeypatch, text) == 2
    err = capsys.readouterr().err
    assert "none of the 1 documented name(s) could be found" in err
    assert "ModuleNotFoundError: No module named 'a_dependency_that_is_not_installed'" in err


def test_verbose_says_why_a_name_is_unresolved(tmp_path, monkeypatch, capsys):
    text = ".. module:: sample_pkg\n\n.. function:: loads(value)\n\n.. function:: gone(x)\n"
    assert run_doc(tmp_path, monkeypatch, text, "-v") == 0
    assert "unresolved sample_pkg.gone (sample_pkg has no gone)" in capsys.readouterr().err


def test_import_output_does_not_break_json(tmp_path, monkeypatch, capsys):
    text = ".. module:: sample_pkg.chatty\n\n.. function:: run(data)\n"
    assert run_doc(tmp_path, monkeypatch, text, "--format", "json") == 1
    out, err = capsys.readouterr()
    assert json.loads(out)["findings"][0]["param"] == "data"
    assert "license server" in err


def test_unparsable_signatures_are_counted_and_listed(tmp_path, monkeypatch, capsys):
    text = ".. module:: sample_pkg\n\n.. function:: loads(value, sep=')\n"
    assert run_doc(tmp_path, monkeypatch, text, "-v") == 0
    err = capsys.readouterr().err
    assert "1 unparsable" in err and "unparsable sample_pkg.loads(value, sep=')" in err


def test_unreadable_file_is_an_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "latin.rst").write_bytes(".. function:: caf\xe9(x)\n".encode("latin-1"))
    with pytest.raises(SystemExit) as exc:
        main([str(tmp_path)])
    assert exc.value.code == 2
    assert "latin.rst (not UTF-8 text)" in capsys.readouterr().err


def test_internal_errors_exit_3(doc, monkeypatch, capsys):
    import sigdrift.cli

    def boom(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(sigdrift.cli, "check_signatures", boom)
    assert main([str(doc)]) == 3
    assert "internal error" in capsys.readouterr().err


def test_overlapping_paths_report_once(doc, capsys):
    assert main([str(doc.parent), str(doc)]) == 1
    assert capsys.readouterr().out.count("SD001") == 1


def test_github_output_escapes_properties(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "a,b%c"  # ":" can't be in a Windows folder name; see below
    folder.mkdir()
    (folder / "doc.rst").write_text(DOC)
    monkeypatch.chdir(tmp_path)
    assert main([str(folder), "--format", "github"]) == 1
    escaped = str(folder).replace("%", "%25").replace(":", "%3A").replace(",", "%2C")
    assert "::error file=" + escaped in capsys.readouterr().out
    assert _escape_property("C:\\a,b%\n") == "C%3A\\a%2Cb%25%0A"


def test_config_paths_are_relative_to_the_config_file(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    (project / "docs").mkdir(parents=True)
    (project / "docs" / "doc.rst").write_text(DOC)
    (project / "pyproject.toml").write_text('[tool.sigdrift]\npaths = ["docs"]\nselect = ["sd001"]\n')
    monkeypatch.chdir(tmp_path)
    assert main(["--config", str(project / "pyproject.toml")]) == 1
    # Found by searching upward from a subfolder, too.
    monkeypatch.chdir(project / "docs")
    assert main([]) == 1


@pytest.mark.parametrize(
    "toml, message",
    [
        ("select = [1]", "select must be a list of strings"),
        ("ignore = [3]", "ignore must be a list of strings"),
        ("aliases = {a = 1}", "aliases must be a table of strings"),
    ],
)
def test_config_value_types_are_checked(doc, capsys, toml, message):
    (doc.parent / "pyproject.toml").write_text(f"[tool.sigdrift]\n{toml}\n")
    with pytest.raises(SystemExit) as exc:
        main([str(doc)])
    assert exc.value.code == 2 and message in capsys.readouterr().err


def test_tool_sigdrift_must_be_a_table(doc, capsys):
    (doc.parent / "pyproject.toml").write_text("[tool]\nsigdrift = 3\n")
    with pytest.raises(SystemExit):
        main([str(doc)])
    assert "must be a table" in capsys.readouterr().err


def test_extra_suffixes_are_read_as_rst(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ref.txt").write_text(DOC)
    with pytest.raises(SystemExit) as exc:  # .txt is not searched by default: no docs found
        main(["docs"])
    assert exc.value.code == 2
    assert "--suffix" in capsys.readouterr().err
    assert main(["docs", "--suffix", ".txt"]) == 1
    (tmp_path / "pyproject.toml").write_text('[tool.sigdrift]\nsuffixes = ["txt"]\n')
    assert main(["docs"]) == 1


def test_a_docs_folder_named_translations(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "translations").mkdir()
    (tmp_path / "translations" / "doc.rst").write_text(DOC)
    assert main(["translations"]) == 1
    assert "SD001 sample_pkg.loads" in capsys.readouterr().out


def test_github_paths_are_relative_to_the_workspace(doc, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_WORKSPACE", str(doc.parent.parent))
    assert main([str(doc), "--format", "github"]) == 1
    assert capsys.readouterr().out.startswith(f"::error file={doc.parent.name}/doc.rst,line=3,")


def test_no_signature_is_not_reported_as_not_importable(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "doc.rst").write_text(
        ".. function:: getattr(object, name)\n   :module: builtins\n\n.. module:: not_here\n\n.. function:: f(x)\n"
    )
    assert main(["doc.rst"]) == 0
    assert "could be found" not in capsys.readouterr().err


def test_an_empty_folder_next_to_a_file_is_an_error(doc, capsys):
    (doc.parent / "empty").mkdir()
    with pytest.raises(SystemExit) as exc:
        main([str(doc), "empty"])
    assert exc.value.code == 2 and "no .rst or .md files in: empty" in capsys.readouterr().err


@pytest.mark.parametrize("config", [None, "[tool.sigdrift]\nselect = []\n"])
def test_an_empty_select_is_an_error(doc, capsys, config):
    if config:
        (doc.parent / "pyproject.toml").write_text(config)
        argv = [str(doc)]
    else:
        argv = [str(doc), "--select", ","]
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2 and "select" in capsys.readouterr().err


def test_help_names_the_translations_command(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "sigdrift translations" in capsys.readouterr().out


def test_translations_help_with_a_translations_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "translations").mkdir()
    with pytest.raises(SystemExit):
        main(["translations", "--help"])
    assert "usage: sigdrift translations" in capsys.readouterr().out


def test_attribute_access_that_exits_does_not_end_the_run(tmp_path, monkeypatch, capsys):
    # sample_pkg.hostile.plugins raises SystemExit(0) on any attribute. That
    # used to end sigdrift at once with status 0 and no output: a silent pass.
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "doc.rst"
    path.write_text(
        ".. module:: sample_pkg.hostile\n\n"
        ".. function:: plugins.run(value)\n\n"
        ".. function:: settings(value)\n\n"
        ".. function:: fine(data)\n"
    )
    assert main([str(path), "--format", "json"]) == 1
    out, err = capsys.readouterr()
    data = json.loads(out)  # what the lookup printed is not in the JSON
    assert data["unresolved"] == ["sample_pkg.hostile.plugins.run"]
    assert data["no_signature"] == ["sample_pkg.hostile.settings"]
    assert [f["name"] for f in data["findings"]] == ["sample_pkg.hostile.fine"]
    assert "loading plugins..." in err


def test_a_param_field_without_a_name_is_not_a_crash(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "doc.rst"
    path.write_text(".. module:: sample_pkg\n\n.. function:: loads(value)\n\n   :param  : The input.\n")
    assert main([str(path)]) == 0
    assert "1 checked signature(s)" in capsys.readouterr().err


def _many_findings(tmp_path):
    path = tmp_path / "doc.rst"
    path.write_text(
        ".. module:: textwrap\n\n"
        + "".join(f".. function:: dedent(text, wrong_{i}=1, other_{i}=2)\n\n" for i in range(3000))
    )
    return path


@pytest.mark.skipif(sys.platform == "win32", reason="a closed pipe is reported differently on Windows")
@pytest.mark.parametrize("fmt", ["text", "json", "github"])
def test_reader_that_stops_reading_gets_no_traceback(tmp_path, fmt):
    # `sigdrift docs/ | head -1`: this was a traceback, "please report it"
    # and exit status 120.
    import subprocess

    path = _many_findings(tmp_path)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parent.parent / "src")}
    proc = subprocess.Popen(
        [sys.executable, "-m", "sigdrift", str(path), "--format", fmt],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=tmp_path, env=env,
    )
    assert proc.stdout.readline()  # read one line, then leave, as `head -1` does
    proc.stdout.close()
    err = proc.stderr.read().decode()
    assert proc.wait() == 1  # there were findings
    assert "Traceback" not in err and "internal error" not in err and "Exception ignored" not in err
    if fmt != "json":
        assert "6000 finding(s) in 3000 checked signature(s)" in err  # the summary still arrives


def test_closed_stdout_and_stderr(tmp_path, monkeypatch):
    # `sigdrift docs/ --format json >&-` crashed; with stderr closed, the
    # summary was printed to stdout, into the findings.
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "doc.rst"
    path.write_text(DOC)
    monkeypatch.setattr(sys, "stdout", None)
    assert main([str(path), "--format", "json"]) == 1
    assert main([str(path)]) == 1
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", None)
    assert main([str(path)]) == 1
    assert out.getvalue().splitlines() == [
        f"{path}:3: SD001 sample_pkg.loads: 'data' is not accepted as a keyword; the real name is 'value'"
    ]


def test_pages_without_a_module_get_advice_about_default_module(tmp_path, monkeypatch, capsys):
    # psutil, curio and huey: "install the package" while it was installed.
    assert run_doc(tmp_path, monkeypatch, ".. function:: loads(data)\n.. function:: Widget(size)\n") == 2
    err = capsys.readouterr().err
    assert "none of the 2 documented name(s) could be found" in err
    assert "2 of them are on pages that declare no module" in err and "--default-module mypkg" in err
    assert "installed" not in err


def test_a_module_without_the_documented_names_gets_advice_about_aliases(tmp_path, monkeypatch, capsys):
    assert run_doc(tmp_path, monkeypatch, ".. module:: sample_pkg\n\n.. function:: nothing_here(data)\n") == 2
    err = capsys.readouterr().err
    assert "sample_pkg has no nothing_here" in err and "aliases" in err and "installed" not in err


def test_names_not_found_on_pages_without_a_module_are_pointed_out(tmp_path, monkeypatch, capsys):
    text = ".. module:: sample_pkg\n\n.. function:: loads(value)\n"
    (tmp_path / "other.rst").write_text(".. function:: not_a_builtin(data)\n")
    assert run_doc(tmp_path, monkeypatch, text, str(tmp_path / "other.rst")) == 0
    assert "1 signature(s) on pages that declare no module" in capsys.readouterr().err


def test_an_old_baseline_entry_with_the_default_module_twice_still_matches(tmp_path, monkeypatch, capsys):
    text = ".. function:: sample_pkg.loads(data)\n"
    baseline = tmp_path / "b.json"
    baseline.write_text(json.dumps(
        {"version": 1, "findings": [{"name": "sample_pkg.sample_pkg.loads", "param": "data", "code": "SD001"}]}
    ))
    args = ("--default-module", "sample_pkg", "--baseline", str(baseline))
    assert run_doc(tmp_path, monkeypatch, text, *args) == 0
    assert "1 more accepted by the baseline" in capsys.readouterr().err
    assert run_doc(tmp_path, monkeypatch, text, *args, "--update-baseline") == 0
    assert json.loads(baseline.read_text())["findings"] == [{"name": "sample_pkg.loads", "param": "data", "code": "SD001"}]


def test_an_unclosed_parenthesis_is_explained(tmp_path, monkeypatch, capsys):
    text = ".. module:: sample_pkg\n\n.. function:: loads(value, *, fmt=None,\n              strict=False)\n"
    assert run_doc(tmp_path, monkeypatch, text, "-v") == 0
    err = capsys.readouterr().err
    assert "unparsable sample_pkg.loads(value, *, fmt=None,: no closing parenthesis" in err
    assert "1 unparsable" in err


@pytest.mark.skipif(sys.platform == "win32", reason="Windows file names cannot hold a line break or ':'")
def test_a_file_name_cannot_print_a_workflow_command(tmp_path, monkeypatch, capsys):
    # A pull request chooses file names. Notes go to stderr, which GitHub
    # Actions also reads for workflow commands.
    name = "x\n::error file=README.md,line=1::injected\n.rst"
    assert run_doc(tmp_path, monkeypatch, ".. module:: nope\n\n.. function:: f(a)\n", "-v", "--format", "github",
                   name=name) == 2
    err = capsys.readouterr().err
    assert all(not line.startswith("::") for line in err.splitlines()), err
    assert "x\\n::error file=README.md" in err


def test_exit_zero_lists_findings_and_passes(tmp_path, monkeypatch, capsys):
    # How CPython introduced its last docs check: report first, fail later.
    text = ".. module:: sample_pkg\n\n.. function:: loads(data)\n"
    assert run_doc(tmp_path, monkeypatch, text, "--exit-zero") == 0
    assert "SD001 sample_pkg.loads: 'data'" in capsys.readouterr().out
    assert run_doc(tmp_path, monkeypatch, text, "--exit-zero", "--format", "github") == 0
    assert capsys.readouterr().out.startswith("::warning file=")
    assert run_doc(tmp_path, monkeypatch, text, "--format", "github") == 1
    assert capsys.readouterr().out.startswith("::error file=")
    (tmp_path / "pyproject.toml").write_text("[tool.sigdrift]\nexit-zero = true\n")
    assert run_doc(tmp_path, monkeypatch, text) == 0
    # Nothing could be checked is still an error.
    assert run_doc(tmp_path, monkeypatch, ".. module:: nope\n\n.. function:: f(a)\n", "--exit-zero") == 2


def test_a_projects_own_directives_are_read_when_mapped(tmp_path, monkeypatch, capsys):
    # curio's docs use `.. asyncfunction::` for most of the API; 4 real
    # mismatches were invisible.
    text = ".. module:: sample_pkg\n\n.. asyncfunction:: loads(data)\n\n.. asyncmethod:: Widget.resize(w, height)\n"
    assert run_doc(tmp_path, monkeypatch, text) == 0
    capsys.readouterr()
    args = ("--directive", "asyncfunction=function", "--directive", "asyncmethod=method")
    assert run_doc(tmp_path, monkeypatch, text, *args) == 1
    out = capsys.readouterr().out
    assert "SD001 sample_pkg.loads: 'data'" in out and "SD001 sample_pkg.Widget.resize: 'w'" in out
    (tmp_path / "pyproject.toml").write_text(
        '[tool.sigdrift]\ndirectives = { asyncfunction = "function", asyncmethod = "method" }\n'
    )
    assert run_doc(tmp_path, monkeypatch, text) == 1
    (tmp_path / "pyproject.toml").write_text('[tool.sigdrift]\ndirectives = { asyncfunction = "fonction" }\n')
    with pytest.raises(SystemExit):
        run_doc(tmp_path, monkeypatch, text)
    assert "unknown kind(s) fonction" in capsys.readouterr().err


def test_a_mapped_directive_in_markdown(tmp_path, monkeypatch, capsys):
    text = "```{module} sample_pkg\n```\n\n```{asyncfunction} loads(data)\n```\n"
    assert run_doc(tmp_path, monkeypatch, text, "--directive", "asyncfunction=function", name="api.md") == 1
    assert "SD001 sample_pkg.loads: 'data'" in capsys.readouterr().out


def test_exit_zero_still_explains_why_nothing_was_checked(tmp_path, monkeypatch, capsys):
    text = ".. module:: not_installed_pkg\n\n.. function:: f(a)\n\n   :param b: x\n"
    assert run_doc(tmp_path, monkeypatch, text, "--exit-zero") == 2
    assert "none of the 1 documented name(s) could be found" in capsys.readouterr().err


def test_a_note_never_starts_a_workflow_command_even_after_spaces():
    from sigdrift.cli import _clean

    assert _clean("::error::x").startswith("sigdrift: ")
    assert _clean("  ::error::x").startswith("sigdrift: ")
    assert _clean("doc.rst:3: x") == "doc.rst:3: x"


def test_a_project_directive_name_may_hold_underscores_and_digits(tmp_path, monkeypatch, capsys):
    text = ".. module:: sample_pkg\n\n.. async_function2:: loads(data)\n"
    assert run_doc(tmp_path, monkeypatch, text, "--directive", "async_function2=function") == 1
    assert "SD001 sample_pkg.loads: 'data'" in capsys.readouterr().out


def test_a_config_file_without_settings_is_said_so(doc, tmp_path, capsys):
    config = tmp_path / "sigdrift.toml"
    config.write_text('select = ["SD003"]\n')  # the [tool.sigdrift] line is missing
    assert main([str(doc), "--config", str(config)]) == 1
    _, err = capsys.readouterr()
    assert f"note: {config} has no [tool.sigdrift] table" in err
    config.write_text('[tool.sigdrift]\nselect = ["SD003"]\n')
    assert main([str(doc), "--config", str(config)]) == 0
    assert "note:" not in capsys.readouterr().err


def test_settings_and_baselines_saved_with_a_byte_order_mark_are_read(doc, tmp_path, capsys):
    config = tmp_path / "pyproject.toml"
    config.write_text('[tool.sigdrift]\npaths = ["doc.rst"]\nbaseline = "b.json"\n', encoding="utf-8-sig")
    assert main(["--update-baseline"]) == 0
    baseline = tmp_path / "b.json"
    baseline.write_text(baseline.read_text(encoding="utf-8"), encoding="utf-8-sig")
    assert main([]) == 0
