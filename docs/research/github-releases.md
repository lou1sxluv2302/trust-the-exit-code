# Git tags and GitHub Releases for the `kit` plugin

Date: 2026-12-21. Nothing was created, committed, pushed, tagged or released. No `gh` or `git` command was run (the research agent had no shell; repo facts come from reading files, `.git/packed-refs` and `.git/logs`). Facts the owner's brief settled by command (no tags, no releases, version only in `plugins/kit/.claude-plugin/plugin.json`) are taken as given.

## Question

Does the repo gain anything by using git tags and GitHub Releases (it has neither today), and if so which option, with which check?

## Short answer (confidence: Medium)

Adopt annotated git tags named `kit--v<version>` on main, one per plugin.json version, created by hand with `claude plugin tag --push`. This is the name and the command Claude Code's own docs define. Do not add a release workflow, a CHANGELOG file or immutable releases yet; each is a separate owner decision (see the table and open questions). Enforce the tag rule with one new deterministic check, not prose.

Why tags and not releases first:
- Claude Code reads git refs and tags, never GitHub Releases. A tag alone lets a user pin the marketplace to a known-good kit version, and lets other plugins resolve a version range. A Release adds notes and a page, nothing Claude Code uses.
- A tag needs no CI write permission, so it does not touch the owner rule that publishing and releases need approval.
- Confidence is Medium, not High: the pin and roll-back path is documented but was not run here (no Claude Code session), and the repo's version history for 0.4.0 to 0.4.3 was not readable without git.

## Findings per question

### 1. How Claude Code uses git refs

Marketplace entries and sources:
- Source object fields. Source: https://code.claude.com/docs/en/plugins/marketplace-reference.md ("Plugin sources"). Quote: "`github`, `url`, and `git-subdir` sources share the `ref` and `sha` fields: **`ref`**: a branch or tag. Defaults to the repository's default branch. **`sha`**: a full 40-character lowercase commit SHA."
- This repo's entry is `"source": "./plugins/kit"` (a relative path, read in `.claude-plugin/marketplace.json`), so `ref` and `sha` on the entry do not apply. The pin point is the marketplace itself.
- A user can pin the marketplace to a tag. Source: https://code.claude.com/docs/en/plugins/host-marketplace.md. Quote: "To pin a branch or tag of a GitHub or git-URL marketplace, tell users to append `#<ref>`, as in `your-org/your-marketplace#stable`." The CLI reference (https://code.claude.com/docs/en/plugins/cli-reference.md, "plugin marketplace add") lists `owner/repo#ref` and says "Clones the GitHub repository, pinned to `ref` when given."
- A SHA works too. Marketplace reference, source fields table: "`ref` ... Branch, tag, or the full lowercase SHA of a commit on a branch or tag ... A SHA requires Claude Code v2.1.324 or later". Same page: "To keep refreshes and auto-updates from moving a `github` or `git` marketplace off a commit you've reviewed, set `ref` to that commit's full SHA".
- A pinned ref follows its ref on refresh. CLI reference, "plugin marketplace update": "A marketplace added with a branch or tag `ref` updates to the latest commit of that ref, not the repository's default branch."

How an update is detected:
- Source: https://code.claude.com/docs/en/plugins/loading.md ("Versions and updates"). Quote: "Claude Code computes a version for every plugin it installs, and that version is how it detects an update." Order: "1. The `version` field in the plugin's manifest comes first 2. Then the `version` field in the plugin's marketplace entry 3. When neither is set, the version comes from the source type" (for a relative path in a git marketplace: "The commit SHA of the installed directory").
- Quote: "a manifest that pins `"version": "1.0.0"` keeps every user on the cached copy until its author changes the string, however many commits they push." This confirms CLAUDE.md's reason for `check_version_bump`.
- Auto-update is off for most third-party marketplaces: "off for most other marketplaces" (same page). Without it users run `/plugin marketplace update <name>` or `claude plugin update <plugin>@<name>` (host-marketplace.md, "Turn on auto-update").
- Cached copies live in `cache/<marketplace>/<plugin>/<version>/` (loading.md, "Find plugins on disk"), and an old version directory is removed after 14 days (loading.md, "Cleanup of previous versions"). So the cache is not a rollback store.

Does a tag give users a pin and a roll-back?
- Pin: yes, by adding the marketplace as `lou1sxluv2302/trust-the-exit-code#kit--v<version>`. Because the kit is a relative-path plugin inside the marketplace repo, the clone at that tag carries that version's plugin files. The relative-path-in-git-marketplace case is the one the loading page describes. The step from "marketplace pinned to a tag" to "plugin files from that tag" is Inference from those two facts; it was not run.
- Roll-back needs care. Inference: the marketplace name `claude-agent-kit` is fixed and "a user can't have two marketplaces with the same name" (marketplace reference, "Marketplace file"), so a user cannot add a second, pinned copy beside the unpinned one. They must remove and re-add it. The CLI reference says `marketplace remove` "removes the marketplace and uninstalls its plugins" (create-marketplace page: "The command removes the marketplace and uninstalls its plugins."), so the roll-back instruction must include re-installing `kit@claude-agent-kit`. The `#<ref>` form on `marketplace add` is documented for GitHub marketplaces; whether re-adding under the same name over an existing registration needs `remove` first was not tested.
- Anthropic's own tag command: https://code.claude.com/docs/en/plugins/cli-reference.md ("plugin tag"). Quote: "Create an annotated git tag named `<name>--v<version>` for a plugin release. Before tagging, the command checks that the plugin's `plugin.json` and any marketplace entry that lists it agree on the version." Flags: `--push`, `--dry-run`, `-f/--force` ("Skip the dirty-working-tree and tag-already-exists checks"), `-m`, `--remote`. Failures (exit 1): "No `version` ...", "The tag already exists", "The working tree is dirty". Our entry carries no `version`, so the agreement check is trivial.
- Tag naming source of truth: https://code.claude.com/docs/en/plugins/dependencies.md. Quote: "Tag each release as `<plugin-name>--v<version>`, where `<version>` matches the `version` field in that commit's `plugin.json`." Another plugin's version range resolves against these tags ("Claude Code looks up the highest `secrets-vault--v` tag that satisfies `~2.1.0`"). Relative-path plugins: "the marketplace repository, so the marketplace maintainer creates the tags". So `kit--v0.8.2` is the only name Claude Code understands; a plain `v0.8.2` would not be found by dependency resolution (Inference from the quoted rule, not tested).
- Publish page: https://code.claude.com/docs/en/plugins/publish.md ("Tag a release"). Quote: "Tag the release in git when other plugins declare a version range on yours, because those ranges resolve against tags." Nothing in the kit declares or is depended on today, so this is future-proofing, not a current need.
- Same page, "Offer an earlier compatible release": Claude Code tries "up to five" highest tags and reads `engines` from plugin.json; the kit sets none (Inference: not read from plugin.json here, the brief says only `version` is there). That feature needs tags too.

### 2. What GitHub tags and releases add

- Release creation, tag, notes, latest. Source: https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository. Quotes: "You can create releases to bundle and deliver iterations of a project to users."; "To create a new tag, type a version number for your release"; "If you do not select this option, the latest release label will automatically be assigned based on semantic versioning." (Inference: a tag `kit--v0.8.2` is not a bare semver string, so the automatic label may pick oddly; pass `--latest` explicitly in any automation.)
- Generated notes. Source: https://docs.github.com/en/repositories/releasing-projects-on-github/automatically-generated-release-notes. Quote: "Automatically generated release notes include a list of merged pull requests." Configurable in `.github/release.yml` with categories by label and exclusion by label or author. The kit's PR titles are conventional-commit style (see git log in the task brief), so notes would be usable; Inference.
- `gh release create`. Source: https://cli.github.com/manual/gh_release_create. Quotes: `--generate-notes` "Automatically generate title and notes for the release via GitHub Release Notes API"; `--verify-tag` "Abort in case the git tag doesn't already exist in the remote repository"; "If a matching git tag does not yet exist, one will automatically get created from the latest state of the default branch." `--target` picks another branch or sha; `--latest=false` opts out; `--fail-on-no-commits`; `--draft`.
- Immutable releases. Source: https://docs.github.com/en/code-security/supply-chain-security/understanding-your-software-supply-chain/immutable-releases (and the concept page that WebSearch listed: https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases). Quotes: "Immutable releases are releases where the assets and associated Git tag cannot be changed after publication."; the tag "can't be deleted while the release exists" (fetch summary wording, not verbatim: the exact text was paraphrased by the fetch tool); "you cannot reuse the same tag name" after deleting. Creating one "automatically generates a release attestation". Title and notes remain editable. Enabling: https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes. Quote: "Be aware that immutability will only apply to future releases." Steps: repository Settings, "Releases" section, "Enable release immutability". The fetch did not state which role is required; a WebSearch summary said the REST endpoint needs repository admin, which is unverified here. The draft-first advice is on the managing-releases page: "If you have enabled immutable releases for your repository, it's recommended to create releases as drafts first."
- Attestation value for this repo: the attestation covers "the release tag, commit SHA, and release assets" (WebSearch summary of the how-to page, not quoted from the page). The kit has no build artifacts: users install from a git clone, not from a release asset. So the attestation attests a tag-to-commit link only. Inference.
- Tag protection. Source: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets. Quotes: "Restrict creations: If selected, only users with bypass permissions can create branches or tags whose name matches the pattern you specify."; "Restrict updates ... only users with bypass permissions can push to branches or tags whose name matches the pattern"; "Restrict deletions ... only users with bypass permissions can delete branches or tags whose name matches the pattern"; "Block force pushes". A tag ruleset on `kit--v*` with deletions, updates and force-push blocked keeps a published tag from being moved, without needing the Releases feature. (Which pattern syntax and the UI steps were not fetched; unverified.)

Relevance to a plugin without build artifacts: tags matter (they are the pin); notes and the Releases page matter only for humans; attestations and assets do not apply.

### 3. Options compared

| Option | Cost | What can go wrong | Check that would enforce it |
|---|---|---|---|
| (a) Hand-made annotated tag `kit--v<version>` on main via `claude plugin tag --push` | One command per version bump, after the PR merges. No CI change. | Tag on the wrong commit (a branch commit that never lands on main, or a squash-merge sha mismatch); forgotten tag; a moved tag changes what a pinned user gets. Without a ruleset, anyone with write access can delete or move it. | Extend `scripts/check_version_bump.py`: when it passes because the version went up, also fail (or on push to main, warn) if `kit--v<new>` already exists on the remote, since the tag would be wrong to reuse. Add a separate local-only report `scripts/check_tags.py`: every version that appears in `git log -p -- plugins/kit/.claude-plugin/plugin.json` on main has a tag whose commit is the one that introduced it. Test with throwaway repos like `tests/test_check_version_bump.py`. |
| (b) Workflow on push to main that tags and creates a Release with generated notes | One new workflow file (about 30 lines), `contents: write` for that job only, one test module. No manual step. | Runs on every plugins/kit change, since `check_version_bump` forces a bump on each one: that means a Release per merged kit change (Inference). Publishing happens without the owner at the keyboard, which the owner's rule requires approval for. Tags created with `GITHUB_TOKEN` do not start other workflows ("events triggered by the `GITHUB_TOKEN` will not create a new workflow run", https://docs.github.com/en/actions/concepts/security/github_token, except `workflow_dispatch` and `repository_dispatch`), which is fine here but matters if a later workflow listens for tags. A failed run after the tag but before the Release leaves a tag with no Release. | Test module in the style of `tests/test_vuln_workflow.py` (cut the step's shell out of the YAML, run it with bash and a stub `gh` and `git`): idempotent when `gh release view` succeeds; derives the tag from plugin.json; refuses when plugin.json version equals the tag of an existing release; `permissions` are exactly `contents: write`; every `uses:` pinned by sha (already enforced by `check_pinned_actions`); plain `gh` and `git` need no extra action, so nothing new to pin. Add a static test that the tag template in the YAML equals `kit--v` plus the plugin.json version. |
| (c) CHANGELOG file | Owner writes or generates an entry per version; a second place to keep in sync with plugin.json. | Drifts from the version; duplicates what generated notes and `git log` already say. | Only a check that a heading for the current plugin.json version exists (cheap, deterministic). Without the tag it adds nothing Claude Code uses. Release notes only (generated, option b) avoid the second file. |
| (d) Tag protection ruleset and/or immutable releases | One-time repo settings change by the owner. No code. | Immutable releases: "you cannot reuse the same tag name", so a wrongly cut tag is permanent and the version number is burnt; only affects "future releases". Ruleset: blocks the owner's own correction unless bypass is configured. | Settings are not in the repo, so no test. A script could read the rulesets with `gh api` (read only) and be a local-only report; the endpoint was not verified here. |

### 4. Backfill

- Which versions exist: plugin.json is 0.4.3 on main and 0.8.2 on `integrate/vuln-response`. `.git/logs/HEAD` shows the branch bumps 0.6.0, 0.7.0, 0.8.0, 0.8.1, 0.8.2 (commit messages end in "plugin 0.x.y"). The main-branch history 0.4.0 to 0.4.3 could not be read: no `git log -p -- plugins/kit/.claude-plugin/plugin.json` was possible and loose objects are compressed. `.git/packed-refs` holds only `refs/heads/main` at 835a0634f87c98a9f592a4187b527457155f6d46 (a local ref, so not proof of what is on origin).
- Is backfill worth it? Low value, Inference: nobody can need to roll back to 0.4.0 to 0.4.2 specifically, and Claude Code's cache keeps old versions only 14 days. Tag from now on; backfill only the version main has at the moment of adopting, or none. If the owner wants history, tag only versions whose commit is on main.
- Safe method if done. The publish docs say: "To tag a past release, check out its commit first" (publish.md, "Offer an earlier compatible release"). Safer still (Inference): use `git tag -a kit--v0.4.3 <sha> -m "kit 0.4.3"` with the sha found by `git log --format=%H -S'"version": "0.4.3"' -- plugins/kit/.claude-plugin/plugin.json` on main, check with `git show <sha>:plugins/kit/.claude-plugin/plugin.json`, preview with `claude plugin tag --dry-run`, then `git push origin kit--v0.4.3`. Never use `claude plugin tag --force`. Push tags one at a time; do not use `git push --tags`, since it would push any stray local tag.
- Cost of a backfilled tag on a wrong commit: with a ruleset or immutable release it cannot be fixed. So verify the sha before the first push.

### 5. Other things in this area the repo does not use

- `upstream.json` pinning forked skills by sha is the same idea as `sha` on a source and `ref` on a marketplace. A tag gives the kit itself the property it already demands of its upstreams. (Inference, from CLAUDE.md in the brief.)
- Release-based or tag-based install instructions in README: `claude plugin marketplace add lou1sxluv2302/trust-the-exit-code#kit--v<version>` for a pinned install, and the unpinned form for latest. Not verified end to end; check on a throwaway Claude Code profile before publishing it in README.md and README.vi.md.
- Sharing without a marketplace: publish.md says people can start with `--plugin-url` "pointed at a `.zip` you attach to a release". That would need a release asset (a zip of `plugins/kit/`), the only case where a Release carries something the kit's users could use. Not needed while the marketplace works.
- Dependabot and Renovate: not researched for this plugin (it has no package manifest to bump). Their reading of Releases for GitHub Actions the repo uses is outside the question; unverified.
- `.github/release.yml` for note categories: only if option (b) is chosen.
- Claude Code's `claude plugin validate` accepts a plugin entry with no `version`; nothing to change there.

## Recommendation, exact steps and checks

1. Owner approves the name `kit--v<version>` (the Claude Code form; see open questions).
2. After each merge to main that bumped plugin.json: from a clean checkout of main at the merge commit, run `claude plugin tag plugins/kit --dry-run`, then `claude plugin tag plugins/kit --push` (annotated tag, checks the tree is clean, refuses an existing tag). The docs example is `claude plugin tag plugins/formatter --dry-run` run from a marketplace checkout.
3. Add `scripts/check_tags.py` (local report, exit 0 even with gaps, like `check_cc_facts`) comparing plugin.json versions in `main` history with `git tag -l 'kit--v*'`, and extend `scripts/check_version_bump.py`: fail on a push event when the new version's tag already exists in the repo (a bump that reuses a published version). Tests in the existing style (throwaway repos through `scripts/git_env.py` `run_git`).
4. Add a short README section: pin with `#kit--v<version>`, how to roll back (remove marketplace, add with ref, reinstall), noted as tested only after step 5.
5. Test the roll-back once in a throwaway Claude Code profile and record the Claude Code version, as CLAUDE.md does for other tested facts.
6. Only then decide on (b) and (d).

## Open questions for the owner

- Tag name: `kit--v0.8.2` (Claude Code's documented form) or `kit-v0.8.2` / `v0.8.2` (not resolved by Claude Code dependency lookup).
- Backfill 0.4.x: none, only the current main version, or all four.
- May CI create tags and Releases, or does every release stay a manual command? (Owner rule: publishing needs approval.)
- Turn on immutable releases and/or a tag ruleset? Immutable releases burn a version number if a tag is wrong and affect only future releases.
- Keep release notes only (generated) or also a CHANGELOG file?
- Is a pinned-install section in README.md and README.vi.md wanted, given the roll-back steps were not run here?

## Source table

| Source | URL | Verified | Key point | Relevance |
|---|---|---|---|---|
| Marketplace reference | https://code.claude.com/docs/en/plugins/marketplace-reference.md | 2026-12-21 (opened) | `ref` is a branch or tag, `sha` a 40-char commit, on `github`, `url`, `git-subdir`; marketplace `ref` can be a SHA from v2.1.324 | How to pin |
| Plugin loading reference | https://code.claude.com/docs/en/plugins/loading.md | 2026-12-21 | Version order manifest, entry, source; manifest version keeps users on cache; auto-update off by default; 14-day orphan cleanup | Update rule |
| Host and maintain a marketplace | https://code.claude.com/docs/en/plugins/host-marketplace.md | 2026-12-21 | `#<ref>` on add; release channels; hold users on a version | Pin and roll back |
| Plugin commands reference | https://code.claude.com/docs/en/plugins/cli-reference.md | 2026-12-21 | `claude plugin tag` flags, `<name>--v<version>`, failures; `marketplace add owner/repo#ref`; update follows ref | Tag command |
| Plugin dependencies | https://code.claude.com/docs/en/plugins/dependencies.md | 2026-12-21 | Tag format and who tags a relative-path plugin; tag resolution | Naming |
| Publish and distribute | https://code.claude.com/docs/en/plugins/publish.md | 2026-12-21 | "Tag a release"; check out an old commit to tag it; `--plugin-url` zip on a release | Backfill, extras |
| Create a marketplace | https://code.claude.com/docs/en/plugin-marketplaces (fetch returned the create-marketplace text) | 2026-12-21 | `marketplace remove` uninstalls its plugins | Roll-back caveat |
| Managing releases | https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository | 2026-12-21 | Release and tag creation, latest label, draft-first with immutability | Releases |
| Automatically generated release notes | https://docs.github.com/en/repositories/releasing-projects-on-github/automatically-generated-release-notes | 2026-12-21 | Notes list merged PRs; `.github/release.yml` categories | Notes |
| Immutable releases | https://docs.github.com/en/code-security/supply-chain-security/understanding-your-software-supply-chain/immutable-releases | 2026-12-21 | Tag and assets locked; no tag reuse; attestation | Option d |
| Preventing changes to your releases | https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes | 2026-12-21 (found by search, opened) | Enable under Settings, Releases; "only apply to future releases" | Option d |
| Available rules for rulesets | https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets | 2026-12-21 | Restrict creations, updates, deletions, force pushes on tags; bypass | Option d |
| `gh release create` manual | https://cli.github.com/manual/gh_release_create | 2026-12-21 | `--generate-notes`, `--verify-tag`, `--latest`, `--target`, tag auto-created from default branch | Option b |
| GITHUB_TOKEN concept page | https://docs.github.com/en/actions/concepts/security/github_token | 2026-12-21 | Token-triggered events do not start new runs (excerpt only) | Option b |
| Workflow syntax | https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax | 2026-12-21 (first 100000 characters) | `permissions` unspecified are `none`; `concurrency` with `cancel-in-progress` | Option b |
| Repo files | `.claude-plugin/marketplace.json`, `scripts/check_version_bump.py`, `.github/workflows/check.yml`, `upstream-watch.yml`, `tests/test_vuln_workflow.py`, `.git/packed-refs`, `.git/logs/HEAD` | 2026-12-21 (read) | Relative-path source; bump check; workflow style | Repo facts |

## Gaps and what could not be verified

- No shell: no `git log -p`, so the commits for 0.4.0 to 0.4.3 and whether main's current head carries 0.4.3 as a tagged-ready commit are unknown.
- The pin and roll-back path was not run in Claude Code; the claim that re-adding the marketplace at a tag works under the same name is Inference.
- Which repository role may enable immutable releases, and ruleset tag pattern syntax and UI steps, were not confirmed. `gh release verify` was not confirmed to exist.
- The GitHub page for `GITHUB_TOKEN` events returned an excerpt, not the full sentence; the `contents: write` need for creating releases and tags was not confirmed by a quoted line (the workflow-syntax fetch gave only `contents: read` text). Treat `contents: write` as Inference until checked in the REST docs for releases.
- Dependabot/Renovate reading releases: not researched.
- Paraphrased by the fetch tool rather than quoted: the "tag can't be deleted while the release exists" line and the attestation contents.
