# ci-templates

Reusable GitHub Actions workflows, one per project type, plus ready-to-copy
caller files ("starters"). Public on purpose: public reusable workflows can be
called from **private repos in any org or account**.

Every workflow: `permissions: contents: read` at the top (raised per job only
where required), third-party actions pinned to full commit SHAs, a
`timeout-minutes` on every job, `ubuntu-latest`, and **no secrets required**
(only the built-in `GITHUB_TOKEN`).

## Branch model

Pick by whether the project runs somewhere people use it.

| Project | Branches | Flow |
| --- | --- | --- |
| **Deployed** (web app, API, site with real users or a client) | `staging` + `main` | Feature branch → PR into `staging` (checks, no deploy). Push to `staging` deploys staging, then a smoke/E2E check. `staging` → `main` by a promote PR, or by auto-promote for safe paths. Push to `main` deploys production. |
| **Library / tool / config** (published package, reusable workflow, CLI, agent config) | `main` only | Feature branch → PR into `main`. Releases are tags cut from `main`; consumers pin the tag or SHA. Add `staging` once other projects depend on it running correctly, e.g. a tool used by client repos. |
| **Docs / notes, no code** | `main` only | No CI. |

Rules that go with it:

- **`main` is production.** Nobody pushes to it; it changes through a merged PR or the auto-promote job.
- **`staging` is shared.** Humans and agents may push to it (checks and the staging deploy run on every push), but it is never deleted or force-pushed.
- **Auto-delete head branches:** off in every repo, so merging a `staging` → `main` promote PR never deletes `staging`. Whoever merges a feature branch deletes it.
- **Redeploy without an empty commit:** the deployed starter has `workflow_dispatch`: Actions → CI → Run workflow on the branch.

Use [`starters/deployed/ci.yml`](starters/deployed/ci.yml) for the deployed flow. It calls
[`promote.yml`](.github/workflows/promote.yml), which merges the tested staging commit into `main` only when every
path `main` would gain matches `allow` and none matches `deny` (renames count as delete + add). It merges as the
GitHub App (`GOBLIN_APP_ID` / `GOBLIN_APP_PRIVATE_KEY`): a merge made with `GITHUB_TOKEN` would not start the
production deploy. Reference implementation: swing-shuffle's `ci.yml` and `docs/runbooks/auto-promote-ui.md`.

## Project type → starter → what it checks

| Project type | Starter | What it checks |
| --- | --- | --- |
| Node / TypeScript (`package.json`, `tsconfig.json`) | [`starters/node-ts/ci.yml`](starters/node-ts/ci.yml) | `npm ci`, then `lint`, `typecheck`, `test`, `build` — each only if that npm script exists. Node version from input, else `.nvmrc`, else 22. |
| Python (`requirements*.txt` / `pyproject.toml`) | [`starters/python/ci.yml`](starters/python/ci.yml) | Installs dependencies, `ruff check .` (ruff installed in the job if absent; errors-only rules `E4,E7,E9,F` when the repo has no ruff config), `pytest` if a `tests/` (or `test/`) dir exists. |
| Go (`go.mod`) | [`starters/go/ci.yml`](starters/go/ci.yml) | Go version from `go.mod`; `go vet ./...`, `go test ./...`, `go build ./...`. |
| Anything with a `Dockerfile` | [`starters/docker-build/ci.yml`](starters/docker-build/ci.yml) | Builds the image (no push, no registry login) to prove it builds. Inputs `context`, `file`. |
| Deployed project (staging + production) | [`starters/deployed/ci.yml`](starters/deployed/ci.yml) | Your type's checks on PRs and pushes; deploy staging on push to `staging` + smoke check; optional auto-promote of safe paths to `main` ([`promote.yml`](.github/workflows/promote.yml)); deploy production on push to `main`. Deploy steps are placeholders. |
| Static HTML site deployed to GitHub Pages | [`starters/static-pages/ci.yml`](starters/static-pages/ci.yml) | Optional build command, upload Pages artifact, deploy on push (build-only on PRs). Caller job needs `pages: write` + `id-token: write`; repo Pages source must be "GitHub Actions". |
| Every repo: docs check | [`starters/docs/docs.yml`](starters/docs/docs.yml) (copy as `.github/workflows/docs.yml`) | Runs [`scripts/docs-check.py`](scripts/docs-check.py) on every PR and push, docs-only included: docs map, front matter, runaway Markdown, CLAUDE.md = `@AGENTS.md`. Expired Work docs and long AGENTS.md only warn. Run it locally: `python3 -I scripts/docs-check.py <repo> [--all]`. |

The reusable workflows live in [`.github/workflows/`](.github/workflows/)
(`node-ts.yml`, `python.yml`, `go.yml`, `docker-build.yml`, `static-pages.yml`, `promote.yml`, `docs.yml`)
and take `working-directory` / version / timeout inputs — see the `inputs:`
block at the top of each file.

## Licence check

The docs workflow also runs [`scripts/licence-check.py`](scripts/licence-check.py). Each repo declares its type in
`.github/repo-profile.json`:

```json
{ "type": "tool", "holder": "Full Name", "public_reason": "", "vendored": [], "dependency_exceptions": [] }
```

| Type | May be public | Root `LICENSE` | Package `license` | Extra |
| --- | --- | --- | --- | --- |
| `tool` | yes | MIT, with `holder` | `MIT` | |
| `product` | yes | AGPL-3.0; `holder` there or in `NOTICE` | `AGPL-3.0-only` | while private it may have none |
| `site` | yes | MIT, with `holder` | `MIT` | `NOTICE` reserving content and brand |
| `client` | only with `public_reason` | [`PROPRIETARY.txt`](scripts/licences/PROPRIETARY.txt) | `UNLICENSED` | `"private": true` |
| `private` | no | none | `UNLICENSED` or absent | |

It also fails on:
- third-party files (`vendor/`, `vendored/`, `third_party/`, fonts, `*.min.js`, folders listed in `vendored`) with no
  licence text beside or above them;
- a production dependency (npm, pnpm, Python, Go) whose licence is not permissive, or unknown. `product` also allows
  GPL-3.0, LGPL and AGPL-3.0. `dependency_exceptions` takes `{"name": "package or pattern*", "reason": "..."}`.
  Private repos skip this, and other lockfile formats only warn.

A private repo without a profile only gets warnings. A public one fails without a profile and a `LICENSE`, so add
both in the same PR that moves a public repo to this release.

[`licence-sweep.yml`](.github/workflows/licence-sweep.yml) lists public repos every week, so a repo with no CI is
seen too. Set the repo variables `LICENCE_SWEEP_OWNERS` (default: this repo's owner) and `LICENCE_SWEEP_EXEMPT`.
Before making a repo public, follow [docs/runbooks/make-a-repo-public.md](docs/runbooks/make-a-repo-public.md).

## Adopting a starter

1. Copy the matching `starters/<type>/ci.yml` to `.github/workflows/ci.yml` in your repo.
2. Set `push.branches` to the repo's default branch (the starters say `main`).
3. For several types (e.g. Python + Docker) put each starter's job under one
   `jobs:` block in the same `ci.yml` (job names are already distinct).
4. Open a PR; the workflow runs on `pull_request` and on pushes to the default branch.
   Doc-only changes (`docs/**`, `**.md`) are ignored. In-progress runs are
   cancelled on pull requests only.

## Bumping the pinned SHA

Starters call the reusable workflow as
`Solo-Pr3neur/ci-templates/.github/workflows/<type>.yml@<full-sha> # v1`.
To move a repo to newer templates:

```bash
gh api repos/Solo-Pr3neur/ci-templates/commits/v1 --jq .sha   # SHA the moving v1 tag points at
```

Replace the SHA in the repo's `ci.yml` (keep the `# v1` comment). Dependabot's
`github-actions` ecosystem can also bump these pins. Releases: `v1.0.0` is
immutable; `v1` moves forward with compatible changes; breaking changes get `v2`.

## Notes

- **Public reusable workflows are callable from private repos in any org.**
- **Minutes are billed to the calling repo's owner**, not to this repo. If the
  caller's account has no Actions minutes left, the run will not start.
- No PATs. The check workflows only use `GITHUB_TOKEN`. `promote.yml` alone takes the GitHub App key, passed
  explicitly (never `secrets: inherit`), and runs only on pushes to `staging`.
- Self-test: [`lint-workflows.yml`](.github/workflows/lint-workflows.yml) runs
  `actionlint` on every workflow and starter in this repo.
