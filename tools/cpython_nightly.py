"""Nightly sigdrift run on CPython main: record the result, report what changed.

Used by .github/workflows/cpython-nightly.yml:

    python tools/cpython_nightly.py TODAY.json DATA_DIR \
        --date 2026-12-07 --cpython-sha SHA --sigdrift-sha SHA --summary OUT.md

TODAY.json is ``sigdrift Doc --format json`` run from the CPython checkout
with its freshly built interpreter. DATA_DIR keeps the record:

- ``latest.json``: the last run's findings, to compare against;
- ``history.jsonl``: one line per night with the counts, which is the track
  record (how long it ran, what it caught, any false alarms found later).

A finding is identified by documented name, parameter and code, as in a
baseline, so line moves don't count as changes. The first run records a
starting point and reports nothing as new.

Writes a Markdown summary and, under GitHub Actions, the outputs ``new``
(new findings in the default codes) and ``title``.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path

DEFAULT_CODES = ("SD001", "SD003", "SD004")


def key(finding: dict) -> tuple[str, str, str]:
    return finding["name"], finding["param"], finding["code"]


def link(finding: dict, sha: str) -> str:
    path, line = finding["path"], finding["line"]
    return f"[{path}:{line}](https://github.com/python/cpython/blob/{sha}/{path}#L{line})"


#: Rows per table, so the summary fits in an issue (65,536 characters).
MAX_ROWS = 100
#: GitHub's limit for an issue body is 65,536 characters.
MAX_CHARS = 65_000


def table(findings: list[dict], sha: str) -> list[str]:
    """Findings as Markdown tables: the default codes in full (they are what
    an issue is opened for), then SD002, cut at MAX_ROWS rows."""
    out: list[str] = []
    default = [f for f in findings if f["code"] in DEFAULT_CODES]
    optional = [f for f in findings if f["code"] not in DEFAULT_CODES]
    for label, group, limit in (("Default codes", default, None), ("SD002 (opt-in)", optional, MAX_ROWS)):
        if not group:
            continue
        ordered = sorted(group, key=lambda f: (f["path"], f["line"], f["code"]))
        shown = ordered if limit is None else ordered[:limit]
        out += [f"#### {label}: {len(ordered)}", "", "| Where | Code | Name | Parameter | Message |", "|---|---|---|---|---|"]
        for f in shown:
            message = f["message"].replace("|", "\\|")
            out.append(f"| {link(f, sha)} | {f['code']} | `{f['name']}` | `{f['param']}` | {message} |")
        if len(ordered) > len(shown):
            out += ["", f"...and {len(ordered) - len(shown)} more, in `latest.json` on the `nightly-data` branch."]
        out.append("")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("today", type=Path)
    ap.add_argument("data", type=Path)
    ap.add_argument("--date", required=True)
    ap.add_argument("--cpython-sha", required=True)
    ap.add_argument("--sigdrift-sha", required=True)
    ap.add_argument("--summary", type=Path, required=True)
    args = ap.parse_args()

    today = json.loads(args.today.read_text(encoding="utf-8"))
    findings = today["findings"]
    latest_path = args.data / "latest.json"
    previous = json.loads(latest_path.read_text(encoding="utf-8")) if latest_path.exists() else None

    keys = {key(f) for f in findings}
    if previous is None:
        new, gone = [], []
    else:
        old_keys = {key(f) for f in previous["findings"]}
        new = [f for f in findings if key(f) not in old_keys]
        gone = [f for f in previous["findings"] if key(f) not in keys]
    new_default = [f for f in new if f["code"] in DEFAULT_CODES]

    counts = Counter(f["code"] for f in findings)
    record = {
        "date": args.date,
        "cpython": args.cpython_sha,
        "sigdrift": args.sigdrift_sha,
        "findings": {code: counts.get(code, 0) for code in ("SD001", "SD002", "SD003", "SD004")},
        "checked": today["checked"],
        "unresolved": len(today["unresolved"]),
        "no_signature": len(today["no_signature"]),
        "new": len(new),
        "gone": len(gone),
    }
    args.data.mkdir(parents=True, exist_ok=True)
    with (args.data / "history.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    latest_path.write_text(json.dumps({**record, "findings": findings}, indent=1) + "\n", encoding="utf-8")

    sha = args.cpython_sha
    default_total = sum(counts.get(c, 0) for c in DEFAULT_CODES)
    lines = [
        f"## sigdrift on CPython main, {args.date}",
        "",
        f"CPython [`{sha[:10]}`](https://github.com/python/cpython/commit/{sha}), "
        f"sigdrift [`{args.sigdrift_sha[:10]}`](https://github.com/thejesh23/sigdrift/commit/{args.sigdrift_sha}).",
        "",
        f"{default_total} findings in the default codes ({', '.join(f'{c}: {counts.get(c, 0)}' for c in DEFAULT_CODES)}), "
        f"plus {counts.get('SD002', 0)} SD002; {today['checked']} signatures checked, "
        f"{len(today['unresolved'])} unresolved, {len(today['no_signature'])} without a signature.",
        "",
    ]
    if previous is None:
        lines.append("First run: this is the starting point, so nothing is reported as new.")
    else:
        if previous.get("sigdrift") != args.sigdrift_sha:
            lines += [
                f"**sigdrift itself changed since the last run** "
                f"([compare](https://github.com/thejesh23/sigdrift/compare/{previous['sigdrift']}...{args.sigdrift_sha})), "
                "so a change below may come from sigdrift rather than from CPython.",
                "",
            ]
        lines.append(f"Since the last run ({previous['date']}): {len(new)} new, {len(gone)} gone.")
        if new:
            lines += ["", "### New", "", *table(new, sha)]
        if gone:
            lines += ["", "### Gone (fixed, or the docs or code moved)", "", *table(gone, previous["cpython"])]
    text = "\n".join(lines) + "\n"
    if len(text) > MAX_CHARS:
        # Too long for an issue body: cut at a row and say where the rest is.
        text = text[: text.rfind("\n", 0, MAX_CHARS - 200)] + (
            "\n\n...cut to fit an issue; every finding is in `latest.json` on the `nightly-data` branch.\n"
        )
    args.summary.write_text(text, encoding="utf-8")

    title = f"CPython main: {len(new_default)} new sigdrift finding(s) on {args.date}"
    print(f"{args.date}: {len(findings)} findings, {len(new)} new ({len(new_default)} in default codes), {len(gone)} gone")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"new={len(new_default)}\ntitle={title}\n")


if __name__ == "__main__":
    main()
