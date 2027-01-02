"""Command line entry point: ``sigdrift Doc/`` or ``python -m sigdrift Doc/``.

Run it with the interpreter whose packages the docs describe; sigdrift
imports them to read their real signatures.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import traceback
from functools import partial
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import TextIO

from . import __version__
from .baseline import BaselineError, load_baseline, split, write_baseline
from .check import ALL_CODES, Finding, Report, Resolver, check_signatures
from .config import ConfigError, load_config
from .rst import KNOWN_KINDS, UNCLOSED, directive_kinds
from .sources import iter_doc_files, parse_doc


def _codes(text: str) -> list[str]:
    codes = [c.strip().upper() for c in text.split(",") if c.strip()]
    if not codes:
        raise argparse.ArgumentTypeError(f"no codes given (choose from {', '.join(ALL_CODES)})")
    bad = [c for c in codes if c not in ALL_CODES]
    if bad:
        raise argparse.ArgumentTypeError(f"unknown code(s): {', '.join(bad)}")
    return codes


def _alias(text: str) -> tuple[str, str]:
    old, sep, new = text.partition("=")
    if not sep or not old or not new:
        raise argparse.ArgumentTypeError("expected OLD=NEW, e.g. asyncio.loop=asyncio.BaseEventLoop")
    return old, new


class _Parser(argparse.ArgumentParser):
    """Error messages may hold file names: print them as _note() would."""

    def error(self, message: str):  # type: ignore[override]
        super().error(_clean(message))


def _directive(text: str) -> tuple[str, str]:
    name, sep, kind = text.partition("=")
    if not sep or not name or kind not in KNOWN_KINDS:
        raise argparse.ArgumentTypeError(
            f"expected NAME=KIND with KIND one of {', '.join(sorted(KNOWN_KINDS))}, e.g. asyncfunction=function"
        )
    return name, kind


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="sigdrift",
        description="Find parameter names in Sphinx docs (RST or MyST) that the real callable rejects as keywords.",
        epilog="To check gettext translations of the docs: sigdrift translations --help",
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
        "--directive", action="append", default=[], type=_directive, metavar="NAME=KIND",
        help="read the project's own directive NAME as KIND (e.g. asyncfunction=function); repeatable",
    )
    parser.add_argument(
        "--default-module", metavar="MODULE",
        help="module for docs pages that don't declare one (default: config 'default-module')",
    )
    parser.add_argument(
        "--suffix", action="append", default=[], metavar=".EXT",
        help="also search folders for files ending in .EXT, read as RST (e.g. .txt); repeatable",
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
    parser.add_argument(
        "--exit-zero", action="store_true", default=None,
        help="list findings but exit 0, to introduce the check before it may fail (GitHub "
        "annotations become warnings); errors still exit 2 or 3",
    )
    parser.add_argument("--config", type=Path, help="pyproject.toml to read [tool.sigdrift] from")
    parser.add_argument("--verbose", "-v", action="store_true", help="also list names that could not be checked")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _format_text(finding: Finding) -> str:
    return f"{finding.path}:{finding.line}: {finding.code} {finding.name}: {finding.message}"


def _escape_data(text: str) -> str:
    """GitHub workflow commands: escape a message."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    """GitHub workflow commands: escape a property value (file=, title=)."""
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")


def _annotation_path(path: Path) -> str:
    """GitHub matches ``file=`` against the repository root: in a workflow,
    write paths under it relative to it, whatever the working directory."""
    workspace = os.environ.get("GITHUB_WORKSPACE")
    if workspace:
        try:
            return Path(path).resolve().relative_to(Path(workspace).resolve()).as_posix()
        except (OSError, ValueError):
            pass
    return str(path)


def _format_github(finding: Finding, named: bool = True, level: str = "error") -> str:
    message = _escape_data(f"{finding.name}: {finding.message}" if named else finding.message)
    return (
        f"::{level} file={_escape_property(_annotation_path(finding.path))},line={finding.line},"
        f"title={_escape_property(f'sigdrift {finding.code}')}::{message}"
    )


def _utf8_stdout() -> None:
    """GitHub reads workflow commands as UTF-8, whatever the runner's locale."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def _summary(report: Report, baselined: int = 0) -> str:
    text = (
        f"{len(report.findings)} finding(s) in {report.checked} checked signature(s); "
        f"{len(report.unresolved)} unresolved, {len(report.no_signature)} without a signature"
    )
    if report.unparsable:
        text += f", {len(report.unparsable)} unparsable"
    if baselined:
        text += f"; {baselined} more accepted by the baseline"
    return text


#: Exit codes: findings, a usage or input error, sigdrift itself failed.
EXIT_FINDINGS, EXIT_ERROR, EXIT_CRASH = 1, 2, 3


def _safe_output() -> None:
    """Never crash on a character the console can't show (a translated word,
    a non-ASCII path on a Windows runner): escape it instead."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(errors="backslashreplace")


@contextlib.contextmanager
def _reader_may_leave(stream: TextIO | None) -> Iterator[None]:
    """Write to ``stream`` for a reader that may stop reading (``sigdrift
    docs | head``): once it has gone, stop writing quietly. The exit status
    still says what was found."""
    try:
        yield
        if stream is not None:
            stream.flush()  # a closed pipe shows here, not when Python exits
    except BrokenPipeError:
        # Python flushes the stream again when it exits. Point it at devnull,
        # or that flush fails too and the exit status becomes 120.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())  # type: ignore[union-attr]
        except (OSError, ValueError, AttributeError):
            pass


def _clean(text: str) -> str:
    """A note or an error as one line that no CI system reads as a command.

    Notes hold file names, which a pull request chooses: a name with a line
    break and ``::error ...`` after it would otherwise print a line that
    GitHub Actions reads as a workflow command, as would a line that starts
    with ``::``. Control characters are written as escapes.
    """
    text = "".join(ch if ch.isprintable() or ch == " " else repr(ch)[1:-1] for ch in text)
    # The runner may skip leading spaces before "::": a word in front does not.
    return "sigdrift: " + text if text.lstrip().startswith("::") else text


def _note(text: str) -> None:
    """Print to stderr. If it is closed there is nowhere to say it; print()
    would then write to stdout, into the findings."""
    if sys.stderr is not None:
        print(_clean(text), file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    """Run sigdrift. Exit 0: clean; 1: findings; 2: usage or input error,
    or nothing could be checked; 3: sigdrift itself failed."""
    _safe_output()
    try:
        return _main(argv)
    except Exception:  # noqa: BLE001 - report it apart from findings and usage errors
        traceback.print_exc()
        print(
            "sigdrift: internal error; please report it at https://github.com/thejesh23/sigdrift/issues",
            file=sys.stderr,
        )
        return EXIT_CRASH


def _names_source(argv: Sequence[str]) -> bool:
    """Whether argv has --source (or an abbreviation, --sou, like argparse
    accepts), or asks for help: only ``sigdrift translations`` takes them."""
    for arg in argv:
        option = arg.partition("=")[0]
        if arg in ("-h", "--help") or (len(option) >= 4 and "--source".startswith(option)):
            return True
    return False


def _main(argv: Sequence[str] | None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["translations"] and (_names_source(argv) or not Path("translations").exists()):
        return _translations_main(argv[1:])
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        parser.error(str(exc))
    if config.note:
        _note(config.note)

    # Paths from the config file are relative to its folder.
    paths = args.paths or [config.root / p for p in config.paths]
    if not paths:
        parser.error("no paths given (pass .rst/.md files or folders, or set [tool.sigdrift] paths)")
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        parser.error(f"no such file or folder: {', '.join(missing)}")

    resolver = Resolver(
        skip_modules=config.skip_modules + args.skip_module,
        aliases={**config.aliases, **dict(args.alias)},
    )
    sigs = []
    unreadable = []
    suffixes = config.suffixes + args.suffix
    files = iter_doc_files(paths, suffixes)
    # A folder with nothing to read is almost always a wrong path.
    empty = [str(p) for p in paths if p.is_dir() and not iter_doc_files([p], suffixes)]
    if empty:
        parser.error(
            f"no .rst or .md files in: {', '.join(empty)} "
            "(--suffix .txt also reads other extensions)"
        )
    kinds = directive_kinds({**config.directives, **dict(args.directive)})
    for path in files:
        try:
            with kinds:
                sigs.extend(parse_doc(path))
        except (OSError, UnicodeDecodeError) as exc:
            reason = "not UTF-8 text" if isinstance(exc, UnicodeDecodeError) else exc.strerror or str(exc)
            unreadable.append(f"{path} ({reason})")
    if unreadable:
        parser.error(f"cannot read: {', '.join(unreadable)}")
    select = args.select or config.select
    report = check_signatures(
        sigs,
        ignore=config.ignore + args.ignore,
        select=select,
        include_brackets=config.include_brackets if args.include_brackets is None else True,
        resolver=resolver,
        default_module=args.default_module or config.default_module,
    )

    baseline_path = args.baseline or (config.root / config.baseline if config.baseline else None)
    # Names this run could not check (not importable here, no signature):
    # their baseline entries may still apply, so they are kept, never stale.
    unchecked = {s.fullname for s in (*report.unresolved, *report.no_signature, *report.unparsable)}
    # Names documented in the files of this run. Entries for other names
    # (pages not in this run, like a pre-commit run on changed files) were
    # not checked either.
    default_module = args.default_module or config.default_module
    documented = {
        f"{default_module}.{s.qualname}" if s.module is None and default_module else s.fullname for s in sigs
    }
    # A name written in full on a page without a module is reported as
    # written (sigdrift 1.0.5 put the default module in front of it too).
    documented |= set(report.as_written.values())
    renamed = report.as_written

    def current(entries: set) -> set:
        """Baseline entries under the names this version reports."""
        return {(renamed.get(n, n), p, c) for n, p, c in entries}
    if args.update_baseline:
        if report.checked == 0 and report.unresolved:
            parser.error(
                "nothing could be checked, so the baseline was not changed; run with the Python "
                "that has the documented package installed (-v lists the names)"
            )
        if baseline_path is None:
            parser.error("--update-baseline needs --baseline FILE or [tool.sigdrift] baseline")
        # Entries for codes this run did not check are kept as they are.
        keep: set = set()
        if baseline_path.is_file() and baseline_path.stat().st_size:  # an empty file has nothing to keep
            try:
                keep = {
                    k
                    for k in current(load_baseline(baseline_path))
                    if k[2] not in select or k[0] in unchecked or k[0] not in documented
                }
            except BaselineError as exc:
                parser.error(str(exc))
        try:
            count = write_baseline(baseline_path, report.findings, keep)
        except BaselineError as exc:
            parser.error(str(exc))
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
            baseline = current(load_baseline(baseline_path))
            not_run = {k[0] for k in baseline if k[0] not in documented}
            parts = split(report.findings, baseline, select, unchecked | not_run)
        except BaselineError as exc:
            parser.error(str(exc))
        report.findings, baselined, stale = parts.new, parts.baselined, parts.stale

    # Baselined findings don't count: from names that weren't imported, they
    # are field checks only (SD004), so nothing was compared to code.
    nothing_imported = report.checked == 0 and bool(report.unresolved) and not report.no_signature
    with _reader_may_leave(sys.stdout):
        if args.format == "json":
            print(
                json.dumps(
                    {
                        "findings": [f.as_dict() for f in report.findings],
                        "baselined": len(baselined),
                        "stale_baseline": [{"name": n, "param": p, "code": c} for n, p, c in stale],
                        "via_builtins": [s.fullname for s in report.via_builtins],
                        "checked": report.checked,
                        "unresolved": [s.fullname for s in report.unresolved],
                        "unresolved_reasons": dict(
                            zip((s.fullname for s in report.unresolved), report.unresolved_reasons)
                        ),
                        "no_signature": [s.fullname for s in report.no_signature],
                        "unparsable": [s.fullname for s in report.unparsable],
                    },
                    indent=2,
                )
            )
        else:
            exit_zero = config.exit_zero if args.exit_zero is None else True
            level = "warning" if exit_zero else "error"
            fmt = partial(_format_github, level=level) if args.format == "github" else _format_text
            if args.format == "github":
                _utf8_stdout()
            for finding in report.findings:
                print(fmt(finding))
    with _reader_may_leave(sys.stderr):
        if args.format != "json":
            if args.verbose:
                for sig, why in zip(report.unresolved, report.unresolved_reasons):
                    _note(f"{sig.path}:{sig.line}: unresolved {sig.fullname} ({why})")
                for sig in report.no_signature:
                    _note(f"{sig.path}:{sig.line}: no signature {sig.fullname}")
                for sig in report.unparsable:
                    if sig.params is not None and sig.params.endswith(UNCLOSED):
                        _note(
                            f"{sig.path}:{sig.line}: unparsable {sig.fullname}({sig.params[:-1]}: no closing "
                            "parenthesis (a signature that goes on in the next line needs a backslash at the "
                            "end of the line)"
                        )
                    else:
                        _note(f"{sig.path}:{sig.line}: unparsable {sig.fullname}({sig.params})")
            _note(_summary(report, len(baselined)))
            no_module = sum(r.endswith("(no module declared)") for r in report.unresolved_reasons)
            if report.via_builtins and not default_module:
                n = len(report.via_builtins)
                _note(
                    f"note: {n} signature(s) with no module were checked against Python's "
                    "builtins; if they belong to your package, set default-module "
                    "(e.g. --default-module mypkg)"
                )
            elif no_module and not nothing_imported and not default_module:
                _note(
                    f"note: {no_module} signature(s) on pages that declare no module (no `module` or "
                    "`currentmodule` directive) were not found; if they belong to your package, set "
                    "default-module (e.g. --default-module mypkg)"
                )
            if stale:
                _note(
                    f"{len(stale)} baseline entr{'y no longer occurs' if len(stale) == 1 else 'ies no longer occur'}; "
                    "run with --update-baseline to drop them"
                )
        exit_zero = config.exit_zero or bool(args.exit_zero)
        if nothing_imported and (not report.findings or exit_zero):
            # Nothing could be compared: almost always the documented package
            # isn't importable here, which must not pass as "no drift".
            first = report.unresolved_reasons[0]
            _note(
                f"error: none of the {len(report.unresolved)} documented name(s) could be found "
                f"(first: {report.unresolved[0].fullname}: {first}). "
                f"{_why_nothing(report.unresolved_reasons, bool(default_module))}; -v lists every name."
            )
    if nothing_imported:
        return EXIT_FINDINGS if report.findings and not (config.exit_zero or args.exit_zero) else EXIT_ERROR
    if report.findings and not (config.exit_zero or args.exit_zero):
        return EXIT_FINDINGS
    return 0


def _why_nothing(reasons: list[str], default_module: bool) -> str:
    """What to do when no documented name could be found, by the reasons."""
    no_module = sum(r.endswith("(no module declared)") for r in reasons)
    not_imported = sum(r.startswith("cannot import ") for r in reasons)
    if no_module * 2 >= len(reasons) and not default_module:
        return (
            f"{no_module} of them are on pages that declare no module (no `module` or `currentmodule` "
            "directive): set default-module to the package they document (e.g. --default-module mypkg)"
        )
    if not_imported * 2 >= len(reasons):
        return "Run sigdrift with the Python that has the documented package installed"
    return (
        "The modules were imported but do not have these names: check them, or map names that "
        "exist only in the docs with aliases (e.g. --alias mypkg.loop=mypkg.events.EventLoop)"
    )


def build_translations_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="sigdrift translations",
        description=(
            "Find parameter names that a translation (gettext .po files) changed or dropped: "
            "*weights* in the English text must stay *weights*, not become *poids*. "
            "Nothing is imported."
        ),
    )
    parser.add_argument(
        "po", nargs="+", type=Path,
        help=".po files, or folders of .po files laid out like the docs",
    )
    parser.add_argument(
        "--source", type=Path, required=True, metavar="DOCS",
        help="the English docs folder the .po files translate (e.g. cpython/Doc)",
    )
    parser.add_argument("--format", choices=("text", "json", "github"), default="text")
    parser.add_argument("--baseline", type=Path, metavar="FILE", help="don't report findings listed in FILE")
    parser.add_argument(
        "--update-baseline", action="store_true",
        help="write all current findings to the baseline file and exit 0",
    )
    parser.add_argument(
        "--exit-zero", action="store_true", default=None,
        help="list findings but exit 0, to introduce the check before it may fail (GitHub "
        "annotations become warnings); errors still exit 2 or 3",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="also list .po files with no English source")
    return parser


def _page_of(name: str) -> str:
    """``library/os#1a2b3c4d`` -> ``library/os``: the page of a translation key."""
    return name.rpartition("#")[0]


def _format_translation(finding: Finding) -> str:
    return f"{finding.path}:{finding.line}: {finding.code} {finding.message}"


def _translations_main(argv: Sequence[str]) -> int:
    from .translations import TRANSLATED, TranslationError, check_translations

    parser = build_translations_parser()
    args = parser.parse_args(argv)
    missing = [str(p) for p in (*args.po, args.source) if not p.exists()]
    if missing:
        parser.error(f"no such file or folder: {', '.join(missing)}")
    try:
        report = check_translations(args.po, args.source)
    except TranslationError as exc:
        parser.error(str(exc))
    if report.files == 0 and not report.unmatched:
        parser.error(f"no .po files in: {', '.join(str(p) for p in args.po)}")
    if report.files == 0:
        if all(p.is_file() for p in args.po):
            # Files named one by one, as pre-commit and changed-files jobs pass
            # them: one without a page (sphinx.po, a removed page) is normal.
            if args.format == "json":
                print(json.dumps({"findings": [], "baselined": 0, "stale_baseline": [], "files": 0, "checked": 0,
                                  "unmatched": [str(p) for p in report.unmatched]}, indent=2))
            else:
                _note(
                    f"{len(report.unmatched)} .po file(s) with no English source under {args.source}: "
                    "nothing to check"
                )
            return 0
        parser.error(
            f"none of the {len(report.unmatched)} .po file(s) has an English source under {args.source} "
            "(--source must be the folder the .po paths are relative to)"
        )

    if args.update_baseline:
        if args.baseline is None:
            parser.error("--update-baseline needs --baseline FILE")
        # A baseline shared with the docs check keeps its entries.
        keep: set = set()
        if args.baseline.is_file() and args.baseline.stat().st_size:  # an empty file has nothing to keep
            try:
                # So does every page this run did not check.
                keep = {
                    k for k in load_baseline(args.baseline) if k[2] != TRANSLATED or _page_of(k[0]) not in report.pages
                }
            except BaselineError as exc:
                parser.error(str(exc))
        try:
            count = write_baseline(args.baseline, report.findings, keep)
        except BaselineError as exc:
            parser.error(str(exc))
        print(
            f"wrote {count} baseline entr{'y' if count == 1 else 'ies'} "
            f"({len(report.findings)} finding(s)) to {args.baseline}",
            file=sys.stderr,
        )
        return 0

    baselined: list[Finding] = []
    stale: list[tuple[str, str, str]] = []
    if args.baseline is not None:
        try:
            baseline = load_baseline(args.baseline)
            not_run = {k[0] for k in baseline if _page_of(k[0]) not in report.pages}
            parts = split(report.findings, baseline, [TRANSLATED], not_run)
        except BaselineError as exc:
            parser.error(str(exc))
        report.findings, baselined, stale = parts.new, parts.baselined, parts.stale

    with _reader_may_leave(sys.stdout):
        if args.format == "json":
            print(
                json.dumps(
                    {
                        "findings": [f.as_dict() for f in report.findings],
                        "baselined": len(baselined),
                        "stale_baseline": [{"name": n, "param": p, "code": c} for n, p, c in stale],
                        "files": report.files,
                        "checked": report.checked,
                        "unmatched": [str(p) for p in report.unmatched],
                    },
                    indent=2,
                )
            )
        else:
            # A translation finding's name is an internal message key: not shown.
            level = "warning" if args.exit_zero else "error"
            fmt = partial(_format_github, named=False, level=level) if args.format == "github" else _format_translation
            if args.format == "github":
                _utf8_stdout()
            for finding in report.findings:
                print(fmt(finding))
    if args.format != "json":
        with _reader_may_leave(sys.stderr):
            if args.verbose:
                for path in report.unmatched:
                    _note(f"{path}: no English source under {args.source}")
            summary = (
                f"{len(report.findings)} finding(s) in {report.checked} translated message(s) naming a parameter, "
                f"{report.files} file(s)"
            )
            if report.unmatched:
                summary += f"; {len(report.unmatched)} file(s) with no English source"
            if baselined:
                summary += f"; {len(baselined)} more accepted by the baseline"
            _note(summary)
            if stale:
                _note(
                    f"{len(stale)} baseline entr{'y no longer occurs' if len(stale) == 1 else 'ies no longer occur'}; "
                    "run with --update-baseline to drop them"
                )
    return EXIT_FINDINGS if report.findings and not args.exit_zero else 0
