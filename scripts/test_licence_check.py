#!/usr/bin/env python3
"""Self-test for licence-check.py and licence-sweep.py. No network. Run: python3 -I scripts/test_licence_check.py"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lc = load("licence-check")
sweep = load("licence-sweep")

HOLDER = "Jane Doe"
MIT = (HERE / "licences/MIT.txt").read_text().replace("[year] [fullname]", f"2026 {HOLDER}")
AGPL = f"Copyright (c) 2026 {HOLDER}\n\n" + (HERE / "licences/AGPL-3.0.txt").read_text()
PROPRIETARY = (HERE / "licences/PROPRIETARY.txt").read_text()
FILLED = PROPRIETARY.replace("<year>", "2026").replace("[COPYRIGHT HOLDER - TAKE FROM THE CONTRACT]", "Acme Ltd")


def profile(kind, **more):
    return json.dumps({"type": kind, "holder": HOLDER, **more})


def pkg(licence=None, **more):
    data = {"name": "x", **more}
    if licence:
        data["license"] = licence
    return json.dumps(data)


def result(files, visibility):
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d)
        subprocess.run(["git", "init", "-q", d], check=True)
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        subprocess.run(["git", "-C", d, "add", "-A", "-f"], check=True)
        r = lc.check(repo, visibility)
    fmt = lambda items: " | ".join(f"{f}: {m}" for f, m in items)
    return len(r.errors), len(r.warnings), fmt(r.errors), fmt(r.warnings)


results = []


def expect(name, ok, detail=""):
    results.append(ok)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     {detail}"))


def passes(name, files, visibility="public", warns=0):
    errors, warnings, e, w = result(files, visibility)
    expect(name, errors == 0 and warnings == warns, f"errors: {e}\n     warnings: {w}")


def fails(name, files, needle, visibility="public"):
    errors, _, e, w = result(files, visibility)
    expect(name, errors > 0 and needle in e, f"errors: {e}\n     warnings: {w}")


def warns_only(name, files, needle):
    errors, _, e, w = result(files, "private")
    expect(name, errors == 0 and needle in w, f"errors: {e}\n     warnings: {w}")


P = ".github/repo-profile.json"
tool = {P: profile("tool"), "LICENSE": MIT, "package.json": pkg("MIT")}

# no profile
warns_only("private repo without a profile only warns", {"README.md": "x"}, "missing: declare")
warns_only("private repo without a profile: vendored code warns", {"vendor/a.js": "x"}, "without a licence text")
warns_only("private repo without a profile: broken manifest does not fail", {"package.json": "{"}, "missing")
fails("public repo without a profile fails", {"LICENSE": MIT}, "missing: declare")
fails("public repo without a licence fails", {"README.md": "x"}, "needs a root LICENSE")

# tool, site, product
passes("public MIT tool", tool)
fails("tool with another text", {**tool, "LICENSE": AGPL}, "not the MIT text")
fails("tool with an edited MIT text", {**tool, "LICENSE": MIT + "\nNo commercial use.\n"}, "not the MIT text")
fails("tool with another holder", {**tool, "LICENSE": MIT.replace(HOLDER, "Someone")}, "no line 'Copyright")
fails("tool without a holder in the profile", {**tool, P: json.dumps({"type": "tool"})}, "`holder`")
fails("tool with the wrong package licence", {**tool, "package.json": pkg("ISC")}, "declares MIT")
fails("nested package without a licence", {**tool, "web/package.json": pkg()}, "web/package.json")
passes("a folder's module marker is not a package", {**tool, "a/package.json": '{"type": "module"}'})
passes("a pyproject with only tool settings", {**tool, "pyproject.toml": "[tool.ruff]\n"})
fails("pyproject licence", {**tool, "pyproject.toml": '[project]\nname="x"\nlicense="ISC"\n'}, "declares MIT")
fails("site without NOTICE", {**tool, P: profile("site")}, "NOTICE")
passes("site with NOTICE", {**tool, P: profile("site"), "NOTICE.md": "x"})
passes("public AGPL product", {P: profile("product"), "LICENSE": AGPL, "package.json": pkg("AGPL-3.0-only")})
passes("AGPL with the holder in NOTICE",
       {P: profile("product"), "LICENSE": (HERE / "licences/AGPL-3.0.txt").read_text(),
        "NOTICE": f"Copyright (c) 2026 {HOLDER}\n"})
passes("private product without a licence", {P: profile("product"), "package.json": pkg()}, "private")
fails("public product without a licence", {P: profile("product")}, "needs a root LICENSE")
fails("product with MIT", {P: profile("product"), "LICENSE": MIT}, "not the AGPL-3.0 text")

# client, private
client = {P: json.dumps({"type": "client"}), "LICENSE": PROPRIETARY,
          "package.json": pkg("UNLICENSED", private=True)}
passes("private client with a blank holder warns", client, "private", warns=1)
passes("private client with the holder filled in", {**client, "LICENSE": FILLED}, "private")
fails("client with MIT", {**client, "LICENSE": MIT}, "All rights reserved", "private")
fails("client package not private", {**client, "package.json": pkg("UNLICENSED")}, '"private": true', "private")
fails("public client without a reason", {**client, "LICENSE": FILLED}, "public_reason")
fails("public client with a blank holder", {**client, P: json.dumps({"type": "client", "public_reason": "x"})},
      "still blank")
passes("public client with a reason",
       {**client, "LICENSE": FILLED, P: json.dumps({"type": "client", "public_reason": "portfolio"})})
passes("private repo needs no licence", {P: profile("private"), "package.json": pkg()}, "private")
fails("private type in a public repo", {P: profile("private")}, "but the repo is public")
fails("unknown type", {P: profile("library")}, "expected one of")

# vendored files
fails("vendor folder without a licence", {**tool, "app/vendor/pocketbase.umd.js": "x"}, "app/vendor")
passes("vendor folder with a licence", {**tool, "vendor/a/LICENSE": "x", "vendor/a/a.js": "x", "vendor/a/README.md": "x"})
fails("one vendored package of two is bare", {**tool, "vendor/a/LICENSE": "x", "vendor/a/a.js": "x", "vendor/b/b.js": "x"},
      "vendor/b")
fails("fonts without a licence", {**tool, "src/fonts/a.ttf": "x"}, "src/fonts")
fails("the root licence does not cover a font", {**tool, "a.woff2": "x"}, "without a licence text")
passes("a licence above the font folder", {**tool, "fonts/Inter/OFL.txt": "x", "fonts/Inter/static/a.ttf": "x"})
fails("a folder named in the profile", {**tool, P: profile("tool", vendored=["lib/copied"]), "lib/copied/a.js": "x"},
      "lib/copied")


# dependencies
def lock(**packages):
    return json.dumps({"lockfileVersion": 3, "packages": {"": {}, **{f"node_modules/{k}": v for k, v in packages.items()}}})


passes("allowed production and ignored dev dependencies",
       {**tool, "package-lock.json": lock(a={"license": "(MIT OR GPL-2.0)"}, b={"license": "GPL-3.0", "dev": True})})
fails("GPL dependency of a tool", {**tool, "package-lock.json": lock(a={"license": "GPL-3.0-only"})}, "a: licence")
fails("unknown dependency licence", {**tool, "package-lock.json": lock(a={})}, "'unknown'")
fails("old lockfile", {**tool, "package-lock.json": '{"lockfileVersion": 1}'}, "could not be read")
passes("GPL dependency of a product",
       {P: profile("product"), "LICENSE": AGPL, "package-lock.json": lock(a={"license": "GPL-3.0-only"})})
passes("an exception with a reason",
       {**tool, P: profile("tool", dependency_exceptions=[{"name": "a", "reason": "data file"}]),
        "package-lock.json": lock(a={"license": "CC-BY-4.0"})})
passes("an exception by pattern",
       {**tool, P: profile("tool", dependency_exceptions=[{"name": "@img/sharp-*", "reason": "unused at build"}]),
        "package-lock.json": lock(**{"@img/sharp-libvips-x": {"license": "LGPL-3.0-or-later"},
                                     "@img/sharp-win32-x": {"license": "LGPL-3.0-or-later"}})})
fails("an exception without a reason",
      {**tool, P: profile("tool", dependency_exceptions=[{"name": "a"}])}, "needs a name and a reason")
passes("dependencies of a private repo are not checked",
       {P: profile("private"), "package-lock.json": lock(a={"license": "GPL-3.0"})}, "private")
passes("an unsupported lockfile warns", {**tool, "yarn.lock": ""}, warns=1)

for expression, ok in [("MIT", True), ("MIT License", True), ("MIT AND ISC", True), ("MIT AND GPL-2.0", False),
                       ("GPL-2.0 OR MIT", True), ("(MIT OR Apache-2.0) AND GPL-3.0", False),
                       ("Apache-2.0 WITH LLVM-exception", True), ("SEE LICENSE IN x.txt", False),
                       ("UNLICENSED", False), ("", False)]:
    expect(f"expression {expression!r}", lc.allowed(expression, lc.ALLOWED) is ok)
expect("pnpm listing", lc.pnpm_deps('{"MIT": [{"name": "a"}], "ISC": [{"name": "b"}]}') == [("a", "MIT"), ("b", "ISC")])
expect("pnpm without dependencies", lc.pnpm_deps("No licenses in packages found\n") == [])

# sweep
repos = [{"full_name": "o/ok", "size": 1}, {"full_name": "o/bare", "size": 1}, {"full_name": "o/skip", "size": 1},
         {"full_name": "o/fork", "size": 1, "fork": True}, {"full_name": "o/old", "size": 1, "archived": True},
         {"full_name": "o/hidden", "size": 1, "private": True}, {"full_name": "o/empty", "size": 0}]
have = {"o/ok": (["LICENSE", "README.md"], True), "o/bare": (["README.md"], False)}
found = sweep.problems(repos, have.__getitem__, {"o/skip"})
expect("sweep reports only the bare public repo",
       found == [("o/bare", "no root LICENSE"), ("o/bare", f"no {P}")], str(found))

print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
