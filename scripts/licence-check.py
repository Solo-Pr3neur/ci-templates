#!/usr/bin/env python3
"""Check that a repo's licence, package metadata and visibility match the type it declares.

    python3 -I licence-check.py [REPO] [--visibility public|private|internal] [--no-deps] [--github]

REPO          repo root (default: current directory); only tracked files are checked
--visibility  without it, asked from GitHub with `gh api repos/$GITHUB_REPOSITORY`
--no-deps     skip the dependency licence check (it installs packages)
--github      print GitHub Actions annotations
Exit 1 when there are errors, 2 when the check could not run; warnings never fail.

The type is declared in .github/repo-profile.json:
    {"type": "tool|product|site|client|private", "holder": "who holds the copyright (tool, product, site)",
     "public_reason": "why a client repo is public", "vendored": ["extra/third-party/folder"],
     "dependency_exceptions": [{"name": "package or pattern*", "reason": "why it is fine"}]}
A private repo without a profile only gets warnings. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
from fnmatch import fnmatchcase
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

PROFILE = ".github/repo-profile.json"
TYPES = ("tool", "product", "site", "client", "private")
TEXTS = Path(__file__).with_name("licences")
ROOT_LICENCE = re.compile(r"^(licen[cs]e|copying)(\.(md|txt))?$", re.I)
NOTICE = re.compile(r"^notice(\.(md|txt))?$", re.I)
# A licence file that covers the third-party files in its folder.
COVERING = re.compile(r"^((licen[cs]e|copying|notice|ofl)([-._].*)?|.+-licen[cs]e(\.\w+)?)$", re.I)
VENDOR_NAMES = {"vendor", "vendored", "third_party"}
ASSET = re.compile(r"(\.(ttf|otf|woff2?)|\.min\.js)$", re.I)
SKIP_PARTS = {"node_modules", ".ci-templates"}
COPYRIGHT_LINE = re.compile(r"^\s*copyright\s*(\(c\)|©)", re.I)
PLACEHOLDERS = ("[COPYRIGHT HOLDER", "<year>")

# expected package `license` per type; None = the field may be absent
EXPECTED = {
    "tool": {"MIT"},
    "site": {"MIT"},
    "product": {"AGPL-3.0-only"},
    "client": {"UNLICENSED", "LicenseRef-Proprietary"},
    "private": {"UNLICENSED", "LicenseRef-Proprietary", None},
}

ALLOWED = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0", "Unlicense",
           "OFL-1.1", "MPL-2.0"}
PRODUCT_ALLOWED = {f"{family}{suffix}" for family in ("GPL-3.0", "AGPL-3.0", "LGPL-2.1", "LGPL-3.0")
                   for suffix in ("", "-only", "-or-later", "+")} | {"GPL-2.0-or-later", "GPL-2.0+"}
# names that package metadata uses instead of SPDX identifiers
ALIASES = {
    "mit license": "MIT",
    "apache 2.0": "Apache-2.0", "apache license 2.0": "Apache-2.0", "apache software license": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0",
    "bsd": "BSD-3-Clause", "bsd license": "BSD-3-Clause", "3-clause bsd license": "BSD-3-Clause",
    "isc license": "ISC", "isc license (iscl)": "ISC",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "the unlicense (unlicense)": "Unlicense",
    "cc0 1.0 universal (cc0 1.0) public domain dedication": "CC0-1.0",
}
GO_LICENSES = "github.com/google/go-licenses/v2@v2.0.1"


class Report:
    def __init__(self) -> None:
        self.errors: list[tuple[str, str]] = []
        self.warnings: list[tuple[str, str]] = []
        self.advisory = False   # no profile in a private repo: nothing may fail

    def err(self, file: str, message: str) -> None:
        (self.warnings if self.advisory else self.errors).append((file, message))

    def warn(self, file: str, message: str) -> None:
        self.warnings.append((file, message))


def tracked_files(repo: Path) -> list[str]:
    out = subprocess.run(["git", "-c", "core.quotePath=false", "-C", str(repo), "ls-files", "-z"],
                         capture_output=True, check=True).stdout.decode(errors="replace")
    return [f for f in out.split("\0") if f and not set(PurePosixPath(f).parts) & SKIP_PARTS]


def read(repo: Path, rel: str) -> str:
    try:
        return (repo / rel).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def load_profile(repo: Path, files: list[str], report: Report) -> dict | None:
    if PROFILE not in files:
        return None
    try:
        profile = json.loads(read(repo, PROFILE))
        assert isinstance(profile, dict)
    except (ValueError, AssertionError):
        report.err(PROFILE, "not a JSON object")
        return {}
    if profile.get("type") not in TYPES:
        report.err(PROFILE, f"type is {profile.get('type')!r}, expected one of {', '.join(TYPES)}")
    for key in ("vendored", "dependency_exceptions"):
        if not isinstance(profile.get(key, []), list):
            report.err(PROFILE, f"{key} must be a list")
            profile[key] = []
    return profile


# ---- licence text ---------------------------------------------------------------------------------------------

def normalise(text: str) -> str:
    text = text.split("END OF TERMS AND CONDITIONS")[0]   # the appendix after the GPL family is free-form
    lines = [line for line in text.splitlines() if not COPYRIGHT_LINE.match(line)
             and line.strip().lower() not in ("mit license", "the mit license", "the mit license (mit)")]
    return " ".join(" ".join(lines).split()).replace("https://", "http://")


def same_text(text: str, name: str, preamble_ok: bool = False) -> bool:
    official = normalise((TEXTS / name).read_text(encoding="utf-8"))
    found = normalise(text)
    return found.endswith(official) if preamble_ok else found == official


def names_holder(text: str, holder: str) -> bool:
    line = re.compile(r"^\s*copyright\s*(?:\(c\)|©)\s*\d{4}(?:\s*-\s*\d{4})?,?\s+" + re.escape(holder) + r"\.?\s*$",
                      re.I | re.M)
    return bool(line.search(text))


def check_licence(repo: Path, files: list[str], profile: dict, public: bool, report: Report) -> None:
    kind = profile.get("type")
    root = [f for f in files if "/" not in f and ROOT_LICENCE.match(f)]
    notices = [f for f in files if "/" not in f and NOTICE.match(f)]
    if kind == "site" and not notices:
        report.err("NOTICE.md", "a site reserves its content and brand in a root NOTICE")
    if kind == "private" or kind not in TYPES:
        return
    if not root:
        if kind == "product" and not public:
            return
        report.err("LICENSE", f"a {kind} repo needs a root LICENSE")
        return
    name, text = root[0], read(repo, root[0])

    if kind == "client":
        if not same_text(text, "PROPRIETARY.txt"):
            report.err(name, "a client repo carries the 'All rights reserved' text (ci-templates "
                             "scripts/licences/PROPRIETARY.txt)")
        if any(p in text for p in PLACEHOLDERS):
            message = "the copyright holder or year is still blank: take it from the contract, never guess"
            (report.err if public else report.warn)(name, message)
        return

    wanted = "AGPL-3.0.txt" if kind == "product" else "MIT.txt"
    if not same_text(text, wanted, preamble_ok=kind == "product"):
        report.err(name, f"not the {wanted.removesuffix('.txt')} text that a {kind} repo uses")
    holder = str(profile.get("holder") or "").strip()
    if not holder:
        report.err(PROFILE, f"a {kind} repo names its copyright holder in `holder`")
        return
    places = [text] + ([read(repo, n) for n in notices] if kind == "product" else [])
    if not any(names_holder(t, holder) for t in places):
        report.err(name, f"no line 'Copyright (c) <year> {holder}'")


# ---- package metadata -----------------------------------------------------------------------------------------

def vendor_root(rel: str, extra: list[str]) -> str | None:
    """The outermost vendored folder that holds this file, if any."""
    parts = PurePosixPath(rel).parts
    for i, part in enumerate(parts[:-1]):
        folder = "/".join(parts[:i + 1])
        if part in VENDOR_NAMES or folder in extra:
            return folder
    return None


def declared_licence(rel: str, text: str) -> tuple[bool, str | None, dict]:
    """(is a package manifest, its licence, the parsed data)"""
    name = PurePosixPath(rel).name
    if name in ("package.json", "composer.json"):
        data = json.loads(text)
        if not any(k in data for k in ("name", "license", "dependencies", "require", "scripts")):
            return False, None, data   # e.g. a folder's {"type": "module"}
        value = data.get("license")
        if isinstance(value, list):
            value = " OR ".join(value)
        return True, value, data
    data = tomllib.loads(text)
    if name == "Cargo.toml":
        package = data.get("package")
        return (False, None, data) if package is None else (True, package.get("license"), data)
    project = data.get("project") or data.get("tool", {}).get("poetry")
    if project is None:
        return False, None, data   # only tool settings
    value = project.get("license")
    return True, value.get("text") if isinstance(value, dict) else value, data


MANIFESTS = ("package.json", "composer.json", "Cargo.toml", "pyproject.toml")


def check_metadata(repo: Path, files: list[str], profile: dict, report: Report) -> None:
    kind = profile.get("type")
    if kind not in TYPES:
        return
    licensed = any("/" not in f and ROOT_LICENCE.match(f) for f in files)
    for rel in files:
        name = PurePosixPath(rel).name
        if name not in MANIFESTS or vendor_root(rel, profile.get("vendored", [])):
            continue
        try:
            is_manifest, found, data = declared_licence(rel, read(repo, rel))
        except (ValueError, TypeError, AttributeError):
            report.err(rel, "cannot be read")
            continue
        if not is_manifest:
            continue
        expected = EXPECTED[kind]
        if kind == "product" and not licensed:
            expected = EXPECTED["private"] | expected
        if kind == "client" and name == "composer.json":
            expected = {"proprietary"}
        if found not in expected:
            wanted = " or ".join(sorted(e for e in expected if e))
            report.err(rel, f"license is {found!r}; a {kind} repo declares {wanted}")
        if kind == "client" and name == "package.json" and data.get("private") is not True:
            report.err(rel, 'a client package sets "private": true')


# ---- vendored files -------------------------------------------------------------------------------------------

def check_vendored(files: list[str], profile: dict, report: Report) -> None:
    extra = [str(p).strip("/") for p in profile.get("vendored", [])]
    covered_dirs = {str(PurePosixPath(f).parent) for f in files if COVERING.match(PurePosixPath(f).name)}
    covered_dirs.discard(".")   # the repo's own licence says nothing about third-party files
    bare: set[str] = set()
    for rel in files:
        path = PurePosixPath(rel)
        root = vendor_root(rel, extra)
        if root is None and not ASSET.search(path.name):
            continue
        if COVERING.match(path.name) or path.name.lower() in ("readme.md", "modules.txt"):
            continue
        folder = path.parent
        while str(folder) != ".":
            if str(folder) in covered_dirs or str(folder) == root:
                break
            folder = folder.parent
        if str(folder) not in covered_dirs:
            bare.add(str(path.parent))
    for folder in sorted(bare):
        report.err(folder, "third-party files without a licence text (LICENSE, COPYING, OFL or NOTICE) in this "
                           "folder or above it")


# ---- dependency licences --------------------------------------------------------------------------------------

def allowed(expression: str, permitted: set[str]) -> bool:
    """Evaluate an SPDX expression: any side of OR, every side of AND. Anything unreadable is not allowed."""
    text = ALIASES.get(expression.strip().lower(), expression.strip())
    text = re.sub(r"\s+WITH\s+[\w.-]+", "", text)
    tokens = re.findall(r"\(|\)|[^\s()]+", text)
    pos = 0

    def either() -> bool:
        nonlocal pos
        value = both()
        while pos < len(tokens) and tokens[pos] == "OR":
            pos += 1
            value = both() or value
        return value

    def both() -> bool:
        nonlocal pos
        value = one()
        while pos < len(tokens) and tokens[pos] == "AND":
            pos += 1
            value = one() and value
        return value

    def one() -> bool:
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError
        token = tokens[pos]
        pos += 1
        if token == "(":
            value = either()
            pos += 1
            return value
        return token in permitted

    try:
        value = either()
    except ValueError:
        return False
    return value and pos == len(tokens)


def run(cmd: list[str], cwd: Path, env: dict | None = None) -> str:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env={**os.environ, **(env or {})})
    if done.returncode:
        tail = " | ".join((done.stderr or done.stdout).strip().splitlines()[-3:])
        raise RuntimeError(f"`{' '.join(cmd[:4])}` failed: {tail}")
    return done.stdout


def npm_deps(lock_text: str) -> list[tuple[str, str]]:
    """Production packages and their licence from package-lock.json (lockfile version 2 or 3): no install needed."""
    lock = json.loads(lock_text)
    if "packages" not in lock:
        raise RuntimeError("lockfile version 1 records no licences: regenerate it with a current npm")
    found = []
    for key, info in lock["packages"].items():
        if "node_modules/" not in key or info.get("dev") or info.get("link") or info.get("extraneous"):
            continue
        name = info.get("name") or key.rsplit("node_modules/", 1)[1]
        value = info.get("license")
        found.append((name, value if isinstance(value, str) else "unknown"))
    return found


def pnpm_deps(listing: str) -> list[tuple[str, str]]:
    """Output of `pnpm licenses list --prod --json`: {licence: [{name, ...}]}."""
    if not listing.lstrip().startswith("{"):
        return []   # pnpm prints a sentence when there are no production dependencies
    return [(p["name"], licence) for licence, packages in json.loads(listing).items() for p in packages]


PY_DUMP = """
import json
from importlib.metadata import distributions
out = []
for d in distributions():
    m = d.metadata
    name = m["Name"]
    if name.lower() in ("pip", "setuptools", "wheel"):
        continue
    classifiers = [c.split("::")[-1].strip() for c in m.get_all("Classifier", []) if c.startswith("License ::")]
    classifiers = [c for c in classifiers if c != "OSI Approved"]
    short = (m.get("License") or "").strip()
    licence = m.get("License-Expression") or " OR ".join(classifiers)
    if not licence and short and len(short) < 60 and "\\n" not in short:
        licence = short
    out.append([name, licence or "unknown"])
print(json.dumps(out))
"""


def python_deps(repo: Path, requirements: list[str]) -> list[tuple[str, str]]:
    with tempfile.TemporaryDirectory() as tmp:
        run([sys.executable, "-m", "venv", f"{tmp}/venv"], repo)
        python = f"{tmp}/venv/bin/python"
        # wheels only: installing a source package would run its code
        run([python, "-m", "pip", "install", "--quiet", "--only-binary=:all:", *requirements], repo)
        found = json.loads(run([python, "-c", PY_DUMP], Path(tmp)))
    # a classifier list such as "MIT License OR Apache Software License"
    return [(name, " OR ".join(ALIASES.get(p.strip().lower(), p.strip()) for p in licence.split(" OR ")))
            for name, licence in found]


def go_deps(folder: Path) -> list[tuple[str, str]]:
    own = re.search(r"^module\s+(\S+)", read(folder, "go.mod"), re.M)
    listing = run(["go", "run", GO_LICENSES, "report", "./..."], folder, {"GOFLAGS": "-mod=mod"})
    return [(row[0], "unknown" if row[2] == "Unknown" else row[2])
            for row in csv.reader(io.StringIO(listing)) if len(row) >= 3
            and not (own and row[0].startswith(own.group(1)))]


def collect_deps(repo: Path, files: list[str], profile: dict, report: Report):
    """Yield (manifest, [(package, licence)])."""
    own = [f for f in files if not vendor_root(f, profile.get("vendored", []))]
    folders = {name: sorted({str(PurePosixPath(f).parent) for f in own if PurePosixPath(f).name == name})
               for name in ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "requirements.txt",
                            "pyproject.toml", "go.mod", "Cargo.lock", "composer.lock", "bun.lock", "bun.lockb")}
    jobs = []
    for d in folders["package-lock.json"]:
        jobs.append((d, "package-lock.json", lambda d=d: npm_deps(read(repo / d, "package-lock.json"))))
    env = {"COREPACK_ENABLE_DOWNLOAD_PROMPT": "0", "CI": "true"}
    for d in folders["pnpm-lock.yaml"]:
        def pnpm(d=d):
            run(["corepack", "pnpm", "install", "--frozen-lockfile", "--ignore-scripts", "--ignore-pnpmfile"],
                repo / d, env)
            return pnpm_deps(run(["corepack", "pnpm", "licenses", "list", "--prod", "--json"], repo / d, env))
        jobs.append((d, "pnpm-lock.yaml", pnpm))
    for d in folders["requirements.txt"]:
        jobs.append((d, "requirements.txt", lambda d=d: python_deps(repo / d, ["-r", "requirements.txt"])))
    for d in folders["pyproject.toml"]:
        if d in folders["requirements.txt"]:
            continue
        try:
            wanted = tomllib.loads(read(repo / d, "pyproject.toml")).get("project", {}).get("dependencies", [])
        except ValueError:
            wanted = []
        if wanted:
            jobs.append((d, "pyproject.toml", lambda d=d, w=wanted: python_deps(repo / d, w)))
    for d in folders["go.mod"]:
        jobs.append((d, "go.mod", lambda d=d: go_deps(repo / d)))
    for name in ("yarn.lock", "bun.lock", "bun.lockb", "Cargo.lock", "composer.lock"):
        for d in folders[name]:
            report.warn(str(PurePosixPath(d, name)), "dependency licences are not checked for this format")

    for d, name, job in jobs:
        manifest = str(PurePosixPath(d, name))
        try:
            yield manifest, job()
        except (RuntimeError, ValueError, OSError, KeyError) as problem:
            report.err(manifest, f"dependency licences could not be read: {problem}")


def check_dependencies(repo: Path, files: list[str], profile: dict, report: Report) -> None:
    kind = profile.get("type")
    if kind not in TYPES or kind == "private":
        return
    permitted = ALLOWED | PRODUCT_ALLOWED if kind == "product" else ALLOWED
    excepted = set()
    for entry in profile.get("dependency_exceptions", []):
        if isinstance(entry, dict) and entry.get("name") and str(entry.get("reason", "")).strip():
            excepted.add(entry["name"])
        else:
            report.err(PROFILE, f"a dependency exception needs a name and a reason: {entry!r}")
    for manifest, packages in collect_deps(repo, files, profile, report):
        for name, licence in sorted(set(packages)):
            if not any(fnmatchcase(name, pattern) for pattern in excepted) and not allowed(licence, permitted):
                report.err(manifest, f"{name}: licence '{licence}' is not allowed for a {kind} repo "
                                     "(or add it to dependency_exceptions with a reason)")


# ---- run ------------------------------------------------------------------------------------------------------

def check(repo: Path, visibility: str, deps: bool = True) -> Report:
    report = Report()
    files = tracked_files(repo)
    public = visibility == "public"
    report.advisory = not public and PROFILE not in files
    profile = load_profile(repo, files, report)
    if profile is None:
        report.err(PROFILE, "missing: declare the repo's type (tool, product, site, client, private)")
        if public and not any("/" not in f and ROOT_LICENCE.match(f) for f in files):
            report.err("LICENSE", "a public repo needs a root LICENSE")
        check_vendored(files, {}, report)
        return report

    kind = profile.get("type")
    if public and kind == "private":
        report.err(PROFILE, "declared private, but the repo is public")
    if public and kind == "client" and not str(profile.get("public_reason") or "").strip():
        report.err(PROFILE, "a client repo is public only with the owner's reason in `public_reason`")
    check_licence(repo, files, profile, public, report)
    check_metadata(repo, files, profile, report)
    check_vendored(files, profile, report)
    if deps:
        check_dependencies(repo, files, profile, report)
    return report


def github_visibility() -> str:
    name = os.environ.get("GITHUB_REPOSITORY")
    if not name:
        raise RuntimeError("give --visibility, or set GITHUB_REPOSITORY")
    return run(["gh", "api", f"repos/{name}", "--jq", ".visibility"], Path.cwd()).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("repo", nargs="?", default=".")
    ap.add_argument("--visibility", choices=["public", "private", "internal"])
    ap.add_argument("--no-deps", action="store_true", help="skip the dependency licence check")
    ap.add_argument("--github", action="store_true", help="GitHub Actions annotations")
    a = ap.parse_args()
    try:
        report = check(Path(a.repo).resolve(), a.visibility or github_visibility(), not a.no_deps)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as problem:
        print(f"licence-check could not run: {problem}", file=sys.stderr)
        return 2
    for level, items in (("error", report.errors), ("warning", report.warnings)):
        for f, m in items:
            m = " ".join(m.split())
            print(f"::{level} file={f}::{m}" if a.github else f"{level}: {f}: {m}")
    print(f"licence-check: {len(report.errors)} error(s), {len(report.warnings)} warning(s)")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
