"""Classify a project for kit:kickoff: empty, early or established, plus what it already has.

  python stage.py [PATH] [--threshold LINES]

Prints one JSON object. Stdlib only; works on Windows, macOS and Linux.

Source = files with a code or config-DSL extension, outside dependency and build folders, not
minified, under 1 MB; in a git repo only files git tracks or would track (gitignored files are
skipped). Lines = non-blank lines. Stage: 0 lines -> empty, under the threshold -> early,
otherwise established.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_THRESHOLD = 2000
MAX_BYTES = 1_000_000

SOURCE_EXTS = {
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte",
    ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".cs", ".fs", ".rb", ".php", ".swift",
    ".m", ".mm", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".dart", ".lua", ".r", ".jl",
    ".ex", ".exs", ".erl", ".hs", ".clj", ".sql", ".sh", ".ps1", ".sol",
    ".lkml", ".lookml", ".tf",
}
SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", "out",
    "target", "vendor", ".next", ".nuxt", "coverage", ".tox", ".mypy_cache", ".ruff_cache",
    ".pytest_cache", ".claude", ".idea", ".vscode",
}
TEST_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$")
CI_RE = re.compile(r"^(\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.yml|azure-pipelines\.yml|"
                   r"\.circleci/config\.yml|Jenkinsfile|bitbucket-pipelines\.yml)$")
LINT_FILES = {
    "ruff.toml", ".ruff.toml", ".flake8", "mypy.ini", "pyrightconfig.json", ".pylintrc",
    "biome.json", "biome.jsonc", ".golangci.yml", ".golangci.yaml", "clippy.toml", ".rubocop.yml",
}
LINT_PREFIXES = (".eslintrc", "eslint.config.")
PYPROJECT_LINT = ("[tool.ruff", "[tool.pyright", "[tool.mypy", "[tool.pylint")


def git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError:
        return None
    return result.stdout if result.returncode == 0 else None


def list_files(root: Path) -> tuple[list[str], bool]:
    """Relative POSIX paths, and whether git chose them."""
    if git(root, "rev-parse", "--is-inside-work-tree") is not None:
        listed = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        if listed is not None:
            return sorted({p for p in listed.split("\0") if p}), True
    files = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            files.append((Path(folder) / name).relative_to(root).as_posix())
    return sorted(files), False


def is_source(rel: str) -> bool:
    parts = rel.split("/")
    if any(part in SKIP_DIRS for part in parts[:-1]):
        return False
    name = parts[-1].lower()
    if ".min." in name:
        return False
    return Path(name).suffix in SOURCE_EXTS


def count_lines(path: Path) -> int | None:
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None
    return sum(1 for line in text.splitlines() if line.strip())


def has_lint_config(root: Path, files: list[str]) -> bool:
    for rel in files:
        if "/" in rel:
            continue
        if rel in LINT_FILES or rel.startswith(LINT_PREFIXES):
            return True
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8", errors="replace")
        return any(marker in text for marker in PYPROJECT_LINT)
    return False


def classify(root: Path, threshold: int) -> dict:
    files, from_git = list_files(root)
    source_files = 0
    source_lines = 0
    for rel in files:
        if not is_source(rel):
            continue
        lines = count_lines(root / rel)
        if lines is None:
            continue
        source_files += 1
        source_lines += lines
    is_git = git(root, "rev-parse", "--is-inside-work-tree") is not None
    commits = None
    if is_git:
        count = git(root, "rev-list", "--count", "HEAD")
        commits = int(count.strip()) if count else 0
    stage = "empty" if source_lines == 0 else "early" if source_lines < threshold else "established"
    return {
        "stage": stage,
        "source_files": source_files,
        "source_lines": source_lines,
        "threshold": threshold,
        "git": is_git,
        "commits": commits,
        "has": {
            "tests": any(TEST_RE.search(rel) and is_source(rel) for rel in files),
            "ci": any(CI_RE.match(rel) for rel in files),
            "lint_config": has_lint_config(root, files),
            "claude_md": (root / "CLAUDE.md").is_file() or (root / "AGENTS.md").is_file(),
        },
        "listed_by": "git" if from_git else "walk",
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", default=".")
    parser.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD)
    args = parser.parse_args(argv)
    root = Path(args.path)
    if not root.is_dir():
        print(f"stage.py: {root} is not a directory", file=sys.stderr)
        return 2
    print(json.dumps(classify(root.resolve(), args.threshold), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
