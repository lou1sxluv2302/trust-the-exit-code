"""The one way tests and scripts run git: with the variables that point git at a repository removed from the environment.

Why: a session or a hook (`git commit` inside a hook, a worktree) may have GIT_DIR or GIT_INDEX_FILE set, and a test that
inherits it then writes into that repository instead of its throwaway one (a review found a replay overwriting another
checkout's index and moving its main). tests/test_git_env.py (it scans tests/ and scripts/) is a line-based tripwire: it fails on a one-line subprocess call with a literal ["git", ...] list, not on a multi-line call, a list in a variable or a shell string."""
from __future__ import annotations

import os
import subprocess

REPOSITORY_LOCATING = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)


def scrubbed_env(env: dict | None = None) -> dict:
    """`env` (default: the process environment) without the repository-locating variables; PATH and the rest stay."""
    return {key: value for key, value in (os.environ if env is None else env).items() if key not in REPOSITORY_LOCATING}


def run_git(*args: str, cwd=None, **kwargs) -> subprocess.CompletedProcess:
    """`git *args` with a scrubbed environment; other keyword arguments go to subprocess.run."""
    return subprocess.run(["git", *args], cwd=cwd, env=scrubbed_env(kwargs.pop("env", None)), **kwargs)


def git_runner(repo):
    """callable(*git_args) -> stripped stdout, run with `git -C repo` in a scrubbed environment; raises RuntimeError
    (with git's stderr) when git exits non-zero. `choose_base` and `effective_base` take this as `run`."""
    def run(*args: str) -> str:
        done = run_git("-C", str(repo), *args, capture_output=True)
        if done.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
        return done.stdout.decode("utf-8", "replace").strip()
    return run


def scrub_process_environment() -> None:
    """Also drop them from this process, for tests that start a hook or script which runs git itself."""
    for key in REPOSITORY_LOCATING:
        os.environ.pop(key, None)
