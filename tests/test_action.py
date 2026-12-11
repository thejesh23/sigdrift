"""The GitHub Action's inline script, run the way action.yml runs it."""

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

ACTION = Path(__file__).resolve().parent.parent / "action.yml"


def _step():
    text = ACTION.read_text(encoding="utf-8")
    found = re.search(r'\n( +)"\$PYTHON" ([^\n]*?) <<\'EOF\'\n(.*?)\n\1EOF\n', text, re.S)
    assert found, "check step not found in action.yml"
    return shlex.split(found[2]), dedent(found[3])


def run_action(cwd, *, paths="docs", args="", pythonpath=None):
    """Run the step in ``cwd``, which is also the workspace, as in a workflow."""
    flags, script = _step()
    env = {**os.environ, "COMMAND": "check", "PATHS": paths, "SOURCE": "", "BASELINE": "", "ARGS": args}
    src = str(Path(__file__).resolve().parent.parent / "src")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (pythonpath, src) if p)
    env["GITHUB_WORKSPACE"] = str(cwd)
    return subprocess.run(
        [sys.executable, *flags], input=script, cwd=cwd, env=env, capture_output=True, text=True
    )


def test_the_installed_package_is_imported_not_the_checkout(tmp_path):
    """A flat-layout checkout whose package needs building (a compiled
    extension) must not shadow the installed copy."""
    (tmp_path / "repo" / "flatpkg").mkdir(parents=True)
    (tmp_path / "repo" / "flatpkg" / "__init__.py").write_text("from ._speedups import loads\n")
    (tmp_path / "repo" / "docs").mkdir()
    (tmp_path / "repo" / "docs" / "api.rst").write_text(".. module:: flatpkg\n\n.. function:: loads(data)\n")
    (tmp_path / "site" / "flatpkg").mkdir(parents=True)
    (tmp_path / "site" / "flatpkg" / "__init__.py").write_text("def loads(value): pass\n")
    result = run_action(tmp_path / "repo", pythonpath=str(tmp_path / "site"))
    assert result.returncode == 1, result.stderr
    assert "::error file=docs/api.rst,line=3,title=sigdrift SD001::" in result.stdout


@pytest.mark.parametrize("field", ["paths", "args"])
def test_an_unbalanced_quote_is_a_usage_error(tmp_path, field):
    result = run_action(tmp_path, **{field: "docs 'x"})
    assert result.returncode == 2
    assert result.stdout.startswith("::error::sigdrift: cannot split paths or args")
