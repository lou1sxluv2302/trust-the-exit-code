"""Prints Markdown release notes for one kit version, from git alone.

The notes list the commits that touch plugins/kit between the previous version's commit (exclusive) and this version's commit (inclusive):
`- <subject> (<short sha>)`, merges left out, subjects only (no bodies, so no trailers). Versions and their commits come from
check_tags.versions on `--ref` (default main). The first version lists every kit commit up to it. Ends with the pinned-install line.
Deterministic: same repository, same text. Exit 0, 1 unknown version, 2 cannot run."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_tags import PREFIX, ROOT, versions  # noqa: E402
from git_env import git_runner  # noqa: E402

MARKETPLACE = "lou1sxluv2302/trust-the-exit-code"


def notes(run, ref: str, version: str) -> str | None:
    """The Markdown for `version`, None when plugin.json never had it on `ref`."""
    rows = versions(run, ref)
    names = [v for v, _ in rows]
    if version not in names:
        return None
    index = names.index(version)
    sha = rows[index][1]
    span = f"{rows[index - 1][1]}..{sha}" if index else sha
    commits = run("log", "--no-merges", "--format=%s (%h)", span, "--", "plugins/kit").splitlines()
    lines = [f"## kit {version}", ""]
    lines += [f"- {c}" for c in commits] or ["- no commit under plugins/kit in this range"]
    lines += ["", f"Pin this version: `claude plugin marketplace add {MARKETPLACE}#{PREFIX}{version}`", ""]
    return "\n".join(lines)


def run_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("version")
    parser.add_argument("--ref", default="main")
    parser.add_argument("--repo", default=str(ROOT))
    args = parser.parse_args(argv)
    try:
        text = notes(git_runner(args.repo), args.ref, args.version)
    except RuntimeError as error:
        print(f"cannot run: {error}", file=sys.stderr)
        return 2
    if text is None:
        print(f"version {args.version} not found on {args.ref}", file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        if sys.stderr is None:  # print(file=None) would write the messages to stdout
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):  # not None, and not a test's StringIO
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        return run_main(argv)
    except Exception as error:  # 1 means an unknown version; anything unexpected is "could not run"
        print(f"release_notes: internal error: {type(error).__name__}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
