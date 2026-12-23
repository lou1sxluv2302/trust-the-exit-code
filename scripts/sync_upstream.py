"""Vendor forked skills from upstream and show drift. Stdlib + the `gh` CLI.

  python scripts/sync_upstream.py vendor [--source REPO] [--ref SHA]   copy upstream skills into plugins/kit/skills (overwrites!)
  python scripts/sync_upstream.py diff   [--source REPO] [--ref REF]   list forked files that differ from upstream at REF (default: pinned sha)
                                                                       [--exit-code]: exit 1 when any file differs, 0 when none, 2 when upstream could not be fetched
  python scripts/sync_upstream.py moved  [--source REPO] [--ref REF]   list forked files that differ between the pinned sha and REF (default: the source's default branch head),
                                                                       upstream against upstream, so a local addition never counts
                                                                       [--exit-code]: exit 1 when upstream moved, 0 when not, 2 on any fetch or parse failure

Every source in upstream.json with a "skills" map is vendored; --source picks one (needed with --ref).

Both apply the same mechanical transform (bare skill names after "Skill tool" become kit:<name>),
so `diff` only shows real local edits or real upstream changes. It never writes in diff mode.
"""
from __future__ import annotations

import argparse
import contextlib
import difflib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import run_git  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugins" / "kit" / "skills"
CACHE = ROOT / ".upstream-cache"


def vendored_sources() -> dict[str, dict]:
    """Sources whose skills are copied verbatim (a non-empty "skills" map), by repo. Adapted-only sources are skipped."""
    sources = json.loads((ROOT / "upstream.json").read_text(encoding="utf-8"))["sources"]
    return {repo: cfg for repo, cfg in sources.items() if cfg.get("skills")}


SHA_RE = re.compile(r"[0-9a-f]{40}")
MARKER = ".fetch-complete"


def resolve_sha(repo: str, ref: str) -> str:
    """The full commit sha of ref (a branch, tag, HEAD or sha). A branch moves, so only a sha may key the cache."""
    if SHA_RE.fullmatch(ref):
        return ref
    out = subprocess.run(
        ["gh", "api", f"repos/{repo}/commits/{ref}", "--jq", ".sha"], check=True, capture_output=True
    ).stdout.decode("utf-8").strip()
    if not SHA_RE.fullmatch(out):
        raise ValueError(f"unexpected sha for {repo}@{ref}: {out[:60]!r}")
    return out


LOCK_TIMEOUT_S = 300  # a fetch of a big tarball on a slow link can take minutes


@contextlib.contextmanager
def sha_lock(path: Path, timeout_s: float = LOCK_TIMEOUT_S):
    """Exclusive lock on one byte of `path` (msvcrt on Windows, flock elsewhere); TimeoutError after timeout_s.

    The OS drops it when the process dies, so a killed run never leaves a stuck lock.
    """
    deadline = time.monotonic() + timeout_s
    with open(path, "a+b") as handle:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"waited {timeout_s:g} s for another run to finish fetching ({path.name})") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def fetch(repo: str, sha: str) -> Path:
    """Download the upstream tarball at a full sha once; return the extracted root.

    One run per sha at a time (an exclusive lock next to the target): without it a second run's
    stale-temp cleanup deletes the first run's live temp dir, and a tree missing files is moved in
    under a marker. Extraction goes to a temp dir, gets a completion marker, and is renamed into
    place, so a killed run leaves no directory that looks finished.
    """
    if not SHA_RE.fullmatch(sha):
        raise ValueError(f"fetch needs a full sha, got {sha!r}")
    parent = CACHE / repo.replace("/", "__")
    target = parent / sha
    if (target / MARKER).is_file():
        return target
    parent.mkdir(parents=True, exist_ok=True)
    with sha_lock(parent / f"{sha}.lock"):
        if (target / MARKER).is_file():  # another run finished while we waited
            return target
        shutil.rmtree(target, ignore_errors=True)  # no marker: a partial tree from an interrupted run
        for stale in parent.glob(f"{sha}.tmp-*"):  # under the lock, only dead runs leave these
            shutil.rmtree(stale, ignore_errors=True)
        data = subprocess.run(
            ["gh", "api", f"repos/{repo}/tarball/{sha}"], check=True, capture_output=True
        ).stdout
        tmp = Path(tempfile.mkdtemp(prefix=f"{sha}.tmp-", dir=parent))
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                for member in tar.getmembers():
                    parts = member.name.split("/", 1)
                    if len(parts) < 2 or not parts[1].startswith("skills/") or not (member.isfile() or member.isdir()):
                        continue
                    member.name = parts[1]
                    tar.extract(member, tmp, filter="data")
            (tmp / MARKER).write_text(sha, encoding="utf-8")
            try:
                os.replace(tmp, target)
            except OSError:
                if not (target / MARKER).is_file():
                    raise
                shutil.rmtree(tmp, ignore_errors=True)  # a complete tree is already there: use it
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        return target


def shown(sha: str, ref: str) -> str:
    return sha if ref == sha else f"{sha} (ref {ref})"


def transform(text: str, names: set[str]) -> str:
    """Prefix known skill names with kit: where they follow "Skill tool", up to the end of that clause.

    Only quoted names after the phrase change, so a ticket type like `research` earlier in the
    sentence is left alone.
    """
    def fix_clause(m: re.Match) -> str:
        return re.sub(
            r"([\"`])([a-z0-9-]+)\1",
            lambda q: f"{q.group(1)}kit:{q.group(2)}{q.group(1)}" if q.group(2) in names else q.group(0),
            m.group(0),
        )
    return re.sub(r"Skill tool[^.;:\n]*", fix_clause, text)


def upstream_files(upstream_root: Path, rel_dir: str, exclude: list[str]) -> dict[str, bytes]:
    base = upstream_root / rel_dir
    out = {}
    for path in sorted(p for p in base.rglob("*") if p.is_file()):
        rel = path.relative_to(base).as_posix()
        if rel in exclude:
            continue
        out[rel] = path.read_bytes()
    return out


def rendered(content: bytes, rel: str, names: set[str]) -> bytes:
    if rel.endswith(".md"):
        return transform(content.decode("utf-8"), names).encode("utf-8")
    return content


def vendor(repo: str, cfg: dict, ref: str) -> int:
    ref = resolve_sha(repo, ref)
    names = set(cfg["skills"])
    root = fetch(repo, ref)
    if not (root / MARKER).is_file():
        raise RuntimeError(f"refusing to vendor from {root}: no {MARKER} marker, the cache dir may be incomplete")
    for name, rel_dir in cfg["skills"].items():
        dest = SKILLS / name
        if dest.exists():
            shutil.rmtree(dest)
        for rel, content in upstream_files(root, rel_dir, cfg.get("exclude", [])).items():
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(rendered(content, rel, names))
        print(f"vendored {name} <- {rel_dir}@{ref[:12]}")
    return 0


def kit_files(ours_dir: Path) -> dict[str, bytes]:
    """The files of a kit skill folder except those git ignores, so a stray __pycache__ is no drift; an untracked file that is not ignored counts."""
    if not ours_dir.exists():
        return {}
    done = run_git("ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", ".", cwd=ours_dir, capture_output=True)
    ignored = {Path(ours_dir, name).resolve() for name in done.stdout.decode("utf-8", "replace").split("\0") if name} if done.returncode == 0 else set()
    return {p.relative_to(ours_dir).as_posix(): p.read_bytes()
            for p in ours_dir.rglob("*") if p.is_file() and p.resolve() not in ignored}


def moved(repo: str, cfg: dict, head: str, ref: str) -> list[str]:
    """Forked files that differ between the pinned sha and `head` upstream (added, removed or changed); local edits play no part."""
    pinned = cfg["sha"]
    if head == pinned:
        files = []
    else:
        old, new = fetch(repo, pinned), fetch(repo, head)
        files = []
        for name, rel_dir in cfg["skills"].items():
            a = upstream_files(old, rel_dir, cfg.get("exclude", []))
            b = upstream_files(new, rel_dir, cfg.get("exclude", []))
            files += [f"{'only-head' if rel not in a else 'only-pinned' if rel not in b else 'changed'}: {name}/{rel}"
                      for rel in sorted(set(a) | set(b)) if a.get(rel) != b.get(rel)]
    if files:
        print(f"source: {repo}\npinned: {pinned}\nhead: {shown(head, ref)}\n"
              f"review: python scripts/sync_upstream.py diff --source {repo} --ref {head} --show")
        print("\n".join(files))
    print(f"sync_upstream: {len(files)} forked file(s) moved upstream in {repo} ({pinned[:12]}..{head[:12]})")
    return files


def diff(repo: str, cfg: dict, ref: str, show: bool) -> int:
    """Print the files that differ; return how many."""
    names = set(cfg["skills"])
    given, ref = ref, resolve_sha(repo, ref)
    root = fetch(repo, ref)
    changed = 0
    for name, rel_dir in cfg["skills"].items():
        theirs = {rel: rendered(c, rel, names) for rel, c in upstream_files(root, rel_dir, cfg.get("exclude", [])).items()}
        ours_dir = SKILLS / name
        ours = kit_files(ours_dir)
        for rel in sorted(set(theirs) | set(ours)):
            a, b = theirs.get(rel), ours.get(rel)
            if a == b:
                continue
            changed += 1
            state = "only-upstream" if b is None else "only-kit" if a is None else "differs"
            print(f"{state}: {name}/{rel}")
            if show and a is not None and b is not None:
                sys.stdout.writelines(difflib.unified_diff(
                    a.decode("utf-8").splitlines(True), b.decode("utf-8").splitlines(True),
                    f"upstream/{name}/{rel}", f"kit/{name}/{rel}"))
    print(f"sync_upstream: {changed} file(s) differ from {repo}@{shown(ref, given) if given != ref else ref[:12]}")
    return changed


def main() -> int:
    if sys.stderr is None:  # print(file=None) would write the messages to stdout
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["vendor", "diff", "moved"])
    parser.add_argument("--source", help="one repo from upstream.json (default: every vendored source)")
    parser.add_argument("--ref", help="upstream sha or branch (default: pinned sha in upstream.json); needs --source")
    parser.add_argument("--show", action="store_true", help="print unified diffs (diff mode)")
    parser.add_argument("--exit-code", action="store_true",
                        help="diff/moved mode: exit 1 when any forked file differs (moved: upstream moved), 0 when none, 2 on a fetch or parse failure")
    args = parser.parse_args()
    try:
        return run_main(parser, args)
    except Exception as error:
        if not args.exit_code or args.mode == "vendor":
            raise
        print(f"sync_upstream: internal error: {type(error).__name__}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2


def run_main(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    sources = vendored_sources()
    if args.source:
        if args.source not in sources:
            parser.error(f"--source must be one of: {', '.join(sources)}")
        sources = {args.source: sources[args.source]}
    elif args.ref and len(sources) > 1:
        parser.error("--ref needs --source when upstream.json vendors more than one source")
    differing = 0
    for repo, cfg in sources.items():
        try:
            if args.mode == "vendor":
                vendor(repo, cfg, args.ref or cfg["sha"])
            elif args.mode == "moved":
                given = args.ref or "HEAD"
                differing += len(moved(repo, cfg, resolve_sha(repo, given), given))
            else:
                differing += diff(repo, cfg, args.ref or cfg["sha"], args.show)
        except Exception as error:
            if not args.exit_code or args.mode == "vendor":
                raise
            # Without this a failed download is a traceback with exit 1, which --exit-code reads as drift.
            detail = getattr(error, "stderr", None)
            detail = detail.decode("utf-8", "replace") if isinstance(detail, bytes) else str(error)
            print(f"sync_upstream: could not read {repo}: {type(error).__name__}: {' '.join(detail.split())}", file=sys.stderr)
            return 2
    return 1 if args.exit_code and differing else 0


if __name__ == "__main__":
    sys.exit(main())
