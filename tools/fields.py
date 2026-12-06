"""SD004 on one project's docs: how many ``:param`` fields, and every finding.

Run it with the Python environment that has the project and sigdrift installed:

    python tools/fields.py NAME DOCS_ROOT OUT.json [--default-module M]

Set SIGDRIFT_SRC=/path/to/sigdrift/src to test an unreleased checkout. Each
finding records whether the object was imported (checked against the code)
or not (checked against the documented signature only).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

if os.environ.get("SIGDRIFT_SRC"):  # test an unreleased sigdrift checkout
    sys.path.insert(0, os.environ["SIGDRIFT_SRC"])

from sigdrift.check import Resolver, check_signatures
from sigdrift.sources import iter_doc_files, parse_doc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("docs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--default-module")
    args = ap.parse_args()

    sigs = [s for f in iter_doc_files([args.docs]) for s in parse_doc(f)]
    report = check_signatures(
        sigs, select=["SD004"], resolver=Resolver(), default_module=args.default_module
    )
    not_imported = {(s.path, s.line) for s in report.unresolved + report.no_signature}
    rows = []
    for finding in report.findings:
        sig = next(s for s in sigs if s.path == finding.path and any(f.line == finding.line for f in s.fields))
        lines = finding.path.read_text(encoding="utf-8").splitlines()
        rows.append({
            "where": f"{finding.path.relative_to(args.docs)}:{finding.line}",
            "name": finding.name,
            "param": finding.param,
            "suggestion": finding.suggestion,
            "checked_against": "docs" if (sig.path, sig.line) in not_imported else "code",
            "signature": lines[sig.line - 1].strip(),
            "field": lines[finding.line - 1].strip(),
        })
    fields = sum(len(s.fields) for s in sigs)
    args.out.write_text(json.dumps(
        {"project": args.name, "signatures": len(sigs), "fields": fields, "findings": rows}, indent=1
    ))
    print(f"{args.name:16} signatures={len(sigs):5} fields={fields:5} SD004={len(rows)}")


if __name__ == "__main__":
    main()
