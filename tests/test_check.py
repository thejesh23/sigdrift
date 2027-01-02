import sys
from pathlib import Path

import pytest

from sigdrift.check import ALL_CODES, Resolver, check_signatures
from sigdrift.rst import DocSignature


def sig(qualname, params, module="sample_pkg", directive="function"):
    return DocSignature(Path("doc.rst"), 1, directive, module, qualname, params)


def findings(*sigs, **kwargs):
    kwargs.setdefault("select", ALL_CODES)
    return [(f.code, f.param, f.suggestion) for f in check_signatures(sigs, **kwargs).findings]


def test_correct_docs_have_no_findings():
    assert findings(sig("loads", "value, *, fmt=None")) == []


def test_renamed_parameter_suggests_real_name():
    assert findings(sig("loads", "data, *, fmt=None")) == [("SD001", "data", "value")]


def test_renamed_keyword_only_uses_closest_name():
    assert findings(sig("loads", "value, *, fmts=None")) == [("SD001", "fmts", "fmt")]


def test_positional_only_without_slash():
    assert findings(sig("only_positional", "data")) == [("SD002", "data", None)]
    assert findings(sig("only_positional", "buf")) == [("SD002", "buf", None)]
    assert findings(sig("only_positional", "data, /")) == []


def test_positional_only_is_opt_in():
    assert findings(sig("only_positional", "data"), select=("SD001", "SD003")) == []
    report = check_signatures([sig("only_positional", "data")])
    assert report.findings == []


def test_unknown_parameter():
    assert findings(sig("Widget.resize", "width, height, depth", directive="method")) == [("SD003", "depth", None)]


def test_var_keyword_accepts_anything():
    assert findings(sig("takes_kwargs", "anything, *, at_all")) == []


def test_params_absorbed_by_star_args_are_positional_descriptions():
    assert findings(sig("varargs", "first, second, third")) == []


def test_methods_drop_self_but_static_methods_do_not():
    assert findings(sig("Widget.resize", "width, height", directive="method")) == []
    assert findings(sig("Widget.build", "spec", directive="staticmethod")) == []
    assert findings(sig("Widget.from_dict", "mapping", directive="classmethod")) == []
    assert findings(sig("Widget.resize", "self, w, height", directive="method")) == [("SD001", "w", "width")]


def test_class_signature_is_the_constructor():
    assert findings(sig("Widget", "size, colour='red'", directive="class")) == []
    assert findings(sig("Widget", "length", directive="class")) == [("SD001", "length", "size")]


def test_class_directive_listing_bases_is_skipped():
    assert findings(sig("Gadget", "Widget", directive="class")) == []


def test_bracketed_params_are_skipped_unless_asked():
    assert findings(sig("loads", "[data]")) == []
    assert findings(sig("loads", "[data]"), include_brackets=True) == [("SD001", "data", "value")]


@pytest.mark.parametrize(
    "pattern", ["sample_pkg.loads", "sample_pkg.loads:data", "sample_pkg.*", "*:data"]
)
def test_ignore_patterns(pattern):
    assert findings(sig("loads", "data"), ignore=[pattern]) == []


def test_missing_module_is_unresolved_not_builtins():
    # lzma.open must never be compared with builtins.open.
    report = check_signatures([sig("open", "nonsense", module="no_such_module_xyz")])
    assert report.findings == [] and len(report.unresolved) == 1


def test_builtins_fallback_without_module():
    assert findings(sig("len", "obj", module=None)) == [("SD002", "obj", None)]


def test_skip_modules_are_never_imported():
    report = check_signatures([sig("loads", "data")], resolver=Resolver(skip_modules=["sample_pkg"]))
    assert report.findings == [] and len(report.unresolved) == 1


def test_alias_resolves_doc_only_names():
    resolver = Resolver(aliases={"sample_pkg.widget": "sample_pkg.Widget"})
    report = check_signatures([sig("widget.resize", "w, height", directive="method")], select=ALL_CODES, resolver=resolver)
    assert [(f.code, f.suggestion) for f in report.findings] == [("SD001", "width")]


def test_signatures_without_params_are_not_counted():
    report = check_signatures([sig("loads", None)])
    assert report.checked == 0


def test_inline_ignore_comment():
    from dataclasses import replace

    base = sig("loads", "data, *, fmts=None")
    assert findings(replace(base, ignored=frozenset({"*"}))) == []
    assert findings(replace(base, ignored=frozenset({"data"}))) == [("SD001", "fmts", "fmt")]


def test_lambda_default_is_not_split_into_parameters():
    assert findings(sig("charset", "response, resolver=lambda r, b: 'utf-8', *, strict=False")) == []


def test_name_of_real_var_positional_is_a_positional_description():
    # aiohttp documents add_fields(fields) for def add_fields(self, *fields).
    assert findings(sig("gather", "items")) == []


def test_cython_like_methods_drop_self():
    # h5py's AttributeManager methods are wrapped by a Cython decorator.
    assert findings(sig("Store.put", "name, value", directive="method")) == []
    assert findings(sig("Store.put", "name, val", directive="method")) == [("SD001", "val", "value")]


def test_page_without_module_falls_back_to_builtins_and_says_so():
    # funcy documents its own all(pred, seq) on a page with no module directive.
    report = check_signatures([sig("all", "pred, seq", module=None)], select=ALL_CODES)
    assert [s.qualname for s in report.via_builtins] == ["all"]
    assert report.findings  # compared with builtins.all(iterable, /): a false match


def test_default_module_checks_the_package_instead():
    report = check_signatures([sig("all", "pred, seq", module=None)], select=ALL_CODES, default_module="sample_pkg")
    assert report.findings == [] and report.via_builtins == [] and report.checked == 1


def test_default_module_still_reports_real_drift_with_full_names():
    report = check_signatures([sig("loads", "data", module=None)], default_module="sample_pkg")
    assert [(f.name, f.param, f.suggestion) for f in report.findings] == [("sample_pkg.loads", "data", "value")]


def test_default_module_keeps_absolute_names_working():
    report = check_signatures([sig("sample_pkg.loads", "data", module=None)], default_module="sample_pkg")
    assert [f.suggestion for f in report.findings] == ["value"]


def test_ignore_patterns_see_the_default_module():
    report = check_signatures([sig("loads", "data", module=None)], default_module="sample_pkg", ignore=["sample_pkg.loads"])
    assert report.findings == []


def test_function_directive_keeps_the_first_parameter():
    # numba documents cuda.shared.array(shape, type) with `.. function::`:
    # a plain function in a class body, called on the class.
    assert findings(sig("shared.array", "shape, dtype")) == []
    assert findings(sig("shared.array", "shape, type")) == [("SD001", "type", "dtype")]


def test_double_underscore_parameters_are_positional_only_by_convention():
    # def __call__(self, __values) is stored as _RowMaker__values.
    assert findings(sig("RowMaker.__call__", "values", directive="method")) == [("SD002", "values", None)]
    assert check_signatures([sig("RowMaker.__call__", "values", directive="method")]).findings == []


def test_name_swallowed_by_var_keyword_leaving_required_param_unset():
    # assertRaises(exception, callable, ...) documenting (expected_exception, *args, **kwargs)
    doc = sig("Case.assert_raises", "exception, callable, *args, **kwds", directive="method")
    assert findings(doc) == [("SD001", "exception", "expected_exception")]
    ok = sig("Case.assert_raises", "expected_exception, callable, *args, **kwds", directive="method")
    assert findings(ok) == []


def test_var_keyword_with_optional_counterpart_stays_quiet():
    # UserDict([initialdata]) documenting (dict=None, /, **kwargs): an optional extra
    assert findings(sig("Case.options", "initialdata", directive="method")) == []


def test_swallowed_name_with_positional_only_counterpart_is_sd002():
    assert findings(sig("Case.pick", "name", directive="method")) == [("SD002", "name", None)]
    assert findings(sig("Case.pick", "name", directive="method"), select=("SD001", "SD003")) == []


def test_explicit_empty_module_keeps_the_name_as_written():
    # `:module:` with no value: the dotted name is complete, so default-module doesn't apply.
    doc = sig("sample_pkg.loads", "data", module="")
    assert findings(doc, default_module="other_pkg") == [("SD001", "data", "value")]


def fields_findings(text, **kwargs):
    from sigdrift.rst import parse_rst

    kwargs.setdefault("select", ALL_CODES)
    sigs = parse_rst(Path("doc.rst"), text)
    return [(f.line, f.code, f.param, f.suggestion) for f in check_signatures(sigs, **kwargs).findings]


def test_param_fields_matching_the_code_are_fine():
    text = """.. module:: sample_pkg

.. class:: Widget(size, colour='red')

   :param int size: How big.
   :type size: int
   :keyword colour: Its colour.
"""
    assert fields_findings(text) == []


def test_stale_param_field_after_a_signature_rename():
    # pyca/cryptography#16136: the signature was renamed, its :param was not.
    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None)

   :param bytes data: The input.
   :type data: bytes
"""
    assert fields_findings(text) == [
        (5, "SD004", "data", "value"),
        (6, "SD004", "data", "value"),
    ]


def test_stale_param_field_uses_the_closest_name():
    text = """.. module:: sample_pkg

.. method:: Widget.resize(width, height)

   :param wdth: Width.
   :param height: Height.
"""
    assert fields_findings(text) == [(5, "SD004", "wdth", "width")]


def test_param_fields_of_a_class_without_parentheses_are_checked():
    text = """.. module:: sample_pkg

.. class:: Widget

   :param size: How big.
   :param colour_name: Its colour.
"""
    assert fields_findings(text) == [(6, "SD004", "colour_name", "colour")]


def test_field_named_in_the_signature_is_left_to_the_signature_check():
    text = """.. module:: sample_pkg

.. function:: loads(data, *, fmt=None)

   :param data: The input.
"""
    assert fields_findings(text) == [(3, "SD001", "data", "value")]


def test_param_fields_of_star_callables_stay_quiet():
    text = """.. module:: sample_pkg

.. function:: takes_kwargs(**options)

   :keyword strict: Anything goes into options.

.. function:: varargs(first, *rest)

   :param second: Part of rest.
"""
    assert fields_findings(text) == []


def test_unresolved_field_missing_from_the_documented_signature():
    text = """.. module:: not_a_real_module

.. function:: parse(source, strict=False)

   :param src: The text.
   :param strict: Whether to be strict.
"""
    assert fields_findings(text) == [(5, "SD004", "src", None)]


def test_unresolved_fields_stay_quiet_when_the_signature_is_open_ended():
    text = """.. module:: not_a_real_module

.. function:: parse(source, **options)

   :param strict: Passed through options.

.. function:: render

   :param page: No parameter list was written.
"""
    assert fields_findings(text) == []


def test_fields_may_describe_any_overload():
    text = """.. module:: not_a_real_module

.. function:: pack(value)
              pack(value, width)

   :param width: Only for the second form.
"""
    assert fields_findings(text) == []


def test_field_check_honours_ignores_and_select():
    text = """.. module:: sample_pkg

.. sigdrift: ignore data
.. function:: loads(value, *, fmt=None)

   :param data: The input.
"""
    assert fields_findings(text) == []
    stale = text.replace(".. sigdrift: ignore data\n", "")
    assert fields_findings(stale, ignore=["sample_pkg.loads:data"]) == []
    assert fields_findings(stale, select=("SD001", "SD003")) == []


def test_field_suggestion_skips_cls():
    text = """.. module:: sample_pkg

.. method:: Token.__new__(cls, text, lang)

   :param value: The text.
   :param lang: Language.
"""
    assert fields_findings(text) == [(5, "SD004", "value", "text")]


def test_fields_for_positional_only_parameters_may_use_any_name():
    text = """.. module:: sample_pkg

.. function:: only_positional

   :param int index: The C code calls it something else.
"""
    assert fields_findings(text) == []


def test_unresolved_loose_signatures_are_trusted_over_the_parse():
    text = """.. module:: not_a_real_module

.. method:: serve(objects [host=None, use_ns=True])

   :param objects: The objects.
   :param host: Where.
   :type ns: bool

.. method:: compute(...)

   :param source: Anything.
"""
    assert fields_findings(text) == [(7, "SD004", "ns", None)]


def test_inspect_failing_on_an_object_means_no_signature(monkeypatch):
    # select.epoll.register on Linux: inspect.signature raises AttributeError.
    import inspect

    import sample_pkg
    import sigdrift.check

    real = inspect.signature

    def fake(obj, *args, **kwargs):
        if obj is sample_pkg.loads:
            raise AttributeError("'builtin_function_or_method' object has no attribute 'EPOLLIN'")
        return real(obj, *args, **kwargs)

    monkeypatch.setattr(sigdrift.check.inspect, "signature", fake)
    report = check_signatures([sig("loads", "data")], select=ALL_CODES)
    assert report.findings == []
    assert [s.qualname for s in report.no_signature] == ["loads"]


def test_wrapper_with_its_own_parameters_decides():
    # llvmlite: inspect.signature shows the wrapped (lhs, rhs, name=''), but
    # the wrapper that runs takes flags=() too.
    assert findings(sig("binop", "lhs, rhs, name='', flags=()")) == []
    assert findings(sig("binop", "lhs, rhs, nam=''")) == [("SD001", "nam", "name")]


def test_passthrough_wrapper_is_checked_against_the_wrapped_function():
    assert findings(sig("passed", "value, *, fmt=None")) == []
    assert findings(sig("passed", "data, *, fmt=None")) == [("SD001", "data", "value")]


def test_a_name_the_module_lacks_is_unresolved():
    # Not compared with builtins.open or builtins.print: the module decides.
    report = check_signatures([sig("open", "path, mode"), sig("print", "message")])
    assert report.findings == [] and report.checked == 0
    assert [s.qualname for s in report.unresolved] == ["open", "print"]
    assert report.via_builtins == []


def test_default_module_does_not_fall_back_to_builtins():
    report = check_signatures([sig("print", "message", module=None)], default_module="sample_pkg")
    assert report.checked == 0 and len(report.unresolved) == 1


def test_alias_applies_even_when_the_documented_module_does_not_import():
    report = check_signatures(
        [sig("loads", "data", module="old_name_that_does_not_import")],
        resolver=Resolver(aliases={"old_name_that_does_not_import": "sample_pkg"}),
    )
    assert [f.suggestion for f in report.findings] == ["value"]


def test_an_argument_named_like_a_base_class_is_checked():
    # Every class has `object` among its bases: str(object) documents an argument.
    assert findings(sig("Wrapper", "object, extra=None", directive="class")) == []
    assert findings(sig("Wrapper", "object, wrong=None", directive="class")) == [("SD001", "wrong", "extra")]
    # Bases are only bases when every documented name is one.
    assert findings(sig("Gadget", "Widget, colour", directive="class")) == [("SD001", "Widget", "size")]


def test_positional_only_after_the_first_is_not_a_keyword():
    # bind_partial(key=...) succeeds on Python 3.12+; a real call raises TypeError.
    assert findings(sig("two_positional", "data, key")) == [("SD002", "data", None), ("SD002", "key", None)]
    assert findings(sig("two_positional", "data, *, key")) == [("SD002", "data", None), ("SD002", "key", None)]
    assert findings(sig("two_positional", "data, key, /")) == []


@pytest.mark.skipif(sys.version_info < (3, 14), reason="lazy annotations are Python 3.14+")
def test_annotations_that_cannot_be_evaluated_do_not_hide_the_signature():
    report = check_signatures([sig("convert", "value, *, places=2", module="sample_pkg.lazy_annotations")])
    assert [(f.code, f.param, f.suggestion) for f in report.findings] == [("SD001", "value", "amount")]


def test_required_positional_only_name_in_kwargs_is_sd002():
    # functools.partial(func, /, *args, **keywords): partial(func=f) leaves func unset.
    assert findings(sig("Case.pick", "key", directive="method")) == [("SD002", "key", None)]
    # Optional: the keyword lands in **kwargs and the call works.
    assert findings(sig("Case.options", "data", directive="method")) == []


def test_ctrl_c_during_an_import_is_not_swallowed(tmp_path, monkeypatch):
    (tmp_path / "interrupts_on_import.py").write_text("raise KeyboardInterrupt\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(KeyboardInterrupt):
        check_signatures([sig("f", "x", module="interrupts_on_import")])


def test_longest_alias_wins():
    resolver = Resolver(aliases={"old": "nowhere", "old.loads": "sample_pkg.loads"})
    report = check_signatures([sig("loads", "data", module="old")], resolver=resolver)
    assert [f.suggestion for f in report.findings] == ["value"]


def test_staticmethod_directive_keeps_the_first_parameter():
    assert findings(sig("Holder.static_like", "x", directive="staticmethod")) == []
    assert findings(sig("Holder.static_like", "y", directive="staticmethod")) == [("SD001", "y", "x")]


def test_function_directive_keeps_a_real_cls_parameter():
    # register(klass, func) documented as register(cls, func): cls is a real, wrong name.
    assert findings(sig("register", "cls, func")) == [("SD001", "cls", "klass")]
    # An instance method documented with .. function:: still loses self.
    assert findings(sig("Holder.method", "y")) == [("SD001", "y", "x")]
    assert findings(sig("Holder.method", "self, x")) == []


def test_suggestion_never_names_a_documented_parameter():
    # loads(value, *, fmt=None) documented as loads(value, new): new was added, not renamed.
    assert findings(sig("loads", "value, new")) == [("SD003", "new", None)]


def test_wrapper_keywords_count_even_with_kwargs():
    assert findings(sig("binop_kw", "lhs, rhs, name='', flags=()")) == []
    assert findings(sig("binop_kw", "lhs, rhs, nam=''")) == [("SD001", "nam", "name")]


def test_class_with_a_wrapped_init_binds_against_the_wrapper():
    assert findings(sig("Builder", "name, flags=0", directive="class")) == []
    assert findings(sig("Builder", "name, flag=0", directive="class")) == [("SD001", "flag", "flags")]


def test_attribute_access_that_exits_is_unresolved_and_the_run_goes_on(capsys):
    # hostile.plugins raises SystemExit(0) on any attribute: that used to end
    # sigdrift with exit status 0 and no output, which CI reads as a pass.
    report = check_signatures(
        [sig("plugins.run", "value", module="sample_pkg.hostile"), sig("fine", "data", module="sample_pkg.hostile")]
    )
    assert [s.qualname for s in report.unresolved] == ["plugins.run"]
    assert report.checked == 1
    assert [(f.name, f.param) for f in report.findings] == [("sample_pkg.hostile.fine", "data")]
    out, err = capsys.readouterr()
    assert out == "" and "loading plugins..." in err  # what the lookup printed goes to stderr


def test_object_that_fails_under_inspection_has_no_signature():
    # isinstance(settings, type) raises RuntimeError: one such object must not end the run.
    report = check_signatures(
        [sig("settings", "value", module="sample_pkg.hostile"), sig("fine", "data", module="sample_pkg.hostile")]
    )
    assert [s.qualname for s in report.no_signature] == ["settings"]
    assert report.checked == 1 and len(report.findings) == 1


def test_python_refuses_the_dispatch_argument_as_a_keyword():
    # What the next two tests rest on. (Python 3.11 and 3.12 raise IndexError
    # from the methods, where later versions raise TypeError.)
    from sample_pkg import Shape, show

    assert show(1, indent=2) == "base" and Shape().scale(2, origin=0) == "scale"
    assert Shape.make(1, strict=True) == "make" and Shape.parse("x", strict=True) == "parse"
    for call in (
        lambda: show(value=1),
        lambda: Shape().scale(factor=2),
        lambda: Shape.make(spec=1),
        lambda: Shape.parse(text="x"),
    ):
        with pytest.raises((TypeError, IndexError)):
            call()


def test_singledispatch_takes_its_first_argument_by_position_only():
    # importlib.resources.as_file(traversable) documents a singledispatch
    # function as_file(path). `path=` fails as well ("as_file requires at
    # least 1 positional argument"): there is no real name to suggest.
    assert findings(sig("show", "value, indent=0")) == [("SD002", "value", None)]
    assert findings(sig("show", "item, indent=0")) == [("SD002", "item", None)]
    assert findings(sig("show", "item, /, indent=0")) == []
    assert findings(sig("show", "item, /, depth=0")) == [("SD001", "depth", "indent")]
    # Positional-only findings are opt-in: nothing by default.
    assert check_signatures([sig("show", "item, indent=0")]).findings == []


def test_singledispatch_needs_its_first_argument_even_with_a_default():
    # describe(value=None, **options): the default never applies, and without
    # this rule **options would take `value=` (or the docs' own name for it)
    # and nothing would be reported. Found by tools/oracle.py.
    from sample_pkg import describe

    assert describe(1, colour="red") == "base"
    for call in (lambda: describe(value=1), lambda: describe(item=1), lambda: describe()):
        with pytest.raises(TypeError, match="requires at least 1 positional argument"):
            call()
    assert findings(sig("describe", "value=None, **options")) == [("SD002", "value", None)]
    assert findings(sig("describe", "item=None, **options")) == [("SD002", "item", None)]
    assert findings(sig("describe", "value=None, /, **options")) == []
    assert findings(sig("describe", "item, /, **options")) == []


def test_singledispatchmethod_takes_its_first_argument_by_position_only():
    assert findings(sig("Shape.scale", "factor, origin=None", directive="method")) == [("SD002", "factor", None)]
    assert findings(sig("Shape.scale", "amount, origin=None", directive="method")) == [("SD002", "amount", None)]
    assert findings(sig("Shape.scale", "amount, /, origin=None", directive="method")) == []
    assert findings(sig("Shape.scale", "self, amount, /, origin=None", directive="method")) == []
    assert findings(sig("Shape.scale", "amount, /, centre=None", directive="method")) == [("SD001", "centre", "origin")]
    # Inherited, on a class method and on a static method: the same.
    assert findings(sig("Square.scale", "amount, origin=None", directive="method")) == [("SD002", "amount", None)]
    assert findings(sig("Shape.make", "source, strict=False", directive="classmethod")) == [("SD002", "source", None)]
    assert findings(sig("Shape.make", "source, /, strict=False", directive="classmethod")) == []
    assert findings(sig("Shape.make", "source, /, exact=False", directive="classmethod")) == [("SD001", "exact", "strict")]
    assert findings(sig("Shape.parse", "source, strict=False", directive="staticmethod")) == [("SD002", "source", None)]
    assert findings(sig("Shape.parse", "source, /, strict=False", directive="staticmethod")) == []
    assert check_signatures([sig("Shape.scale", "amount, origin=None", directive="method")]).findings == []


def test_a_form_of_another_platform_is_left_alone_when_one_form_is_exact():
    # os.sendfile in CPython's docs: the form every platform has, then one
    # with headers=, trailers= and flags= that only macOS and FreeBSD have.
    # On Linux the first form is the whole real signature.
    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None)
              loads(value, *, fmt=None, strict=False, hook=None)
"""
    assert fields_findings(text) == []
    # In either order, and with any number of other forms.
    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None, strict=False)
              loads(value, *, fmt=None)
              loads(value, *, fmt=None, hook=None)
"""
    assert fields_findings(text) == []


def test_without_an_exact_form_every_form_is_reported():
    # A form that leaves a parameter out, or renames one, is not the real
    # signature: nothing then tells another platform's form from a mistake.
    text = """.. module:: sample_pkg

.. function:: loads(value)
              loads(value, *, fmt=None, strict=False)
"""
    assert fields_findings(text) == [(4, "SD003", "strict", None)]
    text = """.. module:: sample_pkg

.. function:: loads(data, *, fmt=None)
              loads(data, *, fmt=None, strict=False)
"""
    assert fields_findings(text) == [
        (3, "SD001", "data", "value"),
        (4, "SD001", "data", "value"),
        (4, "SD003", "strict", None),
    ]
    # One form only: as before.
    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None, strict=False)
"""
    assert fields_findings(text) == [(3, "SD003", "strict", None)]


def test_a_form_that_ends_in_an_ellipsis_is_not_exact():
    # "..." says there is more than what is written.
    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None, ...)
              loads(value, *, fmt=None, strict=False)
"""
    assert fields_findings(text) == [(4, "SD003", "strict", None)]


def test_an_exact_form_excuses_unknown_names_only():
    # A renamed parameter in another form is still a rename.
    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None)
              loads(data, *, fmt=None, strict=False)
"""
    assert fields_findings(text) == [(4, "SD001", "data", "value")]


def test_forms_are_the_signatures_of_one_name_in_one_directive():
    # Another function in the same directive, or the same function in
    # another directive, is not a form of this one.
    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None)
              only_positional(data, /, strict=False)

.. function:: loads(value, *, fmt=None, strict=False)
   :no-index:
"""
    assert fields_findings(text) == [(4, "SD003", "strict", None), (6, "SD003", "strict", None)]


def test_an_exact_form_may_spell_out_the_receiver_and_name_var_arguments_freely():
    text = """.. module:: sample_pkg

.. class:: Widget(size, colour='red')

   .. method:: resize(self, width, height)
               resize(self, width, height, depth=0)

      :param depth: Only where the third dimension exists.

.. function:: varargs(first, *others)
              varargs(first, *others, sep=' ')
"""
    assert fields_findings(text) == []
    # `rest` is not what the function calls its second parameter... but a
    # plain parameter is never a match for `*rest`.
    text = """.. module:: sample_pkg

.. function:: varargs(first, rest)
              varargs(first, *rest, sep=' ')
"""
    assert fields_findings(text) == [(4, "SD003", "sep", None)]


def test_os_sendfile_as_cpython_documents_it():
    # The real case: on Linux os.sendfile is (out_fd, in_fd, offset, count),
    # on macOS and FreeBSD it has the three more. Quiet on both; Windows has
    # no os.sendfile, and an unresolved name is no finding either.
    text = """.. module:: os

.. function:: sendfile(out_fd, in_fd, offset, count)
              sendfile(out_fd, in_fd, offset, count, headers=(), trailers=(), flags=0)
"""
    assert fields_findings(text) == []
    # The second form on its own is still checked where the three are missing.
    import inspect
    import os

    alone = """.. module:: os

.. function:: sendfile(out_fd, in_fd, offset, count, headers=(), trailers=(), flags=0)
"""
    try:
        has_headers = "headers" in inspect.signature(os.sendfile).parameters
    except (AttributeError, TypeError, ValueError):
        has_headers = True  # nothing to compare with: no finding
    expected = [] if has_headers else [(3, "SD003", name, None) for name in ("headers", "trailers", "flags")]
    assert fields_findings(alone) == expected


def test_importlib_resources_as_file_as_cpython_documents_it():
    # The real case: as_file(traversable) for a singledispatch as_file(path).
    assert findings(sig("as_file", "traversable", module="importlib.resources")) == [("SD002", "traversable", None)]
    assert findings(sig("as_file", "traversable, /", module="importlib.resources")) == []
    assert check_signatures([sig("as_file", "traversable", module="importlib.resources")]).findings == []


def test_stacked_wrappers_bind_against_the_outermost_one_with_its_own_parameters():
    # inspect.signature follows __wrapped__ to the innermost function,
    # (lhs, rhs, name=''). What runs first with named parameters is the
    # wrapper under the pass-through one: (lhs, rhs, name='', flags=()).
    # Found by tools/oracle.py.
    from sample_pkg import cached, stacked

    for function in (stacked, cached):
        assert function(1, 2, flags=(3,)) == 1
        with pytest.raises(TypeError):
            function(1, 2, nam="")
    for name in ("stacked", "cached"):
        assert findings(sig(name, "lhs, rhs, name='', flags=()")) == []
        assert findings(sig(name, "lhs, rhs, nam=''")) == [("SD001", "nam", "name")]
        assert findings(sig(name, "lhs, rhs, name='', flag=()")) == [("SD001", "flag", "flags")]


def test_a_class_with_new_and_init_binds_against_the_one_that_names_its_parameters():
    # inspect.signature(Flyweight) is (*args, **kwargs), from __new__: every
    # documented keyword seemed fine. Found by tools/oracle.py.
    from sample_pkg import Flyweight, Rigid, RigidChild

    assert Flyweight(1, ttl=5).key == 1
    for cls in (Flyweight, Rigid, RigidChild):
        with pytest.raises(TypeError):
            cls(1, timeout=5)
    for name in ("Flyweight", "Rigid", "RigidChild"):
        assert findings(sig(name, "key, ttl=60", directive="class")) == []
        assert findings(sig(name, "key, timeout=60", directive="class")) == [("SD001", "timeout", "ttl")]


def test_a_method_only_the_metaclass_has_is_not_the_documented_one():
    # object.__or__ in CPython's data model page found type.__or__. Found by
    # adopting sigdrift on CPython (SD002 audit).
    report = check_signatures([sig("Plugin.describe", "verbose=False", directive="method")], select=ALL_CODES)
    assert report.findings == [] and report.checked == 0
    assert [s.qualname for s in report.unresolved] == ["Plugin.describe"]
    assert "only its metaclass _Registry has" in report.unresolved_reasons[0]
    # As a class method it is what a call on the class runs: checked.
    assert findings(sig("Plugin.describe", "verbose=False", directive="classmethod")) == [("SD001", "verbose", "style")]


def test_a_function_documented_as_a_class_may_list_its_base_classes():
    # `.. class:: TypedDict(dict)` in CPython's typing docs, for a function.
    assert findings(sig("Record", "dict", directive="class")) == []
    assert findings(sig("Record", "dict, OrderedDict", directive="class")) == [
        ("SD001", "dict", "typename"), ("SD001", "OrderedDict", "fields"),
    ]  # OrderedDict is no class of builtins or of the module: arguments
    assert findings(sig("Record", "typename, fields=None", directive="class")) == []
    assert findings(sig("Record", "name, fields=None", directive="class")) == [("SD001", "name", "typename")]
    # Under a function directive the names are arguments.
    assert findings(sig("Record", "dict")) == [("SD001", "dict", "typename")]


def test_a_signature_without_its_closing_parenthesis_is_unparsable():
    # typing_extensions wraps three signatures onto a second line without a
    # backslash: Sphinx cannot parse them, and sigdrift checked the first half.
    from sigdrift.rst import parse_rst

    text = """.. module:: sample_pkg

.. function:: loads(value, *, fmt=None,
              strict=False)
.. function:: loads(value, *, fmt=None, \\
              fmts=None)
"""
    report = check_signatures(parse_rst(Path("doc.rst"), text), select=ALL_CODES)
    assert [s.line for s in report.unparsable] == [3]
    assert [(f.line, f.param) for f in report.findings] == [(5, "fmts")]


def test_a_name_written_in_full_on_a_page_without_a_module_keeps_its_name():
    # shapely's manual: `.. function:: shapely.transform(...)` and no module
    # directive. With default-module shapely, 1.0.5 reported
    # shapely.shapely.transform.
    report = check_signatures(
        [sig("sample_pkg.loads", "data", module=None), sig("loads", "data", module=None)],
        default_module="sample_pkg", select=ALL_CODES,
    )
    assert [f.name for f in report.findings] == ["sample_pkg.loads", "sample_pkg.loads"]
    assert report.as_written == {"sample_pkg.sample_pkg.loads": "sample_pkg.loads"}
    for pattern in ("sample_pkg.loads:data", "sample_pkg.sample_pkg.loads:data"):
        quiet = check_signatures(
            [sig("sample_pkg.loads", "data", module=None)], default_module="sample_pkg", ignore=[pattern]
        )
        assert quiet.findings == [], pattern


def test_sd006_keyword_only_in_the_code_shown_as_positional():
    # CPython's style guide asks for '*' where the code has it; 20
    # parameters in CPython's docs miss it (PurePath.relative_to's walk_up).
    assert findings(sig("loads", "value, fmt=None")) == [("SD006", "fmt", None)]
    assert findings(sig("loads", "value, *, fmt=None")) == []
    assert findings(sig("loads", "value[, fmt]"), include_brackets=True) == [("SD006", "fmt", None)]
    assert findings(sig("loads", "value[, fmt]")) == []
    # Off by default, like SD002.
    assert check_signatures([sig("loads", "value, fmt=None")]).findings == []
    # A real *args takes a value passed by position: no SD006.
    assert findings(sig("varargs", "first, extra")) == []
    # A wrapper that takes *args may still accept the positional call.
    assert findings(sig("passed", "value, fmt=None")) == []


def test_a_wrapper_without_args_takes_only_its_own_parameters_by_position():
    # tally(1, "x") fails: the wrapper has one positional parameter. So
    # `name` can only be passed by keyword (found by tools/oracle.py).
    from sample_pkg import tally

    assert tally(1, name="x", verbose=True) == 1
    with pytest.raises(TypeError, match="positional"):
        tally(1, "x")
    assert findings(sig("tally", "count, *, name=None, verbose=False")) == []
    assert findings(sig("tally", "count, name=None")) == [("SD006", "name", None)]


def test_sd006_is_quiet_for_a_class_whose_init_is_behind_a_positional_shim():
    from sample_pkg import Estimator

    assert Estimator(1, 2).b == 2  # the positional call works
    assert findings(sig("Estimator", "a, b=1", directive="class")) == []


def test_sd006_survives_an_object_that_refuses_lookups():
    # A metaclass __getattr__ that raises must not end the run (exit 3).
    assert findings(sig("Lazy", "a, b=1", directive="class")) == [("SD006", "b", None)]


def test_an_unclosed_first_signature_does_not_count_as_an_exact_form():
    from sigdrift.rst import parse_rst

    text = ".. module:: sample_pkg\n\n.. function:: loads(value, *, fmt=None\n              loads(value, *, fmt=None, strict=False)\n"
    report = check_signatures(parse_rst(Path("doc.rst"), text), select=ALL_CODES)
    assert [s.line for s in report.unparsable] == [3]
    assert [(f.line, f.param, f.code) for f in report.findings] == [(4, "strict", "SD003")]


def test_ignoring_the_bare_name_applies_only_to_a_name_found_as_written():
    # `Widget.resize` on a page without a module is sample_pkg.Widget.resize:
    # found under the default module, so an ignore of the bare name is not it.
    widget = sig("Widget.resize", "w, height", module=None, directive="method")
    report = check_signatures([widget], default_module="sample_pkg", ignore=["Widget.resize"])
    assert [f.name for f in report.findings] == ["sample_pkg.Widget.resize"] and report.as_written == {}
    # Written in full, found as written: either name silences it.
    full = sig("sample_pkg.loads", "data", module=None)
    for pattern in ("sample_pkg.loads", "sample_pkg.sample_pkg.loads"):
        assert check_signatures([full], default_module="sample_pkg", ignore=[pattern]).findings == []


def test_a_class_declared_as_the_module_holds_its_methods():
    # Django: ``.. currentmodule:: django.db.models.query.QuerySet``.
    assert findings(sig("resize", "w, height", module="sample_pkg.Widget", directive="method")) == [
        ("SD001", "w", "width")
    ]
    report = check_signatures([sig("nope", "a", module="sample_pkg.Widget", directive="method")])
    assert report.unresolved_reasons == ["sample_pkg.Widget has no nope"]


def test_what_is_no_class_or_does_not_import_is_still_no_module():
    reasons = check_signatures(
        [sig("f", "a", module="sample_pkg.loads"), sig("f", "a", module="sample_pkg.nothing"),
         sig("f", "a", module="no_such_pkg.Thing")]
    ).unresolved_reasons
    assert [r.partition(":")[0] for r in reasons] == [
        "cannot import sample_pkg.loads", "cannot import sample_pkg.nothing", "cannot import no_such_pkg.Thing"
    ]


@pytest.mark.parametrize("directive", ["method", "classmethod", "staticmethod", "abstractmethod"])
def test_a_method_without_its_class_is_not_a_builtin_function(directive):
    # Traits: ``.. method:: set(object, name, value)``, a method readers write.
    report = check_signatures([sig("set", "object, name, value", module=None, directive=directive)])
    assert report.findings == [] and report.via_builtins == [] and len(report.unresolved) == 1


def test_builtins_are_still_found_where_the_docs_can_mean_them():
    assert findings(sig("sorted", "iterable, /, *, kee=None", module=None)) == [("SD001", "kee", "key")]
    assert findings(sig("str.encode", "enc='utf-8'", module=None, directive="method")) == [("SD001", "enc", "encoding")]


def test_methods_python_calls_by_position_may_name_their_parameters_freely():
    assert findings(sig("Lookup.__getitem__", "id", directive="method")) == []
    assert findings(sig("Lookup.__contains__", "id", directive="method")) == []
    assert findings(sig("object.__eq__", "other", module=None, directive="method")) == []
    # One parameter too many is still wrong, and so is a wrong name where
    # people do write keywords.
    assert findings(sig("Lookup.__getitem__", "key, default", directive="method")) == [("SD003", "default", None)]
    assert findings(sig("Lookup.__call__", "id", directive="method")) == [("SD001", "id", "key")]
    assert findings(sig("Lookup.__init__", "tabel", directive="method")) == [("SD001", "tabel", "table")]


def test_fields_may_describe_the_directives_stacked_right_above():
    # PyMuPDF: to_csv(file=None), to_json(file=None), to_pandas(), one text.
    from sigdrift.rst import parse_rst

    page = (
        ".. module:: sample_pkg\n\n"
        ".. class:: Exporter\n\n"
        "   .. method:: to_csv(file=None)\n"
        "   .. method:: to_dicts()\n"
        "   .. method:: to_pandas()\n\n"
        "      :param file: Where to write.\n"
        "      :param fiel: Nobody has this one.\n\n"
        "   .. method:: to_xml()\n\n"
        "      :param file: Not stacked: this describes to_xml alone.\n"
    )
    for name in ("sample_pkg", "not_installed"):
        report = check_signatures(parse_rst(Path("d.rst"), page.replace("sample_pkg", name)))
        assert [(f.line, f.code, f.param) for f in report.findings] == [(10, "SD004", "fiel"), (14, "SD004", "file")]


def test_a_value_keeps_its_place_before_the_parameters():
    assert findings(sig("loads_two", "None, key")) == [("SD001", "key", "second")]


def test_a_method_from_the_projects_own_descriptor_has_no_signature_to_go_by():
    # treq's _Response.deliverBody(protocol): on the class it is an object
    # called as (oself, *args, **kw), and 'protocol' was reported as 'oself'.
    import sample_pkg

    assert sample_pkg.Response().deliver(protocol=1) == 1
    report = check_signatures([sig("Response.deliver", "protocol", directive="method")], select=ALL_CODES)
    assert report.findings == [] and report.checked == 0
    assert [s.qualname for s in report.no_signature] == ["Response.deliver"]


def test_a_wrapper_around_a_class_that_takes_nothing_says_nothing():
    # patsy.scale(x) makes a Standardize() and gives x to one of its methods.
    import sample_pkg

    assert sample_pkg.scale(x=1) == (1, True)
    report = check_signatures([sig("scale", "x, center=True, rescale=True")], select=ALL_CODES)
    assert report.findings == [] and len(report.no_signature) == 1


def test_object_alone_is_the_base_class():
    # pytensor: `.. class:: In(object)`, as Python 2 wrote every class.
    assert findings(sig("Symbolic", "object", directive="class")) == []
    # An argument called so: the class has one of nearly that name.
    assert findings(sig("Reference", "object", directive="class")) == [("SD001", "object", "obj")]
    assert findings(sig("Symbolic", "object, name", directive="class")) == [("SD001", "object", "variable")]
    assert findings(sig("Tensor.zeros_like", "object", directive="method")) == [("SD001", "object", "dtype")]


@pytest.mark.parametrize("name", ["__eq__", "__init__", "__repr__"])
def test_a_method_outside_its_class_is_not_the_modules_own(name):
    # pytensor documents Op.__eq__ as `.. function:: __eq__(other)`, pyppmd a
    # class's __init__ outside the class. Every module object has both.
    report = check_signatures([sig(name, "other")], select=ALL_CODES)
    assert report.findings == [] and report.checked == 0
    assert [s.qualname for s in report.unresolved] == [name]


def test_an_object_that_hides_its_class_is_looked_up_all_the_same():
    # django.conf.settings.configure(default_settings): settings is lazy.
    assert findings(sig("settings.configure", "defaults, **options")) == []
    assert findings(sig("settings.configure", "default, **options")) == [("SD001", "default", "defaults")]


def test_receiver_spelled_as_the_code_names_it():
    assert findings(sig("Tensor.zeros_like", "model, dtype=None", directive="method")) == []
    assert findings(sig("Tensor.zeros_like", "model, type=None", directive="method")) == [("SD001", "type", "dtype")]
    # A class has no receiver to spell: 'data' is the wrapped __init__'s.
    assert findings(sig("OwnInit", "data", directive="class")) == [("SD001", "data", "items")]


def test_a_tuple_parameter_keeps_its_place():
    # modulegraph: _load_module(fqname, fp, pathname, (suffix, mode, type))
    assert findings(sig("load_module", "name, (suffix, mode, type)")) == []
    assert findings(sig("load_module", "name, (suffix, mode), wait")) == [("SD001", "wait", "timeout")]


def test_after_dots_a_default_may_be_keyword_only():
    # hist: `Regular(..., circular=True)` shows one argument of many.
    assert findings(sig("regular", "..., circular=True"), select=ALL_CODES) == []
    assert findings(sig("regular", "..., circle=True"), select=ALL_CODES) == [("SD001", "circle", "circular")]
    assert findings(sig("regular", "[bin1, ...], name"), select=ALL_CODES) == [("SD006", "name", None)]


def _c_method(cls, name, doc):
    """A method descriptor as a C extension makes one, with this docstring."""
    import ctypes

    function = ctypes.PYFUNCTYPE(ctypes.py_object, ctypes.py_object, ctypes.py_object)

    class MethodDef(ctypes.Structure):
        _fields_ = [("name", ctypes.c_char_p), ("meth", function), ("flags", ctypes.c_int), ("doc", ctypes.c_char_p)]

    METH_O = 0x0008
    definition = MethodDef(name.encode(), function(lambda self, arg: arg), METH_O, doc.encode())
    new = ctypes.pythonapi.PyDescr_NewMethod
    new.restype, new.argtypes = ctypes.py_object, [ctypes.py_object, ctypes.POINTER(MethodDef)]
    setattr(cls, name, new(cls, ctypes.pointer(definition)))
    return definition  # the descriptor points to it: keep it alive


@pytest.mark.skipif(sys.implementation.name != "cpython", reason="makes a method with CPython's C API")
def test_a_c_method_whose_text_signature_leaves_the_receiver_out(monkeypatch):
    # turbohtml's Element.has_attribute: "(name, /)", where C code made by
    # Argument Clinic has "($self, name, /)". The name was taken for the receiver.
    import sample_pkg

    class Element:
        pass

    Element.__module__ = "sample_pkg"
    monkeypatch.setattr(sample_pkg, "Element", Element, raising=False)
    alive = [
        _c_method(Element, "has_attribute", "has_attribute(name, /)\n--\n\n"),
        _c_method(Element, "remove", "remove($self, name, /)\n--\n\n"),
    ]
    assert Element().has_attribute("a") == "a"
    for method in ("has_attribute", "remove"):
        where = f"Element.{method}"
        assert findings(sig(where, "name, /", directive="method")) == []
        assert findings(sig(where, "name", directive="method")) == [("SD002", "name", None)]
        assert findings(sig(where, "name, extra", directive="method")) == [
            ("SD002", "name", None), ("SD003", "extra", None),
        ]
    assert len(alive) == 2
