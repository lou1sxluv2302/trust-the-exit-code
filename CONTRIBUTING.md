# Contributing

Thanks for taking a look. Bug reports, fixes and new checks are all welcome; open an issue first for anything larger than a fix, so we can agree on the shape before you write it.

## What lives where

Only `plugins/kit/` is installed into other projects. Everything else (`scripts/`, `tests/`, `docs/`, CI) exists to develop and check the kit. [CLAUDE.md](CLAUDE.md) lists every rule the repo keeps and the check that enforces it; read it before a change that touches more than one file.

## Setup

You need Python 3.11 or newer and git. Install [uv](https://docs.astral.sh/uv/) as well: the prose-gate tests run slop-guard through `uvx` and skip without it, and CI does not accept those skips. PyYAML is needed only to regenerate the frontmatter fixture or run the fuzz.

Try your copy of the plugin without installing it:

```bash
claude --plugin-dir plugins/kit
```

## Before you open a pull request

Run the same checks CI runs:

```bash
python scripts/check_kit.py && python scripts/check_version_bump.py && python scripts/check_commit_trailers.py && python scripts/run_tests.py && python scripts/check_svg.py
```

A few rules catch people out. The checks enforce all of them, and their errors name the fix:

- A change under `plugins/kit/` needs a higher `version` in `plugins/kit/.claude-plugin/plugin.json`. Installed copies only update when the version goes up.
- Skills listed in `upstream.json` are forks. Do not edit them by hand; the only exception is an appended block marked `<!-- kit: local addition -->`, recorded in [UPSTREAM.md](UPSTREAM.md).
- A new agent goes into the coordinator's `Agent(...)` allowlist, both READMEs and both `docs/workflow*.svg` diagrams.
- Refer to other skills as `kit:<name>`, keep kit skills and agents in English without project-specific details, and pin GitHub Actions to a commit SHA.
- Files are LF, and Markdown the kit wrote has no em dash (use a hyphen).

## Pull requests

Say what changed, why, and how you checked it: the command you ran and what it printed is enough. CI runs on every pull request; for a first-time contributor a maintainer approves the run first.

## License

By contributing you agree that your work is released under the repo's [MIT License](LICENSE).
