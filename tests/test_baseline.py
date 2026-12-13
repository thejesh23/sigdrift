import json
from pathlib import Path
from textwrap import dedent

import pytest

from sigdrift.baseline import BaselineError, load_baseline, split, write_baseline
from sigdrift.check import Finding
from sigdrift.cli import main


def finding(name, param, code="SD001", line=1):
    return Finding(Path("doc.rst"), line, code, name, param, "msg")


def test_write_then_load_round_trip(tmp_path):
    path = tmp_path / "b.json"
    assert write_baseline(path, [finding("m.f", "a"), finding("m.f", "a", line=9), finding("m.g", "b", "SD003")]) == 2
    data = json.loads(path.read_text())
    assert data["version"] == 1
    assert data["findings"] == [
        {"name": "m.f", "param": "a", "code": "SD001"},
        {"name": "m.g", "param": "b", "code": "SD003"},
    ]
    assert load_baseline(path) == {("m.f", "a", "SD001"), ("m.g", "b", "SD003")}


def test_split_ignores_line_numbers_and_reports_stale():
    base = {("m.f", "a", "SD001"), ("m.gone", "x", "SD001")}
    parts = split([finding("m.f", "a", line=42), finding("m.new", "b")], base)
    assert [f.name for f in parts.new] == ["m.new"]
    assert [f.name for f in parts.baselined] == ["m.f"]
    assert parts.stale == [("m.gone", "x", "SD001")]


@pytest.mark.parametrize("content", ["not json", "[]", '{"version": 2, "findings": []}', '{"version": 1, "findings": [{"name": "x"}]}'])
def test_bad_baseline_files(tmp_path, content):
    path = tmp_path / "b.json"
    path.write_text(content)
    with pytest.raises(BaselineError):
        load_baseline(path)


def test_missing_baseline_file(tmp_path):
    with pytest.raises(BaselineError, match="--update-baseline"):
        load_baseline(tmp_path / "nope.json")


DOC = dedent(
    """\
    .. module:: sample_pkg

    .. function:: loads(data, *, fmt=None)
    """
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "doc.rst").write_text(DOC)
    return tmp_path


def test_cli_adopt_with_baseline_then_catch_new_drift(project, capsys):
    base = project / "sigdrift-baseline.json"
    assert main(["doc.rst", "--baseline", str(base), "--update-baseline"]) == 0
    assert "wrote 1 baseline entry (1 finding(s))" in capsys.readouterr().err

    # Existing finding is accepted: clean run.
    assert main(["doc.rst", "--baseline", str(base)]) == 0
    assert "1 more accepted by the baseline" in capsys.readouterr().err

    # New drift still fails.
    (project / "doc.rst").write_text(DOC + "\n.. function:: only_positional(data)\n.. function:: loads(other, *, fmt=None)\n")
    assert main(["doc.rst", "--baseline", str(base)]) == 1
    out, _ = capsys.readouterr()
    assert "'other'" in out and "'data'" not in out


def test_cli_reports_stale_entries(project, capsys):
    base = project / "b.json"
    main(["doc.rst", "--baseline", str(base), "--update-baseline"])
    (project / "doc.rst").write_text(".. module:: sample_pkg\n\n.. function:: loads(value, *, fmt=None)\n")
    capsys.readouterr()
    assert main(["doc.rst", "--baseline", str(base)]) == 0
    assert "1 baseline entry no longer occur" in capsys.readouterr().err


def test_baseline_from_config_is_relative_to_pyproject(project, capsys):
    (project / "sub").mkdir()
    (project / "sub" / "pyproject.toml").write_text('[tool.sigdrift]\nbaseline = "accepted.json"\n')
    cfg = ["--config", str(project / "sub" / "pyproject.toml")]
    assert main(["doc.rst", *cfg, "--update-baseline"]) == 0
    assert (project / "sub" / "accepted.json").is_file()
    assert main(["doc.rst", *cfg]) == 0


def test_update_baseline_needs_a_path(project):
    with pytest.raises(SystemExit) as exc:
        main(["doc.rst", "--update-baseline"])
    assert exc.value.code == 2


def test_json_output_counts_baselined(project, capsys):
    base = project / "b.json"
    main(["doc.rst", "--baseline", str(base), "--update-baseline"])
    capsys.readouterr()
    main(["doc.rst", "--baseline", str(base), "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert data["findings"] == [] and data["baselined"] == 1 and data["stale_baseline"] == []


def test_update_baseline_into_a_missing_folder_is_an_error(project, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["doc.rst", "--baseline", "no/such/folder/b.json", "--update-baseline"])
    assert exc.value.code == 2 and "cannot write the baseline" in capsys.readouterr().err


def test_select_keeps_and_does_not_call_stale_other_codes(project, capsys):
    import json as _json

    (project / "b.json").write_text(_json.dumps({"version": 1, "findings": [
        {"name": "sample_pkg.other", "param": "x", "code": "SD004"},
    ]}))
    # A run that checks only SD001 must not call the SD004 entry stale...
    assert main(["doc.rst", "--baseline", "b.json", "--select", "SD001"]) == 1
    assert "no longer occur" not in capsys.readouterr().err
    # ...nor drop it when updating.
    assert main(["doc.rst", "--baseline", "b.json", "--select", "SD001", "--update-baseline"]) == 0
    codes = sorted(e["code"] for e in _json.loads((project / "b.json").read_text())["findings"])
    assert codes == ["SD001", "SD004"]


def test_names_not_checked_keep_their_entries(project, monkeypatch, capsys):
    """A name that can't be imported in this run (a platform-only module)
    keeps its baseline entry: not dropped, not reported as stale."""
    (project / "doc.rst").write_text(DOC + "\n.. module:: not_here\n\n.. function:: f(x)\n")
    baseline = project / "b.json"
    baseline.write_text(json.dumps({"version": 1, "findings": [
        {"name": "sample_pkg.loads", "param": "data", "code": "SD001"},
        {"name": "not_here.f", "param": "x", "code": "SD003"},
    ]}))
    assert main(["doc.rst", "--baseline", str(baseline)]) == 0
    assert "no longer occur" not in capsys.readouterr().err
    assert main(["doc.rst", "--baseline", str(baseline), "--update-baseline"]) == 0
    assert len(json.loads(baseline.read_text())["findings"]) == 2


def test_update_baseline_refuses_when_nothing_was_checked(project, capsys):
    (project / "doc.rst").write_text(".. module:: not_here\n\n.. function:: f(x)\n")
    baseline = project / "b.json"
    baseline.write_text(json.dumps({"version": 1, "findings": [{"name": "not_here.f", "param": "x", "code": "SD003"}]}))
    with pytest.raises(SystemExit) as exc:
        main(["doc.rst", "--baseline", str(baseline), "--update-baseline"])
    assert exc.value.code == 2
    assert len(json.loads(baseline.read_text())["findings"]) == 1


def test_utf16_baseline_is_a_usage_error(tmp_path):
    path = tmp_path / "b.json"
    path.write_bytes('{"version": 1, "findings": []}'.encode("utf-16"))
    with pytest.raises(BaselineError, match="not UTF-8"):
        load_baseline(path)


def test_baselined_field_findings_do_not_hide_an_import_failure(tmp_path, monkeypatch, capsys):
    """A :param: field finding (SD004) needs no import, so a baselined one
    doesn't mean anything was compared to code: still exit 2."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "doc.rst").write_text(".. module:: not_here\n\n.. function:: f(value)\n\n   :param data: x\n")
    baseline = tmp_path / "b.json"
    baseline.write_text(json.dumps({"version": 1, "findings": [{"name": "not_here.f", "param": "data", "code": "SD004"}]}))
    assert main(["doc.rst", "--baseline", str(baseline)]) == 2
    assert "could be imported" in capsys.readouterr().err


def test_entries_of_files_not_in_the_run_are_kept(project, capsys):
    """A run on some files (pre-commit passes the changed ones) neither calls
    the other files' entries stale nor drops them."""
    (project / "other.rst").write_text(".. module:: json\n\n.. function:: dumps(data)\n")
    base = project / "b.json"
    assert main(["doc.rst", "other.rst", "--baseline", str(base), "--update-baseline"]) == 0
    capsys.readouterr()
    assert main(["doc.rst", "--baseline", str(base)]) == 0
    assert "no longer occur" not in capsys.readouterr().err
    assert main(["doc.rst", "--baseline", str(base), "--update-baseline"]) == 0
    assert main(["doc.rst", "other.rst", "--baseline", str(base)]) == 0
    assert len(json.loads(base.read_text())["findings"]) == 2


@pytest.mark.parametrize(
    "entry",
    [
        '{"name": 1, "param": "x", "code": "SD003"}',  # sorting it with the others raised TypeError
        '{"name": "m.f", "param": null, "code": "SD003"}',
        '{"name": "m.f", "param": "x", "code": 3}',
        '["m.f", "x", "SD003"]',
        '"m.f"',
    ],
)
def test_entries_must_be_strings(tmp_path, monkeypatch, capsys, entry):
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / "doc.rst"
    doc.write_text(".. module:: sample_pkg\n\n.. function:: loads(data)\n")
    path = tmp_path / "b.json"
    path.write_text('{"version": 1, "findings": [%s, {"name": "m.g", "param": "y", "code": "SD001"}]}' % entry)
    with pytest.raises(BaselineError, match="malformed entry"):
        load_baseline(path)
    for extra in ([], ["--update-baseline"]):
        with pytest.raises(SystemExit) as exc:
            main([str(doc), "--baseline", str(path), *extra])
        assert exc.value.code == 2  # an input error, not a crash (exit 3)
        assert "malformed entry" in capsys.readouterr().err


def test_update_baseline_fills_an_empty_file(tmp_path, monkeypatch, capsys):
    # `touch baseline.json`, then --update-baseline: the error was JSON's
    # "Expecting value: line 1 column 1".
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / "doc.rst"
    doc.write_text(".. module:: sample_pkg\n\n.. function:: loads(data)\n")
    path = tmp_path / "b.json"
    path.touch()
    assert main([str(doc), "--baseline", str(path), "--update-baseline"]) == 0
    assert load_baseline(path) == {("sample_pkg.loads", "data", "SD001")}
    # Read as a baseline, an empty file is still an error, and says why.
    path.write_text("")
    with pytest.raises(BaselineError, match="not a sigdrift baseline"):
        load_baseline(path)
