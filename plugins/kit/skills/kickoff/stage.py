"""Classify a project for kit:kickoff: empty, early or established, plus what it already has.

  python stage.py [PATH] [--threshold LINES]

Prints one JSON object. Stdlib only; works on Windows, macOS and Linux.

Source = files with a code, markup, style, build-script or config-DSL extension (LookML,
Terraform, SQL, YAML pipelines), not minified, not binary, under 1 MB; notebooks count the lines
of their code cells only. CI config, lockfiles and dot-config YAML do not count. In a git repo the
files are the ones git tracks or would track (gitignored files are skipped) and only dependency
folders (node_modules, virtualenvs, vendor) are dropped; without git every file under PATH is
walked and build-output folders are dropped too, which is less exact, so `warnings` says so.
Submodules are separate repos and are not counted. Lines = non-blank lines; the same file reached
twice through a link or junction counts once. PATH inside a git repo is measured from the repo root.
Stage: 0 lines -> empty, under the threshold -> early, otherwise established.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

DEFAULT_THRESHOLD = 2000
MAX_BYTES = 1_000_000

SOURCE_EXTS = {
    ".py", ".pyi", ".ipynb", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte",
    ".html", ".htm", ".css", ".scss", ".sass", ".less",
    ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".groovy", ".gradle", ".cs", ".fs", ".rb",
    ".php", ".swift", ".m", ".mm", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".dart", ".lua",
    ".r", ".jl", ".ex", ".exs", ".erl", ".hs", ".clj", ".pl", ".pm", ".sh", ".ps1", ".sol",
    ".sql", ".lkml", ".lookml", ".tf", ".proto", ".graphql", ".yml", ".yaml",
}
DEPENDENCY_DIRS = {".git", "node_modules", "bower_components", ".venv", "venv", "site-packages", "__pycache__", "vendor"}
BUILD_DIRS = {
    "env", "dist", "build", "out", "target", ".next", ".nuxt", "coverage", ".tox", ".mypy_cache",
    ".ruff_cache", ".pytest_cache", ".claude", ".idea", ".vscode",
}
CONFIG_YAML_RE = re.compile(r"(^|/)(\.github|\.circleci|\.gitlab)/|(^|/)\.[^/]+\.ya?ml$|lock\.ya?ml$|(^|/)\.gitlab-ci\.yml$")
TEST_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)[^/]+\.tests?/|(^|/)test_[^/]+\.py$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$",
                     re.IGNORECASE)
CI_RE = re.compile(r"^(\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.yml|azure-pipelines\.yml|"
                   r"\.circleci/config\.yml|Jenkinsfile|bitbucket-pipelines\.yml)$")
LINT_FILES = {
    "ruff.toml", ".ruff.toml", ".flake8", "mypy.ini", "pyrightconfig.json", ".pylintrc",
    "biome.json", "biome.jsonc", ".golangci.yml", ".golangci.yaml", "clippy.toml", ".rubocop.yml",
}
LINT_PREFIXES = (".eslintrc", "eslint.config.")
LINT_MARKERS = {
    "pyproject.toml": ("[tool.ruff", "[tool.pyright", "[tool.mypy", "[tool.pylint", "[tool.flake8"),
    "setup.cfg": ("[flake8]", "[mypy]", "[pylint"),
    "tox.ini": ("[flake8]",),
    "package.json": ('"eslintConfig"',),
}


def run_git(root: Path, *args: str) -> bytes | None:
    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True)
    except (FileNotFoundError, OSError):
        return None
    return result.stdout if result.returncode == 0 else None


def git_text(root: Path, *args: str) -> str | None:
    out = run_git(root, *args)
    return None if out is None else out.decode("utf-8", errors="replace").strip()


def is_link_dir(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return True
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(reparse)


def walk(root: Path) -> list[str]:
    files = []
    for folder, dirs, names in os.walk(root):
        here = Path(folder)
        dirs[:] = [d for d in dirs if d not in DEPENDENCY_DIRS | BUILD_DIRS and not is_link_dir(here / d)]
        files.extend((here / name).relative_to(root).as_posix() for name in names)
    return sorted(files)


def is_source(rel: str, from_git: bool) -> bool:
    parts = rel.split("/")
    skip = DEPENDENCY_DIRS if from_git else DEPENDENCY_DIRS | BUILD_DIRS
    if any(part in skip for part in parts[:-1]):
        return False
    name = parts[-1].lower()
    if ".min." in name:
        return False
    suffix = Path(name).suffix
    if suffix in (".yml", ".yaml") and CONFIG_YAML_RE.search(rel):
        return False
    return suffix in SOURCE_EXTS


def count_lines(path: Path) -> int | None:
    """Non-blank lines; None for unreadable, binary or oversized files."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    text = data.decode("utf-8", errors="replace")
    if path.suffix.lower() == ".ipynb":
        try:
            cells = json.loads(text).get("cells", [])
        except (ValueError, AttributeError):
            return None
        text = "".join("".join(c.get("source", [])) + "\n" for c in cells
                       if isinstance(c, dict) and c.get("cell_type") == "code")
    return sum(1 for line in text.splitlines() if line.strip())


def has_lint_config(root: Path, files: list[str]) -> bool:
    top = {rel for rel in files if "/" not in rel}
    if top & LINT_FILES or any(rel.startswith(LINT_PREFIXES) for rel in top):
        return True
    for name, markers in LINT_MARKERS.items():
        path = root / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            if any(marker in text for marker in markers):
                return True
    return False


def classify(path: Path, threshold: int) -> dict:
    warnings: list[str] = []
    root = path
    is_git: bool | None = False
    commits = None
    files: list[str] = []
    from_git = False
    if shutil.which("git") is None:
        is_git = None
        warnings.append("git not found on PATH: every file under the folder was walked, including files .gitignore would skip")
    elif git_text(path, "rev-parse", "--is-inside-work-tree") == "true":
        is_git = True
        top = git_text(path, "rev-parse", "--show-toplevel")
        root = Path(top) if top else path
        count = git_text(root, "rev-list", "--count", "HEAD")
        commits = int(count) if count and count.isdigit() else 0
        listed = run_git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        if listed is None:
            warnings.append("git ls-files failed: every file was walked, including files .gitignore would skip")
        else:
            files = sorted({p for p in listed.decode("utf-8", errors="surrogateescape").split("\0") if p})
            from_git = True
    if not from_git:
        files = walk(root)

    seen: set[str] = set()
    source_files = 0
    source_lines = 0
    for rel in files:
        if not is_source(rel, from_git):
            continue
        real = os.path.normcase(os.path.realpath(root / rel))
        if real in seen:
            continue
        seen.add(real)
        lines = count_lines(root / rel)
        if lines is None:
            continue
        source_files += 1
        source_lines += lines

    stage = "empty" if source_lines == 0 else "early" if source_lines < threshold else "established"
    return {
        "stage": stage,
        "source_files": source_files,
        "source_lines": source_lines,
        "threshold": threshold,
        "root": root.as_posix(),
        "git": is_git,
        "commits": commits,
        "has": {
            "tests": any(TEST_RE.search(rel) and is_source(rel, from_git) for rel in files),
            "ci": any(CI_RE.match(rel) for rel in files),
            "lint_config": has_lint_config(root, files),
            "claude_md": (root / "CLAUDE.md").is_file(),  # an AGENTS.md alone is not one: step 1 of the early flow must still write CLAUDE.md
        },
        "listed_by": "git" if from_git else "walk",
        "warnings": warnings,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", default=".")
    parser.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD)
    args = parser.parse_args(argv)
    path = Path(args.path)
    if not path.is_dir():
        print(f"stage.py: {path} is not a directory", file=sys.stderr)
        return 2
    print(json.dumps(classify(path.resolve(), args.threshold), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
