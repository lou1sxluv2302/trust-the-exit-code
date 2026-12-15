# trust-the-exit-code

The kit moves verification from agent judgment to deterministic checks. These terms describe the guardrails it installs in a target project.

## Guardrails in a target project

**Project root**:
The top of the working tree the session is currently in. Inside an agent worktree it is that worktree, not the main checkout. Outside git it is the folder the session started in.
_Avoid_: cwd, repo dir, project dir

**Guardrails config**:
The file that declares a project's **Protected paths**, per-file lint commands and optional **Review gate**. It is read from the **Project root**, or from the main checkout when a worktree has none. A config that cannot be read, or that has a wrong type or an unknown key, is reported, never ignored.
_Avoid_: hook config, settings

**Protected path**:
A path pattern in the **Guardrails config** that Claude's file-editing tools may not change without the owner. A broken **Guardrails config** can still be edited, so it can always be fixed. Protection is judged against the config of the session's **Project root** and of every project that encloses the edited file (its repo, and any repo above it such as a superproject).
_Avoid_: locked file, read-only path

**Review gate**:
The opt-in rule that keeps the main session from ending its turn while the branch has commits that have no **Review record**.
_Avoid_: stop hook, merge gate

**Review record**:
A note, kept inside the repository's git directory, that a reviewer looked at one exact commit, or that the owner waived the review.
_Avoid_: review file, approval
