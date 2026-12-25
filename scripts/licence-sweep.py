#!/usr/bin/env python3
"""Report public repos without a licence or a repo profile, including repos that have no CI.

    LICENCE_SWEEP_OWNERS="owner1 owner2" python3 -I licence-sweep.py

LICENCE_SWEEP_OWNERS  users or organisations to list (space or comma separated)
LICENCE_SWEEP_EXEMPT  owner/name entries to leave out
Reads public data through `gh`. Forks, archived and empty repos are skipped. Exit 1 when something is missing.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

LICENCE = re.compile(r"^(licen[cs]e|copying)(\.(md|txt))?$", re.I)
PROFILE = ".github/repo-profile.json"


def gh(path: str, *args: str) -> str:
    return subprocess.run(["gh", "api", path, *args], capture_output=True, text=True, check=True).stdout


def public_repos(owner: str) -> list[dict]:
    out = gh(f"users/{owner}/repos?type=owner&per_page=100", "--paginate", "--jq", ".[]")
    return [json.loads(line) for line in out.splitlines() if line]


def contents(repo: str) -> tuple[list[str], bool]:
    """(names at the root, whether there is a profile)"""
    names = gh(f"repos/{repo}/contents", "--jq", ".[].name").split()
    has_profile = ".github" in names and "repo-profile.json" in gh(f"repos/{repo}/contents/.github", "--jq",
                                                                  ".[].name").split()
    return names, has_profile


def problems(repos: list[dict], look, exempt: set[str]) -> list[tuple[str, str]]:
    found = []
    for repo in repos:
        name = repo["full_name"]
        if (repo.get("private") or repo.get("fork") or repo.get("archived") or not repo.get("size")
                or name in exempt):
            continue
        names, has_profile = look(name)
        if not any(LICENCE.match(n) for n in names):
            found.append((name, "no root LICENSE"))
        if not has_profile:
            found.append((name, f"no {PROFILE}"))
    return found


def words(value: str) -> list[str]:
    return [w for w in re.split(r"[\s,]+", value) if w]


def main() -> int:
    owners = words(os.environ.get("LICENCE_SWEEP_OWNERS", ""))
    if not owners:
        print("set LICENCE_SWEEP_OWNERS", file=sys.stderr)
        return 2
    repos = [r for owner in owners for r in public_repos(owner)]
    found = problems(repos, contents, set(words(os.environ.get("LICENCE_SWEEP_EXEMPT", ""))))
    for name, message in found:
        print(f"::error title={name}::{message}")
    print(f"licence-sweep: {len(repos)} public repos listed, {len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
