"""Lists every `version` plugins/kit/.claude-plugin/plugin.json ever had on a ref and whether `kit--v<version>` tags it.

Why: Claude Code resolves a pinned or ranged kit against tags named `<plugin>--v<version>` (docs/research/github-releases.md). Tags are
made by hand with the owner's approval after a version reaches main; this shows what is missing or wrong. Local only, not in CI (CI clones are shallow).
Version to commit: walking `--first-parent` history of the ref oldest first, the first commit where plugin.json has that version. A version set
twice (changed away and back) keeps its first commit. A commit whose plugin.json does not parse or has no `version` is skipped.
Tag state: ok (the tag, peeled, points at that commit), missing, wrong (it points at another commit).
`--plan` prints the exact commands for the missing tags: an annotated tag, then a push of that one ref; never `--force`, never `--tags`.
Exit 0 every version tagged correctly, 1 a version untagged or a tag on another commit, 2 cannot run (not a repo, ref unreadable)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import git_runner  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_JSON = "plugins/kit/.claude-plugin/plugin.json"
PREFIX = "kit--v"


def versions(run, ref: str) -> list[tuple[str, str]]:
    """[(version, sha)] oldest first, one per distinct version, its first-parent first commit."""
    shas = run("log", "--first-parent", "--reverse", "--format=%H", ref, "--", PLUGIN_JSON).split()
    seen: dict[str, str] = {}
    for sha in shas:
        try:
            version = json.loads(run("show", f"{sha}:{PLUGIN_JSON}")).get("version")
        except (RuntimeError, ValueError, AttributeError):
            continue
        if isinstance(version, str) and version not in seen:
            seen[version] = sha
    return list(seen.items())


def tag_target(run, tag: str) -> str | None:
    """The commit `tag` points at (annotated tags peeled), None when there is no such tag."""
    try:
        return run("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}") or None
    except RuntimeError:
        return None


def states(run, ref: str) -> list[tuple[str, str, str]]:
    """[(version, sha, state)] with state ok, missing or wrong."""
    out = []
    for version, sha in versions(run, ref):
        target = tag_target(run, PREFIX + version)
        out.append((version, sha, "missing" if target is None else "ok" if target == sha else "wrong"))
    return out


def plan(rows: list[tuple[str, str, str]]) -> list[str]:
    lines = []
    for version, sha, state in rows:
        if state == "missing":
            lines.append(f'git tag -a {PREFIX}{version} {sha} -m "kit {version}"')
            lines.append(f"git push origin refs/tags/{PREFIX}{version}")
    return lines


def run_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ref", default="main")
    parser.add_argument("--repo", default=str(ROOT))
    parser.add_argument("--plan", action="store_true", help="print the commands that create and push the missing tags")
    args = parser.parse_args(argv)
    run = git_runner(args.repo)
    try:
        run("rev-parse", "--verify", f"{args.ref}^{{commit}}")
        rows = states(run, args.ref)
    except RuntimeError as error:
        print(f"cannot run: {error}", file=sys.stderr)
        return 2
    if args.plan:
        print("\n".join(plan(rows)))
    else:
        for version, sha, state in rows:
            print(f"{PREFIX}{version} {sha[:7]} {state}")
    bad = [r for r in rows if r[2] != "ok"]
    if bad and not args.plan:
        print(f"{len(bad)} of {len(rows)} versions not tagged correctly", file=sys.stderr)
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    try:
        if sys.stderr is None:  # print(file=None) would write the messages to stdout
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):  # not None, and not a test's StringIO
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        return run_main(argv)
    except Exception as error:  # 1 means a version is not tagged; anything unexpected is "could not run"
        print(f"check_tags: internal error: {type(error).__name__}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
