"""Accept today's findings so that only new drift fails.

A baseline is a small JSON file listing findings by documented name,
parameter and code. Line numbers and paths are left out on purpose, so
ordinary edits to the docs don't make a baselined finding reappear.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .check import Finding

VERSION = 1

Key = tuple[str, str, str]  # (name, param, code)


class BaselineError(ValueError):
    pass


def key(finding: Finding) -> Key:
    return (finding.name, finding.param, finding.code)


def load_baseline(path: Path) -> set[Key]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BaselineError(f"{path}: baseline file not found (create it with --update-baseline)") from None
    except (OSError, json.JSONDecodeError) as exc:
        raise BaselineError(f"{path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("findings"), list):
        raise BaselineError(f"{path}: not a sigdrift baseline (expected version {VERSION})")
    try:
        return {(f["name"], f["param"], f["code"]) for f in data["findings"]}
    except (KeyError, TypeError) as exc:
        raise BaselineError(f"{path}: malformed entry ({exc})") from exc


def write_baseline(path: Path, findings: Iterable[Finding]) -> int:
    entries = sorted({key(f) for f in findings})
    data = {
        "version": VERSION,
        "findings": [{"name": n, "param": p, "code": c} for n, p, c in entries],
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return len(entries)


@dataclass
class Split:
    new: list[Finding]
    #: Findings that match a baseline entry.
    baselined: list[Finding]
    #: Baseline entries that no longer occur, so the baseline can shrink.
    stale: list[Key]


def split(findings: Iterable[Finding], baseline: set[Key]) -> Split:
    findings = list(findings)
    new = [f for f in findings if key(f) not in baseline]
    baselined = [f for f in findings if key(f) in baseline]
    seen = {key(f) for f in baselined}
    return Split(new, baselined, sorted(baseline - seen))
