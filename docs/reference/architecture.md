---
type: reference
title: Architecture (draft)
updated: 2026-12-25
---

# Architecture (draft)

ci-templates has three parts. Callers never copy workflow logic; they copy a small starter that calls a
reusable workflow pinned to a commit SHA.

| Part | Where | What it is |
|---|---|---|
| Reusable workflows | `.github/workflows/*.yml` (`node-ts`, `python`, `go`, `docker-build`, `static-pages`, `promote`, `docs`) | `on: workflow_call` jobs with inputs (`working-directory`, versions, timeouts). Read-only `GITHUB_TOKEN` unless a job needs more. |
| Starters | `starters/<type>/ci.yml`, `starters/docs/docs.yml` | Caller files a repo copies to `.github/workflows/`. Each `uses:` a reusable workflow at `@<full-sha> # v1`. |
| Docs checker | `scripts/docs-check.py`, self-test `scripts/test_docs_check.py` | Enforces the docs standard (map, front matter, runaway Markdown, `CLAUDE.md` = `@AGENTS.md`). Called by `docs.yml`; runs locally with `python3 -I scripts/docs-check.py <repo>`. |
| Licence checker | `scripts/licence-check.py`, official texts in `scripts/licences/`, self-test `scripts/test_licence_check.py` | Checks a repo against its `.github/repo-profile.json` (README "Licence check"). Called by `docs.yml`. |
| Licence sweep | `scripts/licence-sweep.py`, run weekly by `licence-sweep.yml` | Public repos without a `LICENSE` or a profile, per owner. |

## Rules every workflow keeps
- `permissions: contents: read` at the top; raised per job only where needed.
- Third-party actions pinned to full commit SHAs; `timeout-minutes` on every job; `ubuntu-latest`.
- No secrets, apart from `promote.yml`, which takes the GitHub App key passed explicitly (never
  `secrets: inherit`) and runs only on pushes to `staging`.

## Why the repo is public
Public reusable workflows can be called from private repos in any org or account. Actions minutes are billed to the
calling repo's owner.

## Self-test
`lint-workflows.yml` runs `actionlint` over every workflow and starter, and the docs-checker self-test.
