"""Check the checker: sigdrift's answers against what Python does when called.

    python tools/oracle.py [--count 20000] [--seed 1] [--out oracle-failures]
    python tools/oracle.py --seconds 300 --seed 7
    python tools/oracle.py --replay oracle-failures/miss-method-SD-none.json

Each case is a small callable written at random, and a signature "documented"
for it that is right or wrong in a random way. The callable is a function, a
method or a class, plain or behind one of the wrappers the standard library
offers: functools.wraps, partial, partialmethod, lru_cache, singledispatch,
singledispatchmethod, contextmanager, a dataclass, a named tuple, a metaclass,
or a method made by a descriptor of the project's own.

For every parameter the documented signature presents as a keyword, the
callable is really called with that keyword, the way a reader of the docs
would, and Python's answer is compared with sigdrift's:

- **no false alarm**: a finding means the call fails;
- **no miss**: a call that fails means a finding, wherever the docs
  describe keywords (the cases sigdrift leaves alone on purpose, such as
  names that describe what ``*args`` takes, are left alone here too);
- **the suggestion works**: a name given as "the real name" is accepted
  when it is passed;
- **the code fits**: SD002 only for a parameter that cannot be passed by
  keyword, SD003 only for a name the callable does not have.

The parameters each callable really has are known here by construction, and
they are used to build calls that are valid apart from the one keyword under
test. They are never used as the answer: the answer is what the call does.

A case that breaks a rule is saved under --out, one file per kind of
failure, and the exit status is 1. --replay runs one saved case again. The
same seed gives the same cases.

Set SIGDRIFT_SRC=/path/to/sigdrift/src to test an unreleased checkout.
"""

from __future__ import annotations

import argparse
import dataclasses
import inspect
import json
import os
import random
import re
import sys
import time
import types
import warnings
from pathlib import Path

if os.environ.get("SIGDRIFT_SRC"):
    sys.path.insert(0, os.environ["SIGDRIFT_SRC"])

from sigdrift.check import ALL_CODES, Resolver, check_signatures  # noqa: E402
from sigdrift.params import Kind, ParseError, parse_params  # noqa: E402
from sigdrift.rst import DocSignature  # noqa: E402

#: Names close enough to each other for the "closest name" suggestions to matter.
NAMES = [
    "data", "date", "value", "values", "key", "keys", "name", "names", "path", "paths",
    "mode", "flag", "flags", "size", "count", "index", "item", "items", "obj", "func",
    "callback", "timeout", "default", "sep", "end", "encoding", "errors", "strict", "level", "target_id",
]
#: The value passed for every argument. It is hashable (lru_cache) and of a
#: type no generated function registers (singledispatch falls back to the base).
VALUE = 0


@dataclasses.dataclass(frozen=True)
class P:
    """A parameter: po (positional-only), pk, vp (*args), ko (keyword-only) or vk (**kwargs)."""

    name: str
    kind: str
    default: bool = False


def render(params: list[P], *, slash: bool = True, star: bool = True, brackets: bool = False) -> str:
    """The parameter list as Python and Sphinx write it. ``brackets``: the
    old notation for optional parameters, ``a[, b[, c]]`` (plain ones only)."""
    show = lambda p: p.name + ("=0" if p.default else "")  # noqa: E731
    by = {kind: [p for p in params if p.kind == kind] for kind in ("po", "pk", "vp", "ko", "vk")}
    if brackets and not by["po"] and not by["vp"] and not by["ko"] and not by["vk"]:
        required = [p.name for p in by["pk"] if not p.default]
        optional = [p.name for p in by["pk"] if p.default]
        text = ", ".join(required)
        for i, name in enumerate(optional):
            text += ("[, " if text or i else "[") + name
        return text + "]" * len(optional)
    out = [show(p) for p in by["po"]]
    if by["po"] and slash:
        out.append("/")
    out += [show(p) for p in by["pk"]]
    if by["vp"]:
        out.append("*" + by["vp"][0].name)
    elif by["ko"] and star:
        out.append("*")
    out += [show(p) for p in by["ko"]]
    if by["vk"]:
        out.append("**" + by["vk"][0].name)
    return ", ".join(out)


def random_params(
    rng: random.Random, *, po: bool = True, vp: bool = True, ko: bool = True, vk: bool = True,
    first_positional: bool = False, at_least_one: bool = False,
) -> list[P]:
    n_po = rng.choice([0, 0, 0, 1, 2]) if po else 0
    n_pk = rng.choice([0, 1, 1, 2, 2, 3])
    n_ko = rng.choice([0, 0, 1, 2]) if ko else 0
    if (first_positional or at_least_one) and n_po + n_pk == 0:
        n_pk = 1
    names = rng.sample(NAMES, n_po + n_pk + n_ko + 2)
    n_pos = n_po + n_pk
    # Among positional parameters, those with a default come last.
    first_default = rng.choice([n_pos] * 3 + list(range(n_pos + 1)))
    params = []
    for i in range(n_pos):
        params.append(P(names[i], "po" if i < n_po else "pk", i >= first_default))
    if vp and rng.random() < 0.15:
        params.append(P(names[-1], "vp"))
    for i in range(n_ko):
        params.append(P(names[n_pos + i], "ko", rng.random() < 0.6))
    if vk and rng.random() < 0.15:
        params.append(P(names[-2], "vk"))
    return params


# ---- the callables -----------------------------------------------------------


@dataclasses.dataclass
class Case:
    shape: str
    source: str
    directive: str
    qualname: str
    #: Expression, in the module, for what a reader would call.
    call: str
    #: The parameters a call really has (see the module docstring).
    model: list[P]
    #: Names the documented signatures never use: a parameter that
    #: functools.partial has already filled by position. Passing it again
    #: fails ("multiple values") even into **kwargs, which no signature shows.
    taken: tuple[str, ...] = ()
    #: Nothing that Python says about the callable tells what a call accepts:
    #: sigdrift must count it as "without a signature" and report nothing.
    unreadable: bool = False
    #: What a method calls its receiver, if not ``self`` or ``cls``.
    receiver: str = ""


def _dispatched(params: list[P]) -> list[P]:
    """``params`` as single dispatch takes them: the first one by position,
    always (the call needs it to pick an implementation, default or not)."""
    return [dataclasses.replace(params[0], kind="po", default=False), *params[1:]]


def _function(rng: random.Random) -> Case:
    params = random_params(rng)
    kind = rng.choice(["def", "def", "def", "async def", "generator"])
    body = "yield" if kind == "generator" else "return None"
    keyword = "async def" if kind == "async def" else "def"
    return Case(kind, f"{keyword} target({render(params)}):\n    {body}\n", "function", "target", "target", params)


def _passthrough(rng: random.Random) -> Case:
    params = random_params(rng)
    source = (
        "import functools\n\ndef _deco(fn):\n    @functools.wraps(fn)\n"
        "    def wrapper(*args, **kwargs):\n        return fn(*args, **kwargs)\n    return wrapper\n\n"
        f"@_deco\ndef target({render(params)}):\n    return None\n"
    )
    return Case("passthrough wrapper", source, "function", "target", "target", params)


def _own_wrapper(rng: random.Random) -> Case:
    inner, own = random_params(rng), random_params(rng, vk=False)
    source = (
        "import functools\n\ndef _deco(fn):\n    @functools.wraps(fn)\n"
        f"    def wrapper({render(own)}):\n        return None\n    return wrapper\n\n"
        f"@_deco\ndef target({render(inner)}):\n    return None\n"
    )
    return Case("wrapper with its own parameters", source, "function", "target", "target", own)


def _forwarding_wrapper(rng: random.Random) -> Case:
    inner = random_params(rng, po=False, vp=False, vk=False, at_least_one=True)
    required = [p for p in inner if p.kind == "pk" and not p.default]
    rest = [dataclasses.replace(p, kind="ko") for p in inner if p not in required]
    extra = next(n for n in NAMES if n not in {p.name for p in inner})
    names = ", ".join(p.name for p in required)
    source = (
        "import functools\n\ndef _deco(fn):\n    @functools.wraps(fn)\n"
        f"    def wrapper({names + ', ' if names else ''}*, {extra}=0, **kw):\n"
        f"        return fn({names + ', ' if names else ''}**kw)\n    return wrapper\n\n"
        f"@_deco\ndef target({render(inner)}):\n    return None\n"
    )
    return Case("wrapper that passes keywords on", source, "function", "target", "target",
                [*required, *rest, P(extra, "ko", True)])


def _stacked_wrappers(rng: random.Random) -> Case:
    """A wrapper that passes everything on, around one with parameters of its
    own (or the other way round): the innermost one with its own parameters
    is what a call binds against."""
    inner, own = random_params(rng), random_params(rng, vk=False)
    passing = (
        "def _pass(fn):\n    @functools.wraps(fn)\n"
        "    def wrapper(*args, **kwargs):\n        return fn(*args, **kwargs)\n    return wrapper\n\n"
    )
    changing = (
        "def _change(fn):\n    @functools.wraps(fn)\n"
        f"    def wrapper({render(own)}):\n        return None\n    return wrapper\n\n"
    )
    order = rng.choice([("_pass", "_change"), ("_change", "_pass"), ("_pass", "_pass", "_change")])
    decorators = "".join(f"@{name}\n" for name in order)
    source = f"import functools\n\n{passing}{changing}{decorators}def target({render(inner)}):\n    return None\n"
    return Case("stacked wrappers (" + " over ".join(order) + ")", source, "function", "target", "target", own)


def _new_and_init(rng: random.Random) -> Case:
    """A class that defines both: a call must get past ``__new__`` and ``__init__``."""
    params = random_params(rng)
    sep = ", " if params else ""
    loose = rng.choice(["__new__", "__init__"])
    if loose == "__new__":
        source = (
            "class Target:\n    def __new__(cls, *args, **kwargs):\n        return super().__new__(cls)\n"
            f"    def __init__(self{sep}{render(params)}):\n        pass\n"
        )
    else:
        source = (
            f"class Target:\n    def __new__(cls{sep}{render(params)}):\n        return super().__new__(cls)\n"
            "    def __init__(self, *args, **kwargs):\n        pass\n"
        )
    return Case(f"class (__new__ and __init__, {loose} takes anything)", source, "class", "Target", "Target", params)


def _singledispatch(rng: random.Random) -> Case:
    params = random_params(rng, first_positional=True)
    source = f"import functools\n\n@functools.singledispatch\ndef target({render(params)}):\n    return None\n"
    return Case("singledispatch", source, "function", "target", "target", _dispatched(params))


def _lru_cache(rng: random.Random) -> Case:
    params = random_params(rng)
    source = f"import functools\n\n@functools.lru_cache(maxsize=None)\ndef target({render(params)}):\n    return None\n"
    return Case("lru_cache", source, "function", "target", "target", params)


def _contextmanager(rng: random.Random) -> Case:
    params = random_params(rng)
    source = f"import contextlib\n\n@contextlib.contextmanager\ndef target({render(params)}):\n    yield\n"
    return Case("contextmanager", source, "function", "target", "target", params)


def _partial(rng: random.Random) -> Case:
    params = random_params(rng, first_positional=True)
    if rng.random() < 0.5:
        # The first positional argument is given: it is gone from the call.
        source = f"import functools\n\ndef _f({render(params)}):\n    return None\n\ntarget = functools.partial(_f, 0)\n"
        return Case("partial with a positional argument", source, "function", "target", "target", params[1:],
                    (params[0].name,))
    # A keyword is given: it keeps working as a keyword, with a default, and
    # every positional parameter after it can only be passed by keyword now.
    choices = [p for p in params if p.kind in ("pk", "ko")]
    if not choices:
        return _partial(rng)
    bound = rng.choice(choices)
    model, after = [], False
    for p in params:
        if p == bound:
            after = p.kind == "pk"
            model.append(P(p.name, "ko", True))
        elif after and p.kind == "pk":
            model.append(P(p.name, "ko", p.default))
        elif after and p.kind == "vp":
            continue  # nothing can reach *args past a keyword: Python drops it
        else:
            model.append(p)
    source = f"import functools\n\ndef _f({render(params)}):\n    return None\n\ntarget = functools.partial(_f, {bound.name}=0)\n"
    return Case("partial with a keyword", source, "function", "target", "target", model)


def _callable_instance(rng: random.Random) -> Case:
    params = random_params(rng)
    sep = ", " if params else ""
    source = f"class _Callable:\n    def __call__(self{sep}{render(params)}):\n        return None\n\ntarget = _Callable()\n"
    return Case("callable instance", source, "function", "target", "target", params)


def _decorator_object(rng: random.Random) -> Case:
    params = random_params(rng)
    source = (
        "import functools\n\nclass _Wrap:\n    def __init__(self, fn):\n        functools.update_wrapper(self, fn)\n"
        "        self.fn = fn\n    def __call__(self, *args, **kwargs):\n        return self.fn(*args, **kwargs)\n\n"
        f"@_Wrap\ndef target({render(params)}):\n    return None\n"
    )
    return Case("wrapper object", source, "function", "target", "target", params)


def _bound_alias(rng: random.Random) -> Case:
    params = random_params(rng)
    sep = ", " if params else ""
    source = f"class _Klass:\n    def run(self{sep}{render(params)}):\n        return None\n\ntarget = _Klass().run\n"
    return Case("bound method under a module name", source, "function", "target", "target", params)


def _method(rng: random.Random) -> Case:
    params = random_params(rng)
    sep = ", " if params else ""
    kind = rng.choice(["method", "method", "classmethod", "staticmethod", "inherited method", "wrapped method"])
    me = rng.choice(["self", "self", "this", "oself"])
    if kind == "classmethod":
        source = f"class Klass:\n    @classmethod\n    def target(cls{sep}{render(params)}):\n        return None\n"
        return Case(kind, source, "classmethod", "Klass.target", "Klass.target", params)
    if kind == "staticmethod":
        source = f"class Klass:\n    @staticmethod\n    def target({render(params)}):\n        return None\n"
        return Case(kind, source, "staticmethod", "Klass.target", "Klass.target", params)
    if kind == "inherited method":
        source = f"class _Base:\n    def target({me}{sep}{render(params)}):\n        return None\n\nclass Klass(_Base):\n    pass\n"
    elif kind == "wrapped method":
        source = (
            "import functools\n\ndef _deco(fn):\n    @functools.wraps(fn)\n"
            "    def wrapper(*args, **kwargs):\n        return fn(*args, **kwargs)\n    return wrapper\n\n"
            f"class Klass:\n    @_deco\n    def target({me}{sep}{render(params)}):\n        return None\n"
        )
    else:
        source = f"class Klass:\n    def target({me}{sep}{render(params)}):\n        return None\n"
    return Case(kind, source, "method", "Klass.target", "Klass().target", params, receiver=me)


def _descriptor_method(rng: random.Random) -> Case:
    """A method made by a project's own descriptor."""
    params = random_params(rng)
    sep = ", " if params else ""
    me = rng.choice(["self", "this", "oself"])
    kind = rng.choice(["proxy", "itself", "wraps", "bound", "partial"])
    on_class, on_instance, extra, unreadable = {
        # Twisted's proxyForInterface (treq's _Response.deliverBody).
        "proxy": ("_OnClass()", "self.fn.__get__(obj)", "", True),
        "itself": ("self", "self.fn.__get__(obj)", "", True),
        "wraps": ("self", "self.fn.__get__(obj)", "        functools.update_wrapper(self, fn)\n", False),
        # Called on the class or on an instance alike.
        "bound": ("types.MethodType(self.fn, owner)", "types.MethodType(self.fn, obj)", "", False),
        "partial": ("functools.partial(self.fn, owner)", "functools.partial(self.fn, obj)", "", False),
    }[kind]
    if kind == "wraps":
        me = "self"  # any other name is not known to be the receiver
    source = (
        "import functools, types\n\nclass _OnClass:\n    def __call__(self, oself, *args, **kw):\n        return None\n\n"
        f"class _Made:\n    def __init__(self, fn):\n        self.fn = fn\n{extra}"
        f"    def __get__(self, obj, owner=None):\n        return {on_class} if obj is None else {on_instance}\n"
        "    def __call__(self, inst, *args, **kw):\n        return self.fn(inst, *args, **kw)\n\n"
        f"class Klass:\n    @_Made\n    def target({me}{sep}{render(params)}):\n        return None\n"
    )
    return Case(
        f"own descriptor ({kind})", source, "method", "Klass.target", "Klass().target", params, unreadable=unreadable,
    )


def _dispatch_method(rng: random.Random) -> Case:
    params = random_params(rng, first_positional=True)
    kind = rng.choice(["method", "classmethod", "staticmethod"])
    head = {"method": "def target(self, ", "classmethod": "@classmethod\n    def target(cls, ",
            "staticmethod": "@staticmethod\n    def target("}[kind]
    source = (
        f"import functools\n\nclass Klass:\n    @functools.singledispatchmethod\n    {head}{render(params)}):\n"
        "        return None\n"
    )
    call = "Klass().target" if kind == "method" else "Klass.target"
    return Case(f"singledispatchmethod ({kind})", source, kind, "Klass.target", call, _dispatched(params))


def _partialmethod(rng: random.Random) -> Case:
    params = random_params(rng, first_positional=True)
    source = (
        f"import functools\n\nclass Klass:\n    def _impl(self, {render(params)}):\n        return None\n"
        "    target = functools.partialmethod(_impl, 0)\n"
    )
    return Case("partialmethod", source, "method", "Klass.target", "Klass().target", params[1:], (params[0].name,))


def _class(rng: random.Random) -> Case:
    params = random_params(rng)
    sep = ", " if params else ""
    kind = rng.choice(["__init__", "__init__", "__new__", "exception", "metaclass", "inherited __init__", "wrapped __init__"])
    if kind == "__new__":
        source = f"class Target:\n    def __new__(cls{sep}{render(params)}):\n        return super().__new__(cls)\n"
    elif kind == "exception":
        source = f"class Target(Exception):\n    def __init__(self{sep}{render(params)}):\n        super().__init__()\n"
        return Case(kind, source, "exception", "Target", "Target", params)
    elif kind == "metaclass":
        source = (
            f"class _Meta(type):\n    def __call__(cls{sep}{render(params)}):\n        return super().__call__()\n\n"
            "class Target(metaclass=_Meta):\n    pass\n"
        )
    elif kind == "inherited __init__":
        source = f"class _Base:\n    def __init__(self{sep}{render(params)}):\n        pass\n\nclass Target(_Base):\n    pass\n"
    elif kind == "wrapped __init__":
        own = random_params(rng, vk=False)
        own_sep = ", " if own else ""
        source = (
            "import functools\n\ndef _deco(fn):\n    @functools.wraps(fn)\n"
            f"    def wrapper(self{own_sep}{render(own)}):\n        return None\n    return wrapper\n\n"
            f"class Target:\n    @_deco\n    def __init__(self{sep}{render(params)}):\n        pass\n"
        )
        return Case(kind, source, "class", "Target", "Target", own)
    else:
        source = f"class Target:\n    def __init__(self{sep}{render(params)}):\n        pass\n"
    return Case(f"class ({kind})", source, "class", "Target", "Target", params)


def _dataclass(rng: random.Random) -> Case:
    params = random_params(rng, po=False, vp=False, vk=False)
    lines = ["import dataclasses", "", "@dataclasses.dataclass", "class Target:"]
    plain = [p for p in params if p.kind == "pk"]
    only = [p for p in params if p.kind == "ko"]
    lines += [f"    {p.name}: int" + (" = 0" if p.default else "") for p in plain]
    if only:
        lines.append("    _: dataclasses.KW_ONLY")
        lines += [f"    {p.name}: int" + (" = 0" if p.default else "") for p in only]
    if not params:
        lines.append("    pass")
    return Case("dataclass", "\n".join(lines) + "\n", "class", "Target", "Target", params)


def _namedtuple(rng: random.Random) -> Case:
    params = random_params(rng, po=False, vp=False, ko=False, vk=False, at_least_one=True)
    if rng.random() < 0.5:
        defaults = sum(p.default for p in params)
        names = [p.name for p in params]
        source = f"import collections\n\nTarget = collections.namedtuple('Target', {names!r}, defaults={[0] * defaults!r})\n"
    else:
        fields = "".join(f"    {p.name}: int" + (" = 0" if p.default else "") + "\n" for p in params)
        source = f"import typing\n\nclass Target(typing.NamedTuple):\n{fields}"
    return Case("named tuple", source, "class", "Target", "Target", params)


def _plain_function_in_class(rng: random.Random) -> Case:
    # Called on the class, never on an instance (numba's cuda.shared.array).
    params = random_params(rng, at_least_one=True)
    source = f"class shared:\n    def target({render(params)}):\n        return None\n"
    return Case("plain function in a class body", source, "function", "shared.target", "shared.target", params)


SHAPES = [
    (_function, 6), (_passthrough, 3), (_own_wrapper, 3), (_forwarding_wrapper, 2), (_singledispatch, 3),
    (_stacked_wrappers, 3), (_new_and_init, 2),
    (_lru_cache, 1), (_contextmanager, 1), (_partial, 3), (_callable_instance, 2), (_decorator_object, 2),
    (_bound_alias, 2), (_method, 6), (_dispatch_method, 3), (_partialmethod, 2), (_descriptor_method, 3), (_class, 6),
    (_dataclass, 2), (_namedtuple, 1), (_plain_function_in_class, 1),
]


# ---- the documented signatures ---------------------------------------------


def documented(rng: random.Random, case: Case) -> list[tuple[str, str]]:
    """(what was done, parameter text) for a few signatures of ``case``, the first one exact."""
    model = case.model

    def fresh(params: list[P], count: int = 1) -> list[str]:
        """Names that neither the callable nor these parameters have."""
        used = {p.name for p in model} | {p.name for p in params} | set(case.taken)
        return rng.sample([n for n in NAMES if n not in used], count)

    out = [("exact", render(model))]

    def renamed(params: list[P]) -> list[P] | None:
        named = [i for i, p in enumerate(params) if p.kind in ("po", "pk", "ko")]
        if not named:
            return None
        i = rng.choice(named)
        return [dataclasses.replace(p, name=fresh(params)[0]) if j == i else p for j, p in enumerate(params)]

    def added(params: list[P]) -> list[P]:
        new = P(fresh(params)[0], rng.choice(["pk", "pk", "ko"]), rng.random() < 0.5)
        if new.kind == "pk":
            # Keep a valid order: required before optional.
            plain = [p for p in params if p.kind in ("po", "pk")]
            if any(p.default for p in plain):
                new = dataclasses.replace(new, default=True)
            at = max((i for i, p in enumerate(params) if p.kind in ("po", "pk")), default=-1) + 1
            at = rng.randint(sum(p.kind == "po" for p in params), at)
            if not new.default:
                at = min(at, next((i for i, p in enumerate(params) if p.kind in ("po", "pk") and p.default), at))
            return [*params[:at], new, *params[at:]]
        at = max((i for i, p in enumerate(params) if p.kind != "vk"), default=-1) + 1
        return [*params[:at], new, *params[at:]]

    def dropped(params: list[P]) -> list[P] | None:
        named = [i for i, p in enumerate(params) if p.kind in ("po", "pk", "ko")]
        if not named:
            return None
        i = rng.choice(named)
        return [p for j, p in enumerate(params) if j != i]

    def swapped(params: list[P]) -> list[P] | None:
        plain = [i for i, p in enumerate(params) if p.kind == "pk"]
        if len(plain) < 2:
            return None
        k = rng.randrange(len(plain) - 1)
        a, b = plain[k], plain[k + 1]
        params = list(params)
        params[a], params[b] = (dataclasses.replace(params[b], default=params[a].default),
                                dataclasses.replace(params[a], default=params[b].default))
        return params

    def positions_named(params: list[P]) -> list[P] | None:
        # ``nlst(argument, ...)`` for ``def nlst(self, *args)``: the docs name positions.
        if not any(p.kind == "vp" for p in params):
            return None
        new = [P(n, "pk", True) for n in fresh(params, rng.randint(1, 2))]
        return [q for p in params for q in (new if p.kind == "vp" else [p])]

    steps = [("renamed", renamed), ("added", added), ("dropped", dropped), ("swapped", swapped),
             ("positions named", positions_named)]
    for _ in range(5):
        label, step = rng.choice(steps)
        params = step(list(model))
        if params is None:
            continue
        if rng.random() < 0.25:
            label2, step2 = rng.choice(steps)
            again = step2(list(params))
            if again is not None:
                params, label = again, f"{label}, {label2}"
        slash, star, brackets = rng.random() < 0.6, rng.random() < 0.8, rng.random() < 0.1
        label += "" if slash else ", no '/'"
        label += "" if star else ", no '*'"
        text = render(params, slash=slash, star=star, brackets=brackets)
        out.append((label + (", brackets" if "[" in text else ""), text))
    if any(p.kind == "po" for p in model):
        out.append(("no '/'", render(model, slash=False)))
    if any(p.kind == "ko" for p in model) and not any(p.kind == "vp" for p in model):
        out.append(("no '*'", render(model, star=False)))
    if case.directive in ("method", "classmethod") and rng.random() < 0.3:
        receiver = "cls" if case.directive == "classmethod" else rng.choice(["self", case.receiver or "self"])
        out.append(("receiver spelled out", ", ".join(x for x in (receiver, render(model)) if x)))
    return out


# ---- what Python does ------------------------------------------------------


def _attempt(target: object, args: list, kwargs: dict) -> str | None:
    """None if the call binds its arguments, else Python's TypeError message."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            result = target(*args, **kwargs)
        except TypeError as exc:
            return str(exc) or "TypeError"
        except IndexError as exc:
            # Python 3.11 and 3.12: a singledispatchmethod called without a
            # positional argument (later versions raise TypeError).
            return f"IndexError: {exc}"
        close = getattr(result, "close", None)  # a coroutine or generator that was never started
        if callable(close) and isinstance(result, (types.CoroutineType, types.GeneratorType)):
            close()
    return None


def reader_call(
    model: list[P], documented_names: list[str], name: str, index: int | None
) -> tuple[list, dict, str | None]:
    """The call of a reader who passes ``name`` as a keyword and is right
    about everything else, and the real parameter that ``name`` stands in
    for, if the reader leaves one out.

    ``index``: where the docs list it among the plain positional parameters,
    or None if they show it as keyword-only.
    """
    positional = [p for p in model if p.kind in ("po", "pk")]
    required_only = {p.name: VALUE for p in model if p.kind == "ko" and not p.default}
    real = next((i for i, p in enumerate(positional) if p.name == name), None)
    if real is not None:
        # A real positional parameter: everything before it by position, it
        # and the required ones after it by keyword.
        kwargs = {name: VALUE, **{p.name: VALUE for p in positional[real + 1:] if not p.default}, **required_only}
        return [VALUE] * real, kwargs, None
    if any(p.name == name for p in model if p.kind == "ko") or index is None:
        # A real keyword-only parameter, or a name shown as keyword-only:
        # the rest of the call is complete.
        return [VALUE] * sum(not p.default for p in positional), {**required_only, name: VALUE}, None
    # A name the callable does not have, at a position: the reader means the
    # parameter at that position, unless the docs list that one as well.
    kwargs = {name: VALUE}
    stands_for = None
    for j, p in enumerate(positional[index:], start=index):
        if p.default:
            continue
        if j == index and p.name not in documented_names:
            stands_for = p.name
            continue
        kwargs[p.name] = VALUE
    return [VALUE] * min(index, len(positional)), {**kwargs, **required_only}, stands_for


def verdict(message: str | None, name: str, stands_for: str | None) -> str:
    """What Python's answer says about ``name``: accepted, rejected, or
    unclear when the call failed over something else (docs that leave a
    parameter out cannot be followed, whatever the name)."""
    if message is None:
        return "accepted"
    quoted = re.findall(r"'([^']*)'", message)
    names = {part.strip() for text in quoted for part in text.split(",")}
    if "unexpected keyword argument" in message or "multiple values for argument" in message:
        return "rejected" if name in names else "unclear"
    if "positional-only arguments passed as keyword" in message:
        return "rejected" if name in names else "unclear"
    if "required positional argument" in message:
        # The keyword went into **kwargs and left the parameter it was meant for unset.
        return "rejected" if stands_for is not None and stands_for in names else "unclear"
    if "requires at least 1 positional argument" in message or message.startswith("IndexError"):
        # Single dispatch got no positional argument: only the first
        # parameter can be the one that was passed by keyword instead.
        return "rejected"
    return "unclear"


# ---- one case --------------------------------------------------------------


@dataclasses.dataclass
class Failure:
    rule: str
    case: Case
    change: str
    documented: str
    param: str
    sigdrift: str
    python: str

    @property
    def kind(self) -> str:
        code = self.sigdrift.split()[0] if self.sigdrift.startswith("SD") else "none"
        return re.sub(r"[^a-z0-9]+", "-", f"{self.rule}-{self.case.shape}-{code}".lower()).strip("-")

    def as_dict(self) -> dict:
        return {
            "rule": self.rule, "shape": self.case.shape, "source": self.case.source,
            "directive": self.case.directive, "qualname": self.case.qualname, "call": self.case.call,
            "model": [dataclasses.asdict(p) for p in self.case.model], "change": self.change,
            "documented": self.documented, "param": self.param, "sigdrift": self.sigdrift, "python": self.python,
        }


_MODULE = "sigdrift_oracle_case"
#: How many keywords Python accepted, rejected, or left unclear.
STATES = {"accepted": 0, "rejected": 0, "unclear": 0}


def judge(case: Case, variants: list[tuple[str, str]]) -> list[Failure]:
    module = types.ModuleType(_MODULE)
    # Registered first: a dataclass looks its module up while it is defined.
    sys.modules[_MODULE] = module
    try:
        exec(compile(case.source, f"<{_MODULE}>", "exec"), module.__dict__)  # noqa: S102 - our own text
        return [f for change, text in variants for f in _judge(case, module, change, text)]
    finally:
        del sys.modules[_MODULE]


def _judge(case: Case, module: types.ModuleType, change: str, text: str) -> list[Failure]:
    model = case.model
    sig = DocSignature(Path("oracle.rst"), 1, case.directive, _MODULE, case.qualname, text)
    # Bracketed parameters are checked only on request: ask for it every other time.
    include_brackets = "[" in text and len(text) % 2 == 0
    report = check_signatures([sig], select=ALL_CODES, resolver=Resolver(), include_brackets=include_brackets)
    found = {f.param: f for f in report.findings}
    failures = []

    def fail(rule: str, param: str, python: str) -> None:
        said = found.get(param)
        failures.append(Failure(
            rule, case, change, text, param, f"{said.code} {said.message}" if said else "no finding", python,
        ))

    try:
        doc_params = parse_params(text)
    except ParseError as exc:  # the generator wrote something the parser refuses
        fail("unparsable", "", str(exc))
        return failures
    if doc_params and doc_params[0].name in ("self", "cls", case.receiver or "self") and case.directive in ("method", "classmethod"):
        doc_params = doc_params[1:]
    failures += _forms(case, sig, report, fail)
    if not any(p.keyword_passable and (include_brackets or not p.bracketed) for p in doc_params):
        if report.findings:
            fail("finding where the docs present no keyword", report.findings[0].param, "")
        return failures
    if case.unreadable:
        if len(report.no_signature) != 1:
            fail("read a signature that says nothing", "", f"checked={report.checked}")
        for f in report.findings:
            fail("false alarm", f.param, "no signature to go by")
        return failures
    if report.checked != 1:
        fail("not checked", "", f"unresolved={report.unresolved_reasons} no_signature={len(report.no_signature)}")
        return failures
    plain = [p for p in doc_params if p.kind in (Kind.POSITIONAL_ONLY, Kind.POSITIONAL_OR_KEYWORD)]
    documented_names = [p.name for p in doc_params]
    real = {p.name: p for p in model}
    positional = [p for p in model if p.kind in ("po", "pk")]
    #: How many plain positional parameters come before a real *args.
    has_star = any(p.kind == "vp" for p in model)
    star = len(positional)

    def answer(name: str, index: int | None) -> tuple[str, str]:
        args, kwargs, stands_for = reader_call(model, documented_names, name, index)
        message = _attempt(eval(case.call, module.__dict__), args, kwargs)  # noqa: S307 - our own text
        shown = f"{case.call}({', '.join(['0'] * len(args) + [f'{k}=0' for k in kwargs])})"
        return verdict(message, name, stands_for), f"{shown} -> {message or 'accepted'}"

    for p in doc_params:
        if not p.keyword_passable or (p.bracketed and not include_brackets):
            if p.name in found:
                fail("finding on a parameter the docs do not present as a keyword", p.name, "")
            continue
        index = plain.index(p) if p.kind is Kind.POSITIONAL_OR_KEYWORD else None
        said = found.get(p.name)
        if said is not None and said.code == "SD006" or _expects_sd006(case, module, model, p):
            # SD006 is about a value passed by position: judged on its own,
            # and the keyword test below must find no other finding.
            failures += _judge_sd006(case, module, model, p, said, fail)
            if said is not None and said.code == "SD006":
                said = None
        state, shown = answer(p.name, index)
        STATES[state] += 1
        if state == "unclear":
            continue
        works = state == "accepted"
        if said is not None and works:
            fail("false alarm", p.name, shown)
            continue
        if said is None and not works:
            mine = real.get(p.name)
            # Left alone on purpose: a name for what *args takes, in the
            # docs' own words or as the parameter's name.
            names_a_position = has_star and index is not None and index >= star and mine is None
            if not names_a_position and not (mine is not None and mine.kind == "vp"):
                fail("miss", p.name, shown)
            continue
        if said is None:
            continue
        if said.code == "SD001":
            if said.suggestion is None:
                fail("SD001 without a name", p.name, shown)
            else:
                state, tried = answer(said.suggestion, None)
                if said.suggestion not in real or state != "accepted":
                    fail("the suggested name does not work", p.name, tried)
        elif said.code == "SD002":
            mine = real.get(p.name)
            other = re.search(r"real name '([^']+)'|leaving the required '([^']+)'", said.message)
            named = real.get(next((g for g in (other.groups() if other else ()) if g), ""))
            if not ((mine is not None and mine.kind == "po") or (named is not None and named.kind == "po")):
                fail("SD002 for a parameter that is not positional-only", p.name, shown)
        elif said.code == "SD003" and p.name in real and real[p.name].kind in ("po", "pk", "ko"):
            fail("SD003 for a name the callable has", p.name, shown)
    return failures


def _shimmed(target: object) -> bool:
    """Behind a wrapper whose own signature takes *args (or cannot be read),
    which may accept a positional call for a keyword-only parameter: sigdrift
    leaves SD006 alone there on purpose."""
    if not hasattr(target, "__wrapped__"):
        return False
    try:
        outer = inspect.signature(target, follow_wrapped=False)
    except (TypeError, ValueError):
        return True
    return any(q.kind is q.VAR_POSITIONAL for q in outer.parameters.values())


def _expects_sd006(case: Case, module: types.ModuleType, model: list[P], p) -> bool:
    mine = next((q for q in model if q.name == p.name), None)
    if p.kind is not Kind.POSITIONAL_OR_KEYWORD or mine is None or mine.kind != "ko":
        return False
    if any(q.kind == "vp" for q in model):
        return False
    target = eval(case.call, module.__dict__)  # noqa: S307 - our own text
    # A descriptor of the project's own may give the plain method to an
    # instance, and only the class shows that there is a wrapper.
    on_class = eval(case.call.replace("Klass()", "Klass"), module.__dict__)  # noqa: S307
    return not any(map(_shimmed, (target, getattr(target, "__func__", None), on_class)))


def _judge_sd006(case: Case, module: types.ModuleType, model: list[P], p, said, fail) -> list:
    """A positional value for a keyword-only parameter must fail, and SD006
    must say so exactly when it does."""
    positional = [q for q in model if q.kind in ("po", "pk")]
    kwargs = {q.name: VALUE for q in model if q.kind == "ko" and not q.default and q.name != p.name}
    message = _attempt(eval(case.call, module.__dict__), [VALUE] * (len(positional) + 1), kwargs)  # noqa: S307
    shown = f"positional value for {p.name} -> {message or 'accepted'}"
    expected = _expects_sd006(case, module, model, p)
    if said is not None and said.code != "SD006":
        fail(f"{said.code} on a keyword-only parameter shown as positional", p.name, shown)
    elif said is not None and not expected:
        fail("SD006 for a parameter that is not keyword-only", p.name, shown)
    elif said is None and expected:
        fail("miss (SD006)", p.name, shown)
    elif said is not None and (
        message is None or ("positional argument" not in message and "multiple values" not in message)
    ):
        fail("SD006 but the positional call works", p.name, shown)
    return []


def _forms(case: Case, sig: DocSignature, alone, fail) -> list:
    """A directive may give a callable several signatures. Next to one that
    lists the real parameters exactly, names that only this one has are left
    alone (a form for another platform); everything else is reported as when
    it stands alone. Next to one that is not exact, nothing changes."""
    exact = render(case.model)
    if sig.params == exact:
        return []
    key = lambda report: sorted((f.param, f.code, f.message) for f in report.findings)  # noqa: E731
    for other, excused in ((exact, {"SD003"}), (exact + ", not_a_parameter" if exact else "not_a_parameter", set())):
        both = dataclasses.replace(sig, forms=(other, sig.params))
        with_form = check_signatures([both], select=ALL_CODES, resolver=Resolver())
        expected = [f for f in key(alone) if f[1] not in excused]
        if key(with_form) != expected and not _bracketed(sig.params):
            fail("another signature of the directive changed the findings", "", f"next to ({other}): {key(with_form)}")
    return []


def _bracketed(text: str | None) -> bool:
    return bool(text) and "[" in text


def cases(rng: random.Random):
    shapes = [shape for shape, weight in SHAPES for _ in range(weight)]
    while True:
        case = rng.choice(shapes)(rng)
        yield case, documented(rng, case)


def run(args: argparse.Namespace) -> int:
    rng = random.Random(args.seed)
    kinds: dict[str, Failure] = {}
    counts: dict[str, int] = {}
    checked = signatures = 0
    started = time.monotonic()
    for case, variants in cases(rng):
        if args.seconds is not None:
            if time.monotonic() - started >= args.seconds:
                break
        elif checked >= args.count:
            break
        checked += 1
        signatures += len(variants)
        for failure in judge(case, variants):
            counts[failure.kind] = counts.get(failure.kind, 0) + 1
            kinds.setdefault(failure.kind, failure)
        if len(kinds) >= args.max_failures:
            break
    print(
        f"seed {args.seed}: {checked} callables, {signatures} documented signatures, "
        f"{STATES['accepted'] + STATES['rejected']} keywords called "
        f"({STATES['accepted']} accepted, {STATES['rejected']} rejected, {STATES['unclear']} unclear), "
        f"{len(kinds)} kind(s) of failure"
    )
    if kinds:
        args.out.mkdir(parents=True, exist_ok=True)
    for kind, failure in sorted(kinds.items()):
        path = args.out / f"{kind}.json"
        path.write_text(json.dumps(failure.as_dict(), indent=1) + "\n", encoding="utf-8")
        print(f"\n{failure.rule} ({counts[kind]} time(s); {failure.case.shape}) -> {path}")
        print("  " + failure.case.source.rstrip().replace("\n", "\n  "))
        print(f"  documented ({failure.change}): {failure.case.qualname}({failure.documented})")
        print(f"  parameter: {failure.param}\n  sigdrift:  {failure.sigdrift}\n  Python:    {failure.python}")
    return 1 if kinds else 0


def replay(path: Path) -> int:
    saved = json.loads(path.read_text(encoding="utf-8"))
    case = Case(saved["shape"], saved["source"], saved["directive"], saved["qualname"], saved["call"],
                [P(**p) for p in saved["model"]])
    failures = judge(case, [(saved["change"], saved["documented"])])
    for failure in failures:
        print(f"{failure.rule}: {failure.param}\n  sigdrift: {failure.sigdrift}\n  Python:   {failure.python}")
    if not failures:
        print("no failure")
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--count", type=int, default=20000, help="callables to write (default 20000)")
    ap.add_argument("--seconds", type=float, help="run this long instead of a fixed count")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", type=Path, default=Path("oracle-failures"), help="folder for failing cases")
    ap.add_argument("--max-failures", type=int, default=40, help="stop after this many kinds of failure (default 40)")
    ap.add_argument("--replay", type=Path, metavar="FILE", help="run one saved case again and stop")
    args = ap.parse_args()
    if args.replay:
        return replay(args.replay)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
