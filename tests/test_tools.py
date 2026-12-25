"""The tools the nightly checks run (.github/workflows/nightly-checks.yml)
must keep working: a short run of each, and the fuzzer's verdicts."""

import importlib.util
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sigdrift.sources import parse_doc

TOOLS = Path(__file__).parent.parent / "tools"


def run(tool, *args, cwd):
    return subprocess.run(
        [sys.executable, str(TOOLS / tool), *map(str, args)], cwd=cwd, capture_output=True, text=True
    )


@pytest.fixture(scope="module")
def fuzz():
    spec = importlib.util.spec_from_file_location("fuzz_tool", TOOLS / "fuzz.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_pages_depend_only_on_the_seed(tmp_path):
    for name in ("a", "b"):
        result = run("generate_pages.py", tmp_path / name, "--rst", "20", "--md", "20", "--seed", "3", cwd=tmp_path)
        assert result.returncode == 0, result.stderr
    names = sorted(p.name for p in (tmp_path / "a").iterdir())
    assert len(names) == 42  # 40 pages, index.rst and conf.py
    # A failed night can be repeated from its seed alone.
    assert all((tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes() for name in names)


def test_generated_pages_hold_signatures_in_both_formats(tmp_path):
    assert run("generate_pages.py", tmp_path, "--rst", "20", "--md", "20", cwd=tmp_path).returncode == 0
    rst = sum(len(parse_doc(p)) for p in tmp_path.glob("r*.rst"))
    md = sum(len(parse_doc(p)) for p in tmp_path.glob("m*.md"))
    assert rst > 20 and md > 20


def test_generated_pages_nest_directives_under_dotted_names(tmp_path):
    # What 1.0.1 read wrong and the generator could not show: a directive
    # nested in an attribute (or the like) that has a dotted name.
    assert run("generate_pages.py", tmp_path, "--rst", "300", "--md", "0", "--seed", "4", cwd=tmp_path).returncode == 0
    opening = re.compile(r"^( *)\.\. (?:py:)?(?:attribute|data|property|decorator|type)::\s+\w+\.\w")
    nested = re.compile(r"^( +)(?:[*-] )?\.\. (?:py:)?(?:function|method|class)::")
    found = 0
    for page in tmp_path.glob("r*.rst"):
        lines = page.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            match = opening.match(line)
            if not match:
                continue
            for below in lines[i + 1 :]:
                if below.strip() and len(below) - len(below.lstrip()) <= len(match[1]):
                    break  # the directive's content has ended
                if nested.match(below):
                    found += 1
                    break
    assert found >= 3


def test_generated_pages_put_directives_in_csv_tables(tmp_path):
    assert run("generate_pages.py", tmp_path, "--rst", "200", "--md", "200", "--seed", "4", cwd=tmp_path).returncode == 0
    in_rst = re.compile(r'^ +"?\.\. (?:py:)?(?:function|method|class)::')
    in_md = re.compile(r'^"?```\{(?:function|method|class)\}')
    found = {"rst": 0, "md": 0}
    for page in sorted(tmp_path.glob("[rm]*.*")):
        lines = page.read_text(encoding="utf-8").splitlines()
        kind, cell = ("rst", in_rst) if page.suffix == ".rst" else ("md", in_md)
        for i, line in enumerate(lines):
            if "csv-table" in line and any(cell.match(below) for below in lines[i + 1 : i + 8]):
                found[kind] += 1
    assert found["rst"] >= 3 and found["md"] >= 3, found


def test_generated_pages_put_directives_in_tables(tmp_path):
    assert run("generate_pages.py", tmp_path, "--rst", "300", "--md", "0", "--seed", "4", cwd=tmp_path).returncode == 0
    in_grid = re.compile(r"^ *\|.*\.\. (?:py:)?(?:function|method|class)::")
    simple_top = re.compile(r"^ *=+( +=+)+$")
    in_simple = re.compile(r"^ *(?:\S.*)?\.\. (?:py:)?(?:function|method|class)::")
    found = {"grid": 0, "simple": 0}
    for page in sorted(tmp_path.glob("r*.rst")):
        lines = page.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if in_grid.match(line):
                found["grid"] += 1
            elif simple_top.match(line) and i + 1 < len(lines) and in_simple.match(lines[i + 1]):
                found["simple"] += 1
    assert found["grid"] >= 10 and found["simple"] >= 5, found


def test_generated_pages_put_fences_in_every_block_of_markdown(tmp_path):
    assert run("generate_pages.py", tmp_path, "--rst", "0", "--md", "400", "--seed", "4", cwd=tmp_path).returncode == 0
    fence = r"(?:`{3,}|~{3,}|:{3,})\{"
    kinds = {
        "a block quote": re.compile(rf"^ ?> ?{fence}"),
        "a list item": re.compile(rf"^(?:[-*+]|\d+[.)]) +{fence}"),
        "a footnote": re.compile(rf"^\[\^\w+\]: {fence}"),
        "a definition": re.compile(rf"^[:~] +{fence}"),
        "a field": re.compile(rf"^:[\w ]+: {fence}"),
        "an html comment": re.compile(r"^<!--"),
        "text after a directive's name": re.compile(rf"^{fence}\w+\}} First line"),
    }
    found = dict.fromkeys(kinds, 0)
    for page in sorted(tmp_path.glob("m*.md")):
        for line in page.read_text(encoding="utf-8").splitlines():
            for kind, pattern in kinds.items():
                found[kind] += bool(pattern.match(line))
    assert all(count >= 5 for count in found.values()), found


def test_the_block_reader_agrees_with_markdown_it(tmp_path):
    markdown_it = pytest.importorskip("markdown_it")
    plugins = pytest.importorskip("mdit_py_plugins")
    pytest.importorskip("myst_parser")

    def version(module):
        return tuple(int(part) for part in re.match(r"(\d+)\.(\d+)", module.__version__).groups())

    # An older one reads a few pages in a hundred thousand differently
    # (docs/reference.md, "Versions"): whether one is among these is chance.
    if version(markdown_it) < (4, 4) or version(plugins) < (0, 8):
        pytest.skip("the block reader follows markdown-it-py 4.4 and mdit-py-plugins 0.8")
    result = run("compare_blocks.py", "--count", "3000", "--seed", "7", cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "3000 pages: 0 read differently, 0 that sigdrift fails on" in result.stdout


def test_the_comparison_with_sphinx_leaves_nothing_behind(tmp_path):
    # A build of 5,000 pages writes more than a gigabyte. The tool used to
    # leave it in the temporary folder, and a day of comparisons filled a disk.
    pytest.importorskip("myst_parser")
    pages, scratch = tmp_path / "pages", tmp_path / "scratch"
    scratch.mkdir()
    # With the switches for the oldest Sphinx, so that any Sphinx can build the pages.
    made = run("generate_pages.py", pages, "--rst", "6", "--md", "4", "--seed", "2", "--no-type", "--no-breaks",
               cwd=tmp_path)
    assert made.returncode == 0, made.stderr
    env = {**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch), "TMP": str(scratch)}
    result = subprocess.run(
        [sys.executable, str(TOOLS / "compare_readers.py"), str(pages)], cwd=tmp_path, env=env,
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "signatures from Sphinx" in result.stdout
    assert list(scratch.iterdir()) == []


def test_a_short_fuzz_run_finds_nothing(tmp_path):
    result = run("fuzz.py", "--seconds", "2", "--seed", "5", "--out", tmp_path / "failures", cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 kind(s) of failure" in result.stdout
    assert not list((tmp_path / "failures").iterdir())


def test_the_fuzzer_calls_a_crash_a_crash(fuzz, tmp_path, monkeypatch):
    def crashes(kind, text, scratch):
        raise IndexError("list index out of range")

    monkeypatch.setattr(fuzz, "run_input", crashes)
    what, details = fuzz.judge("rst", "text", tmp_path / "x.po", slow=0.5, hang=20)
    assert what == "IndexError" and "list index out of range" in details


def test_the_fuzzer_calls_a_slow_input_slow_only_if_it_stays_slow(fuzz, tmp_path, monkeypatch):
    calls = []

    def slow_once(kind, text, scratch):
        calls.append(1)
        if len(calls) == 1:
            time.sleep(0.2)  # a busy machine, not a slow pattern

    monkeypatch.setattr(fuzz, "run_input", slow_once)
    assert fuzz.judge("rst", "text", tmp_path / "x.po", slow=0.1, hang=20) is None
    assert len(calls) >= 2  # measured again, and fast

    monkeypatch.setattr(fuzz, "run_input", lambda kind, text, scratch: time.sleep(0.2))
    what, details = fuzz.judge("rst", "text", tmp_path / "x.po", slow=0.1, hang=20)
    assert what == "slow" and "the limit is 0.1" in details


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="no alarms on Windows")
def test_the_fuzzer_stops_an_input_that_hangs(fuzz, tmp_path, monkeypatch):
    def hangs(kind, text, scratch):
        while True:
            pass

    monkeypatch.setattr(fuzz, "run_input", hangs)
    previous = signal.getsignal(signal.SIGALRM)
    fuzz.install_alarm()
    try:
        start = time.perf_counter()
        what, _ = fuzz.judge("rst", "text", tmp_path / "x.po", slow=0.5, hang=0.2)
    finally:
        signal.signal(signal.SIGALRM, previous)
    assert what == "hang" and time.perf_counter() - start < 5


def test_the_fuzzer_accepts_what_the_command_line_reports_as_bad_input(fuzz, tmp_path):
    scratch = tmp_path / "x.po"
    # A .po file that is not one, a charset Python cannot decode, a signature
    # that does not parse: input errors, not failures.
    assert fuzz.judge("po", "not a po file", scratch, slow=5, hang=20) is None
    header = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=undefined\\n"\n'
    assert fuzz.judge("po", header, scratch, slow=5, hang=20) is None
    assert fuzz.judge("rst", ".. function:: f(a, b='unclosed)\n", scratch, slow=5, hang=20) is None


def test_the_checker_agrees_with_real_calls(tmp_path):
    # tools/oracle.py writes callables, documents them right and wrong, and
    # calls each documented keyword: sigdrift must agree with Python.
    result = run("oracle.py", "--count", "400", "--seed", "3", "--out", tmp_path / "out", cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 kind(s) of failure" in result.stdout


def test_the_oracle_catches_a_checker_that_ignores_single_dispatch(tmp_path, monkeypatch):
    # The tool is only worth running if it fails on a known bug: 1.0.5 read
    # a singledispatch function's first parameter as a keyword.
    script = tmp_path / "broken.py"
    script.write_text(
        "import runpy, sys\n"
        "import sigdrift.check as check\n"
        "check._SINGLEDISPATCH_CODE = object()\n"
        f"sys.argv = ['oracle.py', '--count', '2000', '--seed', '1', '--out', {str(tmp_path / 'out')!r}]\n"
        f"runpy.run_path({str(TOOLS / 'oracle.py')!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    result = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, cwd=tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "singledispatch" in result.stdout
