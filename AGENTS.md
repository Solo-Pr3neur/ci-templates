# ci-templates: reusable GitHub Actions workflows and starters. Docs map: [docs/README.md](docs/README.md)

## Instructions for coding agents in other repos

When you set up a new project, or first touch a project that has **no**
`.github/workflows/`, add CI from this repo's starters.

0. Decide the branch model (README "Branch model"): a **deployed** project gets `staging` + `main`
   and `starters/deployed/ci.yml`; a library, tool or config repo stays `main` only.
   For a deployed project, create and push `staging` from `main` right away. Setting deploy secrets
   and environments is the user's step: list it as an operator step, don't do it.

0a. Write `.github/repo-profile.json` with the repo's type (`tool`, `product`, `site`, `client`, `private`) and add
   the `LICENSE` and package `license` that type needs (global rules, "Licences"; README "Licence check"). Unsure of
   the type: ask the user. Copy `starters/docs/docs.yml` so CI checks it.

1. Detect the project type from its files:
   - `package.json` + `tsconfig.json` → `starters/node-ts/ci.yml`
   - `requirements.txt` or `pyproject.toml` → `starters/python/ci.yml`
   - `go.mod` → `starters/go/ci.yml`
   - `Dockerfile` → also `starters/docker-build/ci.yml` (combine jobs in one `ci.yml`)
   - plain HTML site that deploys to GitHub Pages → `starters/static-pages/ci.yml`; otherwise no CI
   - docs / agent-workspace repos with no code → **no CI**
2. Copy the starter(s) into `.github/workflows/ci.yml`, set `push.branches` to the
   repo's default branch (the deployed starter already lists `staging` and `main`),
   keep the pinned `uses:` SHA and its `# v1` comment.
3. Run the same commands locally first (lint/test/build). Fix workflow inputs only;
   never change application code just to make CI pass — report failures instead.
4. Open a PR; never push directly to `main`. In a repo with `staging`, the PR targets `staging`.
5. Never add PATs or other secrets. Use the built-in `GITHUB_TOKEN`; keep
   `permissions: contents: read` and raise permissions per job only when required.
   The one exception is auto-promote, which uses the GitHub App key, passed explicitly to
   `promote.yml` and only from pushes to `staging`.
6. Pin any additional third-party action to a full commit SHA with a `# vX.Y.Z` comment.

## Verify (changes to this repo)
- `python3 -I scripts/test_docs_check.py` (docs-check self-test)
- `python3 -I scripts/test_licence_check.py` (licence-check and sweep self-test)
- `actionlint .github/workflows/*.yml starters/*/*.yml` (CI runs it in `lint-workflows.yml`)
