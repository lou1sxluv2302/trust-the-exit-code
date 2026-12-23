"""Claude Code hook for guardrails. Stdlib only, works on Windows, macOS and Linux.

Wire it in .claude/settings.json (see settings.json next to this file). The path goes through
$CLAUDE_PROJECT_DIR because hooks run in the session's current directory, which moves with `cd`. Keep the quotes
around the whole path and the `; exit $LASTEXITCODE`: a tool that runs hooks with PowerShell (Grok Build on Windows) otherwise
never starts the script, or turns its exit code 2 into 1, which blocks nothing. In sh and bash that variable is not set, so
`exit` keeps the status of the command before it:
  PreToolUse  (Edit|Write|MultiEdit|NotebookEdit): python "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.py" pre; exit $LASTEXITCODE
  PostToolUse (Edit|Write|MultiEdit):              python "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.py" post; exit $LASTEXITCODE
  PreToolUse  (Skill|Agent):                       python "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.py" usage; exit $LASTEXITCODE
  Stop:                                            python "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.py" stop; exit $LASTEXITCODE

Config: <project root>/.claude/guardrails.json
  {"protected": ["data/**", ".env*"],                 # list of globs; edits here are blocked
   "lint": {"*.py": "ruff check {file}", "*.ts": "npx eslint {file}"},  # run after each edit
   "review_gate": {"base": "main"},                    # opt-in: no stopping with unreviewed commits
   "prose_lint": {"scan": "/abs/path/to/viet-nhu-nguoi/scripts/scan.py"},  # opt-in: lint long replies
   "usage_log": true}                                  # opt-in: log every Skill and Agent call
Keys starting with "_" (for example "_comment") are ignored; any other unknown key is an error. So is a key that
appears twice in one object (JSON would keep the last and drop the rest), and a glob in "protected" or "lint" that can
never match a path: empty, a space at an end, a control character or a non-plain space, a backslash, a leading ./ or a
trailing / (write "data/**" to cover a folder). Matching compares names in Unicode NFC, so a pattern typed with a
composed letter protects the decomposed spelling of the same path too. A config read as anything but UTF-8 (UTF-16,
UTF-32, Latin-1 with an accent, a NUL byte, a line separator JSON does not know) is reported; a UTF-8 BOM and CRLF are fine.

Project context: the project root is `git rev-parse --show-toplevel` run from the event's cwd (so a
session that cd'd into a subfolder, or works in a worktree, is judged by its own tree); outside git it
is $CLAUDE_PROJECT_DIR, then the cwd. If the root is a linked worktree with no config of its own, the
config of the main working tree (the first entry of `git worktree list`, when it is a real checkout
with a .git inside; never a bare repo, never a folder beside or inside a git dir) is used; when both
exist the worktree's wins. No config anywhere means the hook does nothing, except that a pre or post
event naming no file is still blocked (see below); so wire pre and post only to the file-editing tools
above (Claude Code reads a matcher of only letters and `|` as exact names). post and stop use only the
session's root. `pre` also checks every project that encloses the edited file, so a file in another
checkout or repo, or in a submodule or nested repo of the session's project, is judged by the config of each
one, and any one may block: a nested .git can add rules, and remove one only by a forged linked worktree (see below). The enclosing projects are the git
toplevel of the target's nearest existing folder (`git rev-parse --show-toplevel`) plus every folder above it
holding a real .git (a directory with a HEAD file, or a file starting `gitdir:`; a stray empty .git folder
does not count), up to the filesystem root. Both the target as resolved and as written (a link out of the
repo does not hide it) are walked. An enclosing project's config applies to every edit below it, however far
above: a repo in the home folder with a config protects everything under home. A project with no config adds
nothing. The one project left out is the same repository as a linked worktree nearer the target: Claude Code keeps
worktrees under <main>/.claude/worktrees/, and the main checkout's patterns must not be matched against that
path. The worktree's own context, with its fallback to the main checkout's config, covers it. A .git file
counts as a linked worktree only if its admin dir is <common git dir>/worktrees/<name> (the common dir named
by file identity, holding a HEAD) and that admin dir names the .git file back (by file identity). Forging one
needs a write inside a .git dir or a hard link to a real worktree's .git file (a shell command); neither is
guarded by this hook, which covers Claude's file-editing tools only. A submodule,
a nested repo or a .git file that cannot be verified is a distinct repository and keeps both configs.
A config that cannot be read or fails validation (invalid JSON, wrong types, unknown key) is reported
with its path and exit code 2 in every mode, never silently ignored. The one exception: `pre` still
allows an edit of that config file itself, so it can be fixed. A hook event with fields of the wrong
type, a pre or post event that names no file (no tool_input.file_path or tool_input.notebook_path: another
tool such as Codex or Grok Build running this hook with its own event format, or a changed Claude Code
format), or a target path that cannot be resolved, is reported the same way (exit 2), because exit 1
would not block anything. A target is placed under a root by file
identity (os.stat on its existing ancestors), never by comparing spellings, so every Windows name of one
file (drive, subst, extended-length, admin share, UNC loopback, volume GUID) is judged alike.

Exit code 2 = block (pre), send the lint output back to Claude (post), or keep Claude working
(stop). Exit 0 = fine.

Review gate: while HEAD has commits that `base` lacks, Claude may not end its turn until
<git common dir>/kit-reviews/<HEAD sha>.md exists and is not empty (written after a review, see
kit:orchestrate). It lives inside .git, so it is never committed and worktrees share it. The
second Stop in a row (stop_hook_active) is let through, so a refusal cannot loop forever. A base that
is not a commit is reported, never silently ignored.

Prose gate: with "prose_lint" on, Stop lints the main agent's last reply (event field
last_assistant_message) with the tool for its language, as kit:prose-lint says: Vietnamese with the
viet-nhu-nguoi scan.py, English with `uvx --from slop-guard==0.5.0 sg` (needs uv). slop-guard lints every reply
that reaches min_words. scan.py lints the Vietnamese paragraphs of every reply alone, so an English quote cannot
dilute their score. A reply whose letters are at least 3% Vietnamese-only also goes to scan.py whole; slop-guard then
runs only its lexical rules on the whole (fixed words and phrases, LEXICAL_RULES), because its structural rules
(colons, bold, bullets, rhythm) block clean Vietnamese, and all its rules on the paragraphs that read as English,
alone, once they reach min_words (a few Vietnamese names must not switch the structural rules off). Any other reply
gets all of slop-guard's rules. The reply is blocked if any run fails. A
Vietnamese paragraph quoting English slop can be blocked by slop-guard (a known false block).
Fenced code, tables, headings, quotes, inline code, URLs, HTML tags and list markers are stripped first; leading
labels and indented text stay (a label is often the tell itself; indented text is mostly list continuation). A
reply left with fewer than min_words (40) words is not linted. A failing lint exits 2 with the tool's hit
list; the second Stop in a row (stop_hook_active) is let through, so one rewrite, or a kept hit named with its
reason, ends the turn. That also means the reply sent after the review gate blocked is not linted: the gate
blocks first, the next Stop is the second one and passes both gates. Subagent events (SubagentStop, or an event with agent_id) are never linted. A
missing or wrong scan path, no uvx, a tool crash, a slop-guard rule that no longer exists, or a timeout, or an event without last_assistant_message is
reported (exit 2), never passed. Keys (all optional): scan (the absolute path of scan.py, or relative to the
project root; the only way the hook finds it), vi_max (30), en_min (80), min_words (40), timeout_s (90, at most 110: the Stop hook times out at 120). timeout_s is one
budget for all the tools of a Stop; a tool still running when it runs out is killed with its child processes.
The review gate message comes first when both fail.

Usage log: with "usage_log": true, `guard.py usage` (PreToolUse on Skill|Agent) appends one line of JSON to
<git common dir>/kit-usage.jsonl (inside .git, never committed, shared by worktrees): ts (UTC, ISO 8601), tool ("Skill" or
"Agent"), name (tool_input.skill, or tool_input.subagent_type; null when an Agent call names none), session_id, and agent_id
when the call came from a subagent. It never blocks: any failure (a bad event, an invalid config, a write that fails, a log
lock not taken within 2 s) is one line on stderr and exit 1 (visible, the call goes on); it is never exit 2, unlike the other
modes. Appends take an exclusive lock (a sibling kit-usage.lock) and write each record, plain ASCII, in one call, so parallel
calls never tear a line. `guard.py usage-report [--since YYYY-MM-DD]` prints "count<TAB>tool<TAB>name", most used first; it
skips blank lines, and a line of the log that is not a record is named by its number (exit 1).

Scope: "protected" stops Claude's file-editing tools only. A shell command (Bash/PowerShell) can
still write there; deny those with permission rules or keep the data outside the repo.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

KNOWN_KEYS = {"protected", "lint", "review_gate", "prose_lint", "usage_log"}
PROSE_DEFAULTS = {"min_words": 40, "vi_max": 30, "en_min": 80, "timeout_s": 90}
PROSE_RANGES = {"min_words": (1, 10**6), "vi_max": (0, 100), "en_min": (0, 100), "timeout_s": (1, 110)}  # 110: under the 120 s Stop hook timeout
SLOP_GUARD = "slop-guard==0.5.0"
# The rules of slop-guard 0.5.0 that match fixed words or phrases, as its own JSONL lines (the packaged default.jsonl
# values), run alone on a reply with Vietnamese in it: the rest are structural or statistical (colon, em dash, bullet,
# bold, blockquote and rule counts, sentence and paragraph rhythm, contrast and setup patterns, phrase reuse) and read
# clean Vietnamese dev replies as slop. Kept: slop_word and slop_phrase (the word and phrase lists), tone_marker (meta
# phrases such as "let me know if", openers such as "Certainly,"), weasel_phrase, ai_disclosure and placeholder
# (bracketed "[insert ...]", a fixed pattern). A name slop-guard no longer knows makes sg fail, which is reported.
LEXICAL_RULES = [
    ("word.slop_word.SlopWordRule", {"context_window_chars": 60, "penalty": -2}),
    ("sentence.slop_phrase.SlopPhraseRule", {"context_window_chars": 60, "penalty": -3}),
    ("sentence.tone_marker.ToneMarkerRule", {"context_window_chars": 60, "sentence_opener_penalty": -2, "tone_penalty": -3}),
    ("sentence.weasel_phrase.WeaselPhraseRule", {"context_window_chars": 60, "penalty": -2}),
    ("sentence.ai_disclosure.AIDisclosureRule", {"context_window_chars": 60, "penalty": -10}),
    ("sentence.placeholder.PlaceholderRule", {"context_window_chars": 60, "penalty": -5}),
]


class ConfigError(Exception):
    """The guardrails config exists but cannot be used; the message says why."""


class EventError(Exception):
    """The hook event has a field of the wrong type."""


class Context:
    """A project root, the config file in use (or None) and its parsed content."""

    def __init__(self, root: Path, path: Path | None, absolute: bool = False) -> None:
        self.root = root
        self.path = path
        self.absolute = absolute  # name the file by its full path (a project other than the session's)
        self.config: dict = {}

    @property
    def shown(self) -> str:
        """The config file as people should read it: relative to the root when inside it, else absolute."""
        path = self.path or self.root / ".claude" / "guardrails.json"
        if self.absolute:
            return path.as_posix()
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except (OSError, ValueError, RuntimeError):
            return path.as_posix()

    def load(self) -> None:
        if self.path is None:
            return
        try:
            self.config = validate(json.loads(self.path.read_text(encoding="utf-8-sig"), object_pairs_hook=no_repeated_keys))
        except (ValueError, OSError, RecursionError) as error:
            raise ConfigError(str(error)) from error


def git(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def find_root(cwd: Path) -> Path:
    top = git(cwd, "rev-parse", "--show-toplevel")
    if top:
        return Path(top)
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)


def main_checkout(root: Path) -> Path | None:
    """The main working tree of root's repo, or None (bare repo, separate git dir, not a worktree)."""
    listing = git(root, "worktree", "list", "--porcelain")
    if not listing:
        return None
    first = listing.split("\n\n")[0].splitlines()
    if not first or not first[0].startswith("worktree ") or "bare" in first[1:]:
        return None
    main = Path(first[0][len("worktree "):])
    if not (main / ".git").exists():
        return None
    return main


def find_config(root: Path) -> Path | None:
    own = root / ".claude" / "guardrails.json"
    if own.is_file():
        return own
    if (root / ".git").is_dir():  # a .git directory means this is the main checkout: no other to fall back to
        return None
    main = main_checkout(root)
    if main and not same_dir(main, root):
        fallback = main / ".claude" / "guardrails.json"
        if fallback.is_file():
            return fallback
    return None


def no_repeated_keys(pairs: list[tuple[str, object]]) -> dict:
    """json.loads keeps the last of a repeated key and drops the others without a word, so a second "protected" would
    silently unprotect what the first listed."""
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            raise ConfigError(f"the key {key!r} appears twice in one object; JSON would keep only the last, so remove one")
        seen.add(key)
    return dict(pairs)


def check_glob(where: str, pattern: str) -> None:
    """A glob that can never match is a rule that silently does nothing. Refuse the spellings that look right but never
    match a path (the hook compares text): empty, spaces or control characters at an end or inside, a backslash (read as a
    separator on Windows only), a leading ./ and a trailing / (a path has neither)."""
    problem = None
    if not pattern.strip():
        problem = "it is empty"
    elif pattern != pattern.strip() or any(unicodedata.category(c) == "Cc" or c.isspace() and c != " " for c in pattern):
        problem = "it has a space at an end, or a control character or a space that is not a plain one"
    elif "\\" in pattern:
        problem = "it has a backslash (only Windows reads it as a separator): write /"
    elif pattern.startswith("./"):
        problem = "it starts with ./ (paths are matched relative to the project root without it): drop it"
    elif pattern.endswith("/"):
        problem = "it ends with / (a path has no trailing slash): write dir/** to cover a folder"
    if problem:
        raise ConfigError(f"{where} {pattern!r} can never match a path: {problem}")


def validate(config: object) -> dict:
    if not isinstance(config, dict):
        raise ConfigError(f"the top level must be an object, got {type(config).__name__}")
    unknown = sorted(key for key in config if key not in KNOWN_KEYS and not key.startswith("_"))
    if unknown:
        raise ConfigError(f"unknown key(s) {unknown}; allowed: {sorted(KNOWN_KEYS)} (keys starting with _ are ignored)")
    protected = config.get("protected", [])
    if not isinstance(protected, list) or not all(isinstance(item, str) for item in protected):
        raise ConfigError(f"'protected' must be a list of glob strings, got {protected!r}")
    for item in protected:
        check_glob("protected pattern", item)
    lint = config.get("lint", {})
    if not isinstance(lint, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in lint.items()):
        raise ConfigError(f"'lint' must be an object of glob -> command strings, got {lint!r}")
    for item in lint:
        check_glob("lint pattern", item)
    if "review_gate" in config:
        gate = config["review_gate"]
        base = gate.get("base", "main") if isinstance(gate, dict) else None
        if not isinstance(base, str) or not base.strip():
            raise ConfigError(f'review_gate must look like {{"base": "main"}}, got {gate!r}. '
                              "Remove the key to turn the gate off")
    if "prose_lint" in config:
        validate_prose_lint(config["prose_lint"])
    if "usage_log" in config and not isinstance(config["usage_log"], bool):
        raise ConfigError(f"usage_log must be true or false, got {config['usage_log']!r}. Remove the key to turn the log off")
    return config


def validate_prose_lint(gate: object) -> None:
    hint = 'Use {"prose_lint": {}} for the defaults, or remove the key to turn the gate off'
    if not isinstance(gate, dict):
        raise ConfigError(f"prose_lint must be an object, got {gate!r}. {hint}")
    allowed = sorted([*PROSE_RANGES, "scan"])
    unknown = sorted(str(key) for key in gate if key not in allowed and not str(key).startswith("_"))
    if unknown:
        raise ConfigError(f"prose_lint has unknown key(s) {unknown}; allowed: {allowed} (keys starting with _ are ignored)")
    for key, (low, high) in PROSE_RANGES.items():
        value = gate.get(key, PROSE_DEFAULTS[key])
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ConfigError(f"prose_lint.{key} must be an integer from {low} to {high}, got {value!r}"
                              + (" (the Stop hook times out at 120 s)" if key == "timeout_s" else ""))
    scan = gate.get("scan", "x")
    if not isinstance(scan, str) or not scan.strip() or "\x00" in scan:
        raise ConfigError(f"prose_lint.scan must be a path string, got {scan!r}")


def resolved(path: Path) -> Path:
    """Path.resolve(), with the errors a hostile or absurd path can raise reported as a malformed event."""
    try:
        return path.resolve()
    except (OSError, ValueError, RuntimeError) as error:
        raise EventError(f"cannot resolve the path {str(path)[:80]!r}... ({error})") from error


def same_file(a: os.stat_result, b: os.stat_result, a_path: Path | None = None, b_path: Path | None = None) -> bool:
    """Same file by identity. An inode of 0 means unknown (FAT, exFAT, some SMB shares), not "equal": then
    the real paths are compared, if the caller gave them."""
    if a.st_ino == 0 or b.st_ino == 0:
        if a_path is None or b_path is None:
            return False
        try:
            return os.path.normcase(os.path.realpath(a_path)) == os.path.normcase(os.path.realpath(b_path))
        except (OSError, ValueError):
            return False
    return os.path.samestat(a, b)


def same_dir(a: Path, b: Path) -> bool:
    try:
        return same_file(os.stat(a), os.stat(b), a, b)
    except OSError:
        return False


def as_written(file_path: str) -> Path:
    """The target as the event wrote it, made absolute but with no link followed."""
    try:
        return Path(os.path.abspath(file_path))
    except (OSError, ValueError) as error:
        raise EventError(f"cannot place the path {file_path[:80]!r}... ({error})") from error


def locate(file_path: str, folder: Path, lexical: bool) -> list[str] | None:
    """Where the target sits under `folder`, by file identity, not by spelling: the components below it, or None.

    One file has many names on Windows (drive, subst drive, \\\\?\\, \\\\localhost\\C$, \\\\[::1]\\C$, a volume
    GUID ...), so strings are never compared. Walk up from the target through its existing ancestors (the
    target itself may not exist yet; the missing tail is kept) and ask whether one of them is `folder`.
    `lexical` walks the path as written (a link such as data -> elsewhere is not followed), otherwise the
    resolved path: a file can sit under the folder by either name, and both must be judged."""
    try:
        wanted = os.stat(folder)
    except OSError:
        return None
    current, tail, existed = (as_written(file_path) if lexical else resolved(Path(file_path))), [], False
    while True:
        try:
            here = os.stat(current)
        except OSError:
            pass
        else:
            existed = True
            if same_file(here, wanted, current, folder):
                return tail[::-1]
        if current.parent == current:
            if not existed:
                raise EventError(f"no part of {file_path[:80]!r} exists, so it cannot be placed")
            return None
        tail.append(current.name)
        current = current.parent


def placements(file_path: str, folder: Path) -> list[list[str]]:
    found = (locate(file_path, folder, lexical) for lexical in (False, True))
    return [inside for inside in found if inside is not None]


def relatives(file_path: str, project: Path) -> list[str]:
    """The target's names to match patterns against: for each view (resolved, as written), its path relative to
    the project when that view sits under it, else its full path. A link from inside the project to a folder
    outside it is judged by both names."""
    names: list[str] = []
    for view in (resolved(Path(file_path)), as_written(file_path)):
        inside = ["/".join(parts) for parts in placements(str(view), project)]
        names.extend(inside or [view.as_posix()])
    return list(dict.fromkeys(names))


def matches(rel: str, pattern: str) -> bool:
    # NFC on both sides: "é" typed as one character or as e + accent is one name to a person, two to fnmatch
    rel, pattern = unicodedata.normalize("NFC", rel), unicodedata.normalize("NFC", pattern)
    return fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(Path(rel).name, pattern)


def target_of(event: dict, *keys: str) -> str | None:
    tool_input = event.get("tool_input")
    if tool_input is None:
        return None
    if not isinstance(tool_input, dict):
        raise EventError(f"tool_input must be an object, got {tool_input!r}")
    for key in keys:
        value = tool_input.get(key)
        if value is not None and not isinstance(value, str):
            raise EventError(f"tool_input.{key} must be a string, got {value!r}")
        if value and "\x00" in value:
            raise EventError(f"tool_input.{key} contains a NUL byte")
    found = next((tool_input[key] for key in keys if tool_input.get(key)), None)
    return found or None


def blocked_by(file_path: str, ctx: Context) -> str | None:
    for rel in relatives(file_path, ctx.root):
        for pattern in ctx.config.get("protected", []):
            if matches(rel, pattern):
                return (f"Blocked: '{rel}' matches protected pattern '{pattern}' in {ctx.shown}. "
                        "Ask the user before changing it, or change the config if the rule is wrong.")
    return None


def is_repo(folder: Path) -> bool:
    """True when `folder` holds a real .git: a directory with a HEAD file, or a file starting `gitdir:` (a linked
    worktree or submodule). An empty or stray .git is skipped, as git skips it."""
    entry = folder / ".git"
    try:
        if entry.is_dir():
            return (entry / "HEAD").is_file()
        return entry.is_file() and read_head(entry, 7) == b"gitdir:"
    except OSError:
        return False


def read_head(path: Path, size: int) -> bytes:
    """The first `size` bytes of a file, never the whole of a hostile one."""
    with open(path, "rb") as handle:
        return handle.read(size)


def linked_common_dir(folder: Path) -> Path | None:
    """The common git dir of `folder` when its .git file is a verified linked worktree, else None.

    Verified, as `git worktree add` writes it: `gitdir: X` where X is `<common>/worktrees/<name>`, X/commondir
    names that common dir (compared by file identity), the common dir holds a HEAD, and X/gitdir names this very
    .git file back. Anything else (a submodule's absorbed git dir, an admin dir outside a git dir, a missing
    target) gives None, and None means a distinct repository."""
    entry = folder / ".git"
    try:
        if not entry.is_file():
            return None
        line = read_head(entry, 4096).decode("utf-8", errors="replace").splitlines()[0]
        if not line.startswith("gitdir:"):
            return None
        admin = Path(os.path.abspath(folder / line[len("gitdir:"):].strip()))
        common = admin / read_head(admin / "commondir", 4096).decode("utf-8", errors="replace").strip()
        back = admin / read_head(admin / "gitdir", 4096).decode("utf-8", errors="replace").strip()
        if admin.parent.name != "worktrees" or not same_dir(admin.parent.parent, common):
            return None
        if not (common / "HEAD").is_file() or not same_dir(back, entry):
            return None
        return common
    except (OSError, IndexError, ValueError):
        return None


def common_dir_of(folder: Path) -> Path | None:
    """The common git dir of a repo folder: its .git directory, or that of a verified linked worktree."""
    entry = folder / ".git"
    try:
        return entry if entry.is_dir() else linked_common_dir(folder)
    except OSError:
        return None


def drop_same_repository(chain: list[Path]) -> list[Path]:
    """From repos nearest first, drop one that is the same repository (same common git dir, compared by identity)
    as a verified linked worktree nearer the target: the worktree's own context already covers it, and judging
    the target against the main checkout's patterns at its path below it (<main>/.claude/worktrees/<name>/...)
    would be wrong. Submodules, nested repos, superprojects and anything unverifiable stay."""
    kept: list[Path] = []
    linked: list[Path] = []  # common dirs of the linked worktrees kept so far
    for repo in chain:
        common = common_dir_of(repo)
        if common is not None and any(same_dir(common, known) for known in linked):
            continue
        kept.append(repo)
        if linked_common_dir(repo) is not None:
            linked.append(common)
    return kept


def repos_above(start: Path) -> list[Path]:
    """Every folder at or above `start` that is a repo, nearest first."""
    found, current = [], start
    while True:
        if is_repo(current):
            found.append(current)
        if current.parent == current:
            return found
        current = current.parent


def nearest_folder(path: Path) -> Path:
    current = path.parent
    while not current.is_dir() and current.parent != current:
        current = current.parent
    return current


def enclosing_repos(file_path: str) -> list[Path]:
    """Every repo that encloses the target, as resolved and as written (see the module docstring)."""
    resolved_start = nearest_folder(resolved(Path(file_path)))
    top = git(resolved_start, "rev-parse", "--show-toplevel")
    found: list[Path] = []
    for start in (resolved_start, nearest_folder(as_written(file_path))):
        chain = ([Path(top)] if top and start is resolved_start else []) + repos_above(start)
        found.extend(drop_same_repository(chain))
    return found


def is_config_file(file_path: str, ctx: Context) -> bool:
    """True when the target is this context's guardrails config (the root's own path or the one in use)."""
    if any(inside == [".claude", "guardrails.json"] for inside in placements(file_path, ctx.root)):
        return True
    return bool(ctx.path) and any(inside == [ctx.path.name] for inside in placements(file_path, ctx.path.parent))


def report(ctx: Context, error: ConfigError, code: int = 2) -> int:
    print(f"Guardrails: cannot use {ctx.shown}: {error}. Fix the file (editing it is always allowed), "
          "or tell the owner the guardrails are off.", file=sys.stderr)
    return code


def event_cwd(event: dict) -> str | None:
    cwd = event.get("cwd")
    if cwd is not None and not isinstance(cwd, str):
        raise EventError(f"cwd must be a string, got {cwd!r}")
    if cwd and "\x00" in cwd:
        raise EventError("cwd contains a NUL byte")
    return cwd


def pre(event: dict, session: Context) -> int:
    file_path = target_of(event, "file_path", "notebook_path")
    if not file_path:
        return 0
    contexts = [session]
    for root in enclosing_repos(file_path):
        if not any(same_dir(root, known.root) for known in contexts):
            contexts.append(Context(root, find_config(root), absolute=True))
    for ctx in contexts:
        try:
            if ctx is not session:
                ctx.load()
        except ConfigError as error:
            if is_config_file(file_path, ctx):
                continue
            return report(ctx, error)
        message = blocked_by(file_path, ctx)
        if message:
            print(message, file=sys.stderr)
            return 2
    return 0


def post(event: dict, ctx: Context) -> int:
    file_path = target_of(event, "file_path")
    if not file_path:
        return 0
    project = ctx.root
    rel = relatives(file_path, project)[0]
    for pattern, command in ctx.config.get("lint", {}).items():
        if not matches(rel, pattern):
            continue
        try:
            parts = shlex.split(command)
        except ValueError as error:
            parts, problem = [], str(error)
        else:
            problem = "it is empty"
        if not parts:
            print(f"Lint command for {pattern!r} cannot be run ({problem}): {command!r}", file=sys.stderr)
            return 2
        args = [part.replace("{file}", rel) for part in parts]
        # No shell: a file name can never inject a command. which() finds npx.cmd etc. on Windows.
        args[0] = shutil.which(args[0]) or args[0]
        try:
            result = subprocess.run(args, cwd=project, capture_output=True, encoding="utf-8", errors="replace")
        except FileNotFoundError:
            print(f"Lint command not found for {rel}: {command}", file=sys.stderr)
            return 2
        except OSError as error:
            print(f"Lint command could not run for {rel} ({error}): {command}", file=sys.stderr)
            return 2
        if result.returncode != 0:
            print(f"Lint failed for {rel} ({command}):\n{result.stdout}{result.stderr}".strip(), file=sys.stderr)
            return 2
    return 0


def record_written(record: Path) -> bool:
    """True when the record holds some text. Tolerates any encoding (PowerShell writes ANSI or UTF-16)."""
    try:
        text = record.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return False
    return bool("".join(ch for ch in text if ch not in "\ufeff\ufffd\x00").strip())


def review_gate(ctx: Context) -> int:
    config, root = ctx.config, ctx.root
    if "review_gate" not in config:
        return 0
    base = config["review_gate"].get("base", "main")  # validated: an object, base a non-empty string
    head = git(root, "rev-parse", "HEAD")
    if not head:
        return 0
    if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") is None:
        print(f"Review gate: base '{base}' is not a commit here. Set review_gate.base in {ctx.shown} "
              "to the default branch (for example main, master or origin/main).", file=sys.stderr)
        return 2
    ahead = git(root, "rev-list", "--count", f"{base}..HEAD")
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not ahead or ahead == "0" or not common:
        return 0
    record = Path(common) / "kit-reviews" / f"{head}.md"
    if record.is_file() and record_written(record):
        return 0
    print(f"Review gate: HEAD {head} has commits not on '{base}' and no review record at {record.as_posix()}. "
          "Before ending: send this commit to kit:adversarial-reviewer, check its findings against the real files, "
          "then write the record (reviewer, commit, verdict, findings and what was done) as kit:orchestrate describes. "
          "If the owner waived review, write the record with 'waived by owner:' and their reason.", file=sys.stderr)
    return 2


VIETNAMESE_ONLY = set("ăâđêôơưẠạẢảÃãẤấẦầẨẩẪẫẬậẮắẰằẲẳẴẵẶặẸẹẺẻẼẽẾếỀềỂểỄễỆệỈỉỊịỌọỎỏỐốỒồỔổỖỗỘộỚớỜờỞởỠỡỢợỤụỦủỨứỪừỬửỮữỰựỲỳỴỵỶỷỸỹĂÂĐÊÔƠƯ")
# One Vietnamese syllable without its marks (tones and ă â ê ô ơ ư folded to a e o u, đ to d): an optional onset, a
# nucleus of one to three vowels, an optional coda. ch and nh end only after a, e, i or y. f, j, w and z are in no
# Vietnamese syllable, so a word with one is foreign, and so is one with a cluster or coda such as "st", "ml" or "nd".
SYLLABLE = re.compile(r"(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnprstvx])?"
                      r"(?:[aeiouy]{0,2}[aeiy](?:ch|nh)|[aeiouy]{1,3}(?:ng|[cmnpt])?)")
MARKS = re.compile(r"[\u0300-\u036f]")
FENCE = re.compile(r"^\s*(```|~~~)")
LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
TAG = re.compile(r"</?[A-Za-z][\w-]*(?:\s[^<>\n]*)?/?>")


class Paragraph(NamedTuple):
    text: str
    broken: bool  # a blank line or a left-out block came before it


class Run(NamedTuple):
    """One lint run: a tool on a text. `lexical` limits slop-guard to LEXICAL_RULES; `label` heads its hits in the block message."""
    tool: str  # "vi" (scan.py) or "en" (slop-guard)
    text: str
    lexical: bool
    label: str


def word_count(paragraphs: list[Paragraph]) -> int:
    return sum(len(re.findall(r"\w+", paragraph.text)) for paragraph in paragraphs)


def split_paragraphs(text: str) -> list[Paragraph]:
    """The reply's paragraphs minus what kit:prose-lint leaves out: fenced code, tables, headings, quotes, inline
    code, URLs, HTML tags and the markers of list items, each with whether a blank line or a left-out block comes
    before it. Every list item starts a paragraph; a blank line ends one, except before an indented line that
    continues a list item.

    Leading labels ("Tóm lại:", "Here's the kicker:") stay: many are the very tells the lint looks for, and stripping
    them passed replies that fail on their raw text. Indented blocks stay too: a chat reply writes code in fences,
    and a four-space indent is far more often the continuation of a list item."""
    paragraphs: list[tuple[list[str], bool]] = []
    current: list[str] | None = None
    in_item = gap = False
    fence: str | None = None
    for line in text.splitlines():
        marker = FENCE.match(line)
        if fence is not None:
            if marker and marker.group(1) == fence:
                fence = None
            continue
        if marker or line.lstrip().startswith(("|", "#", ">")):
            fence = marker.group(1) if marker else None
            continue  # dropped, not a break: a fence inside a paragraph must not split it (slop-guard scores lengths)
        if not line.strip():
            gap = True
            continue
        if LIST_MARKER.match(line):
            current, in_item = [LIST_MARKER.sub("", line).rstrip()], True
            paragraphs.append((current, gap))
        elif current is not None and (not gap or (in_item and line[:1].isspace())):
            current.append(line.rstrip())
        else:
            current, in_item = [line.rstrip()], False
            paragraphs.append((current, gap))
        gap = False
    cleaned = []
    dropped = False
    for lines, broken in paragraphs:
        prose = re.sub(r"`[^`\n]*`", " ", "\n".join(lines))
        prose = TAG.sub(" ", re.sub(r"https?://\S+", " ", prose))
        if prose.strip():
            cleaned.append(Paragraph(unicodedata.normalize("NFC", prose), broken or dropped))
        dropped = not prose.strip()
    return cleaned


def join_paragraphs(paragraphs: list[Paragraph]) -> str:
    """Rebuild text from split_paragraphs: a blank line where the reply had a break, a newline between adjacent list
    items or lines (slop-guard scores paragraph lengths, and each list item as its own paragraph read as too uniform)."""
    return "".join(("\n\n" if broken else "\n") * (i > 0) + prose for i, (prose, broken) in enumerate(paragraphs))


def free_paragraphs(text: str) -> list[str]:
    return [paragraph.text for paragraph in split_paragraphs(text)]


def free_prose(text: str) -> str:
    return join_paragraphs(split_paragraphs(text))


def foreign_words(text: str) -> list[str]:
    """The whole-word tokens of `text` (split on Unicode \\w, so "toàn" is never cut at its accent) that cannot be a
    Vietnamese syllable, lowercased. Tokens with a digit or underscore, and words in other scripts, are skipped. A
    toneless syllable-shaped English word ("the", "to") passes as Vietnamese; the many that do not decide the reply.
    French or Spanish text reads as English here: the check says "not Vietnamese", not "English"."""
    found = []
    for word in re.findall(r"\w+", text.lower()):
        bare = MARKS.sub("", unicodedata.normalize("NFD", word.replace("đ", "d")))
        if bare.isascii() and bare.isalpha() and not SYLLABLE.fullmatch(bare):
            found.append(word)
    return found


def has_vietnamese(prose: str) -> bool:
    """Whether at least 3% of the letters are Vietnamese-only (ă â đ ê ô ơ ư and tone marks on vowels)."""
    letters = [ch for ch in prose if ch.isalpha()]
    return bool(letters) and sum(ch in VIETNAMESE_ONLY for ch in letters) * 100 >= len(letters) * 3


def language_of(paragraph: str) -> str:
    """"vi", "en" or "other": a guess, used only to add a run of scan.py on the Vietnamese paragraphs alone, never to
    take text away from a tool. No word count separates an English paragraph naming four Vietnamese people (35% of
    its words have a Vietnamese-only letter) from a Vietnamese one quoting an English error (36%), so routing each
    paragraph to one tool let slop through both ways (review of f72c25f)."""
    vietnamese = sum(any(ch in VIETNAMESE_ONLY for ch in word) for word in re.findall(r"\w+", paragraph))
    english = len(foreign_words(paragraph))
    if vietnamese and vietnamese >= english:
        return "vi"
    return "en" if english else "other"


def prose_failure(what: str, fix: str) -> int:
    print(f"Prose lint: {what}. {fix}", file=sys.stderr)
    return 2


def kill_tree(process: subprocess.Popen) -> None:
    """Stop the process and everything it started (a launcher such as uvx.bat keeps its child running)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, timeout=10)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        process.kill()
    except OSError:
        pass


def run_prose_tool(args: list[str], text: str, deadline: float, timeout: int, ctx: Context,
                   rules: list[tuple[str, dict]] | None = None) -> tuple[int, str] | int:
    """Run a lint tool on `text` (a UTF-8 temp file, last argument) until `deadline` (time.monotonic), which every
    tool of one Stop shares: timeout_s is the budget for the whole gate. (exit code, output), or 2 after reporting.

    The tool gets its own process group and its output goes to a file, not a pipe: on a timeout the whole tree is
    killed and nothing waits on a pipe that a surviving grandchild still holds open.

    `rules` (slop-guard only) become a JSONL rule configuration in the temp folder, passed with -c."""
    off = f"Fix that, or remove prose_lint from {ctx.shown} to turn the gate off"
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    folder = Path(tempfile.mkdtemp(prefix="kit-prose-"))
    try:
        target = folder / "reply.txt"
        target.write_text(text, encoding="utf-8", newline="\n")
        log = folder / "output.txt"
        if rules is not None:
            config = folder / "rules.jsonl"
            config.write_text("".join(json.dumps({"config": values, "rule_type": f"slop_guard.rules.{name}"}) + "\n"
                                      for name, values in rules), encoding="utf-8", newline="\n")
            args = [*args, "-c", str(config)]
        group = ({"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if os.name == "nt"
                 else {"start_new_session": True})
        with log.open("wb") as sink:
            try:
                process = subprocess.Popen([*args, str(target)], stdin=subprocess.DEVNULL, stdout=sink,
                                           stderr=subprocess.STDOUT, env=env, cwd=ctx.root, **group)
            except OSError as error:
                return prose_failure(f"cannot start {args[0]} ({error})", off)
            try:
                process.wait(timeout=max(deadline - time.monotonic(), 0.01))
            except subprocess.TimeoutExpired:
                kill_tree(process)
                return prose_failure(f"the lint tools did not finish in timeout_s ({timeout} s for all of them; a first "
                                     "uvx run downloads slop-guard)",
                                     f"Raise prose_lint.timeout_s (at most 110), or run the command once by hand. {off}")
        output = log.read_bytes().decode("utf-8", errors="replace").strip()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if process.returncode == 1 and not re.search(r"\d+/100", output):
        return prose_failure(f"the lint tool exited 1 without a score (a crash, or a lexical rule slop-guard no longer has): {output[-600:]}", off)  # a score below the threshold prints one
    if process.returncode not in (0, 1):
        return prose_failure(f"the lint tool failed (exit {process.returncode}): {output[:600]}", off)
    return process.returncode, output


def prose_gate(ctx: Context, event: dict) -> int:
    if "prose_lint" not in ctx.config:
        return 0
    if event.get("hook_event_name") == "SubagentStop" or "agent_id" in event:
        return 0  # agent-facing text is not linted
    settings = {**PROSE_DEFAULTS, **ctx.config["prose_lint"]}
    message = event.get("last_assistant_message")
    if not isinstance(message, str):
        return prose_failure(f"the Stop event has no last_assistant_message text (got {type(message).__name__}); the "
                             "prose gate needs a Claude Code version that sends it",
                             f"Update Claude Code, or remove prose_lint from {ctx.shown} to turn the gate off")
    paragraphs = split_paragraphs(message)
    if word_count(paragraphs) < settings["min_words"]:
        return 0
    # slop-guard lints the whole reply, whatever its language, so no guess takes text away from it; on a reply with
    # Vietnamese it runs only its lexical rules, and then also with all its rules on the paragraphs that read as
    # English, alone (a few Vietnamese names in an English reply must not switch its structural rules off). scan.py
    # lints the whole reply when it has Vietnamese, and, on every reply, the Vietnamese paragraphs alone, so an
    # English paragraph cannot dilute their score; runs only add blocks.
    # A fence with no blank line around it still joins the paragraphs on both sides into one, and that one is not alone.
    prose = join_paragraphs(paragraphs)
    vietnamese_in_it = has_vietnamese(prose)
    votes: dict[str, list[Paragraph]] = {"vi": [], "en": []}
    previous = None
    for paragraph in paragraphs:
        voted = language_of(paragraph.text)
        if voted in votes:
            votes[voted].append(Paragraph(paragraph.text, paragraph.broken or previous != voted))
        previous = voted
    vietnamese, english = votes["vi"], votes["en"]
    runs: list[Run] = []
    if vietnamese_in_it:
        runs.append(Run("vi", prose, False, "scan.py on the whole reply"))
    if vietnamese and (len(vietnamese) < len(paragraphs) or not vietnamese_in_it):
        runs.append(Run("vi", join_paragraphs(vietnamese), False, "scan.py on the Vietnamese paragraphs alone"))
    runs.append(Run("en", prose, vietnamese_in_it, "slop-guard, lexical rules only, on the whole reply" if vietnamese_in_it
                    else "slop-guard on the whole reply"))
    if vietnamese_in_it and english and word_count(english) >= settings["min_words"]:
        runs.append(Run("en", join_paragraphs(english), False, "slop-guard on the English paragraphs alone"))
    deadline = time.monotonic() + settings["timeout_s"]
    failures = []
    for run in runs:
        rules = None
        if run.tool == "vi":
            scan = ctx.config["prose_lint"].get("scan")
            where = Path(scan) if scan else None
            if where is not None and not where.is_absolute():
                where = ctx.root / where
            if where is None or not where.is_file():
                return prose_failure(f"cannot find the Vietnamese lint script ({scan!r}) for a reply that has Vietnamese in it",
                                     f"Set prose_lint.scan in {ctx.shown} to the absolute path of kit:viet-nhu-nguoi's "
                                     "scripts/scan.py (the 'Base directory for this skill' shown when that skill loads, "
                                     "plus /scripts/scan.py), or remove prose_lint to turn the gate off")
            args = [sys.executable, "-I", str(where), "--max", str(settings["vi_max"])]
        else:
            uvx = shutil.which("uvx")
            if not uvx:
                return prose_failure("uvx is not on PATH, and slop-guard runs through it",
                                     f"Install uv (https://docs.astral.sh/uv/), or remove prose_lint from {ctx.shown} to turn the gate off")
            args = [uvx, "--from", SLOP_GUARD, "sg", "-v", "-t", str(settings["en_min"])]
            rules = LEXICAL_RULES if run.lexical else None
        outcome = run_prose_tool(args, run.text, deadline, settings["timeout_s"], ctx, rules)
        if isinstance(outcome, int):
            return outcome
        code, output = outcome
        if code != 0:
            failures.append(f"[{run.label}]\n{output}")
    if not failures:
        return 0
    print("Prose lint (kit:prose-lint) failed on your last reply:\n" + "\n".join(failures) + "\n"
          "Rewrite the reply: fix what each hit flags without changing a fact, number, quotation or name. If a required "
          "term or a quotation causes a hit, keep it and say so in the next message, naming the hit, the reason and the "
          "score. That next message is not linted again.", file=sys.stderr)
    return 2


def stop(ctx: Context, event: dict) -> int:
    return review_gate(ctx) or prose_gate(ctx, event)


USAGE_LOG = "kit-usage.jsonl"


def usage_log_path(root: Path) -> Path | None:
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common) / USAGE_LOG if common else None


LOCK_WAIT_S = 2.0


def locked_append(log: Path, data: bytes) -> None:
    """Append data with one write while holding an exclusive lock on a sibling file, so records of parallel calls
    neither interleave nor tear (a plain append is not atomic across processes on Windows). A lock not taken within
    LOCK_WAIT_S raises TimeoutError."""
    with log.with_suffix(".lock").open("a+b") as lock:
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"could not lock {log.with_suffix('.lock').name} within {LOCK_WAIT_S:g} s") from None
                time.sleep(0.01)
        try:
            with log.open("ab", buffering=0) as handle:
                handle.write(data)
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def usage(argv_event: bytes) -> int:
    """Append one record for a Skill or Agent call. Never exit 2, whatever goes wrong (bad event, bad config, failed
    write): the log is a convenience and must not stop the call."""
    try:
        event = json.loads(argv_event.decode("utf-8") or "{}")
        if not isinstance(event, dict):
            raise ValueError("expected a JSON object")
        cwd = event_cwd(event)
        root = find_root(Path(cwd or "."))
        ctx = Context(root, find_config(root))
        try:
            ctx.load()
        except ConfigError as error:
            return report(ctx, error, code=1)
        if not ctx.config.get("usage_log"):
            return 0
        tool = event.get("tool_name")
        if not isinstance(tool, str):
            raise EventError(f"tool_name must be a string, got {tool!r}")
        tool_input = event.get("tool_input")
        tool_input = tool_input if isinstance(tool_input, dict) else {}
        name = tool_input.get("skill" if tool == "Skill" else "subagent_type")
        record = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tool": tool,
                  "name": name if isinstance(name, str) else None, "session_id": event.get("session_id")}
        if isinstance(event.get("agent_id"), str):
            record["agent_id"] = event["agent_id"]
        log = usage_log_path(root)
        if log is None:
            raise OSError(f"{root} is not in a git repository, so there is no place for {USAGE_LOG}")
        # ASCII only: U+2028, U+0085 and lone surrogates stay escapes, so a line is always one line to any reader.
        locked_append(log, (json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii"))
        return 0
    except Exception as error:  # noqa: BLE001 - visible but non-blocking, whatever went wrong
        print(f"Guardrails usage log: not written ({type(error).__name__}: {str(error)[:200]})", file=sys.stderr)
        return 1


def usage_report(args: list[str]) -> int:
    since = None
    if args:
        if len(args) != 2 or args[0] != "--since" or not re.fullmatch(r"\d{4}-\d\d-\d\d", args[1]):
            print("usage: guard.py usage-report [--since YYYY-MM-DD]", file=sys.stderr)
            return 1
        since = args[1]
    log = usage_log_path(find_root(Path(".")))
    if log is None:
        print("usage-report: not in a git repository, so there is no log.", file=sys.stderr)
        return 1
    if not log.is_file():
        print(f"No usage log yet ({log.as_posix()}); set \"usage_log\": true in .claude/guardrails.json to start one.")
        return 0
    counts: dict[tuple[str, str], int] = {}
    for number, line in enumerate(log.read_bytes().decode("utf-8-sig", errors="replace").split("\n"), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            ts, tool, name = record["ts"], record["tool"], record["name"]
            if not isinstance(ts, str) or not isinstance(tool, str) or not (name is None or isinstance(name, str)):
                raise ValueError("ts and tool must be strings, name a string or null")
        except (ValueError, KeyError, TypeError) as error:
            print(f"usage-report: {log.as_posix()} line {number} is not a usage record ({error})", file=sys.stderr)
            return 1
        if since is None or ts[:10] >= since:
            key = (tool, name if name is not None else "(none)")
            counts[key] = counts.get(key, 0) + 1
    for (tool, name), count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        print(f"{count}\t{tool}\t{name}")
    return 0


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "usage-report":
        return usage_report(argv[2:])
    if mode == "usage":
        try:
            data = sys.stdin.buffer.read()
        except Exception as error:  # noqa: BLE001 - a closed stdin (None) or a failed read: usage never exits 2
            print(f"Guardrails usage log: cannot read the event ({type(error).__name__}); not written.", file=sys.stderr)
            return 1
        return usage(data)
    if mode not in ("pre", "post", "stop"):
        print(f"usage: guard.py pre|post|stop|usage|usage-report (got {mode!r})", file=sys.stderr)
        return 1
    try:
        # Claude Code sends UTF-8; sys.stdin would decode with the locale (cp1252 on Windows) and garble
        # every non-ASCII path, so a protected "dữ-liệu/**" never matched. A non-UTF-8 event is reported.
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        if not isinstance(event, dict):
            raise ValueError("expected a JSON object")
    except (ValueError, RecursionError) as error:
        print(f"Guardrails: cannot read the hook event ({error}); protection did not run.", file=sys.stderr)
        return 2
    if mode == "stop" and event.get("stop_hook_active"):
        return 0
    try:
        cwd = event_cwd(event)
        file_path = target_of(event, "file_path", "notebook_path") if mode != "stop" else None
        if mode != "stop" and not file_path:
            keys = sorted(str(key)[:40] for key in event)[:20]
            raise EventError(f"it names no file (no tool_input.file_path or tool_input.notebook_path; top-level "
                             f"keys {keys}). This hook reads Claude Code's event format and is wired only to "
                             "file-editing tools, so an event without a file comes from another tool or a "
                             "changed format; it is blocked rather than let through")
    except EventError as error:
        print(f"Guardrails: malformed hook event ({error}); protection did not run.", file=sys.stderr)
        return 2
    try:
        root = find_root(Path(cwd or "."))
        ctx = Context(root, find_config(root))
        try:
            ctx.load()
        except ConfigError as error:
            if mode == "pre" and file_path and is_config_file(file_path, ctx):
                ctx.config = {}
            else:
                return report(ctx, error)
        if mode == "pre":
            return pre(event, ctx)
        if mode == "post":
            return post(event, ctx)
        return stop(ctx, event)
    except EventError as error:
        print(f"Guardrails: malformed hook event ({error}); protection did not run.", file=sys.stderr)
        return 2
    except OSError as error:  # a device name, a pipe or a path the OS refuses to inspect: cannot judge, so block
        print(f"Guardrails: cannot inspect a path in the hook event ({error}); protection did not run.", file=sys.stderr)
        return 2


def run(argv: list[str]) -> int:
    """Entry point: an exception main() did not foresee blocks (exit 2), because exit 1 lets the tool call through.
    Tests call main() directly so such an exception still shows up as a failure there."""
    try:
        return main(argv)
    except Exception as error:  # noqa: BLE001 - fail closed on anything unforeseen
        print(f"Guardrails: internal error ({type(error).__name__}: {error}); protection did not run, so this "
              "call is blocked. Report it to the owner.", file=sys.stderr)
        return 2


def configure_streams() -> None:
    """Messages name paths; in a Windows locale (cp1252) printing a non-ASCII name would raise, and usage-report
    prints names from the log. A closed stream is None, and anything else that cannot be reconfigured is left as it
    is: this runs before run()'s fail-closed wrapper, so it must never raise."""
    for stream in (sys.stderr, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - None (closed fd) or a stream without reconfigure
            pass


if __name__ == "__main__":
    configure_streams()
    sys.exit(run(sys.argv))
