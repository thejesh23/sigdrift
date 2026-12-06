"""Would sigdrift have caught real docs fixes? Recall test on GitHub PRs.

Run with the interpreter whose code the docs describe (and sigdrift importable),
with the GitHub CLI (``gh``) signed in:

    python tools/recall.py OWNER/REPO CANDIDATES.tsv OUT.json [--alias OLD=NEW ...]

CANDIDATES.tsv: "number<TAB>state<TAB>title" per line. For each PR, every
documented signature line whose parameter names change is a test case:
sigdrift runs on the file before the PR (merge parent, or the PR's base) and
after it (merge commit, or the PR's head).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if os.environ.get("SIGDRIFT_SRC"):  # test an unreleased sigdrift checkout
    sys.path.insert(0, os.environ["SIGDRIFT_SRC"])

from sigdrift.check import ALL_CODES, Resolver, check_signatures
from sigdrift.params import parse_params
from sigdrift.rst import _DIRECTIVE, CALLABLE_DIRECTIVES, _split_signature, parse_rst


def sh(*cmd, cwd=None) -> str:
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, check=False
    ).stdout


def gh_json(path: str):
    out = sh("gh", "api", path)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def directive_sig(line: str):
    """(qualname, [param names]) for a callable directive line, else None."""
    m = _DIRECTIVE.match(line)
    if not m or m["name"] not in CALLABLE_DIRECTIVES:
        return None
    arg = m["arg"].rstrip("\\").strip()
    split = _split_signature(arg)
    if not split or split[1] is None:
        return None
    try:
        names = [p.name for p in parse_params(split[1])]
    except Exception:  # noqa: BLE001
        return None
    return split[0], names


def _join_continuations(lines: list[str]) -> list[str]:
    """Join a directive wrapped with a trailing backslash, per side of the diff."""
    out: list[str] = []
    for line in lines:
        prev = out[-1] if out else ""
        if prev[:1] in "-+ " and prev.rstrip().endswith("\\") and line[:1] == prev[:1]:
            out[-1] = prev.rstrip()[:-1] + " " + line[1:].strip()
        else:
            out.append(line)
    return out


def cases_from_patch(patch: str):
    """Pairs of removed/added directive lines whose parameter names differ."""
    removed, added = [], []
    for line in _join_continuations(patch.splitlines()):
        if line.startswith("-") and not line.startswith("---"):
            s = directive_sig(line[1:])
            if s:
                removed.append((line[1:], s))
        elif line.startswith("+") and not line.startswith("+++"):
            s = directive_sig(line[1:])
            if s:
                added.append((line[1:], s))
    cases = []
    for rline, (rname, rparams) in removed:
        for aline, (aname, aparams) in added:
            if aname.split(".")[-1] == rname.split(".")[-1] and rparams != aparams:
                gone = [p for p in rparams if p not in aparams]
                if gone:
                    cases.append(
                        {
                            "before_line": rline.strip(),
                            "after_line": aline.strip(),
                            "qualname": rname,
                            "renamed_from": gone,
                            "renamed_to": [p for p in aparams if p not in rparams],
                        }
                    )
                break
    return cases


def file_at(repo: str, sha: str, path: str) -> str | None:
    """The file at a commit, straight from GitHub (no local history needed)."""
    out = subprocess.run(
        [
            "gh",
            "api",
            "-H",
            "Accept: application/vnd.github.raw",
            f"repos/{repo}/contents/{path}?ref={sha}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return out.stdout if out.returncode == 0 else None


def findings_for(text: str, path: str, resolver: Resolver):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        sigs = parse_rst(p, text)
        rep = check_signatures(sigs, select=ALL_CODES, resolver=resolver)
        resolved = {s.qualname for s in sigs} - {s.qualname for s in rep.unresolved}
        return [(f.line, f.name, f.param, f.code) for f in rep.findings], resolved


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("candidates", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--alias", action="append", default=[])
    args = ap.parse_args()
    resolver = Resolver(aliases=dict(a.split("=", 1) for a in args.alias))

    results = []
    for row in args.candidates.read_text().splitlines():
        number, state, title = row.split("\t", 2)
        if title.startswith("[3."):  # backports repeat the main-branch PR
            continue
        pr = gh_json(f"repos/{args.repo}/pulls/{number}")
        files = gh_json(f"repos/{args.repo}/pulls/{number}/files?per_page=100") or []
        if not pr:
            continue
        code_changed = any(
            not f["filename"].lower().startswith("doc")
            and f["filename"].endswith((".py", ".c", ".h"))
            for f in files
        )
        if pr.get("merged_at"):
            after = pr["merge_commit_sha"]
            commit = gh_json(f"repos/{args.repo}/commits/{after}") or {}
            before = (commit.get("parents") or [{}])[0].get("sha")
        else:
            before, after = pr["base"]["sha"], pr["head"]["sha"]
            head_repo = (pr["head"].get("repo") or {}).get("full_name") or args.repo
        if not before:
            continue
        for f in files:
            if not f["filename"].endswith(".rst") or "patch" not in f:
                continue
            for case in cases_from_patch(f["patch"]):
                b_text = file_at(args.repo, before, f["filename"])
                a_text = file_at(
                    args.repo if pr.get("merged_at") else head_repo,
                    after,
                    f["filename"],
                )
                if b_text is None or a_text is None:
                    continue
                rel = f["filename"]
                b_find, b_res = findings_for(b_text, rel, resolver)
                a_find, _ = findings_for(a_text, rel, resolver)
                q = case["qualname"]
                hit_before = [
                    x
                    for x in b_find
                    if x[1].endswith(q.split(".")[-1]) and x[2] in case["renamed_from"]
                ]
                left_after = [
                    x
                    for x in a_find
                    if x[1].endswith(q.split(".")[-1]) and x[2] in case["renamed_to"]
                ]
                results.append(
                    {
                        **case,
                        "pr": int(number),
                        "state": "merged" if pr.get("merged_at") else state,
                        "title": title,
                        "file": f["filename"],
                        "code_changed": code_changed,
                        "resolved": any(r.endswith(q.split(".")[-1]) for r in b_res),
                        "caught_before": bool(hit_before),
                        "codes_before": sorted({x[3] for x in hit_before}),
                        "clean_after": not left_after,
                    }
                )
                r = results[-1]
                print(
                    f"#{number:>6} {r['state']:7} {q:45} {','.join(case['renamed_from']):22} -> "
                    f"{','.join(case['renamed_to']):18} caught={r['caught_before']!s:5} {'/'.join(r['codes_before']) or '-':10} "
                    f"clean_after={r['clean_after']!s:5} resolved={r['resolved']!s:5} code_changed={code_changed}"
                )
    args.out.write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
