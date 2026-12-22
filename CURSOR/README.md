# CURSOR/: work in progress, do not use

This folder is PR #16 (a Grok Build port of kit 0.9.0 by a colleague), merged into the work branch `grok/build-support` so it can be folded into `plugins/kit`.

Do not install it. Its hook script `skills/guardrails-bootstrap/templates/hooks/guard.py` is the kit 0.2.0 version: with the setup described in `skills/guardrails-bootstrap/templates/cursor/README.md` it lets every edit through. The plan replaces this folder with a Grok Build manifest for `plugins/kit` (one source for Claude Code and Grok Build), the colleague's mapping table as a Grok Build tool reference, and hook templates tested against real Grok Build payloads. The folder is deleted before the branch reaches `main`.

Third-party notices: see `NOTICE` and `LICENSES/` at the repository root.
