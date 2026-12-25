---
type: runbook
title: Make a repo public
updated: 2026-12-25
---

# Make a repo public

For the repo's owner. An agent may prepare the evidence for steps 2 to 7; the owner decides and does step 8.
Do not go on while a step is open.

1. **Ownership.** You own all of it: contract, co-authors and client consent checked.
2. **Secrets.** Scan the whole history, not only the current files (`gitleaks git .`). Rotate anything found.
3. **People and clients.** No personal data, client names, private links, raw material or recordings, in files,
   history, issues or PRs.
4. **Assets.** You have the right to publish every image, font, video and copied text.
5. **Copied code.** Code pasted from elsewhere (AI output and forums included) is traced to a licence, or removed.
6. **Licence.** `.github/repo-profile.json` has the public type, the licence check is green with
   `--visibility public`, and the README states the licence:

   ```bash
   python3 -I <ci-templates>/scripts/licence-check.py . --visibility public
   ```

7. **CI output.** Actions logs, artifacts and releases are reviewed; they become public too.
8. **Flip the visibility** in the repo's settings, then check that the docs workflow ran on the `public` event.

**Check:** the run is green.
**Rollback:** make the repo private again. Copies and forks made meanwhile stay out there.
