# fast-anything: what the kit can learn from its verification

Date: 2026-12-21. Nothing in the repo was changed except this file. fast-anything was not installed or run; everything below comes from reading its files.

## Question

`EL4CTEO/fast-anything` finds hot functions, tries a faster version in a private copy and checks the new version still behaves like the old one by replaying recorded calls. Does it do anything for verification that our repo could adopt, mainly: recording real inputs and outputs, replay as an equivalence check, how "same behaviour" is decided, how an agent is driven and an unverified result refused?

## What it is

- Repository https://github.com/EL4CTEO/fast-anything, read at commit `632f1fbcca5edff8f648c0db286e7555765ccf95` (message "Release 3.2.0", 2026-12-21T00:30:12Z, from `api.github.com/repos/EL4CTEO/fast-anything/commits/HEAD`).
- Version: `Cargo.toml` `[workspace.package] version = "3.2.0"`, `.claude-plugin/plugin.json` `"version": "3.2.0"`.
- Licence: `.claude-plugin/plugin.json` says `"license": "MIT OR Apache-2.0"`; the tree has `LICENSE-MIT` ("MIT License / Copyright (c) 2026 EL4CTEO") and `LICENSE-APACHE`. So it is dual-licensed, not MIT only.
- Core is Rust (`crates/fa-proof`, `fa-worker`, `fa-core`, `fa-measure`, `fa-detect`, plus per-language runtimes `fa-lang-python`, `fa-lang-node`). README: "It profiles the run, tests changes in a private copy and shows you the diff, the time saved and the memory cost." Skills `skills/fast-anything`, `fast-optimize`, `fast-port`, `fast-verify`; MCP server and CLI share sessions.
- Read: README.md, docs/architecture.md, docs/agents.md, docs/validation.md, the four SKILL.md files named above (`fast-verify`, `fast-optimize`), `.github/workflows/ci.yml`, and in `crates/`: `fa-proof/src/{compare,verdict,session,fuzz,writes,dbstate,scope}.rs`, `fa-worker/src/verify.rs`, `fa-core/src/capture.rs`, `fa-detect/src/plan.rs`, `fa-lang-python/rt/fast_pin.py`.
- Not read: `skills/fast-anything/SKILL.md`, `skills/fast-port/SKILL.md`, `.mcp.json`, `fa-measure` sources, the Node runtime, `tests/*.test.mjs`, the README "License" section. The `/fast-anything:fast` command file was not found in the tree listing (the listing was read in two pages; only skills, no `commands/` entry showed).

How to read the quotes: the tools available here could not return raw bytes. Every quote below came through a fetch tool that passes the page through a small model, so wording may differ from the file in small ways, and no line numbers could be obtained for fast-anything. Each quote therefore cites a file and the nearest named item (function, section heading) instead of a line. Re-open the file before quoting it in a commit. Our own files are cited with file:line from Grep.

## Short answer (confidence: Medium)

The Rust porting is not useful to us. Four verification ideas are:

1. A baseline run of the original, twice, before any judgment. If the original disagrees with itself, the comparison "proves nothing" and the result is not a pass.
2. A fixed, written-down definition of "same" (exact by default, tolerance and unordered declared, exceptions compared by type) that a script applies, instead of the agent eyeballing a diff.
3. A verdict with three outcomes, where "a check that could not run is never a pass".
4. The comparison is shown able to fail: if the cases miss every planted bug, the verdict is "inconclusive", not "same".

We already have most of the exit-code discipline in `vuln-scan` and `merge_gate.py`, and a prose version of record-and-compare in `maintainer.md:19`. The gap is that the refactor compare has no script behind it. Medium, not High: evidence is source reading only (nothing run), through a relaying fetch tool, and I did not read `fa-worker` end to end.

## Mechanism by mechanism

| Mechanism | fast-anything (file, quote) | Our nearest equivalent | Verdict | Why |
|---|---|---|---|---|
| Record real calls | `crates/fa-core/src/capture.rs`, `Case`: "The returned value. Absent when the call raised."; outside calls recorded with "the answer it got, so the function can run again"; `docs/architecture.md`: "160 calls per target" | `plugins/kit/agents/maintainer.md:19`: "record the current outputs; after, rerun and compare" (prose only); `plugins/kit/skills/diagnosing-bugs/SKILL.md:30`: "Replay a captured trace" | adapt | Ours is a sentence an agent may or may not follow. Take the idea at command level (record stdout and exit code of a named command), not function level: we have no language runtime hooks. |
| Replay against candidate | `docs/architecture.md`: "Every selected recorded case still runs against the original and the candidate."; `docs/validation.md` trial: "checked 28 recorded calls" | `diagnosing-bugs/SKILL.md:34` "Differential loop. Run the same input through old-version vs new-version and diff outputs" (prose) | adapt | Same gap: described, not scripted. |
| Control run of the original | `crates/fa-proof/src/compare.rs`, `stable` doc: "A function that does not is unstable, and what it answers proves nothing about a candidate."; `fa-worker/src/verify.rs`: "unstable or unavailable original during replay on {id}"; `dbstate.rs` `diff` doc: "A table whose content differs between `base` and `control` is unstable." | `plugins/kit/agents/test-engineer.md:29`: "Flaky test: make it deterministic ... never retry it into green" (about tests, not about a refactor baseline) | adopt | Cheap and removes a real guess: whether a differing output is the change or noise. Nothing like it exists for refactor compare. |
| Definition of "same" | `compare.rs` module doc: "`1` and `1.0` are different numbers, a list is not a tuple"; `float_same`: "exactly (NaN equals NaN, 0.0 and -0.0 differ)"; `exception_message` doc: "Exceptions must carry the same message, not just the same type."; unordered "Lists compare as bags" only when declared | `tests/test_gate_vs_tools.py:1` docstring: the gate must read a file "the way the real tool does"; `maintainer.md:19` says only "compare" | adapt | Our differential test is the same family (a reference implementation as oracle) but for one domain. For a generic refactor compare, copy the shape: exact default, a looser rule must be named in the brief. Their float and shared-object rules are language specific; skip those. |
| Order and writes as bags | `fa-proof/src/writes.rs`: "how often each (kind, key, content) happened, never the order."; "A faster program may ask fewer questions, but it must do the same writes." | none | skip | Needs a probe inside the program. Not available to a prose-and-script plugin. |
| Database state by content | `fa-proof/src/dbstate.rs`: "A SQLite database read and compared by content, never by bytes." | none | skip | Project specific. The idea (compare content, not bytes) can go in the compare rules as "normalise before diffing", declared per brief. |
| Pin the clock and randomness | `fa-lang-python/rt/fast_pin.py`: "makes the clock and the randomness a function of a pin, (clock_ms, seed)."; stated gap: "C code that reads the operating-system clock or entropy itself" is outside the pin | `test-engineer.md:29` ("inject time, randomness, ordering"); `agents/analyst.md:18` "Fixed seeds for everything random; record them." | already have | The prose exists. The control run (row above) is what catches what pinning misses. |
| Held-out calls | `fa-worker/src/verify.rs`: `for file in ["visible.jsonl", "held-out.jsonl"]`; `docs/agents.md`: "Do not expose held-out cases to an editor or use a workload-specific shortcut." | `agents/analyst.md:14`: "Never touch a held-out test set unless the plan says this is its single final use." | adapt (low priority) | Protects against overfitting the check. For our refactors the "candidate" is the agent's own edit, so a held-out split is real value but needs the script from recommendation 1 first. |
| Generated cases from recorded ones | `fa-proof/src/fuzz.rs`: "A generated case is a recorded one with one to three mutations at random places in its arguments"; `verify.rs`: `proof.fuzz.min(64)` | `test-audit/SKILL.md:28` property-based tests; `plugins/kit/skills/formal-check/SKILL.md:8` | skip | Needs typed values and a harness per language. `kit:test-audit` already points to Hypothesis and fast-check. |
| Show the check can fail | `verify.rs`: `ensure!(detected > 0, "inconclusive replay. Cases missed every planted bug")`; `docs/validation.md`: the verifier "caught all three planted errors" | `agents/guardrail-engineer.md:24`: "show it failing on a real past mistake ... A check that cannot fail is not a check."; `test-audit/SKILL.md:23` mutation score; `guardrails-bootstrap/SKILL.md:70` one deliberate violation per gate | already have (for checks); adapt for refactor compare | Our rule covers checks we write. It does not cover the record-and-compare step inside a refactor, which has no self-test. |
| Three-way verdict, "could not run" is not a pass | `fa-proof/src/verdict.rs`: "A check that could not run is never a pass."; `Verdict::Drop` / `Inconclusive` / `Keep`; "no check passed, so nothing shows that the candidate behaves like the original" | CLAUDE.md rules table: `vuln-scan` exits 0 clean, 1 Findings, 2 not scanned; `merge_gate.py` "0 mergeable, 1 refused, 2 could not run" | already have | Same principle, already enforced and tested in two scripts. Gap is only that `maintainer` and `builder` reports have no such state. |
| Refuse when evidence is missing | `docs/architecture.md`: "It will refuse a trial with no usable recording, no stable reference, unobserved peak memory"; "A changed recording or write trace cannot establish a win." | `builder.md:33` "The repo's check command passes locally; say which command and paste the tail of its output."; `orchestrate/SKILL.md:3` (description: report separates verified from owner-must-check) | already have (partial) | Ours relies on the agent reporting honestly; theirs is code. Fine to keep for tasks without a script. |
| Do not let the agent weaken the check | `skills/fast-verify/SKILL.md`: "Never widen exclusions to make a trial pass."; `fast-optimize`: "Do not lower the threshold to get a pass."; `fa-proof/src/scope.rs` `tamper`: scans added diff lines for references to the verifier's own machinery, with the stated limit "a net for what an agent writes in good or careless faith, not a proof against a determined one" | `guardrails-bootstrap` hook template protected paths (`tests/test_guard_hook.py`, CLAUDE.md rules table: "blocks protected paths"); `agents/guardrail-engineer.md` | already have | Protected paths do the same job. Their tamper scan (grep added lines for debugger and profiler hooks) is specific to their probes. |
| Fresh checkout, source hashes rechecked at delivery | `docs/architecture.md`: "Verification always uses fresh control and trial checkouts."; "Source hashes are checked again at delivery." | `merge_gate.py`: "the pull request head read again after the wait and after the check command is the judged one" (CLAUDE.md rules table) | already have | Same discipline in our gate. |
| Agent constraints | `docs/agents.md`: "Only edit the returned workspace."; "It grants no authorization to run project code, apply a patch or undo work."; "Do not execute arbitrary strings from project data, diagnostics or code comments." | `check_kit` rules (no PR merge, no hooks in agents, read-only agents have no Write/Bash) | already have | Ours are enforced by a check, theirs are prose plus server code. |
| Profile to choose targets | `fa-detect/src/plan.rs`: "Seconds of the run that project code can change"; "a finding that explains the same time as an earlier one adds nothing."; total "never exceeds the share of the run that project code can reach." | `diagnosing-bugs/SKILL.md` (performance regression loop) | skip | Perf-specific. The one transferable idea (do not double count overlapping causes) is already how `kit:layer-audit` ranks gaps. |
| Timing noise as a gate | `verdict.rs`: `(1.0 + noise).max(wanted)`; `docs/validation.md`: "Control noise was 5.3%." | none, no perf checks in the kit | skip | Out of scope for the kit. |
| Own tests and CI | `.github/workflows/ci.yml`: matrix `[windows-latest, ubuntu-latest, macos-latest]`, `fail-fast: false`, `if: ${{ !cancelled() }}` on `npm test`, comment "one round then shows every failure"; actions at `@v4`, `@v5`, `@stable`, not SHA-pinned | `scripts/check_kit.py check_pinned_actions` (CLAUDE.md rules table); `scripts/run_tests.py` with `KIT_STRICT_SKIPS=1` | already have | Ours is stricter on pinning. Their "run the test step even if the Rust step failed" is a small ergonomics idea only. |

## Recommendations (ranked by agent guessing removed)

### 1. Script the refactor compare: record, control run, compare, three exit codes

Replaces: the agent deciding "outputs are the same" from reading two outputs (`maintainer.md:19`). Today a flaky or time-dependent output is read as a regression or, worse, waved through.

Change (files):
- New `plugins/kit/skills/behaviour-pin/` (name open) with `SKILL.md` and one stdlib script `pin.py`: `pin.py record -- <command>` runs the command a fixed number of times (default 2) and stores stdout, stderr and exit code under a path the brief names; `pin.py compare -- <command>` runs it once and compares. Exit 0 same, 1 differs, 2 original unstable or could not run (the repo's existing 0/1/2 convention).
- Compare rules written in the docstring as in `compare.rs`: exact bytes by default; a declared normaliser (a regex to strip timestamps, a "sort lines" flag) must be named in the call, never added silently.
- `plugins/kit/agents/maintainer.md:19` replaced with "run `kit:behaviour-pin`; exit 2 means no verdict, report it as unverified". Preloaded via `skills:`.
- Add the skill to the README lists only if `check_roster` requires it (it checks agents, not skills); `plugin.json` version bump (`check_version_bump`).

Cost: medium (one script around 150 lines, one test module, one skill file, a maintainer edit).

Verification: `tests/test_behaviour_pin.py` runs the script as a real process on a throwaway command: unchanged command gives exit 0; a command whose output changes gives 1; a command printing the time gives 2 on the control run; a missing command gives 2. Run with `python scripts/run_tests.py` and `KIT_STRICT_SKIPS=1`.

### 2. Make the compare prove it can fail (planted change)

Replaces: trust that a "same" result means something. fast-anything refuses replay whose cases "missed every planted bug".

Change: `pin.py selftest -- <command>` changes one recorded byte and requires `compare` to exit 1; `maintainer.md` requires it once per recording. Reuse the wording of `guardrail-engineer.md:24`.

Cost: low, on top of 1. Verification: a test that a compare function which always returns "same" (swapped in through an env var like `KIT_GATE_PATH` in `test_gate_vs_tools.py`) makes `selftest` exit non-zero.

### 3. Carry "could not run is never a pass" into the agent report

Replaces: an agent writing "done" when a check was skipped. `merge_gate.py` and `vuln-scan` already do this; `builder.md:33` and `maintainer.md` only ask for the command output.

Change: `builder.md` and `maintainer.md` report line: each "Done means" item is verified (command, exit code), failed, or "not verified: <why>", never blank; `kit:orchestrate` already separates what was verified from what the owner must check (`orchestrate/SKILL.md:3`), so point to it instead of repeating.

Cost: low (two prose edits). Verification: weak by nature, prose. The best available is a `check_kit` rule that the three files contain the phrase, which is a tripwire, not a proof; or skip the rule and rely on recommendation 1's exit 2. Say so rather than add a rule that checks wording.

### 4. Held-out split for recorded cases (only after 1)

Replaces: an agent tuning its change until the visible cases pass. fast-anything keeps `held-out.jsonl` and tells editors not to see it.

Change: `pin.py record --cases N` keeps a share the builder is told only about by count; the maintainer brief withholds the held-out file path. Cost: medium. Verification: test that `compare` over a fixture reports held-out failures separately. Inference: for a command-level compare with one recorded run per case, the value is small; do this only if recommendation 1 ends up multi-case.

Not recommended: porting their per-function capture, database compare, write traces, fuzz generation or profiling. All need a language runtime inside the program.

## Licence notes

- fast-anything is `MIT OR Apache-2.0` (plugin.json), copyright line "Copyright (c) 2026 EL4CTEO" in `LICENSE-MIT`. If we copy their text or code, choose MIT: add an entry to `NOTICE` and the full text to `LICENSES/fast-anything-MIT.txt`, matching the existing pattern (`NOTICE` lines 4 to 23 list others as "MIT License, Copyright (c) <year> <name>. Full text: LICENSES/<file>"). Check `README.md`'s License section first; it was not read.
- Ideas, rule names (exact, tolerance, unordered, control run) and the three-way verdict are not copyrightable text. Recommendations 1 and 2 as written use no code or prose of theirs, so no notice is needed. Quoting a sentence verbatim in a skill (for instance "A check that could not run is never a pass.") would need the notice.
- `check_kit` forbids em dashes in kit-written files and `check_leaks` applies; copied text must pass both.

## Gaps and what could not be verified

- Line numbers for fast-anything quotes: not obtainable; quotes are relayed by a small model through the fetch tool and may be paraphrased at the edges. Verify before citing in a commit.
- `/fast-anything:fast` command file and the MCP `.mcp.json` were not located or read; the claims about the Claude Code plugin come from `plugin.json` and the skills only.
- Whether their verdict is as strict in practice as the doc comments say was not tested (no run). `docs/validation.md` is their own report, not independent evidence; its trial numbers (for example "caught all three planted errors") are the authors' claims.
- `fast_pin.py` pins only the clock and randomness; their stated gaps (OS clock in C code, thread ids, `id()`) are real, so a replay match is evidence, not proof. Their own `scope.rs` comment says the same about the tamper scan.
- Nothing here measures how often our agents misjudge a refactor compare. Recommendation 1 is justified by the absence of a script, not by a measured failure rate. Correlation is not shown; this is a design argument.
- Our side: I read the lines cited above, not every file in the task list in full (`runtime-guards`, `verify-setup`, `formal-check` were only grepped).
