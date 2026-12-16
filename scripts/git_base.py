"""Which commit a check compares HEAD with: `choose_base`, shared by tests/test_prose_gate_tool_inputs.py and scripts/check_version_bump.py so the two cannot drift."""
from __future__ import annotations

ZEROS = "0" * 40


def choose_base(run, head: str, env: str | None) -> tuple[str | None, str]:
    """(base commit, how it was chosen); the base is None when there is nothing to compare (HEAD is the pushed main).
    Raises RuntimeError with the reason when there is no base at all."""
    why = ""
    env = (env or "").strip()
    if env == ZEROS:
        why = "KIT_GUARD_BASE is all zeros (a new branch has no earlier push): ignored; "
    elif env:
        try:
            if env.startswith("-"):
                raise RuntimeError("not a sha")
            resolved = run("rev-parse", "--verify", "--quiet", f"{env}^{{commit}}")
        except RuntimeError:
            why = f"KIT_GUARD_BASE {env[:12]} is not in history (force push?): ignored; "
        else:
            if resolved == head:
                return None, "KIT_GUARD_BASE is HEAD: nothing to compare"
            return resolved, f"KIT_GUARD_BASE {resolved[:7]}"
    errors = []
    for main in ("main", "origin/main"):
        try:
            base = run("merge-base", "HEAD", main)
        except RuntimeError as error:
            errors.append(str(error))
            continue
        if base != head:
            return base, f"{why}merge-base of HEAD and {main}"
        try:
            remote = run("rev-parse", "--verify", "--quiet", "origin/main^{commit}")
        except RuntimeError as error:
            raise RuntimeError(f"HEAD is on {main}'s line and origin/main does not exist, so there is no base: {error}") from error
        if remote == head:
            return None, f"{why}nothing to compare: HEAD is the pushed main"
        return remote, f"{why}origin/main {remote[:7]}, because HEAD is on {main}'s line"
    raise RuntimeError("no merge-base with main or origin/main (a shallow checkout needs fetch-depth: 0): " + "; ".join(errors))
