# Upstream sources

Machine-readable source of truth: `upstream.json`. This file records why and what changed.

## mattpocock/skills (MIT), forked at `1fffdf0c54d9` (2026-12-09), refreshed to `6634aff3416b` (2026-12-19)

29 skills copied by `scripts/sync_upstream.py vendor`. Every copy gets one mechanical transform: quoted skill names after "Skill tool" become `kit:<name>`, so they resolve to the kit copy even when a user-level copy exists. `agents/openai.yaml` (Codex metadata) is dropped.

Local additions (appended blocks marked `<!-- kit: local addition -->`):

| Skill | Addition |
|---|---|
| tdd | pointer to `kit:test-audit` for auditing existing tests |
| code-review | pointer to `kit:interrogate` for run-proven findings |
| implement-spec | what to do when an implementer returns readings instead of a change |
| ask-matt | "Kit skills" section: namespacing note and the verification track |
| improve-codebase-architecture | the HTML report's free prose goes through `kit:prose-lint` before it is opened |
| pr | the PR body's free prose goes through `kit:prose-lint` before delivery |
| to-questionnaire | the questionnaire's free prose goes through `kit:prose-lint` before handover |

`setup-pre-commit` is no longer tracked: upstream removed it in `1320975ca8` (2026-12-14, "Remove the setup-pre-commit skill", #1602), and the kit still needs it (`kit:guardrail-engineer` preloads it, `kit:guardrails-bootstrap` uses it for JS and TS). The kit keeps the copy from `1fffdf0c54d9` unchanged, under the same MIT notice; it is out of `upstream.json`, so `vendor` and `diff` no longer touch it.

Nested attribution: `pr` contains text from Dex Horthy's `show-me` skill (humanlayer/skills, MIT); see `plugins/kit/skills/pr/CREDITS.md` and NOTICE.

Not taken: `retro` (merged into `mistakes-to-checks`), `writing-beats`, `writing-fragments`, `writing-shape`, `scaffold-exercises`, `migrate-to-shoehorn`, `loop-me`, `chief-of-staff`, `perfect-docs`.

## anhnx000/viet-nhu-nguoi (MIT), forked at `671d1fdd8338` (2026-12-22)

One skill, `viet-nhu-nguoi`: rewrites and reviews Vietnamese prose so it does not read like an LLM wrote it, with `scripts/scan.py`, a stdlib-only scorer (0 to 100, higher means more tells; `--max N` exits 1 above N). `kit:report-writer` uses it for Vietnamese text the way it uses slop-guard for English. Vendored by `sync_upstream.py vendor --source anhnx000/viet-nhu-nguoi`; `agents/openai.yaml` is dropped. Local addition: SKILL.md falls back to `python` where `python3` is missing (Windows Store stub, exit 49) and asks for absolute paths. Nested attribution: `LICENSE-humanizer` (blader/humanizer) and `references/sources.md`.

## pstack by Lauren Tan (MIT), read at `cursor/plugins@688d288e2100` (2026-12-10)

Not vendored. Condensed rewrites for Claude Code, without the Cursor-only parts (multi-model routing, bugbot, automations):

| Kit skill | From |
|---|---|
| mistakes-to-checks | `correct` (+ Matt Pocock's `retro` categories) |
| prose-audit | `no-prose` |
| test-audit | `principle-test-behavior-not-implementation` |
| verify-setup | `create-verification-skill`, `maintain-verification-skill` |
| formal-check | `create-formal-verification-skill` |
| interrogate | `interrogate`, `blast-radius`; status lines and gap rule from `swarm` |
| orchestrate (worker-result rule) | `swarm`, read 2026-12-20 at the same commit (status lines, drop and retry once, a gap is never a pass; see docs/research/swarm.md) |

`layer-audit`, `guardrails-bootstrap` and `runtime-guards` are new; the seven layers come from Lauren Tan's AI Engineer talk "All Code Is Slop (Except Mine)" (https://ai.engineer/code/2026/talks/lauren-tan).
