"""Cross-check sigdrift against independent sources of truth for one project.

Run with the project's own venv python (sigdrift and the package installed):

    python tools/validate.py NAME DOCS_ROOT OUT.json [--inventory URL_OR_FILE] [--default-module M] [--alias OLD=NEW ...]

Set SIGDRIFT_SRC=/path/to/sigdrift/src to test an unreleased checkout.
Results and method: docs/validation.md.

1. Parsing: every name sigdrift parsed should be in the project's published
   Sphinx inventory (objects.inv), which Sphinx itself produced.
2. Binding: for every keyword sigdrift decided on, decide again from the
   function's code object (argument names, positional-only count, **kwargs).
   A decorator's __wrapped__ is followed only while the wrapper passes
   keywords on with **kwargs, as a real call does. Report every disagreement.
3. Skips: count what sigdrift couldn't check, and why.
"""

from __future__ import annotations

import argparse
import inspect
import json
import re
import types
import urllib.request
import zlib
from pathlib import Path

import os
import sys

if os.environ.get("SIGDRIFT_SRC"):  # test an unreleased sigdrift checkout
    sys.path.insert(0, os.environ["SIGDRIFT_SRC"])

from sigdrift.check import ALL_CODES, Resolver, _Unresolved, real_signature, check_signatures
from sigdrift.params import parse_params
from sigdrift.sources import iter_doc_files, parse_doc

CALLABLE_ROLES = {"function", "method", "class", "exception", "classmethod", "staticmethod",
                  "coroutinefunction", "coroutinemethod", "decorator", "abstractmethod"}


def load_inventory(url: str) -> set[str] | None:
    try:
        if not url.startswith(("http://", "https://")):
            raw = Path(url).read_bytes()  # a local objects.inv
        else:
            req = urllib.request.Request(url, headers={"User-Agent": "sigdrift-validate"})
            raw = urllib.request.urlopen(req, timeout=30).read()
    except Exception as exc:  # noqa: BLE001
        print(f"  inventory unavailable: {exc}")
        return None
    lines = raw.split(b"\n", 4)
    if len(lines) < 5 or b"version 2" not in lines[0]:
        print("  inventory: not a version-2 objects.inv")
        return None
    body = zlib.decompress(lines[4]).decode("utf-8", "replace")
    names = set()
    for line in body.splitlines():
        m = re.match(r"(?x)(.+?)\s+(\S+?):(\S+)\s+(-?\d+)\s+(\S+)\s+(.*)", line)
        if m and m.group(2) == "py":
            names.add(m.group(1))
    return names


def code_target(obj, parent, attr):
    """The Python function that really receives the arguments, or None."""
    func = obj
    if isinstance(obj, type):
        init = inspect.getattr_static(obj, "__init__", None)
        new = inspect.getattr_static(obj, "__new__", None)
        func = init if isinstance(init, types.FunctionType) else new
        if isinstance(func, staticmethod):
            func = func.__func__
    if isinstance(parent, type):
        raw = inspect.getattr_static(parent, attr, None)
        if isinstance(raw, (staticmethod, classmethod)):
            func = raw.__func__
    if isinstance(func, types.MethodType):
        func = func.__func__
    # Follow a decorator's __wrapped__ unless the wrapper is a function that
    # doesn't pass keywords on (no **kwargs): then its own parameters decide.
    # Wrapper objects (numba's dispatchers) forward the call, so follow them.
    while (wrapped := getattr(func, "__wrapped__", None)) is not None:
        if isinstance(func, types.FunctionType) and not func.__code__.co_flags & inspect.CO_VARKEYWORDS:
            break
        func = wrapped
    return func if isinstance(func, types.FunctionType) else None


def code_accepts(func: types.FunctionType, name: str) -> bool:
    code = func.__code__
    names = code.co_varnames[: code.co_argcount + code.co_kwonlyargcount]
    if code.co_flags & inspect.CO_VARKEYWORDS:
        return True
    return name in names and names.index(name) >= code.co_posonlyargcount


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("docs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--inventory")
    ap.add_argument("--default-module")
    ap.add_argument("--alias", action="append", default=[])
    args = ap.parse_args()

    aliases = dict(a.split("=", 1) for a in args.alias)
    sigs = [s for f in iter_doc_files([args.docs]) for s in parse_doc(f)]
    # Signatures given the default module: their dotted names may be complete.
    defaulted: set[int] = set()
    if args.default_module:
        from dataclasses import replace
        with_module = []
        for s in sigs:
            if s.module is None:
                s = replace(s, module=args.default_module)
                defaulted.add(id(s))
            with_module.append(s)
        sigs = with_module

    result: dict = {"project": args.name, "parsed": len(sigs)}

    # 1. Parsing vs the published inventory.
    inv = load_inventory(args.inventory) if args.inventory else None
    if inv is not None:
        names = {s.fullname for s in sigs}
        missing = sorted(n for n in names if n not in inv)
        result["inventory"] = {"names": len(names), "in_inventory": len(names) - len(missing),
                               "missing": missing[:60], "missing_count": len(missing)}
        result["missing_files"] = sorted({str(s.path.relative_to(args.docs)).split("/")[0] + "/" + s.path.name
                                          for s in sigs if s.fullname in set(missing)})[:40]

    # 2. Binding decisions vs code objects.
    resolver = Resolver(aliases=aliases)
    decisions = agree = 0
    unverifiable = 0
    disagreements = []
    for sig in sigs:
        if sig.params is None:
            continue
        try:
            doc_params = parse_params(sig.params)
        except Exception:  # noqa: BLE001
            continue
        if doc_params and doc_params[0].name in ("self", "cls"):
            doc_params = doc_params[1:]
        cands = [p for p in doc_params if p.keyword_passable and not p.bracketed]
        if not cands:
            continue
        try:
            obj, parent, attr = resolver.resolve(sig, absolute=id(sig) in defaulted)
        except _Unresolved:
            continue
        real = real_signature(obj, parent, attr, sig.directive)
        if real is None:
            continue
        func = code_target(obj, parent, attr)
        for p in cands:
            try:
                real.bind_partial(**{p.name: None})
                sig_ok = True
            except TypeError:
                sig_ok = False
            decisions += 1
            if func is None:
                unverifiable += 1
                continue
            code_ok = code_accepts(func, p.name)
            if code_ok == sig_ok:
                agree += 1
            else:
                disagreements.append({
                    "where": f"{sig.path.relative_to(args.docs)}:{sig.line}", "name": sig.fullname,
                    "param": p.name, "inspect_says": "accepted" if sig_ok else "rejected",
                    "code_says": "accepted" if code_ok else "rejected",
                    "inspect_sig": str(real)[:120],
                    "code_params": list(func.__code__.co_varnames[: func.__code__.co_argcount + func.__code__.co_kwonlyargcount]),
                })
    result["binding"] = {"decisions": decisions, "agree": agree, "unverifiable_c_or_builtin": unverifiable,
                         "disagree": len(disagreements), "disagreements": disagreements[:40]}

    # 3. What sigdrift itself reports and skips.
    rep = check_signatures(sigs, select=ALL_CODES, resolver=Resolver(aliases=aliases))
    result["sigdrift"] = {"findings": len(rep.findings), "checked": rep.checked, "unresolved": len(rep.unresolved),
                          "no_signature": len(rep.no_signature), "unparsable": len(rep.unparsable),
                          "via_builtins": len(rep.via_builtins)}
    args.out.write_text(json.dumps(result, indent=1))
    inv_s = (f"inventory {result['inventory']['in_inventory']}/{result['inventory']['names']}"
             if "inventory" in result else "inventory n/a")
    b = result["binding"]
    print(f"{args.name:16} parsed={len(sigs):5} {inv_s:22} binding: {b['agree']}/{b['decisions'] - b['unverifiable_c_or_builtin']} agree, "
          f"{b['disagree']} disagree, {b['unverifiable_c_or_builtin']} C/builtin | sigdrift: {result['sigdrift']}")


if __name__ == "__main__":
    main()
