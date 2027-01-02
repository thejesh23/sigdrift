from sigdrift.params import Kind, parse_params


def names(text):
    return [p.name for p in parse_params(text)]


def kinds(text):
    return [(p.name, p.kind, p.bracketed) for p in parse_params(text)]


def test_plain_and_defaults():
    assert kinds("a, b=1") == [
        ("a", Kind.POSITIONAL_OR_KEYWORD, False),
        ("b", Kind.POSITIONAL_OR_KEYWORD, False),
    ]


def test_slash_makes_earlier_params_positional_only():
    assert [k for _, k, _ in kinds("a, b, /, c")] == [
        Kind.POSITIONAL_ONLY,
        Kind.POSITIONAL_ONLY,
        Kind.POSITIONAL_OR_KEYWORD,
    ]


def test_star_and_varargs_make_keyword_only():
    assert kinds("a, *, b")[1][1] is Kind.KEYWORD_ONLY
    assert kinds("a, *rest, b")[1:] == [
        ("rest", Kind.VAR_POSITIONAL, False),
        ("b", Kind.KEYWORD_ONLY, False),
    ]
    assert kinds("**kw") == [("kw", Kind.VAR_KEYWORD, False)]


def test_bracket_notation_marks_optional_params():
    assert kinds("a[, b[, c]]") == [
        ("a", Kind.POSITIONAL_OR_KEYWORD, False),
        ("b", Kind.POSITIONAL_OR_KEYWORD, True),
        ("c", Kind.POSITIONAL_OR_KEYWORD, True),
    ]
    assert kinds("[seed]") == [("seed", Kind.POSITIONAL_OR_KEYWORD, True)]
    assert kinds("a=1[, b]")[1] == ("b", Kind.POSITIONAL_OR_KEYWORD, True)


def test_brackets_and_commas_inside_defaults():
    assert [n for n, _, _ in kinds("x=[], y=[1, 2], z='a,b', w=(1, [2])")] == ["x", "y", "z", "w"]
    assert all(not b for _, _, b in kinds("x=[], y=[1, 2]"))


def test_ellipsis_and_annotations():
    assert [n for n, _, _ in kinds("obj, ...")] == ["obj"]
    assert [n for n, _, _ in kinds("a: int = 3, b")] == ["a", "b"]


def test_lambda_default_keeps_its_commas():
    # aiohttp documents fallback_charset_resolver=lambda r, b: "utf-8".
    text = "response, resolver=lambda r, b: 'utf-8', *, strict=False"
    assert [n for n, _, _ in kinds(text)] == ["response", "resolver", "strict"]


def test_escaped_backslash_ends_a_string_default():
    assert names(r"sep='\\', wrong=1") == ["sep", "wrong"]
    assert names(r"quote='\'', b") == ["quote", "b"]


def test_commas_inside_annotations_do_not_split():
    assert names("a: dict[str, int], b") == ["a", "b"]
    assert names("a: Callable[[int, str], bool], b=1") == ["a", "b"]
    assert names("a: Union[int, None] = None, *, c") == ["a", "c"]
    # The old optional notation still works after an annotation.
    params = parse_params("a: int[, b]")
    assert [(p.name, p.bracketed) for p in params] == [("a", False), ("b", True)]


def test_escaped_stars_are_star_parameters():
    params = parse_params(r"\*args, name=None, \*\*kwargs")
    assert [(p.name, p.kind) for p in params] == [
        ("args", Kind.VAR_POSITIONAL), ("name", Kind.KEYWORD_ONLY), ("kwargs", Kind.VAR_KEYWORD),
    ]


def test_only_a_real_lambda_keeps_commas():
    assert names("x=lambda_, wrong=1") == ["x", "wrong"]
    assert names("x=lambda a, b: a, y") == ["x", "y"]


def test_a_value_in_place_of_a_parameter_is_no_parameter():
    params = parse_params("None, x, True=1")
    assert [p.name for p in params if p.keyword_passable] == ["x"]
    assert params[1].name == "x"  # still the second one


def test_an_escaped_underscore_is_part_of_the_name():
    # RST: ``class_`` alone would be a reference.
    assert [p.name for p in parse_params(r"x, class\_=None, \*rest\_")] == ["x", "class_", "rest_"]
