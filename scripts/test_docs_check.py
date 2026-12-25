#!/usr/bin/env python3
"""Self-test for docs-check.py: builds throwaway repos and checks each rule. Run: python3 -I scripts/test_docs_check.py"""
import subprocess, sys, tempfile
from pathlib import Path

CHECK = Path(__file__).with_name("docs-check.py")
MAP = """# docs
## Reference
- [Domain](reference/domain.md)
## Decisions
- [0001 Use Postgres](decisions/0001-use-postgres.md)
## Runbooks
- [Deploy](runbooks/deploy.md)
## Work
[work/](work/)
## Exempt
- `projects-feedback/`: Forge state
"""
FM = "---\ntype: {t}\ntitle: T\nupdated: 2026-12-01\n{extra}---\n\n# T\n"
GOOD = {
    "README.md": "# r\n", "AGENTS.md": "# r\n", "CLAUDE.md": "@AGENTS.md\n", "LICENSE.md": "MIT\n", "NOTICE.md": "x\n",
    "docs/README.md": MAP,
    "docs/reference/domain.md": FM.format(t="reference", extra=""),
    "docs/decisions/0001-use-postgres.md": FM.format(t="decision", extra=""),
    "docs/runbooks/deploy.md": FM.format(t="runbook", extra=""),
    "docs/work/2026-12-01-plan.md": FM.format(t="work", extra="expires: 2026-12-31\n"),
    "src/README.md": "# code folder readme\n",
    ".github/pull_request_template.md": "x\n",
    ".claude/skills/x/SKILL.md": "x\n", "tools/skill-a/SKILL.md": "x\n", "tools/skill-a/references/r.md": "x\n",
    "projects-feedback/p1/JOURNAL.md": "x\n",
    "node_modules/pkg/notes.md": "x\n",
}

def run(files, today="2026-12-09", extra_args=()):
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        subprocess.run(["git", "-C", str(repo), "add", "-A", "-f"], check=True)
        r = subprocess.run([sys.executable, "-I", str(CHECK), str(repo), "--today", today, *extra_args],
                           capture_output=True, text=True)
        return r.returncode, r.stdout

def expect(name, files, code, *needles, today="2026-12-09"):
    rc, out = run(files, today)
    ok = rc == code and all(n in out for n in needles)
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        print(out)
    return ok

def changed(**kw):
    f = dict(GOOD)
    for k, v in kw.items():
        k = k.replace("__", "/").replace("_DOT_", ".")
        if v is None:
            f.pop(k, None)
        else:
            f[k] = v
    return f

results = [
    expect("clean repo passes", GOOD, 0, "0 error(s), 0 warning(s)"),
    expect("missing map", changed(docs__README_DOT_md=None), 1, "docs/README.md: missing"),
    expect("runaway file", changed(**{"NOTES_DOT_md": "x"}), 1, "NOTES.md: runaway"),
    expect("runaway in _inputs", changed(_inputs__next_session_DOT_md="x"), 1, "runaway"),
    expect("no front matter", changed(docs__reference__domain_DOT_md="# no header\n"), 1, "no front matter"),
    expect("bad type", changed(docs__reference__domain_DOT_md=FM.format(t="notes", extra="")), 1, "type is 'notes'"),
    expect("work without expires", changed(docs__work__2026_12_01_plan_DOT_md=FM.format(t="work", extra="")), 1, "without an expires"),
    expect("expired work warns only", GOOD, 0, "expired on 2026-12-31", today="2027-01-05"),
    expect("unlisted reference", changed(docs__reference__other_DOT_md=FM.format(t="reference", extra="")), 1, "not listed in the docs map"),
    expect("map links missing file", changed(docs__runbooks__deploy_DOT_md=None), 1, "links to a missing file"),
    expect("dated runbook", changed(**{"docs/runbooks/go-live-2026-11.md": FM.format(t="runbook", extra=""),
                                       "docs/README.md": MAP + "- [Go-live](runbooks/go-live-2026-11.md)\n"}), 1, "date in its name"),
    expect("CLAUDE.md with content", changed(CLAUDE_DOT_md="# rules here\n"), 1, "must contain only"),
    expect("exempt file passes", changed(**{"FACTS.md": "x\n", "docs/README.md": MAP + "- `FACTS.md`: product file\n"}), 0,
           "0 error(s), 0 warning(s)"),
    expect("exempt file is exact, not a prefix", changed(**{"FACTS.md.bak.md": "x\n",
           "docs/README.md": MAP + "- `FACTS.md`: product file\n"}), 1, "FACTS.md.bak.md: runaway"),
    expect("INBOX.md at the root and in a module folder passes",
           changed(INBOX_DOT_md="x\n", component_1__INBOX_DOT_md="x\n"), 0, "0 error(s), 0 warning(s)"),
    expect("INBOX.md two folders down is runaway", changed(a__b__INBOX_DOT_md="x\n"), 1, "a/b/INBOX.md: runaway"),
    expect("old per-source inboxes are runaway", changed(**{"TAB-INBOX.md": "x\n"}), 1, "TAB-INBOX.md: runaway"),
    expect("long AGENTS.md warns only", changed(AGENTS_DOT_md="x\n" * 80), 0, "80 lines (soft cap 60)"),
]
sys.exit(0 if all(results) else 1)
