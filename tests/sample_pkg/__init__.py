"""Callables whose real signatures the tests document right and wrong."""

import functools
import inspect
import types


def loads(value, *, fmt=None):
    return value


def only_positional(data, /):
    return data


def takes_kwargs(**options):
    return options


def varargs(first, *rest):
    return first


class Widget:
    """A class with every kind of method."""

    def __init__(self, size, colour="red"):
        self.size = size

    def resize(self, width, height):
        return width, height

    @staticmethod
    def build(spec):
        return spec

    @classmethod
    def from_dict(cls, mapping):
        return cls(**mapping)


class Gadget(Widget):
    pass


def charset(response, resolver=lambda r, b: "utf-8", *, strict=False):
    return resolver(response, b"")


def gather(*items):
    return items


class _CythonLike:
    """Behaves like a Cython-compiled method: not a Python function, but it
    still binds to instances and its signature starts with ``self``."""

    def __init__(self, func):
        self.func = func
        self.__signature__ = inspect.signature(func)

    def __call__(self, *args, **kwargs):
        return self.func(*args, **kwargs)

    def __get__(self, obj, owner=None):
        return self if obj is None else types.MethodType(self, obj)


class Store:
    @_CythonLike
    def put(self, name, value):
        return name, value


def all(pred, seq):  # noqa: A001 - shadows the builtin on purpose, like funcy.all
    return builtins_all(pred(x) for x in seq)


def builtins_all(iterable):
    for item in iterable:
        if not item:
            return False
    return True


class shared:  # noqa: N801 - like numba.cuda.shared: functions called on the class
    def array(shape, dtype):  # noqa: N805 - no self on purpose
        return shape, dtype


class RowMaker:
    """Like psycopg's Protocol classes: `__values` is positional-only by convention."""

    def __call__(self, __values):
        return __values


class Case:
    """Like unittest.TestCase.assertRaises: the first name is required, the rest go to **kwargs."""

    def assert_raises(self, expected_exception, *args, **kwargs):
        return expected_exception, args, kwargs

    def options(self, data=None, /, **kwargs):
        return data, kwargs

    def pick(self, key, /, **kwargs):
        return key, kwargs


class Token(str):
    """A str subclass built in ``__new__``, like Pillow's ``iTXt``."""

    def __new__(cls, text, lang=None):
        return super().__new__(cls, text)


def _with_flags(fn):
    """A decorator whose wrapper has its own parameters, like llvmlite's _binop."""
    @functools.wraps(fn)
    def wrapped(lhs, rhs, name="", flags=()):
        return fn(lhs, rhs, name)
    return wrapped


@_with_flags
def binop(lhs, rhs, name=""):
    return lhs


def _passthrough(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return fn(*args, **kwargs)
    return wrapper


@_passthrough
def passed(value, *, fmt=None):
    return value


def two_positional(data, key, /):
    """Positional-only past the first: ``key=`` raises TypeError."""


class Wrapper:
    """A class whose argument shares a base's name, like ``str(object)``."""

    def __init__(self, object, extra=None):  # noqa: A002
        pass


class Holder:
    def static_like(x):  # noqa: N805 - a plain function in a class body
        pass

    def method(self, x):
        pass


def register(klass, func):
    pass


def _keywords_wrapper(fn):
    @functools.wraps(fn)
    def wrapped(lhs, rhs, name="", flags=(), **kw):
        return fn(lhs, rhs, name=name, **kw)

    return wrapped


@_keywords_wrapper
def binop_kw(lhs, rhs, name=""):
    """The wrapper names flags= itself and passes other keywords on."""


def _init_wrapper(fn):
    @functools.wraps(fn)
    def wrapper(self, name, flags=0):
        return fn(self, name)

    return wrapper


class Builder:
    @_init_wrapper
    def __init__(self, name):
        pass


@functools.singledispatch
def show(value, indent=0):
    """Dispatches on the type of ``value``: ``show(value=1)`` raises TypeError,
    like ``importlib.resources.as_file(path=...)``."""
    return "base"


class Shape:
    """Methods that dispatch on the type of their first argument."""

    @functools.singledispatchmethod
    def scale(self, factor, origin=None):
        return "scale"

    @functools.singledispatchmethod
    @classmethod
    def make(cls, spec, strict=False):
        return "make"

    @functools.singledispatchmethod
    @staticmethod
    def parse(text, strict=False):
        return "parse"


class Square(Shape):
    pass


@functools.singledispatch
def describe(value=None, **options):
    """The default does not help: ``describe(value=1)`` still raises TypeError,
    because single dispatch needs a positional argument to dispatch on."""
    return "base"


@_passthrough
@_with_flags
def stacked(lhs, rhs, name=""):
    """Two decorators: the outer one passes everything on, to one that has
    parameters of its own. ``flags=`` works; nothing reaches this function."""
    return lhs


@functools.lru_cache(maxsize=None)
@_with_flags
def cached(lhs, rhs, name=""):
    """The same under a wrapper written in C, whose own signature cannot be read."""
    return lhs


class Flyweight:
    """``__new__`` takes anything (it would look an instance up); ``__init__``
    names the parameters, and a call has to get past both."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls)

    def __init__(self, key, ttl=60):
        self.key = key


class Rigid:
    """The other way round: ``__new__`` names them, ``__init__`` takes anything."""

    def __new__(cls, key, ttl=60):
        return super().__new__(cls)

    def __init__(self, *args, **kwargs):
        pass


class RigidChild(Rigid):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)


class _Registry(type):
    def describe(cls, style=None):
        """A metaclass method: ``Shape.describe`` finds it, instances never do."""
        return style


class Plugin(metaclass=_Registry):
    """Docs may describe ``Plugin.describe`` as a method plugins write; the
    class itself does not define one."""


def Record(typename, fields=None):  # noqa: N802 - a function that makes classes
    """Documented as ``.. class:: Record(dict)``: a dict subclass is made."""
    return type(typename, (dict,), dict(fields or {}))


def _count_only(fn):
    """Passes its own positional parameter on by position, and keywords."""
    @functools.wraps(fn)
    def wrapper(count, *, verbose=False, **kw):
        return fn(count, **kw)
    return wrapper


@_count_only
def tally(count, name=None):
    return count


def _deprecate_positional(fn):
    """scikit-learn's pattern: extra positional values become keywords."""
    params = inspect.signature(fn).parameters.values()
    kwonly = [p.name for p in params if p.kind is p.KEYWORD_ONLY]
    npos = sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in params)

    @functools.wraps(fn)
    def inner(*args, **kwargs):
        kwargs.update(zip(kwonly, args[npos:]))
        return fn(*args[:npos], **kwargs)
    return inner


class Estimator:
    @_deprecate_positional
    def __init__(self, a, *, b=1):
        self.b = b


class _Refusing(type):
    def __getattr__(cls, name):
        raise RuntimeError(f"not configured: {name}")


class Lazy(metaclass=_Refusing):
    def __new__(cls, *args, **kwargs):
        return super().__new__(cls)

    def __init__(self, a, *, b=1):
        self.b = b


class Lookup:
    def __init__(self, table):
        self.table = table

    def __call__(self, key):
        return self.table[key]

    def __getitem__(self, key):
        return self.table[key]

    def __contains__(self, key):
        return key in self.table


class Exporter:
    def to_csv(self, file=None): ...

    def to_dicts(self): ...

    def to_pandas(self): ...

    def to_xml(self): ...


def reserved(type_, class__=None): ...


def loads_two(first, /, second): ...


class _OnClass:
    """What Twisted's ``proxyForInterface`` gives for a method looked up on the class."""

    def __call__(self, oself, *args, **kw):
        return getattr(oself.original, "deliver")(*args, **kw)


class _Proxied:
    def __get__(self, oself, owner=None):
        return _OnClass() if oself is None else oself.original.deliver


class _Mailer:
    def deliver(self, protocol):
        return protocol


class Response:
    """Like treq's ``_Response``: ``deliver`` is the method of ``original``."""

    deliver = _Proxied()
    original = _Mailer()


class _Standardize:
    def memorize(self, x, center=True):
        return x, center


def _stateful(cls):
    """Like patsy's ``stateful_transform``: the arguments go to a method."""

    @functools.wraps(cls)
    def wrapper(*args, **kwargs):
        return cls().memorize(*args, **kwargs)

    return wrapper


scale = _stateful(_Standardize)


class Symbolic:
    def __init__(self, variable, name=None):
        pass


class Reference:
    def __init__(self, obj):
        pass


class Tensor:
    def zeros_like(model, dtype=None):  # noqa: N805 - the receiver under another name, like pytensor
        return model, dtype


def load_module(name, info, timeout=None):
    return name, info, timeout


def regular(bins, *, name="", circular=False):
    return bins, name, circular


def _own_init(init):
    @functools.wraps(init)
    def wrapper(self, items=0):
        pass

    return wrapper


class OwnInit:
    @_own_init
    def __init__(self, data):
        pass


class _LazySettings:
    """Like ``django.conf.settings``: asking for its class sets it up."""

    @property
    def __class__(self):
        raise RuntimeError("not configured")

    def configure(self, defaults, **options):
        return defaults


settings = _LazySettings()
