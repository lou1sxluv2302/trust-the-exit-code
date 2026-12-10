"""Vendor forked skills from upstream and show drift. Stdlib + the `gh` CLI.

  python scripts/sync_upstream.py vendor [--ref SHA]   copy upstream skills into plugins/kit/skills (overwrites!)
  python scripts/sync_upstream.py diff   [--ref REF]   list forked files that differ from upstream at REF (default: pinned sha)

Both apply the same mechanical transform (bare skill names after "Skill tool" become kit:<name>),
so `diff` only shows real local edits or real upstream changes. It never writes in diff mode.
"""
from __future__ import annotations

import argparse
import difflib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugins" / "kit" / "skills"
CACHE = ROOT / ".upstream-cache"
SOURCE = "mattpocock/skills"


def load_config() -> dict:
    return json.loads((ROOT / "upstream.json").read_text(encoding="utf-8"))["sources"][SOURCE]


def fetch(ref: str) -> Path:
    """Download the upstream tarball at ref once; return the extracted root."""
    target = CACHE / ref
    if target.exists():
        return target
    data = subprocess.run(
        ["gh", "api", f"repos/{SOURCE}/tarball/{ref}"], check=True, capture_output=True
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            parts = member.name.split("/", 1)
            if len(parts) < 2 or not parts[1].startswith("skills/") or not (member.isfile() or member.isdir()):
                continue
            member.name = parts[1]
            tar.extract(member, target, filter="data")
    return target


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


def vendor(ref: str) -> int:
    cfg = load_config()
    names = set(cfg["skills"])
    root = fetch(ref)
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


def diff(ref: str, show: bool) -> int:
    cfg = load_config()
    names = set(cfg["skills"])
    root = fetch(ref)
    changed = 0
    for name, rel_dir in cfg["skills"].items():
        theirs = {rel: rendered(c, rel, names) for rel, c in upstream_files(root, rel_dir, cfg.get("exclude", [])).items()}
        ours_dir = SKILLS / name
        ours = {p.relative_to(ours_dir).as_posix(): p.read_bytes() for p in ours_dir.rglob("*") if p.is_file()} if ours_dir.exists() else {}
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
    print(f"sync_upstream: {changed} file(s) differ from {SOURCE}@{ref[:12]}")
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["vendor", "diff"])
    parser.add_argument("--ref", help="upstream sha or branch (default: pinned sha in upstream.json)")
    parser.add_argument("--show", action="store_true", help="print unified diffs (diff mode)")
    args = parser.parse_args()
    ref = args.ref or load_config()["sha"]
    return vendor(ref) if args.mode == "vendor" else diff(ref, args.show)


if __name__ == "__main__":
    sys.exit(main())
