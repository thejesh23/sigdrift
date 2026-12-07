"""Write sigdrift's complete view of one project's docs as sorted text lines.

Run by tools/golden.py with the project's own Python (so the project imports):

    python -I snapshot.py SIGDRIFT_SRC DOCS_ROOT OUT.txt [--default-module M]

Three kinds of line, so a diff shows exactly what changed:

    S path:line fullname status fields=a,b   every signature parsed
    F path:line CODE name param | message     every finding, all codes
    N key value                               counts

The status says why a signature was not compared with the code: unresolved,
no-signature, unparsable, or builtins (compared, but found only among Python's
builtins). "-" means compared, or nothing to compare.
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sigdrift_src")
    ap.add_argument("docs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--default-module")
    args = ap.parse_args()
    sys.path.insert(0, args.sigdrift_src)
    warnings.simplefilter("ignore")

    from sigdrift.check import ALL_CODES, Resolver, check_signatures
    from sigdrift.sources import iter_doc_files, parse_doc

    root = args.docs.resolve()
    sigs = [s for f in iter_doc_files([root]) for s in parse_doc(f)]
    report = check_signatures(
        sigs, select=ALL_CODES, resolver=Resolver(), default_module=args.default_module
    )

    def rel(path: Path) -> str:
        return path.resolve().relative_to(root).as_posix()

    # Keyed by position: check_signatures may replace a signature (to add
    # default_module), so identity doesn't survive.
    status: dict[tuple[Path, int, str], str] = {}
    # A signature found among the builtins can still have no signature, so
    # the reasons it was not compared come first: "builtins" means compared.
    for label, group in (
        ("unresolved", report.unresolved),
        ("no-signature", report.no_signature),
        ("unparsable", report.unparsable),
        ("builtins", report.via_builtins),
    ):
        for sig in group:
            status.setdefault((sig.path, sig.line, sig.qualname), label)

    lines = []
    for sig in sigs:
        state = status.get((sig.path, sig.line, sig.qualname), "-")
        fields = ",".join(f.name for f in sig.fields)
        lines.append(
            f"S {rel(sig.path)}:{sig.line} {sig.fullname} {state}" + (f" fields={fields}" if fields else "")
        )
    for f in report.findings:
        lines.append(f"F {rel(f.path)}:{f.line} {f.code} {f.name} {f.param} | {f.message}")
    lines.sort(key=lambda line: (line[0] != "S", _sort_key(line)))
    lines += [
        f"N signatures {len(sigs)}",
        f"N fields {sum(len(s.fields) for s in sigs)}",
        f"N checked {report.checked}",
        f"N findings {len(report.findings)}",
        f"N unresolved {len(report.unresolved)}",
        f"N no-signature {len(report.no_signature)}",
        f"N unparsable {len(report.unparsable)}",
        f"N builtins {len(report.via_builtins)}",
    ]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _sort_key(line: str) -> tuple[str, int, str]:
    where = line.split(" ", 2)[1]
    path, _, lineno = where.rpartition(":")
    return path, int(lineno), line


if __name__ == "__main__":
    main()
