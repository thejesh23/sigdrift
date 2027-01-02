"""Compare documented signatures with the callables they describe.

The test for each documented keyword is the one Python itself applies:
``inspect.signature(obj).bind_partial(name=...)``. Nothing documented is
ever called; only the modules named in the docs are imported.
"""

from __future__ import annotations

import builtins
import contextlib
import difflib
import fnmatch
import functools
import importlib
import inspect
import re
import sys
import types
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from .params import DocParam, Kind, ParseError, parse_params

try:  # Python 3.14+: annotations are evaluated lazily, and may fail to evaluate.
    from annotationlib import Format as _Format
except ImportError:  # pragma: no cover - Python < 3.14
    _SIGNATURE_OPTIONS: dict[str, object] = {}
else:
    # Annotations never matter here, and evaluating one that names a
    # TYPE_CHECKING-only import raises NameError: keep them as references.
    _SIGNATURE_OPTIONS = {"annotation_format": _Format.FORWARDREF}
from .rst import CLASS_DIRECTIVES, IGNORE_ALL, UNCLOSED, DocField, DocSignature

#: Modules whose import has visible side effects.
DEFAULT_SKIP_MODULES = ("antigravity", "this", "__main__", "__hello__", "__phello__")

#: Docs name a parameter that exists under another keyword-passable name.
RENAMED = "SD001"
#: Docs imply a keyword, but the real parameter is positional-only.
POSITIONAL_ONLY = "SD002"
#: Docs name a parameter the callable does not have at all.
UNKNOWN = "SD003"
#: A ``:param name:`` field names a parameter the callable does not have.
FIELD = "SD004"
#: The real parameter is keyword-only, but the docs show it before ``*``.
KEYWORD_ONLY = "SD006"

ALL_CODES = (RENAMED, POSITIONAL_ONLY, UNKNOWN, FIELD, KEYWORD_ONLY)
#: SD002 and SD006 are opt-in: they are about the ``/`` and ``*`` markers,
#: which older docs often leave out, so they are a different (and for SD002
#: much larger) cleanup.
DEFAULT_CODES = (RENAMED, UNKNOWN, FIELD)


@dataclass(frozen=True)
class Finding:
    path: Path
    line: int
    code: str
    name: str
    param: str
    message: str
    suggestion: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "line": self.line,
            "code": self.code,
            "name": self.name,
            "param": self.param,
            "message": self.message,
            "suggestion": self.suggestion,
        }


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    checked: int = 0
    #: Documented name could not be imported (platform-only module, typo, ...).
    unresolved: list[DocSignature] = field(default_factory=list)
    #: Why each of ``unresolved`` could not be found, in the same order.
    unresolved_reasons: list[str] = field(default_factory=list)
    #: Resolved, but inspect.signature() has nothing to offer (some C callables).
    no_signature: list[DocSignature] = field(default_factory=list)
    unparsable: list[DocSignature] = field(default_factory=list)
    #: Names written in full on a page without a module (``shapely.transform``
    #: with default-module ``shapely``), each under the name with the
    #: default module in front, as 1.0.5 and earlier reported it.
    as_written: dict[str, str] = field(default_factory=dict)
    #: Documented without a module and found only among Python's builtins.
    #: Right for docs of builtins; a false match if the page belongs to a
    #: package that defines the same name (set ``default_module`` then).
    via_builtins: list[DocSignature] = field(default_factory=list)


#: Directives for what a class has.
METHOD_DIRECTIVES = frozenset({
    "method", "classmethod", "staticmethod", "abstractmethod", "coroutinemethod", "awaitablemethod",
})


class _Unresolved(LookupError):
    """The documented name could not be found; the message says why."""


def _is_class(obj: object) -> bool:
    """``isinstance(obj, type)`` without asking ``obj`` for its ``__class__``,
    which sets up a lazy object such as ``django.conf.settings``, or fails."""
    return issubclass(type(obj), type)


def _every_module_has(obj: object, attr: str) -> bool:
    """Whether ``obj`` is a module and ``attr`` no name of its own but a method
    of all modules: ``.. function:: __eq__(other)``, written outside its class."""
    # Not isinstance(): it asks for __class__, and django.conf.settings then
    # wants to be configured.
    return issubclass(type(obj), types.ModuleType) and attr not in vars(obj) and hasattr(types.ModuleType, attr)


class Resolver:
    """Import dotted names once, caching both successes and failures."""

    def __init__(
        self,
        skip_modules: Iterable[str] = DEFAULT_SKIP_MODULES,
        aliases: dict[str, str] | None = None,
    ) -> None:
        self.skip_modules = tuple(skip_modules)
        #: Doc-only names mapped to importable ones, e.g.
        #: ``{"asyncio.loop": "asyncio.BaseEventLoop"}``.
        self.aliases = dict(aliases or {})
        self._modules: dict[str, types.ModuleType | None] = {}
        #: Why a module failed to import, by module name.
        self.import_errors: dict[str, str] = {}
        #: Of those, the names that no module has (their parent was imported).
        self._absent: set[str] = set()
        #: Whether the last successful resolve() fell back to builtins.
        self.last_via_builtins = False
        #: Whether it found a name written in full, the default module aside.
        self.last_as_written = False

    def _alias(self, dotted: str) -> str:
        # The longest matching alias wins, whatever order they were given in.
        for old in sorted(self.aliases, key=len, reverse=True):
            if dotted == old or dotted.startswith(old + "."):
                return self.aliases[old] + dotted[len(old):]
        return dotted

    def _import(self, name: str) -> types.ModuleType | None:
        if name in self._modules:
            return self._modules[name]
        module = None
        if any(name == s or name.startswith(s + ".") for s in self.skip_modules):
            self.import_errors[name] = "skipped (skip-modules)"
        else:
            # Whatever a module prints when imported goes to stderr, so it
            # never mixes with the findings (or breaks --format json).
            with warnings.catch_warnings(), contextlib.redirect_stdout(sys.stderr):
                warnings.simplefilter("ignore")
                try:
                    module = importlib.import_module(name)
                except KeyboardInterrupt:
                    raise
                except BaseException as exc:  # noqa: BLE001 - SystemExit, platform errors, ...
                    self.import_errors[name] = f"{type(exc).__name__}: {exc}"
                    if isinstance(exc, ModuleNotFoundError) and exc.name == name:
                        self._absent.add(name)
                    module = None
        self._modules[name] = module
        return module

    def _walk(self, dotted: str) -> tuple[object, object | None, str]:
        parts = dotted.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            module = self._import(".".join(parts[:cut]))
            if module is None:
                continue
            obj: object = module
            parent: object | None = None
            try:
                # Looking up an attribute can run code too (a lazy import, a
                # property): what it prints goes to stderr, like an import's.
                with warnings.catch_warnings(), contextlib.redirect_stdout(sys.stderr):
                    warnings.simplefilter("ignore")
                    for attr in parts[cut:]:
                        if _every_module_has(obj, attr):
                            raise AttributeError(attr)
                        parent, obj = obj, getattr(obj, attr)
            except KeyboardInterrupt:
                raise
            except BaseException:  # noqa: BLE001 - anything, even SystemExit from a lazy import
                continue
            return obj, parent, parts[-1]
        raise _Unresolved(dotted)

    def _is_class(self, name: str) -> bool:
        """Whether ``name``, which the docs declare as a module and which is
        none, is a class: ``.. currentmodule:: django.db.models.query.QuerySet``
        above that class's methods."""
        if name not in self._absent:
            return False
        try:
            return isinstance(self._walk(name)[0], type)
        except _Unresolved:
            return False

    def resolve(
        self, sig: DocSignature, *, absolute: bool = False
    ) -> tuple[object, object | None, str]:
        """Find the documented object. ``absolute``: the module is only a
        default (``default-module``), so a dotted name may also be complete."""
        if sig.module:
            # The documented module decides: a name it lacks is unresolved.
            # Falling back to the bare name or to builtins would compare
            # e.g. json.open with builtins.open, or never report a removed
            # function. If the module itself will not import (platform-only,
            # missing C extension), the name is unresolved too, unless an
            # alias maps it somewhere importable.
            dotted = f"{sig.module}.{sig.qualname}"
            if (
                self._alias(dotted) == dotted
                and self._import(sig.module) is None
                and not self._is_class(sig.module)
            ):
                raise _Unresolved(f"cannot import {sig.module}: {self.import_errors.get(sig.module, '?')}")
            candidates = [dotted]
            if absolute and "." in sig.qualname:
                candidates.append(sig.qualname)
        else:
            candidates = [sig.qualname]
            # A method whose class the docs don't name is no builtin function:
            # ``.. method:: set(object, name, value)`` is not ``set``.
            if "." in sig.qualname or sig.directive not in METHOD_DIRECTIVES:
                candidates.append(f"builtins.{sig.qualname}")
        for dotted in candidates:
            try:
                found = self._walk(self._alias(dotted))
            except _Unresolved:
                continue
            self.last_via_builtins = not sig.module and dotted.startswith("builtins.")
            self.last_as_written = absolute and dotted == sig.qualname
            return found
        if sig.module:
            raise _Unresolved(f"{sig.module} has no {sig.qualname}")
        raise _Unresolved(f"{sig.qualname} not found (no module declared)")


def _is_unbound_method(
    obj: object, parent: object | None, attr: str, first: inspect.Parameter | None = None
) -> bool:
    """True when ``obj`` is looked up on a class and still expects ``self``."""
    if not _is_class(parent):
        return False
    try:
        raw = inspect.getattr_static(parent, attr)
    except AttributeError:
        return False
    if isinstance(raw, (staticmethod, classmethod, types.ClassMethodDescriptorType)):
        return False
    if isinstance(obj, (types.MethodDescriptorType, types.WrapperDescriptorType)):
        # A C method's text signature marks the receiver: ``($self, name, /)``.
        # Some leave it out (turbohtml's ``Element.has_attribute(name, /)``),
        # and then the first parameter is a real one.
        text = getattr(obj, "__text_signature__", None)
        return text is None or text.startswith("($") or (first is not None and first.name == "self")
    if inspect.isfunction(obj):
        return True
    # Other callables that bind like methods, such as Cython-compiled
    # functions (h5py wraps its methods this way): trust a leading `self`.
    return (
        first is not None
        and first.name == "self"
        and not inspect.ismethod(obj)
        and not isinstance(obj, type)
    )


def _made_by_own_descriptor(obj: object, parent: object | None, attr: str) -> bool:
    """True when a project's own descriptor made ``obj`` for a lookup on the
    class ``parent``, and ``obj`` is an object of the project's own as well.

    An instance gets something else from that descriptor, and nothing here
    says what. treq's ``_Response.deliverBody`` comes from Twisted's
    ``proxyForInterface``: on the class it is an object called as ``(oself,
    *args, **kw)``, on an instance the method of the object it stands for.
    Read as a signature, the slot for the instance looks like a parameter.
    """
    if not _is_class(parent) or not inspect.isfunction(getattr(type(obj), "__call__", None)):
        return False
    if hasattr(obj, "__wrapped__") or getattr(obj, "__signature__", None) is not None:
        return False  # it says what it stands for
    try:
        raw = inspect.getattr_static(parent, attr)
    except AttributeError:
        return False
    return inspect.isfunction(getattr(type(raw), "__get__", None))


#: Directives that present a callable as a plain function. A function defined
#: in a class body without ``self`` (numba's ``cuda.shared.array``) is called
#: on the class, so its first parameter is a real one; so is a static method's.
FUNCTION_DIRECTIVES = frozenset({"function", "coroutinefunction", "awaitablefunction", "staticmethod"})


#: The code every ``functools.singledispatch`` function runs when it is called:
#: ``wrapper(*args, **kw)``, which raises TypeError ("requires at least 1
#: positional argument") unless the first argument is passed by position.
_SINGLEDISPATCH_CODE = functools.singledispatch(lambda arg: None).__code__


def _first_by_position(sig: inspect.Signature) -> inspect.Signature:
    """``sig`` with its first parameter as single dispatch takes it:
    positional-only, and required even if the function gives it a default
    (the call fails without a positional argument to dispatch on)."""
    params = list(sig.parameters.values())
    if not params or params[0].kind not in (
        inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD
    ):
        return sig
    first = params[0].replace(kind=inspect.Parameter.POSITIONAL_ONLY, default=inspect.Parameter.empty)
    return sig.replace(parameters=[first, *params[1:]])


def _dispatch_method(parent: object | None, attr: str) -> tuple[object, bool] | None:
    """What the ``functools.singledispatchmethod`` named ``attr`` on the class
    ``parent`` wraps, and whether a call hands it a receiver (``self``/``cls``).
    None for anything else."""
    if not _is_class(parent):
        return None
    try:
        raw = inspect.getattr_static(parent, attr)
    except AttributeError:
        return None
    if not isinstance(raw, functools.singledispatchmethod):
        return None
    func = getattr(raw, "func", None)
    if isinstance(func, staticmethod):
        return func.__func__, False
    if isinstance(func, classmethod):
        return func.__func__, True
    return (func, True) if inspect.isfunction(func) else None


def _binding_signature(obj: object) -> inspect.Signature:
    """The signature a call binds its keywords against.

    inspect.signature() follows ``__wrapped__`` to the decorated function. But
    a call binds against the wrapper, the function that actually runs: if the
    wrapper has no ``**kwargs``, its own parameters decide which keywords work.
    llvmlite's ``IRBuilder.add`` is ``wrapped(self, lhs, rhs, name='',
    flags=())`` around ``add(self, lhs, rhs, name='')``, so ``flags=`` works.
    Only a wrapper that takes ``**kwargs`` passes keywords on, and then what
    it wraps decides. That may be a wrapper too, and the same rule applies to
    it: of a stack of decorators, a call binds against the outermost one that
    has parameters of its own and no ``**kwargs``.
    """
    if isinstance(obj, type):
        init = _wrapped_init(obj)
        if init is not None:
            # A class whose __init__ is wrapped: the same rule, on __init__.
            params = list(_binding_signature(init).parameters.values())[1:]  # self
            return inspect.Signature(params)
        stricter = _new_and_init(obj)
        if stricter is not None:
            return stricter
    if getattr(obj, "__code__", None) is _SINGLEDISPATCH_CODE:
        # functools.singledispatch: the function that runs picks what to call
        # by the type of args[0], so its first argument is never a keyword.
        return _first_by_position(_binding_signature(obj.__wrapped__))  # type: ignore[attr-defined]
    if inspect.ismethod(obj):
        # A bound method: the rule applies to its function, less the receiver.
        return _without_receiver(_binding_signature(obj.__func__))
    sig = inspect.signature(obj, **_SIGNATURE_OPTIONS)
    # An explicit __signature__ is the last word, as it is for inspect.
    if not hasattr(obj, "__wrapped__") or getattr(obj, "__signature__", None) is not None:
        return sig
    try:
        raw = inspect.signature(obj, follow_wrapped=False, **_SIGNATURE_OPTIONS)
    except (TypeError, ValueError):
        # A wrapper written in C (functools.lru_cache): it passes everything on.
        raw = None
    if raw is not None and not any(p.kind is p.VAR_KEYWORD for p in raw.parameters.values()):
        return raw
    try:
        inner = _binding_signature(obj.__wrapped__)  # type: ignore[attr-defined]
    except (TypeError, ValueError):
        inner = sig
    if isinstance(obj.__wrapped__, type) and not inner.parameters and raw is not None and _takes_anything(raw):
        # A function around a class that takes nothing, and which takes
        # anything itself, does not pass its arguments to the class: patsy's
        # ``scale(x)`` makes a ``Standardize()`` and gives ``x`` to a method.
        raise ValueError("the wrapper says nothing about its arguments")
    # The wrapper passes other keywords on, but its own named parameters
    # are keywords too (``wrapped(self, lhs, rhs, flags=(), **kw)``).
    return inner if raw is None else _with_wrapper_keywords(inner, raw)


def _without_receiver(sig: inspect.Signature) -> inspect.Signature:
    """``sig`` as a bound method has it: without the first parameter, unless
    that is ``*args`` (which takes the receiver and goes on taking)."""
    params = list(sig.parameters.values())
    if params and params[0].kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
        return sig.replace(parameters=params[1:])
    return sig


def _takes_anything(sig: inspect.Signature) -> bool:
    kinds = [p.kind for p in sig.parameters.values()]
    return kinds == [inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD]


def _new_and_init(cls: type) -> inspect.Signature | None:
    """For a class with a ``__new__`` and an ``__init__`` written in Python,
    one of which takes anything (``*args, **kwargs``): the other one's
    signature. A call has to get past both, so the one that names its
    parameters decides which keywords work; inspect.signature() shows only
    one of the two, and it can be the one that takes anything. None for
    every other class."""
    if type(cls).__call__ is not type.__call__:
        return None
    new = inspect.getattr_static(cls, "__new__", None)
    new = getattr(new, "__func__", new)  # kept in the class as a staticmethod
    init = inspect.getattr_static(cls, "__init__", None)
    if not (inspect.isfunction(new) and inspect.isfunction(init)):
        return None
    new_sig = _without_receiver(_binding_signature(new))
    init_sig = _without_receiver(_binding_signature(init))
    if _takes_anything(new_sig) == _takes_anything(init_sig):
        return None
    return init_sig if _takes_anything(new_sig) else new_sig


def _wrapped_init(cls: type) -> object | None:
    """``cls.__init__`` if it is a decorated function and decides the call:
    no custom ``__new__`` or metaclass ``__call__`` in the way."""
    if type(cls).__call__ is not type.__call__ or cls.__new__ is not object.__new__:
        return None
    init = inspect.getattr_static(cls, "__init__", None)
    return init if inspect.isfunction(init) and hasattr(init, "__wrapped__") else None


def _with_wrapper_keywords(sig: inspect.Signature, raw: inspect.Signature) -> inspect.Signature:
    """``sig`` plus the wrapper's own named parameters it lacks, as keyword-only.

    Without ``*args`` the wrapper takes only its own positional parameters by
    position: ``wrapper(count, *, data=0, **kw)`` around ``f(count, name=0)``
    can get ``name`` only as a keyword, and nothing reaches ``f``'s ``*args``.
    """
    params = list(sig.parameters.values())
    if not any(p.kind is p.VAR_POSITIONAL for p in raw.parameters.values()):
        room = sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in raw.parameters.values())
        narrowed, seen = [], 0
        for p in params:
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
                seen += 1
                if seen > room and p.kind is p.POSITIONAL_OR_KEYWORD:
                    p = p.replace(kind=p.KEYWORD_ONLY)
            elif p.kind is p.VAR_POSITIONAL:
                continue
            narrowed.append(p)
        # Keyword-only parameters go after every positional one.
        order = {p.POSITIONAL_ONLY: 0, p.POSITIONAL_OR_KEYWORD: 1, p.KEYWORD_ONLY: 3, p.VAR_KEYWORD: 4} if params else {}
        params = sorted(narrowed, key=lambda q: order[q.kind])
        sig = sig.replace(parameters=params)
    extra = [
        p.replace(kind=p.KEYWORD_ONLY)
        for p in raw.parameters.values()
        if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) and p.name not in sig.parameters
    ]
    if not extra:
        return sig
    var_keyword = [p for p in params if p.kind is p.VAR_KEYWORD]
    rest = [p for p in params if p.kind is not p.VAR_KEYWORD]
    return sig.replace(parameters=[*rest, *extra, *var_keyword])


def real_signature(
    obj: object, parent: object | None, attr: str, directive: str | None = None
) -> inspect.Signature | None:
    return _real_signature(obj, parent, attr, directive)[0]


def _real_signature(
    obj: object, parent: object | None, attr: str, directive: str | None = None
) -> tuple[inspect.Signature | None, bool]:
    """The signature a call binds against, and whether the callable's receiver
    (``self``/``cls``) is implicit: dropped here, already bound, or a class."""
    dispatched = _dispatch_method(parent, attr)
    if dispatched is not None:
        # functools.singledispatchmethod: what a lookup on the class returns
        # differs between Python versions, so read the wrapped function. The
        # call dispatches on the first argument after the receiver, which is
        # therefore never a keyword.
        func, receiver = dispatched
        try:
            sig = _binding_signature(func)
        except Exception:  # noqa: BLE001 - as below: no signature
            return None, False
        params = list(sig.parameters.values())
        if receiver and params and params[0].kind in (params[0].POSITIONAL_ONLY, params[0].POSITIONAL_OR_KEYWORD):
            params = params[1:]
        return _first_by_position(sig.replace(parameters=params)), receiver
    try:
        sig = _binding_signature(obj)
    except Exception:  # noqa: BLE001
        # TypeError/ValueError: nothing to introspect. Anything else is
        # inspect failing on the object, e.g. on Linux, select.epoll.register's
        # default `select.EPOLLIN | ...` evaluates `select` as the function
        # select.select and raises AttributeError. Either way: no signature.
        return None, False
    params = list(sig.parameters.values())
    if params and params[0].name != "self" and _made_by_own_descriptor(obj, parent, attr):
        return None, False
    if (
        params
        # A plain-function directive keeps the first parameter (numba's
        # cuda.shared.array), unless it is an instance method's `self`.
        and (directive not in FUNCTION_DIRECTIVES or params[0].name == "self")
        and _is_unbound_method(obj, parent, attr, params[0])
        and params[0].kind in (params[0].POSITIONAL_ONLY, params[0].POSITIONAL_OR_KEYWORD)
    ):
        return sig.replace(parameters=params[1:]), True
    return sig, inspect.ismethod(obj) or isinstance(obj, type)


def _counterpart(
    doc_params: list[DocParam], param: DocParam, real: inspect.Signature
) -> inspect.Parameter | None:
    """The real parameter the docs most likely mean: same position, else closest name."""
    real_params = [
        p for p in real.parameters.values() if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)
    ]
    plain = [p for p in doc_params if p.kind not in (Kind.VAR_POSITIONAL, Kind.VAR_KEYWORD)]
    documented = {p.name for p in doc_params}
    if param.kind is Kind.POSITIONAL_OR_KEYWORD and param in plain:
        index = plain.index(param)
        if (
            index < len(real_params)
            and real_params[index].kind is not inspect.Parameter.KEYWORD_ONLY
            # Already documented under its own name: the docs added a
            # parameter rather than renamed this one.
            and real_params[index].name not in documented
        ):
            return real_params[index]
    keywordable = {
        p.name: p
        for p in real_params
        if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) and p.name not in documented
    }
    close = difflib.get_close_matches(param.name, list(keywordable), n=1)
    return keywordable[close[0]] if close else None


def _absorbed_by_var_positional(
    doc_params: list[DocParam], param: DocParam, real: inspect.Signature
) -> bool:
    """``nlst(argument, ...)`` documenting ``def nlst(self, *args)``: docs describe positions."""
    if param.kind is not Kind.POSITIONAL_OR_KEYWORD:
        return False
    real_list = list(real.parameters.values())
    star = next((i for i, p in enumerate(real_list) if p.kind is p.VAR_POSITIONAL), None)
    if star is None:
        return False
    plain = [p for p in doc_params if p.kind not in (Kind.VAR_POSITIONAL, Kind.VAR_KEYWORD)]
    return param in plain and plain.index(param) >= star


def _swallowed_by_var_keyword(
    doc_params: list[DocParam], param: DocParam, real: inspect.Signature
) -> tuple[str, str, str | None] | None:
    """A documented name that only binds because ``**kwargs`` takes anything.

    ``assertRaises(exception, ...)`` documenting
    ``def assertRaises(self, expected_exception, *args, **kwargs)``: passing
    ``exception=`` is accepted, but lands in ``**kwargs`` and leaves the required
    ``expected_exception`` unset. Reported only when the parameter at the same
    position is required and named differently, so optional extras stay quiet.
    """
    if param.name in real.parameters or param.kind is not Kind.POSITIONAL_OR_KEYWORD:
        return None
    if not any(p.kind is p.VAR_KEYWORD for p in real.parameters.values()):
        return None
    plain = [p for p in doc_params if p.kind not in (Kind.VAR_POSITIONAL, Kind.VAR_KEYWORD)]
    if param not in plain:
        return None
    positional = [
        p for p in real.parameters.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
    ]
    index = plain.index(param)
    if index >= len(positional):
        return None
    other = positional[index]
    if other.default is not other.empty or other.name in {p.name for p in doc_params}:
        return None
    swallowed = f"'{param.name}' would go into **{_var_keyword_name(real)}, leaving the required '{other.name}' unset"
    if _positional_only(other):
        return POSITIONAL_ONLY, f"{swallowed} (it is positional-only, but the docs do not mark it with '/')", None
    return RENAMED, f"{swallowed}; the real name is '{other.name}'", other.name


def _var_keyword_name(real: inspect.Signature) -> str:
    return next(p.name for p in real.parameters.values() if p.kind is p.VAR_KEYWORD)


_MANGLED = re.compile(r"^_[A-Za-z][A-Za-z0-9_]*?__[A-Za-z_][A-Za-z0-9_]*$")


def _positional_only(p: inspect.Parameter) -> bool:
    """Positional-only, or so by the typing convention for ``__name`` parameters.

    Type checkers treat a parameter whose name starts with two underscores as
    positional-only (common in Protocol classes); inside a class body Python
    stores it mangled, as ``_ClassName__name``.
    """
    if p.kind is p.POSITIONAL_ONLY:
        return True
    if p.kind is not p.POSITIONAL_OR_KEYWORD or p.name.endswith("__"):
        return False
    return p.name.startswith("__") or bool(_MANGLED.match(p.name))


def _classify(
    doc_params: list[DocParam], param: DocParam, real: inspect.Signature
) -> tuple[str, str, str | None] | None:
    same = real.parameters.get(param.name)
    if same is None and _absorbed_by_var_positional(doc_params, param, real):
        return None
    # add_fields(fields) documenting def add_fields(self, *fields): the docs
    # describe the positional arguments, not a keyword.
    if same is not None and same.kind is same.VAR_POSITIONAL:
        return None
    if same is not None and _positional_only(same):
        return POSITIONAL_ONLY, f"'{param.name}' is positional-only, but the docs do not mark it with '/'", None
    other = _counterpart(doc_params, param, real)
    if other is None:
        return UNKNOWN, f"no parameter named '{param.name}'", None
    if _positional_only(other):
        return (
            POSITIONAL_ONLY,
            f"'{param.name}' is positional-only (real name '{other.name}'), "
            "but the docs do not mark it with '/'",
            None,
        )
    return RENAMED, f"'{param.name}' is not accepted as a keyword; the real name is '{other.name}'", other.name


#: Methods that Python calls for an operator, a statement or a builtin
#: function (``x[key]``, ``key in x``, ``with x:``, ``format(x, spec)``), and
#: passes every argument by position.
_CALLED_BY_PYTHON = frozenset(
    "__{}__".format(name)
    for name in (
        "lt le eq ne gt ge getattr getattribute setattr delattr get set delete set_name "
        "instancecheck subclasscheck subclasshook class_getitem mro_entries "
        "getitem setitem delitem missing contains format round "
        "add sub mul matmul truediv floordiv mod divmod pow lshift rshift and xor or "
        "radd rsub rmul rmatmul rtruediv rfloordiv rmod rdivmod rpow rlshift rrshift rand rxor ror "
        "iadd isub imul imatmul itruediv ifloordiv imod ipow ilshift irshift iand ixor ior "
        "exit aexit buffer release_buffer deepcopy reduce_ex setstate"
    ).split()
)


def _called_by_python(parent: object | None, attr: str) -> bool:
    """Whether the callable is a special method that nobody calls with
    keywords, so the docs may call its parameters anything: ``__getitem__(id)``
    for ``def __getitem__(self, key)`` misleads no reader."""
    return _is_class(parent) and attr in _CALLED_BY_PYTHON


def _lists_exactly(doc_params: list[DocParam], real: inspect.Signature) -> bool:
    """Whether the documented parameters are the callable's own: every one of
    them, by its name and in its place, and nothing else. Only ``*args`` and
    ``**kwargs`` may go by another name."""
    real_params = list(real.parameters.values())
    if len(doc_params) != len(real_params):
        return False
    for doc, param in zip(doc_params, real_params):
        if param.kind is param.VAR_POSITIONAL:
            if doc.kind is not Kind.VAR_POSITIONAL:
                return False
        elif param.kind is param.VAR_KEYWORD:
            if doc.kind is not Kind.VAR_KEYWORD:
                return False
        elif doc.kind in (Kind.VAR_POSITIONAL, Kind.VAR_KEYWORD) or doc.name != param.name:
            return False
    return True


def _has_exact_form(sig: DocSignature, real: inspect.Signature, implicit_receiver: bool) -> bool:
    """Whether one of the signatures the directive gives this name is the real one.

    CPython documents ``os.sendfile(out_fd, in_fd, offset, count)`` and, under
    it, ``sendfile(out_fd, in_fd, offset, count, headers=(), trailers=(),
    flags=0)``: a form that only macOS and FreeBSD have. Where the first form
    is the whole real signature, as on Linux, the parameters that only the
    second names belong to another platform (or version): the docs describe
    them on purpose, and this run cannot check them.
    """
    for text in sig.forms:
        # "..." stands for more parameters than are written: not a full list.
        if text is None or "..." in text:
            continue
        try:
            params = parse_params(text)
        except ParseError:
            continue
        # A spelled-out receiver, as check_signatures() takes it off.
        if (
            params
            and params[0].name in ("self", "cls")
            and (sig.directive not in FUNCTION_DIRECTIVES or implicit_receiver)
        ):
            params = params[1:]
        if _lists_exactly(params, real):
            return True
    return False


def _lists_base_classes(
    obj: object, doc_params: list[DocParam], text: str | None, directive: str | None = None
) -> bool:
    """``.. class:: Transport(ReadTransport, WriteTransport)`` names bases, not arguments.

    Only when every documented name is a base class, written bare: ``str(object)``
    and ``ast.MatchAs(pattern, name)`` document arguments that happen to share
    a base's name (every class has ``object`` among its bases).

    The callable may also be a function that makes classes, documented as a
    class: ``.. class:: TypedDict(dict)`` for ``def TypedDict(typename,
    fields, /, ...)``. Then the names are bases if each is a class (among the
    builtins or in the function's module) and none is a parameter.
    """
    if not doc_params or text is None or any(ch in text for ch in "=:*/["):
        return False
    if not all(p.kind is Kind.POSITIONAL_OR_KEYWORD for p in doc_params):
        return False
    if isinstance(obj, type):
        bases = {cls.__name__ for cls in obj.__mro__[1:-1]}  # all but object
        if directive in CLASS_DIRECTIVES and [p.name for p in doc_params] == ["object"]:
            return _object_is_the_base(obj)
        return all(p.name in bases for p in doc_params)
    if directive not in CLASS_DIRECTIVES or not callable(obj):
        return False
    try:
        params = set(inspect.signature(obj, **_SIGNATURE_OPTIONS).parameters)
    except Exception:  # noqa: BLE001 - no signature: nothing to tell bases from
        return False
    module = sys.modules.get(getattr(obj, "__module__", None) or "")

    def a_class(name: str) -> bool:
        return isinstance(getattr(builtins, name, None), type) or isinstance(getattr(module, name, None), type)

    return all(p.name not in params and a_class(p.name) for p in doc_params)


def _object_is_the_base(cls: type) -> bool:
    """``.. class:: In(object)``, as Python 2 wrote every class, names the base;
    ``.. class:: ref(object)`` names an argument. The latter has a parameter
    called so, or nearly (``obj``); a class written in C is never documented
    the first way."""
    if not cls.__flags__ & _HEAP_TYPE:
        return False
    try:
        params = inspect.signature(cls, **_SIGNATURE_OPTIONS).parameters
    except Exception:  # noqa: BLE001 - no signature: nothing to tell
        return False
    return not any(name.lower().lstrip("_").startswith("ob") for name in params)


#: ``Py_TPFLAGS_HEAPTYPE``: the class was made while running, by a ``class`` statement.
_HEAP_TYPE = 1 << 9


#: Directives for methods of instances, which a class's metaclass never provides.
INSTANCE_METHOD_DIRECTIVES = frozenset({"method", "abstractmethod", "coroutinemethod", "awaitablemethod"})


def _only_on_metaclass(parent: object | None, attr: str) -> bool:
    """Whether looking ``attr`` up on the class ``parent`` found its
    metaclass's attribute: no class in its MRO has it. ``object.__or__`` is
    ``type.__or__`` (the ``int | str`` of classes), not the method of
    instances that CPython's data model page describes."""
    if not _is_class(parent):
        return False
    try:
        return not any(attr in vars(klass) for klass in parent.__mro__)
    except TypeError:  # a class without a __dict__ to look in: assume it has it
        return False


def _binds_as_keyword(real: inspect.Signature, name: str) -> bool:
    """Whether ``f(name=...)`` binds: ``bind_partial``, with one correction.

    Since Python 3.12, ``bind_partial`` can accept a keyword that names a
    positional-only parameter (``f(a, key, /)`` with ``key=``), though a real
    call raises TypeError. Such a keyword can only land in ``**kwargs``, and
    the call then works only if the parameter it names has a default:
    ``partial(func=f)`` leaves the required ``func`` unset.
    """
    same = real.parameters.get(name)
    if same is not None and same.kind is same.POSITIONAL_ONLY:
        var_keyword = any(p.kind is p.VAR_KEYWORD for p in real.parameters.values())
        return var_keyword and same.default is not same.empty
    try:
        real.bind_partial(**{name: None})
    except TypeError:
        return False
    return True


def _overload_params(sig: DocSignature) -> list[list[DocParam]] | None:
    """Parsed parameters of every signature of the directive, or None if any is unknown."""
    parsed = []
    for text in sig.overloads or (sig.params,):
        if text is None:
            return None
        try:
            parsed.append(parse_params(text))
        except ParseError:
            return None
    return parsed


def _stacked_above(sigs: list[DocSignature], index: int) -> frozenset[str]:
    """Parameters of the directives written right above ``sigs[index]``, line
    on line, with nothing between them::

        .. method:: to_csv(file=None)
        .. method:: to_pandas()

           :param file: ...

    Only the last one has a body, and it describes them all."""
    names: set[str] = set()
    below = sigs[index]
    while index:
        index -= 1
        above = sigs[index]
        if (
            above.path != below.path
            or below.line - above.line not in (0, 1)
            or above.fields
            or above.fullname.rpartition(".")[0] != below.fullname.rpartition(".")[0]
        ):
            break
        if above.params is not None:
            try:
                names.update(p.name for p in parse_params(above.params))
            except ParseError:
                pass
        below = above
    return frozenset(names)


def _check_fields(
    sig: DocSignature, real: inspect.Signature | None, resolved: bool, stacked: frozenset[str] = frozenset()
) -> list[tuple[DocField, str, str | None]]:
    """``:param`` fields whose name the callable (or, unresolved, the signature) lacks.

    Names that the signature line also documents are left to the signature
    check. With the callable in hand, a field is fine if the code has that
    parameter. Without it, a field is reported only when
    every documented signature is complete (no ``*args``/``**kwargs``) and
    none has the name: the docs then disagree with themselves. Callables
    with ``*args`` or ``**kwargs`` are skipped: their fields often describe
    what those take. ``stacked``: names that belong to the directives right
    above this one (see _stacked_above).
    """
    overloads = _overload_params(sig)
    documented = {p.name for params in overloads or [] for p in params} | stacked
    fields = [f for f in sig.fields if f.name not in documented and f.name not in ("self", "cls")]
    if not fields:
        return []
    found = []
    if real is not None:
        # **kwargs takes any keyword; *args may be what the fields describe.
        if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in real.parameters.values()):
            return []
        real_params = [p for p in real.parameters.values() if p.name not in ("self", "cls")]
        # Real parameters without a field of their own: what a stale field meant.
        with_field = {f.name for f in sig.fields}
        undocumented = [p.name for p in real_params if p.name not in with_field]
        # A positional-only parameter's name is not part of the API, so a
        # field may call it anything (pygame's ``get_device(object, /)``
        # documented as ``:param int index:``).
        if any(_positional_only(p) for p in real_params if p.name in undocumented):
            return []
        stale = [f for f in fields if f.name not in real.parameters]
        # Fields usually follow the signature's order, so the n-th field
        # names the n-th parameter.
        order = list(dict.fromkeys(f.name for f in sig.fields))
        real_order = [p.name for p in real_params]
        for f in stale:
            close = difflib.get_close_matches(f.name, undocumented, n=1)
            other = close[0] if close else None
            index = order.index(f.name)
            if other is None and index < len(real_order) and real_order[index] in undocumented:
                other = real_order[index]
            message = f"':{f.kind} {f.name}:' names no parameter"
            message += f"; the real name is '{other}'" if other else " of the callable"
            found.append((f, message, other))
        return found
    if resolved or overloads is None:
        return []
    if any(p.kind in (Kind.VAR_POSITIONAL, Kind.VAR_KEYWORD) for params in overloads for p in params):
        return []
    texts = [t or "" for t in sig.overloads or (sig.params,)]
    # "..." means more parameters than written.
    if any("..." in t for t in texts):
        return []
    for f in fields:
        # Loosely written signatures, ``serve(objects [host=None])``, can
        # lose a name in parsing: trust the text over the parse.
        if any(re.search(rf"(?<![\w.]){re.escape(f.name)}(?!\w)", t) for t in texts):
            continue
        found.append((f, f"':{f.kind} {f.name}:' names no parameter of the documented signature", None))
    return found


def ignored(patterns: Iterable[str], name: str, param: str | None = None) -> bool:
    keys = [name] if param is None else [name, f"{name}:{param}"]
    return any(fnmatch.fnmatchcase(key, pat) for pat in patterns for key in keys)


def check_signatures(
    sigs: Iterable[DocSignature],
    *,
    ignore: Iterable[str] = (),
    select: Iterable[str] = DEFAULT_CODES,
    include_brackets: bool = False,
    resolver: Resolver | None = None,
    default_module: str | None = None,
) -> Report:
    ignore = list(ignore)
    select = set(select)
    resolver = resolver or Resolver()
    report = Report()
    sigs = list(sigs)
    for index, sig in enumerate(sigs):
        # Pages that never declare their module document `default_module`.
        absolute = False
        if sig.module is None and default_module:
            sig = replace(sig, module=default_module)
            absolute = True
        if IGNORE_ALL in sig.ignored or ignored(ignore, sig.fullname):
            continue
        check_fields = FIELD in select and bool(sig.fields)
        doc_params: list[DocParam] = []
        if sig.params is not None:
            if sig.params.endswith(UNCLOSED):
                report.unparsable.append(sig)
                continue
            try:
                doc_params = parse_params(sig.params)
            except ParseError:
                report.unparsable.append(sig)
                continue
        # Some docs spell out the receiver: ``.. method:: EnumType.__len__(cls)``.
        # Under a plain-function directive, `cls` may be a real parameter: that
        # waits for the code (below).
        spelled_receiver = bool(doc_params) and doc_params[0].name in ("self", "cls")
        if spelled_receiver and sig.directive not in FUNCTION_DIRECTIVES:
            doc_params = doc_params[1:]
            spelled_receiver = False
        candidates = [
            p for p in doc_params if p.keyword_passable and (include_brackets or not p.bracketed)
        ]
        if not candidates and not check_fields:
            continue

        # The name with the default module in front, which ignore patterns
        # written for 1.0.5 and earlier may use.
        default_name = sig.fullname

        def add(line: int, code: str, param: str, message: str, suggestion: str | None) -> None:
            if (
                code in select
                and param not in sig.ignored
                and not ignored(ignore, sig.fullname, param)
                and not ignored(ignore, default_name, param)
            ):
                report.findings.append(
                    Finding(sig.path, line, code, sig.fullname, param, message, suggestion)
                )

        def add_fields(real: inspect.Signature | None, resolved: bool) -> None:
            if check_fields:
                for f, message, suggestion in _check_fields(sig, real, resolved, _stacked_above(sigs, index)):
                    add(f.line, FIELD, f.name, message, suggestion)

        try:
            obj, parent, attr = resolver.resolve(sig, absolute=absolute)
        except _Unresolved as exc:
            report.unresolved.append(sig)
            report.unresolved_reasons.append(str(exc))
            add_fields(None, False)
            continue
        if resolver.last_as_written:
            # Found as written: report it under that name, as Sphinx does.
            if ignored(ignore, sig.qualname):
                continue
            report.as_written[sig.fullname] = sig.qualname
            sig = replace(sig, module="")
        if resolver.last_via_builtins:
            report.via_builtins.append(sig)
        if sig.directive in INSTANCE_METHOD_DIRECTIVES and _only_on_metaclass(parent, attr):
            report.unresolved.append(sig)
            report.unresolved_reasons.append(
                f"{getattr(parent, '__qualname__', parent)} has no {attr}; "
                f"only its metaclass {type(parent).__qualname__} has"
            )
            add_fields(None, False)
            continue
        try:
            if _lists_base_classes(obj, doc_params, sig.params, sig.directive):
                continue
            real, implicit_receiver = _real_signature(obj, parent, attr, sig.directive)
        except KeyboardInterrupt:
            raise
        except BaseException:  # noqa: BLE001
            # The object itself fails under inspection: a lazy proxy whose
            # __class__ raises until it is configured, a property that calls
            # sys.exit(). It has no signature to compare, and one such
            # object must not end the run.
            real, implicit_receiver = None, False
        if not spelled_receiver and doc_params and sig.directive not in FUNCTION_DIRECTIVES:
            # ... or by the name the code gives it: ``zeros_like(model, dtype)``.
            spelled_receiver = implicit_receiver and real is not None and (
                doc_params[0].name not in real.parameters and doc_params[0].name == _guarded_receiver(obj)
            )
        if spelled_receiver and implicit_receiver:
            doc_params = doc_params[1:]
            candidates = [
                p for p in doc_params if p.keyword_passable and (include_brackets or not p.bracketed)
            ]
        if real is None:
            report.no_signature.append(sig)
            add_fields(None, True)
            continue
        report.checked += 1
        exact_form: bool | None = None  # worked out when a name is unknown
        for param in candidates:
            if _binds_as_keyword(real, param.name):
                classified = _swallowed_by_var_keyword(doc_params, param, real)
            else:
                classified = _classify(doc_params, param, real)
            if classified is not None:
                code, message, suggestion = classified
                if code != UNKNOWN and _called_by_python(parent, attr):
                    continue
                if code == UNKNOWN and len(sig.forms) > 1:
                    # Another form of this callable in the same directive is
                    # the real signature: this one is for another platform.
                    if exact_form is None:
                        exact_form = _has_exact_form(sig, real, implicit_receiver)
                    if exact_form:
                        continue
                add(sig.line, code, param.name, message, suggestion)
            elif KEYWORD_ONLY in select and _guarded(_keyword_only_shown_positional, obj, param, real):
                add(
                    sig.line, KEYWORD_ONLY, param.name,
                    f"'{param.name}' is keyword-only, but the docs show it where it could be passed "
                    "by position (it belongs after '*')",
                    None,
                )
        add_fields(real, True)
    return report


def _guarded_receiver(obj: object) -> str | None:
    """The name a method gives its receiver, None for a class or if nothing tells."""
    if isinstance(obj, type):
        return None
    try:
        return next(iter(inspect.signature(getattr(obj, "__func__", obj), **_SIGNATURE_OPTIONS).parameters), None)
    except Exception:  # noqa: BLE001
        return None


def _guarded(test, *args) -> bool:
    """``test(*args)``, False if looking at the object raises (a metaclass
    __getattr__ that refuses, a property that exits): one such object must
    not end the run."""
    try:
        return test(*args)
    except KeyboardInterrupt:
        raise
    except BaseException:  # noqa: BLE001
        return False


def _deciders(obj: object) -> list[object]:
    """What a call of ``obj`` runs first: the object, or for a class its
    own ``__new__`` and ``__init__``."""
    if not isinstance(obj, type):
        return [obj]
    found = []
    for name in ("__new__", "__init__"):
        raw = inspect.getattr_static(obj, name, None)
        raw = getattr(raw, "__func__", raw)
        if inspect.isfunction(raw) or hasattr(raw, "__wrapped__"):
            found.append(raw)
    return found


def _keyword_only_shown_positional(obj: object, param: DocParam, real: inspect.Signature) -> bool:
    """``relative_to(other, walk_up=False)`` documenting ``def relative_to(self,
    other, *, walk_up=False)``: a reader may pass ``walk_up`` by position, and
    the call fails. Not when the callable takes ``*args`` (a value given by
    position goes there instead), and not behind a wrapper that takes
    ``*args`` itself, which may still accept the old positional call (a
    deprecation shim)."""
    if param.kind is not Kind.POSITIONAL_OR_KEYWORD:
        return False
    same = real.parameters.get(param.name)
    if same is None or same.kind is not same.KEYWORD_ONLY:
        return False
    if any(p.kind is p.VAR_POSITIONAL for p in real.parameters.values()):
        return False
    for decider in _deciders(obj):
        if not hasattr(decider, "__wrapped__"):
            continue
        try:
            outer = inspect.signature(decider, follow_wrapped=False, **_SIGNATURE_OPTIONS)
        except (TypeError, ValueError):
            return False
        if any(p.kind is p.VAR_POSITIONAL for p in outer.parameters.values()):
            return False
        # A wrapper's own parameter, merged in as keyword-only by
        # _with_wrapper_keywords: the wrapper decides how it is passed.
        mine = outer.parameters.get(param.name)
        if mine is not None and mine.kind is not mine.KEYWORD_ONLY:
            return False
    return True
