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
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # some Windows editors add a BOM
    except FileNotFoundError:
        raise BaselineError(f"{path}: baseline file not found (create it with --update-baseline)") from None
    except UnicodeDecodeError:
        raise BaselineError(f"{path}: not a sigdrift baseline (not UTF-8 text)") from None
    except json.JSONDecodeError as exc:
        raise BaselineError(f"{path}: not a sigdrift baseline (not valid JSON: {exc})") from exc
    except OSError as exc:
        raise BaselineError(f"{path}: {exc.strerror or exc}") from exc
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("findings"), list):
        raise BaselineError(f"{path}: not a sigdrift baseline (expected version {VERSION})")
    keys: set[Key] = set()
    for entry in data["findings"]:
        # Checked here, so that a hand-edited file is a clear error and not a
        # failure later, where the entries are sorted and compared.
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ("name", "param", "code")):
            raise BaselineError(f'{path}: malformed entry (each needs a string "name", "param" and "code")')
        keys.add((entry["name"], entry["param"], entry["code"]))
    return keys


def write_baseline(path: Path, findings: Iterable[Finding], keep: Iterable[Key] = ()) -> int:
    """Write the findings as the baseline, plus ``keep``: entries of codes this
    run did not check, which it has no reason to drop."""
    entries = sorted({key(f) for f in findings} | set(keep))
    data = {
        "version": VERSION,
        "findings": [{"name": n, "param": p, "code": c} for n, p, c in entries],
    }
    try:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise BaselineError(f"{path}: cannot write the baseline ({exc.strerror or exc})") from exc
    return len(entries)


@dataclass
class Split:
    new: list[Finding]
    #: Findings that match a baseline entry.
    baselined: list[Finding]
    #: Baseline entries that no longer occur, so the baseline can shrink.
    stale: list[Key]


def split(
    findings: Iterable[Finding],
    baseline: set[Key],
    codes: Iterable[str] | None = None,
    unchecked: Iterable[str] = (),
) -> Split:
    """Sort findings into new and baselined. Entries of ``codes`` (default:
    all) that no finding matched are stale; entries of other codes, and of
    ``unchecked`` names (not importable in this run), were not checked, so
    they are never stale."""
    findings = list(findings)
    new = [f for f in findings if key(f) not in baseline]
    baselined = [f for f in findings if key(f) in baseline]
    seen = {key(f) for f in baselined}
    checked = None if codes is None else set(codes)
    skipped = set(unchecked)
    stale = [k for k in baseline - seen if (checked is None or k[2] in checked) and k[0] not in skipped]
    return Split(new, baselined, sorted(stale))
