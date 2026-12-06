from sigdrift.params import Kind, parse_params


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
