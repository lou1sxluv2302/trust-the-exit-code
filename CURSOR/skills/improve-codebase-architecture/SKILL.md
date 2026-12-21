---
name: improve-codebase-architecture
description: Scan a codebase for deepening opportunities, present them as a visual HTML report, then grill through whichever one you pick.
disable-model-invocation: true
---

# Improve Codebase Architecture

Surface architectural friction and propose **deepening opportunities**: refactors that turn shallow modules into deep ones. The aim is testability and AI-navigability.

## Cursor

You run inside Cursor. There is no Agent tool, no Skill tool, and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

Do not create `CLAUDE.md` or anything under `.claude/`.

This command is _informed_ by the project's domain model and built on a shared design vocabulary:

- Read `codebase-design` for the architecture vocabulary (**module**, **interface**, **depth**, **seam**, **adapter**, **leverage**, **locality**) and its principles (the deletion test, "the interface is the test surface", "one adapter = hypothetical seam, two = real"). Use these terms exactly in every suggestion, and don't drift into "component," "service," "API," or "boundary."
- The domain language in `GLOSSARY.md` gives names to good seams; ADRs in `docs/adr/` record decisions this command should not re-litigate.

## Process

### 1. Explore

**Scope before you scan: YAGNI.** Deepening a module pays off by making future changes to it easier, so put extra weight on the parts of the codebase that have recently changed. Decide *where* to look before you look:

- If the user named a direction (a module, a subsystem, a pain point), take it, and skip the inference below.
- Otherwise, walk back a good stretch of the commit history (`git log --oneline`) to find the codebase's hot spots, the files and areas that keep coming up, and let those paths pull your attention first. If the changes are scattered with no clear hot spot, widen the net.

Read the project's domain glossary (`GLOSSARY.md`) and any ADRs in the area you're touching first.

Then use the Task tool. Set `subagent_type` to `generalPurpose` and `readonly` to true. One prompt, a fresh context. The subagent has not seen this conversation. Do not use an Agent tool. The prompt carries the hot spots, the glossary terms, and these questions. Don't follow rigid heuristics; explore organically and note where you experience friction:

- Where does understanding one concept require bouncing between many small modules?
- Where are modules **shallow**, with an interface nearly as complex as the implementation?
- Where have pure functions been extracted just for testability, but the real bugs hide in how they're called (no **locality**)?
- Where do tightly-coupled modules leak across their seams?
- Which parts of the codebase are untested, or hard to test through their current interface?

Apply the **deletion test** to anything you suspect is shallow: would deleting it concentrate complexity, or just move it? A "yes, concentrates" is the signal you want.

### 2. Present candidates as an HTML report

Read [HTML-REPORT.md](assets/HTML-REPORT.md) before writing. That file is the sample and the spec: scaffold, header, card, diagram patterns, style, top recommendation, and tone. Copy its markup. Fill it with this repo's candidates. The rules below are the ones that change the report if skipped.

Write one self-contained HTML file under the OS temp directory. PowerShell: `$env:TEMP`. cmd: `%TEMP%`. Unix: `$TMPDIR`, then `/tmp`. Path: `<tmpdir>/architecture-review-<timestamp>.html`.

After the file is written and before step 2 opens the HTML report, lint its free prose (card text and the top recommendation; not markup, CSS, Mermaid, labels or glossary terms such as `leverage`): Read `prose-lint` and follow it. Name any hit kept for a required term or label in the message that gives the user the path. Do not run `prose-audit` on the report. If `uv` is missing, say `not run: uv is not installed`.

Then open it (`Start-Process` on Windows, `open` on macOS, `xdg-open` on Linux) and give the user the absolute path.

Tailwind and Mermaid load from the CDNs in the sample. The only scripts are those two. Mermaid for graph-shaped structure: call flow, dependencies, sequences. Hand-built divs and inline SVG for editorial diagrams: mass, cross-section, call-graph collapse. Each candidate has a before/after, about 320px tall. Vary the pattern across cards. Patterns and class snippets are in the sample.

Header: repo name, date, and the legend (solid box = module, dashed line = seam, red arrow = leakage, thick dark box = deep module). Candidates start immediately.

Each candidate is one `<article>`:

- **Title**: names the deepening.
- **Badges**: strength (`Strong` emerald, `Worth exploring` amber, `Speculative` slate) and one dependency tag from the sample (`in-process`, `local-substitutable`, `ports & adapters`, `mock`).
- **Files**: monospaced list of the files and modules involved.
- **Before / After**: side by side. The diagram carries the argument. Shallow before, deep after.
- **Problem**: one sentence. What hurts.
- **Solution**: one sentence. What changes.
- **Wins**: bullets, six words or fewer, in glossary terms (`locality`, `leverage`, a smaller interface, tests through that interface).
- **ADR callout** when friction is real enough to reopen an ADR: one amber line, e.g. "contradicts ADR-0007, but worth reopening because…". Theoretical conflicts stay out of the report.

A diagram that needs a paragraph gets redrawn. Problem and solution stay one sentence each.

Top recommendation: one card. The candidate to tackle first, one sentence why, anchor link to its card.

Domain names come from `GLOSSARY.md`: "the Order intake module" when the glossary says Order, not a class name and not "the Order service". Architecture words are the sample's list, used exactly: module, interface, implementation, depth, deep, shallow, seam, adapter, leverage, locality.

Cards stop at problem, solution, and wins. Interface shape waits for the grilling loop. After the file is open, ask: "Which of these would you like to explore?"

Done when the file is open, every card matches the sample, and the user has been asked which candidate to explore.

### 3. Grilling loop

Once the user picks a candidate, Read `grilling` and `domain-modeling` and follow both. Walk the decision tree with them: constraints, dependencies, the shape of the deepened module, what sits behind the seam, what tests survive.

Side effects happen inline as decisions crystallize:

- **Naming a deepened module after a concept not in `GLOSSARY.md`?** Add the term to `GLOSSARY.md`. Create the file lazily if it doesn't exist.
- **Sharpening a fuzzy term during the conversation?** Update `GLOSSARY.md` right there.
- **User rejects the candidate with a load-bearing reason?** Offer an ADR, framed as: _"Want me to record this as an ADR so future architecture reviews don't re-suggest it?"_ Only offer when the reason would actually be needed by a future explorer to avoid re-suggesting the same thing; skip ephemeral reasons ("not worth it right now") and self-evident ones.
- **Want to explore alternative interfaces for the deepened module?** Read `codebase-design` and follow [DESIGN-IT-TWICE.md](../codebase-design/DESIGN-IT-TWICE.md). That file's spawn step is the Task tool: `subagent_type` `generalPurpose`, `readonly` true, one call per design constraint, all in one message. Each prompt stands alone.
