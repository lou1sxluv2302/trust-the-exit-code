# Contributing

Thanks for taking a look. Bug reports, fixes and new checks are all welcome; open an issue first for anything larger than a fix, so we can agree on the shape before you write it.

## What lives where

Only `plugins/kit/` is installed into other projects. Everything else (`scripts/`, `tests/`, `docs/`, CI) exists to develop and check the kit. [CLAUDE.md](CLAUDE.md) lists every rule the repo keeps and the check that enforces it; read it before a change that touches more than one file.

## Setup

You need Python 3.11 or newer and git, plus two tools some tests skip without: [uv](https://docs.astral.sh/uv/), because the prose-gate tests run slop-guard through `uvx`, and Chrome or Edge (or `CHROME_BIN` pointing at one) for the SVG layout check. CI does not accept those skips. PyYAML is needed only to regenerate the frontmatter fixture or run the fuzz.

Try your copy of the plugin without installing it:

```bash
claude --plugin-dir plugins/kit
```

## Before you open a pull request

Run the checks. `KIT_STRICT_SKIPS=1` makes the tests fail on a skip CI would reject, as CI does:

```bash
python scripts/check_kit.py && python scripts/check_version_bump.py && python scripts/check_commit_trailers.py && KIT_STRICT_SKIPS=1 python scripts/run_tests.py && python scripts/check_svg.py
```

These rules catch people out, and a check fails on each with an error that names the fix:

- A change under `plugins/kit/` needs a higher `version` in `plugins/kit/.claude-plugin/plugin.json`. Installed copies only update when the version goes up.
- A new agent goes into the coordinator's `Agent(...)` allowlist, both READMEs and both `docs/workflow*.svg` diagrams, and for Grok Build into three more places: an entry in `docs/platforms/grok-agents.json` (`{"ship": true}`, or `ship: false` with a `reason` and a `fallback`), its path in the `agents` list of `plugins/kit/.cursor-plugin/plugin.json`, and the sentence that sends a Grok Build session to `kit:platforms` in its body (copy it from another agent).
- GitHub Actions are pinned to a commit SHA, and Markdown the kit wrote has no em dash (use a hyphen).

No check catches these, so they are on you and the reviewer:

- Skills listed in `upstream.json` are forks. Do not edit them by hand; the only exception is an appended block marked `<!-- kit: local addition -->`, recorded in [UPSTREAM.md](UPSTREAM.md).
- Refer to other skills as `kit:<name>`, never by the bare name, and keep kit skills and agents in English without project-specific details.

Line endings are normalised to LF on commit by `.gitattributes`.

## Pull requests

Say what changed, why, and how you checked it: the command you ran and what it printed is enough. CI runs on every pull request; for a first-time contributor a maintainer approves the run first.

## License

By contributing you agree that your work is released under the repo's [MIT License](LICENSE).
