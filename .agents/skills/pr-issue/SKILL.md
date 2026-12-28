---
name: pr-issue
description: "Create and edit haystack GitHub issues and pull requests with the required templates, refs rules, and local gh wrapper."
---

# PR and issue workflow

Apply the global `technical-writing` and `unslop` skills to every issue body, PR body, and commit message. Do not copy prose rules here.

Use `scripts/bin/gh` instead of bare `gh` for `pr create`, `pr edit`, `issue create`, and `issue edit`. The wrapper validates the template headings, required content, `Refs #N` rule, and attribution check before calling `gh`. For `pr create`, it also prints `git log --oneline origin/<base>..<head>` and exits non-zero when the merge-base is behind `origin/<base>` or more than one commit exists, unless `GH_SKIP_BASE_CHECK=1` is set.

## Issue template

Match `.github/ISSUE_TEMPLATE/issue.md` with these five `##` headings in order:

- `## Problem`
- `## Solution`
- `## Out of scope`
- `## Alternatives and risks`
- `## Proof`

Keep each section concrete. Name the files, symbols, or data shapes involved. Label unverified premises as `assumed` or `checked`, and give exact commands with expected output under `## Proof`.

## PR template

Match `.github/pull_request_template.md` with these five `##` headings in order:

- `## Why`
- `## Change`
- `## Tradeoffs and risks`
- `## Proof`
- `## Not done`

## Repo rules

- Write PR titles in Conventional Commits format (`type(scope): subject`).
- Open PRs ready for review. Do not pass `--draft`.
- For reverts and `main-red` fixes, write `Refs #N` in `## Why`, never `Closes #N`, `Fixes #N`, or `Resolves #N`. See `docs/CONTEXT.md` for the `main-red` close path.
- Attach screenshots only when the UI changes, and never commit screenshots to a branch.
- Include zero Claude attribution lines (`Co-Authored-By:` for Claude or `Generated with Claude Code`).
- Write `None.` under `## Not done` when all planned work and checks are complete.
