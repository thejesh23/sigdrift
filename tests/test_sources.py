from pathlib import Path

from sigdrift.sources import iter_doc_files, parse_doc


def test_iter_doc_files_finds_rst_and_md_and_skips_junk(tmp_path):
    for rel in ["a.rst", "b.md", "sub/c.md", "c.txt", ".venv/x.md", "_build/y.rst", "node_modules/z.md"]:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    found = [p.relative_to(tmp_path).as_posix() for p in iter_doc_files([tmp_path])]
    assert sorted(found) == ["a.rst", "b.md", "sub/c.md"]


def test_files_given_directly_are_kept(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("")
    assert iter_doc_files([path]) == [path]


def test_parse_doc_picks_parser_by_suffix_or_type():
    rst = ".. function:: f(a)\n"
    md = "```{function} f(a)\n```\n"
    assert [s.qualname for s in parse_doc(Path("x.rst"), rst)] == ["f"]
    assert [s.qualname for s in parse_doc(Path("x.md"), md)] == ["f"]
    assert parse_doc(Path("x.md"), rst) == []
    # Unknown suffixes are read as RST unless a type is given.
    assert [s.qualname for s in parse_doc(Path("x.txt"), rst)] == ["f"]
    assert [s.qualname for s in parse_doc(Path("x.txt"), md, "markdown")] == ["f"]


def test_a_build_folder_with_pages_right_in_it_is_a_docs_folder(tmp_path):
    # SQLAlchemy's docs are in doc/build. Output has folders of its own.
    for name in ("doc/build/index.rst", "doc/build/core/api.rst", "doc/build/_build/x.rst",
                 "pkg/build/lib/pkg/notes.rst", "pkg/index.md"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    assert [p.relative_to(tmp_path).as_posix() for p in iter_doc_files([tmp_path])] == [
        "doc/build/core/api.rst", "doc/build/index.rst", "pkg/index.md"
    ]
