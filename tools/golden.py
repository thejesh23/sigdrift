"""Golden corpus test: sigdrift's output on real projects must not change unnoticed.

    python tools/golden.py WORKDIR            # set up, run, compare; exit 1 on any change
    python tools/golden.py WORKDIR --update   # accept the new output as golden
    python tools/golden.py WORKDIR --only aiohttp --only cpython
    python tools/golden.py WORKDIR --skip cpython

The corpus (tools/corpus/corpus.toml) pins each project to a package version,
installed from wheels into its own Python, and to the git tag of the same
version for its docs, checked against the commit the tag pointed to when the
golden file was made (a moved tag is an error, not a silent change). WORKDIR
caches those installs and clones; reuse it.

For each project, tools/corpus/snapshot.py writes every parsed signature, every
finding (all codes) and the counts. The golden copies live in
tools/corpus/golden/. Any difference fails, so a change to sigdrift's output
is either a regression to fix or an improvement to accept with --update and
explain in the pull request.

Golden files are made on macOS on Apple silicon, as the workflow does
(.github/workflows/golden.yml): which modules import differs between
machines, so a run on Linux or Windows will show differences in the
unresolved names.

Needs `git` and `uv` (0.13 or later, which can install the pinned Pythons; set
GOLDEN_UV=/path/to/uv to use a particular one).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "corpus" / "corpus.toml"
GOLDEN = HERE / "corpus" / "golden"
SNAPSHOT = HERE / "corpus" / "snapshot.py"
SIGDRIFT_SRC = HERE.parent / "src"
#: The uv to use; set GOLDEN_UV=/path/to/uv to pick one (the workflow pins its version).
UV = os.environ.get("GOLDEN_UV", "uv")


def run(*cmd: str | Path, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], check=True, **kwargs)


def python_of(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def clone(repo: str, tag: str, dest: Path, commit: str, sparse: str | None = None) -> None:
    if not dest.exists():
        _clone(repo, tag, dest, sparse)
    head = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    if head != commit:
        sys.exit(f"{repo} tag {tag} is at {head}, not {commit} as in corpus.toml (moved tag?)")


def _clone(repo: str, tag: str, dest: Path, sparse: str | None) -> None:
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    args = ["git", "clone", "-q", "--depth", "1", "--branch", tag]
    if sparse:
        args += ["--filter=blob:none", "--sparse"]
    run(*args, f"https://github.com/{repo}", tmp)
    if sparse:
        run("git", "-C", tmp, "sparse-checkout", "set", sparse)
    tmp.rename(dest)


def make_venv(dest: Path, python: str, packages: list[str], exclude_newer: str) -> None:
    if dest.exists():
        return
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    # Only uv's own Python builds: a system Python of the same version can be
    # built differently (CPython's `test` package, Tk), which changes results.
    run(UV, "venv", "-q", "--managed-python", "--python", python, tmp)
    if packages:
        run(
            UV, "pip", "install", "-q", "--python", python_of(tmp), "--only-binary", ":all:",
            "--exclude-newer", exclude_newer, *packages,
        )
    tmp.rename(dest)


def venv_dir(base: Path, *pins: str) -> Path:
    """A venv folder named after what it pins, so a changed pin gets a fresh one."""
    return base / ("venv-" + hashlib.sha256("|".join(("managed", *pins)).encode()).hexdigest()[:12])


def snapshot(venv: Path, docs: Path, out: Path, default_module: str | None) -> None:
    extra = ["--default-module", default_module] if default_module else []
    # (Warnings are silenced by snapshot.py itself: -I ignores PYTHONWARNINGS.)
    env = {**os.environ, "PYGAME_HIDE_SUPPORT_PROMPT": "1"}
    # The docs folder as working directory: a few projects read files relative to it.
    run(python_of(venv), "-I", SNAPSHOT, SIGDRIFT_SRC, docs, out, *extra,
        env=env, cwd=docs, stdout=subprocess.DEVNULL)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("workdir", type=Path, help="cache for installs, clones and output")
    ap.add_argument("--update", action="store_true", help="write the new output as golden")
    ap.add_argument("--only", action="append", default=[], metavar="NAME", help="run only these")
    ap.add_argument("--skip", action="append", default=[], metavar="NAME", help="leave these out")
    args = ap.parse_args()

    corpus = tomllib.loads(CORPUS.read_text(encoding="utf-8"))
    names = {p["name"] for p in corpus["project"]} | {"cpython"}
    unknown = sorted(set(args.only + args.skip) - names)
    if unknown:
        ap.error(f"not in the corpus: {', '.join(unknown)} (known: {', '.join(sorted(names))})")
    orphans = sorted(f.stem for f in GOLDEN.glob("*.txt") if f.stem not in names)
    if orphans:
        ap.error(f"golden files with no project in corpus.toml: {', '.join(orphans)}")
    jobs = []  # (name, venv, docs, default_module)
    work = args.workdir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    for project in corpus["project"]:
        name = project["name"]
        if (args.only and name not in args.only) or name in args.skip:
            continue
        base = work / name
        base.mkdir(exist_ok=True)
        print(f"setting up {name}", flush=True)
        venv = venv_dir(base, corpus["python"], project["package"], corpus["exclude-newer"])
        make_venv(venv, corpus["python"], [project["package"]], corpus["exclude-newer"])
        src = base / f"src-{project['tag']}"
        clone(project["repo"], project["tag"], src, project["commit"])
        jobs.append((name, venv, src, project.get("default-module")))
    if (not args.only or "cpython" in args.only) and "cpython" not in args.skip:
        cp = corpus["cpython"]
        base = work / "cpython"
        base.mkdir(exist_ok=True)
        print("setting up cpython", flush=True)
        venv = venv_dir(base, cp["python"])
        make_venv(venv, cp["python"], [], corpus["exclude-newer"])
        src = base / f"src-{cp['tag']}"
        clone("python/cpython", cp["tag"], src, cp["commit"], sparse="Doc")
        jobs.append(("cpython", venv, src / "Doc", None))

    out_dir = work / "out"
    out_dir.mkdir(exist_ok=True)
    changed = []
    for name, venv, docs, default_module in jobs:
        out = out_dir / f"{name}.txt"
        snapshot(venv, docs, out, default_module)
        golden = GOLDEN / f"{name}.txt"
        new = out.read_text(encoding="utf-8").splitlines(keepends=True)
        old = golden.read_text(encoding="utf-8").splitlines(keepends=True) if golden.exists() else []
        counts = {line.split()[1]: line.split()[2] for line in new if line.startswith("N ")}
        same = new == old
        print(f"{'same   ' if same else 'CHANGED'} {name:18} signatures={counts['signatures']:>5} "
              f"findings={counts['findings']:>4} unresolved={counts['unresolved']:>4}", flush=True)
        if same:
            continue
        changed.append(name)
        if args.update:
            GOLDEN.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out, golden)
        else:
            sys.stdout.writelines(difflib.unified_diff(
                old, new, f"golden/{name}.txt", f"new/{name}.txt", n=0))

    if not changed:
        print(f"all {len(jobs)} projects match the golden output")
        return 0
    if args.update:
        print(f"updated {len(changed)} golden file(s): {', '.join(changed)}")
        return 0
    print(f"\n{len(changed)} project(s) changed: {', '.join(changed)}\n"
          "If the change is intended, run with --update, commit tools/corpus/golden/, "
          "and say why in the pull request.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
