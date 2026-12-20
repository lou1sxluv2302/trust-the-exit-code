# trust-the-exit-code

The kit moves verification from agent judgment to deterministic checks. These terms describe the kit itself and the guardrails it installs in a target project.

## The kit

**Kit**:
The one plugin this repo ships: its **Agents** and **Skills**, installed into other projects. Everything else in the repo exists to develop it.
_Avoid_: plugin (when the kit is meant), toolkit

**Agent**:
A specialist the kit ships, defined by one file whose frontmatter states its name, tools, denied tools and preloaded **Skills**.
_Avoid_: subagent (for the definition), bot

**Skill**:
A packaged set of instructions the kit ships, referred to as `kit:<name>`.
_Avoid_: command, prompt

**User-only skill**:
A **Skill** only the owner can start. Agents cannot preload it and the model cannot call it, so the kit never asks them to.
_Avoid_: manual skill

**Forked skill**:
A **Skill** copied from another repository at a pinned commit. It is changed only by an appended local addition.
_Avoid_: vendored skill (for one skill), third-party skill

**External skill**:
A **Skill** outside the kit that an **Agent** may still preload, because the owner listed it as expected to be installed.
_Avoid_: dependency

**Roster**:
The full set of **Agents**. Every place that lists agents for people or routes work to them must name each one.
_Avoid_: agent list, team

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

## Vulnerability response in a target project

**Advisory**:
A published record of one vulnerability in a package. Its ids from different databases (CVE, GHSA, PYSEC) are aliases of the same **Advisory** and count once.
_Avoid_: CVE (for the record itself), vulnerability alert

**Finding**:
An **Advisory** that applies to one package at the version one lockfile of a project resolves it to. The same **Advisory** in three lockfiles is three **Findings**. Urgency and deadlines belong to a **Finding**, not to an id.
_Avoid_: CVE error, vuln, hit

**Accepted finding**:
An **Advisory** the owner chose to leave unfixed for now, in every lockfile where it is a **Finding**, recorded with its reason, who accepted it and an expiry date at most 90 days away. Only a person accepts a **Finding**; an agent never does.
_Avoid_: ignore, suppression, waiver
