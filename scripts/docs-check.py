#!/usr/bin/env python3
"""Check a repo's Markdown against the docs standard.

    python3 -I docs-check.py [REPO] [--all] [--github] [--today YYYY-MM-DD]

REPO      repo root (default: current directory)
--all     also check untracked files (CI checks tracked files only)
--github  print GitHub Actions annotations
Exit 1 when there are errors; warnings never fail.

The standard (agent-config, global AGENTS.md "Docs and Markdown"):
- docs/reference, docs/decisions (NNNN-slug.md), docs/runbooks (no date in the name), docs/work (expires);
- every file under docs/ has front matter: type, title, updated (+ expires for work);
- docs/README.md is the map: it links every reference, decision and runbook doc; `## Exempt` lists tool-owned folders and product files;
- INBOX.md (tab-rescue / yt-extract routing inbox, one ## section per source) is allowed at the root and
  one folder down (a module folder such as venture-os's component-N-*/);
- any other .md is runaway, apart from the allowed places below;
- CLAUDE.md contains only `@AGENTS.md`; AGENTS.md over ~60 lines is a warning.
Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

TYPES = {"reference", "decision", "runbook", "work"}
ROOT_FILES = {"readme", "changelog", "contributing", "security", "license", "notice", "code_of_conduct"}
SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "docker", ".git", ".venv", "venv", "__pycache__",
             ".next", "coverage", "target", ".playwright-mcp"}
INBOX = "INBOX.md"   # the routing inbox: root or a top-level module folder
ALLOWED_PREFIXES = (".github/", ".claude/agents/", ".claude/skills/", ".changeset/")
DATE_IN_NAME = re.compile(r"(19|20)\d\d-(0[1-9]|1[0-2])")
DECISION_NAME = re.compile(r"^\d{4}-[a-z0-9][a-z0-9-]*\.md$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
AGENTS_SOFT_CAP = 60


def git_md_files(repo: Path, include_untracked: bool) -> list[str]:
    cmd = ["git", "-c", "core.quotePath=false", "-C", str(repo), "ls-files", "-z"]
    if include_untracked:
        cmd += ["-c", "-o", "--exclude-standard"]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout.decode()
    files = sorted({f for f in out.split("\0") if f.lower().endswith(".md")})
    return [f for f in files if not set(PurePosixPath(f).parts[:-1]) & SKIP_DIRS]


def front_matter(text: str) -> dict[str, str] | None:
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end == -1:
        return None
    fm = {}
    for line in text[4:end].splitlines():
        line = line.split(" #", 1)[0].rstrip()
        if ":" in line and not line.startswith(" "):
            key, value = line.split(":", 1)
            fm[key.strip()] = value.strip().strip("'\"")
    return fm


def exempt_paths(map_text: str) -> tuple[list[str], set[str]]:
    """Backticked paths under `## Exempt` in docs/README.md: folders (ending in /) and single files."""
    m = re.search(r"^## Exempt\s*$(.*?)(?=^## |\Z)", map_text, re.M | re.S)
    if not m:
        return [], set()
    paths = re.findall(r"`([^`]+)`", m.group(1))
    dirs = [p.strip("/") + "/" for p in paths if p.endswith("/")]
    files = {p.removeprefix("./") for p in paths if not p.endswith("/")}
    return dirs, files


def map_links(map_text: str) -> set[str]:
    """Relative link targets in the map, as repo paths under docs/."""
    links = set()
    for target in re.findall(r"\]\(([^)\s#]+)", map_text):
        if "://" in target or target.startswith("mailto:"):
            continue
        links.add(str(PurePosixPath("docs") / target).replace("/./", "/"))
    return {str(PurePosixPath(*_norm(PurePosixPath(t).parts))) for t in links}


def _norm(parts):
    out = []
    for p in parts:
        if p == "..":
            if out:
                out.pop()
        elif p not in (".", ""):
            out.append(p)
    return out


def in_skill_folder(repo: Path, rel: str) -> bool:
    p = PurePosixPath(rel).parent
    while str(p) not in ("", "."):
        if (repo / p / "SKILL.md").is_file():
            return True
        p = p.parent
    return False


def check(repo: Path, include_untracked: bool, today: dt.date):
    errors, warnings = [], []
    err = lambda f, m: errors.append((f, m))
    warn = lambda f, m: warnings.append((f, m))

    files = git_md_files(repo, include_untracked)
    map_path = repo / "docs" / "README.md"
    map_text = map_path.read_text(encoding="utf-8", errors="replace") if map_path.is_file() else ""
    if not map_text:
        err("docs/README.md", "missing: every repo has a docs map (template: agent-config skills/docs-tidy)")
    exempt, exempt_files = exempt_paths(map_text)
    linked = map_links(map_text)
    for target in sorted(linked):
        if target.startswith("docs/") and target.endswith(".md") and not (repo / target).exists():
            err("docs/README.md", f"links to a missing file: {target}")

    for rel in files:
        path = repo / rel
        if not path.is_file():
            continue
        name = PurePosixPath(rel).name
        parts = PurePosixPath(rel).parts
        if rel in exempt_files or any(rel.startswith(d) for d in exempt):
            continue

        if name in ("AGENTS.md", "CLAUDE.md"):
            if name == "CLAUDE.md":
                body = path.read_text(encoding="utf-8", errors="replace").strip()
                if body != "@AGENTS.md":
                    err(rel, "CLAUDE.md must contain only `@AGENTS.md` (move its content into AGENTS.md)")
                elif not (path.parent / "AGENTS.md").is_file():
                    err(rel, "points at AGENTS.md, but there is none next to it")
            elif len(parts) == 1:
                n = path.read_text(encoding="utf-8", errors="replace").count("\n")
                if n > AGENTS_SOFT_CAP:
                    warn(rel, f"{n} lines (soft cap {AGENTS_SOFT_CAP}): apply the one-line test")
            continue

        if parts[0] == "docs":
            if rel == "docs/README.md":
                continue
            fm = front_matter(path.read_text(encoding="utf-8", errors="replace"))
            if fm is None:
                err(rel, "no front matter (type, title, updated)")
                continue
            kind = fm.get("type", "")
            if kind not in TYPES:
                err(rel, f"type is '{kind}', expected one of {', '.join(sorted(TYPES))}")
            if not fm.get("title"):
                err(rel, "no title")
            if not ISO_DATE.match(fm.get("updated", "")):
                err(rel, "updated is not a YYYY-MM-DD date")
            if kind == "work":
                exp = fm.get("expires", "")
                if not ISO_DATE.match(exp):
                    err(rel, "work doc without an expires date (YYYY-MM-DD)")
                elif dt.date.fromisoformat(exp) < today:
                    warn(rel, f"expired on {exp}: the sweep folds its facts into Reference and deletes it")
            else:
                if rel not in linked:
                    err(rel, "not listed in the docs map (docs/README.md)")
                if kind == "runbook" and DATE_IN_NAME.search(name):
                    err(rel, "runbook with a date in its name: it's a work doc (docs/work/) or needs a general name")
                if kind == "decision" and not DECISION_NAME.match(name):
                    warn(rel, "decision files are named NNNN-slug.md")
            continue

        if len(parts) == 1 and PurePosixPath(name).stem.lower() in ROOT_FILES:
            continue
        if name.lower() == "readme.md":
            continue
        if name == INBOX and len(parts) <= 2:
            continue
        if rel.startswith(ALLOWED_PREFIXES) or name == "SKILL.md" or in_skill_folder(repo, rel):
            continue
        err(rel, "runaway Markdown: move it under docs/ (raw material belongs gitignored in _inputs/), "
                 "or list it (or its tool-owned folder) under ## Exempt in the map")
    return errors, warnings, len(files)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("repo", nargs="?", default=".")
    ap.add_argument("--all", action="store_true", help="include untracked files")
    ap.add_argument("--github", action="store_true", help="GitHub Actions annotations")
    ap.add_argument("--today", help=argparse.SUPPRESS)
    a = ap.parse_args()
    repo = Path(a.repo).resolve()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    try:
        errors, warnings, n = check(repo, a.all, today)
    except subprocess.CalledProcessError:
        print(f"{repo}: not a git repository", file=sys.stderr)
        return 2
    for level, items in (("error", errors), ("warning", warnings)):
        for f, m in items:
            print(f"::{level} file={f}::{m}" if a.github else f"{level}: {f}: {m}")
    print(f"docs-check: {n} Markdown files, {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
