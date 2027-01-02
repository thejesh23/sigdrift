import io
from textwrap import dedent

import pytest

pytest.importorskip("sphinx")

from sphinx.application import Sphinx  # noqa: E402
from sphinx.util.docutils import docutils_namespace  # noqa: E402

INDEX = dedent(
    """\
    Sample
    ======

    .. module:: sample_pkg

    .. function:: loads(data, *, fmt=None)

       Wrong name: the real parameter is ``value``.

    .. function:: only_positional(data)

    .. sigdrift: ignore
    .. method:: Widget.resize(w, h)

    .. function:: takes_kwargs(**options)
    """
)


def build(tmp_path, conf="", warningiserror=False, files=None, mkdir=True):
    src = tmp_path / "src"
    src.mkdir(exist_ok=not mkdir)
    (src / "conf.py").write_text('extensions = ["sigdrift.sphinxext"]\n' + conf)
    for name, text in (files or {"index.rst": INDEX}).items():
        (src / name).write_text(text)
    warnings = io.StringIO()
    # Isolate docutils' global registries between the builds in this process.
    with docutils_namespace():
        app = Sphinx(
            src, src, tmp_path / "out", tmp_path / "doctrees", "html",
            status=io.StringIO(), warning=warnings, freshenv=True,
            warningiserror=warningiserror,
        )
        app.build()
    return app, warnings.getvalue()


def test_findings_become_warnings_with_location(tmp_path):
    _, warnings = build(tmp_path)
    lines = [line for line in warnings.splitlines() if "sigdrift" in line or "SD0" in line]
    assert len(lines) == 1, warnings
    assert "index.rst:6" in lines[0]
    assert "SD001 sample_pkg.loads: 'data' is not accepted as a keyword; the real name is 'value'" in lines[0]


def test_a_form_of_another_platform_is_left_alone_as_on_the_command_line(tmp_path):
    page = dedent(
        """\
        Sample
        ======

        .. module:: sample_pkg

        .. function:: loads(value, *, fmt=None)
                      loads(value, *, fmt=None, strict=False)

           The second form exists on some platforms only.

        .. function:: only_positional(data, /, strict=False)
        """
    )
    _, warnings = build(tmp_path, files={"index.rst": page})
    lines = [line for line in warnings.splitlines() if "SD0" in line]
    assert len(lines) == 1, warnings
    assert "SD003 sample_pkg.only_positional: no parameter named 'strict'" in lines[0]


def test_ignore_comment_renders_nothing(tmp_path):
    build(tmp_path)
    html = (tmp_path / "out" / "index.html").read_text()
    assert "sigdrift" not in html


def test_config_values(tmp_path):
    # SD001 is selected, so only sigdrift_ignore can silence loads.
    _, warnings = build(
        tmp_path,
        'sigdrift_select = ["SD001", "SD002"]\nsigdrift_ignore = ["sample_pkg.loads"]\n',
    )
    assert "sample_pkg.loads" not in warnings
    assert "sample_pkg.only_positional: 'data' is positional-only" in warnings


def test_suppress_warnings_by_code(tmp_path):
    app, warnings = build(tmp_path, 'suppress_warnings = ["sigdrift.SD001"]\n')
    assert "SD001" not in warnings
    assert app.statuscode == 0


def test_warning_is_error_fails_the_build(tmp_path):
    from sphinx.errors import SphinxWarning

    # Sphinx < 8 raises at the first warning; newer versions finish and set the status.
    try:
        app, _ = build(tmp_path, warningiserror=True)
    except SphinxWarning as exc:
        assert "SD001" in str(exc)
    else:
        assert app.statuscode == 1


MYST_INDEX = dedent(
    """\
    # Sample

    ```{module} sample_pkg
    ```

    ```{function} loads(data, *, fmt=None)
    ```

    % sigdrift: ignore
    ```{method} Widget.resize(w, h)
    ```
    """
)


def test_myst_pages(tmp_path):
    pytest.importorskip("myst_parser")
    _, warnings = build(
        tmp_path,
        'extensions.append("myst_parser")\n',
        files={"index.md": MYST_INDEX},
    )
    lines = [line for line in warnings.splitlines() if "SD0" in line]
    assert len(lines) == 1, warnings
    assert "index.md:6" in lines[0] and "SD001 sample_pkg.loads" in lines[0]


def test_baseline_silences_accepted_findings(tmp_path):
    base = tmp_path / "src-baseline.json"
    base.write_text('{"version": 1, "findings": [{"name": "sample_pkg.loads", "param": "data", "code": "SD001"}]}\n')
    # repr() keeps Windows paths (C:\\Users\\...) valid inside conf.py.
    _, warnings = build(tmp_path, f"sigdrift_baseline = {str(base)!r}\n")
    assert "SD0" not in warnings, warnings


def test_baseline_path_is_relative_to_conf_py(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "accepted.json").write_text(
        '{"version": 1, "findings": [{"name": "sample_pkg.loads", "param": "data", "code": "SD001"}]}\n'
    )
    _, warnings = build(tmp_path, 'sigdrift_baseline = "accepted.json"\n', mkdir=False)
    assert "SD0" not in warnings, warnings


def test_missing_baseline_is_a_warning(tmp_path):
    _, warnings = build(tmp_path, 'sigdrift_baseline = "nope.json"\n')
    assert "baseline file not found" in warnings


def test_default_module_setting(tmp_path):
    page = "Sample\n======\n\n.. function:: loads(data, *, fmt=None)\n"
    _, warnings = build(tmp_path, 'sigdrift_default_module = "sample_pkg"\n', files={"index.rst": page})
    assert "SD001 sample_pkg.loads" in warnings


def test_mistyped_settings_warn_instead_of_checking_nothing(tmp_path):
    _, warnings = build(tmp_path, 'sigdrift_reader = "sources"\nsigdrift_select = ["sd001", "SD009"]\n')
    assert "sigdrift_reader must be one of" in warnings
    assert "unknown code(s) SD009" in warnings
    # Lowercase codes still work, and the default reader is used.
    assert "SD001 sample_pkg.loads" in warnings


def test_nothing_importable_is_a_warning(tmp_path):
    page = "Sample\n======\n\n.. module:: sample_pkg.broken\n\n.. function:: loads(data)\n"
    _, warnings = build(tmp_path, files={"index.rst": page})
    assert "none of the 1 documented name(s) could be imported" in warnings


def test_parallel_build_reports_every_page_and_adds_up(tmp_path):
    # Sphinx reads in parallel only above five pages (and only where it can fork).
    page = "Page\n====\n\n.. module:: sample_pkg\n\n.. function:: loads(data{n}, *, fmt=None)\n"
    files = {f"page{n}.rst": page.format(n=n) for n in range(8)}
    files["index.rst"] = "Index\n=====\n\n.. toctree::\n\n" + "".join(f"   page{n}\n" for n in range(8))
    src = tmp_path / "src"
    src.mkdir()
    (src / "conf.py").write_text('extensions = ["sigdrift.sphinxext"]\n')
    for name, text in files.items():
        (src / name).write_text(text)
    status, warnings = io.StringIO(), io.StringIO()
    with docutils_namespace():
        app = Sphinx(
            src, src, tmp_path / "out", tmp_path / "doctrees", "dummy",
            status=status, warning=warnings, freshenv=True, parallel=2,
        )
        app.build()
    found = sorted(line.split("'")[1] for line in warnings.getvalue().splitlines() if "SD001" in line)
    assert found == [f"data{n}" for n in range(8)]
    assert "sigdrift: 8 checked signature(s); 0 unresolved, 0 without a signature" in status.getvalue()


def test_a_projects_own_directive_is_read_when_mapped(tmp_path):
    conf = dedent(
        """\
        from sphinx.domains.python import PyFunction

        def setup(app):
            app.add_directive_to_domain("py", "asyncfunction", PyFunction)

        sigdrift_directives = {"asyncfunction": "function"}
        """
    )
    page = "Sample\n======\n\n.. module:: sample_pkg\n\n.. asyncfunction:: loads(data)\n"
    _, warnings = build(tmp_path, conf=conf, files={"index.rst": page})
    assert "SD001 sample_pkg.loads: 'data'" in warnings, warnings
    (tmp_path / "unmapped").mkdir()
    _, warnings = build(tmp_path / "unmapped", conf=conf.replace("sigdrift_directives", "_unused"),
                        files={"index.rst": page})
    assert "SD001" not in warnings


def test_an_old_baseline_name_with_the_default_module_twice_still_matches(tmp_path):
    import json

    page = "Sample\n======\n\n.. function:: sample_pkg.loads(data)\n"
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.json").write_text(json.dumps(
        {"version": 1, "findings": [{"name": "sample_pkg.sample_pkg.loads", "param": "data", "code": "SD001"}]}
    ))
    conf = 'sigdrift_default_module = "sample_pkg"\nsigdrift_baseline = "b.json"\n'
    _, warnings = build(tmp_path, conf=conf, files={"index.rst": page}, mkdir=False)
    assert "SD001" not in warnings, warnings


def test_mapped_directive_keys_are_read_like_the_command_line(tmp_path):
    conf = dedent(
        """\
        import functools
        from sphinx.domains.python import PyFunction

        def setup(app):
            app.add_directive("asyncfunction", PyFunction)

        sigdrift_directives = {"py:asyncfunction": "function"}
        """
    )
    page = "Sample\n======\n\n.. module:: sample_pkg\n\n.. asyncfunction:: loads(data)\n"
    _, warnings = build(tmp_path, conf=conf, files={"index.rst": page})
    assert "SD001 sample_pkg.loads: 'data'" in warnings, warnings


def test_settings_that_check_nothing_are_warned_about(tmp_path):
    _, warnings = build(tmp_path, "sigdrift_select = []\n")
    assert "sigdrift_select is empty" in warnings
    _, warnings = build(tmp_path, "sigdrift_directives = None\n", mkdir=False)
    assert "SD001" in warnings
    _, warnings = build(tmp_path, 'sigdrift_directives = {"thing": "func", "fn": "function"}\n', mkdir=False)
    assert "sigdrift_directives: unknown kind(s) 'thing': 'func'" in warnings and "SD001" in warnings


def test_the_summary_counts_signatures_that_cannot_be_parsed(tmp_path):
    page = "T\n=\n\n.. module:: sample_pkg\n\n.. function:: loads(value)\n\n.. function:: loads(value='x)\n"
    app, _ = build(tmp_path, files={"index.rst": page})
    assert "1 checked signature(s); 0 unresolved, 0 without a signature, 1 unparsable" in app._status.getvalue()


def test_a_field_keeps_the_underscore_at_the_end_of_its_name(tmp_path):
    # RST reads ``type_`` as a link named "type"; the parameter is ``type_``.
    page = dedent(
        """\
        T
        =

        .. module:: sample_pkg

        .. function:: reserved(type_, class__=None)

           :param type_: The type.
           :arg str class__: The class.
           :param typ_: No such parameter.
        """
    )
    _, warnings = build(tmp_path, files={"index.rst": page})
    lines = [line for line in warnings.splitlines() if "SD0" in line]
    assert len(lines) == 1 and "index.rst:10" in lines[0] and "':param typ_:'" in lines[0], warnings
