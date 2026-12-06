"""Command line entry point: ``sigdrift Doc/`` or ``python -m sigdrift Doc/``.

Run it with the interpreter whose packages the docs describe; sigdrift
imports them to read their real signatures.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .baseline import BaselineError, load_baseline, split, write_baseline
from .check import ALL_CODES, Finding, Report, Resolver, check_signatures
from .config import ConfigError, load_config
from .sources import iter_doc_files, parse_doc


def _codes(text: str) -> list[str]:
    codes = [c.strip().upper() for c in text.split(",") if c.strip()]
    bad = [c for c in codes if c not in ALL_CODES]
    if bad:
        raise argparse.ArgumentTypeError(f"unknown code(s): {', '.join(bad)}")
    return codes


def _alias(text: str) -> tuple[str, str]:
    old, sep, new = text.partition("=")
    if not sep or not old or not new:
        raise argparse.ArgumentTypeError("expected OLD=NEW, e.g. asyncio.loop=asyncio.BaseEventLoop")
    return old, new


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sigdrift",
        description="Find parameter names in Sphinx docs (RST or MyST) that the real callable rejects as keywords.",
    )
    parser.add_argument("paths", nargs="*", type=Path, help=".rst/.md files or folders (default: config 'paths')")
    parser.add_argument("--select", type=_codes, help=f"comma-separated codes to report ({', '.join(ALL_CODES)})")
    parser.add_argument(
        "--ignore", action="append", default=[], metavar="PATTERN",
        help="skip 'module.name' or 'module.name:param' (fnmatch); repeatable",
    )
    parser.add_argument(
        "--include-brackets", action="store_true", default=None,
        help="also check parameters written in the old [optional] bracket notation",
    )
    parser.add_argument("--skip-module", action="append", default=[], metavar="MODULE", help="never import MODULE")
    parser.add_argument(
        "--alias", action="append", default=[], type=_alias, metavar="OLD=NEW",
        help="resolve a doc-only name through an importable one; repeatable",
    )
    parser.add_argument(
        "--default-module", metavar="MODULE",
        help="module for docs pages that don't declare one (default: config 'default-module')",
    )
    parser.add_argument("--format", choices=("text", "json", "github"), default="text")
    parser.add_argument(
        "--baseline", type=Path, metavar="FILE",
        help="don't report findings listed in FILE (default: config 'baseline')",
    )
    parser.add_argument(
        "--update-baseline", action="store_true",
        help="write all current findings to the baseline file and exit 0",
    )
    parser.add_argument("--config", type=Path, help="pyproject.toml to read [tool.sigdrift] from")
    parser.add_argument("--verbose", "-v", action="store_true", help="also list names that could not be checked")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _format_text(finding: Finding) -> str:
    return f"{finding.path}:{finding.line}: {finding.code} {finding.name}: {finding.message}"


def _format_github(finding: Finding) -> str:
    message = f"{finding.name}: {finding.message}".replace("%", "%25").replace("\n", "%0A")
    return f"::error file={finding.path},line={finding.line},title=sigdrift {finding.code}::{message}"


def _summary(report: Report, baselined: int = 0) -> str:
    text = (
        f"{len(report.findings)} finding(s) in {report.checked} checked signature(s); "
        f"{len(report.unresolved)} unresolved, {len(report.no_signature)} without a signature"
    )
    if baselined:
        text += f"; {baselined} more accepted by the baseline"
    return text


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        parser.error(str(exc))

    paths = args.paths or [Path(p) for p in config.paths]
    if not paths:
        parser.error("no paths given (pass .rst/.md files or folders, or set [tool.sigdrift] paths)")
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        parser.error(f"no such file or folder: {', '.join(missing)}")

    resolver = Resolver(
        skip_modules=config.skip_modules + args.skip_module,
        aliases={**config.aliases, **dict(args.alias)},
    )
    sigs = [sig for path in iter_doc_files(paths) for sig in parse_doc(path)]
    report = check_signatures(
        sigs,
        ignore=config.ignore + args.ignore,
        select=args.select or config.select,
        include_brackets=config.include_brackets if args.include_brackets is None else True,
        resolver=resolver,
        default_module=args.default_module or config.default_module,
    )

    baseline_path = args.baseline or (config.root / config.baseline if config.baseline else None)
    if args.update_baseline:
        if baseline_path is None:
            parser.error("--update-baseline needs --baseline FILE or [tool.sigdrift] baseline")
        count = write_baseline(baseline_path, report.findings)
        print(
            f"wrote {count} baseline entr{'y' if count == 1 else 'ies'} "
            f"({len(report.findings)} finding(s)) to {baseline_path}",
            file=sys.stderr,
        )
        return 0

    baselined: list[Finding] = []
    stale: list[tuple[str, str, str]] = []
    if baseline_path is not None:
        try:
            parts = split(report.findings, load_baseline(baseline_path))
        except BaselineError as exc:
            parser.error(str(exc))
        report.findings, baselined, stale = parts.new, parts.baselined, parts.stale

    if args.format == "json":
        json.dump(
            {
                "findings": [f.as_dict() for f in report.findings],
                "baselined": len(baselined),
                "stale_baseline": [{"name": n, "param": p, "code": c} for n, p, c in stale],
                "via_builtins": [s.fullname for s in report.via_builtins],
                "checked": report.checked,
                "unresolved": [s.fullname for s in report.unresolved],
                "no_signature": [s.fullname for s in report.no_signature],
            },
            sys.stdout,
            indent=2,
        )
        print()
    else:
        fmt = _format_github if args.format == "github" else _format_text
        for finding in report.findings:
            print(fmt(finding))
        if args.verbose:
            for sig in report.unresolved:
                print(f"{sig.path}:{sig.line}: unresolved {sig.fullname}", file=sys.stderr)
            for sig in report.no_signature:
                print(f"{sig.path}:{sig.line}: no signature {sig.fullname}", file=sys.stderr)
        print(_summary(report, len(baselined)), file=sys.stderr)
        if report.via_builtins and not (args.default_module or config.default_module):
            n = len(report.via_builtins)
            print(
                f"note: {n} signature(s) with no module were checked against Python's "
                "builtins; if they belong to your package, set default-module "
                "(e.g. --default-module mypkg)",
                file=sys.stderr,
            )
        if stale:
            print(
                f"{len(stale)} baseline entr{'y' if len(stale) == 1 else 'ies'} no longer "
                "occur; run with --update-baseline to drop them",
                file=sys.stderr,
            )
    return 1 if report.findings else 0
