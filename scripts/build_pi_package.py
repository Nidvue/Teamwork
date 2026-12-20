#!/usr/bin/env python3
"""Assemble the pi package from this repository.

Why a build step: the repository root *is* the skill (``SKILL.md`` at the root,
referenced by ``scripts/teamwork.py`` and the pip package), while pi discovers
skills as ``<root>/<name>/SKILL.md``. Copying the skill into the published tree at
build time keeps one source of truth in git and one conventional layout in the
tarball, instead of maintaining two copies of every reference file.

Usage: ``python3 scripts/build_pi_package.py [--out dist]`` - ``--help`` is safe:
argument parsing happens before anything touches the filesystem, so a probe that
asks this script what it does can never leave a build behind.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "@nidvue/teamwork"
REPO_URL = "https://github.com/Nidvue/Teamwork"
REPO_BLOB = REPO_URL + "/blob/main/"
REPO_RAW = REPO_URL.replace("github.com", "raw.githubusercontent.com") + "/main/"
PREVIEW = REPO_RAW + "assets/social-preview.png"

SKILL_TREES = ("extensions", "references", "roles", "templates", "scripts", "src")
SKILL_FILES = ("SKILL.md", "AGENTS.md")
TARBALL_FILES = ("README.md", "LICENSE", "NOTICE", "CHANGELOG.md", "SECURITY.md")
PLUGIN_PATH = "plugins/tw-status"

HOST_PACKAGES = (
    "@earendil-works/pi-ai",
    "@earendil-works/pi-agent-core",
    "@earendil-works/pi-coding-agent",
    "@earendil-works/pi-tui",
    "typebox",
)


def version() -> str:
    """The single source is ``src/teamwork/version.py``; pyproject reads it too."""
    text = (ROOT / "src" / "teamwork" / "version.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit("no __version__ in src/teamwork/version.py")


def package_json(ver: str) -> dict:
    return {
        "name": NAME,
        "version": ver,
        "description": (
            "Nidvue Teamwork - an autonomous, self-governing agent company for pi: "
            "CEO-led decomposition, parallel lanes, two-stage review, hash-chained audit "
            "ledger and layered role-owned tests. Python 3.11+, stdlib only."
        ),
        "keywords": [
            "pi-package",
            "pi",
            "pi-coding-agent",
            "nidvue",
            "teamwork",
            "multi-agent",
            "orchestration",
            "agents",
            "skill",
        ],
        "license": "AGPL-3.0-or-later",
        "author": {"name": "Nidvue contributors"},
        "homepage": REPO_URL,
        "repository": {"type": "git", "url": "git+" + REPO_URL + ".git"},
        "bugs": {"url": REPO_URL + "/issues"},
        "files": [
            "skills",
            "prompts",
            "extensions",
            "plugins",
            "README.md",
            "LICENSE",
            "NOTICE",
            "CHANGELOG.md",
            "SECURITY.md",
        ],
        "exports": {
            "./tui": "./plugins/tw-status/tui.tsx",
        },
        "pi": {
            "skills": ["./skills"],
            "prompts": ["./prompts"],
            "extensions": ["./extensions"],
            "image": PREVIEW,
        },
        "peerDependencies": {name: "*" for name in HOST_PACKAGES},
        "peerDependenciesMeta": {name: {"optional": True} for name in HOST_PACKAGES},
        "engines": {"node": ">=20"},
    }


def copy_skill(dest: Path) -> None:
    skill = dest / "skills" / "tw"
    skill.mkdir(parents=True)
    for name in SKILL_FILES:
        shutil.copy2(ROOT / name, skill / name)
    for name in SKILL_TREES:
        shutil.copytree(
            ROOT / name,
            skill / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info", "pi-package"),
        )
    shutil.copytree(ROOT / "templates" / "pi-package" / "prompts", dest / "prompts")
    shutil.copytree(ROOT / "extensions", dest / "extensions")


def copy_opencode_plugin(dest: Path, ver: str | None = None) -> None:
    """Ship the TUI widget where OpenCode discovers a package's ./tui part."""
    source = ROOT / PLUGIN_PATH
    if not source.is_dir():
        return
    target = dest / PLUGIN_PATH
    shutil.copytree(
        source,
        target,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules"),
    )
    if ver is not None:
        manifest_path = target / "package.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["version"] = ver
            with manifest_path.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


def copy_sibling_skills(dest: Path) -> None:
    source = ROOT / "skills"
    if not source.is_dir():
        return
    for child in sorted(source.iterdir()):
        if child.is_dir() and child.name != "tw":
            shutil.copytree(
                child,
                dest / "skills" / child.name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"),
            )


def ship_readme(dest: Path) -> None:
    """Rewrite repo-relative links and images to absolute ones.

    The tarball ships the skill and the notices, not ``assets/`` or ``docs/``, so a
    relative reference that works in the repository renders broken on npm and in
    the pi gallery - both of which show this README.
    """
    text = (ROOT / "README.md").read_text(encoding="utf-8")

    def keep(target: str) -> bool:
        return target.startswith(("http:", "https:", "#", "mailto:", "data:"))

    def absolute(match: re.Match[str]) -> str:
        target = match.group(2)
        if keep(target):
            return match.group(0)
        return f"[{match.group(1)}]({REPO_BLOB}{target.lstrip('./')})"

    def raw(match: re.Match[str]) -> str:
        target = match.group(2)
        if keep(target):
            return match.group(0)
        return f'{match.group(1)}"{REPO_RAW}{target.lstrip("./")}"'

    rewritten = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", absolute, text)
    rewritten = re.sub(r'(src=)"([^"]+)"', raw, rewritten)
    with Path(dest / "README.md").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(rewritten)


def copy_docs(dest: Path) -> None:
    for name in TARBALL_FILES:
        if name == "README.md":
            continue
        source = ROOT / name
        if source.is_file():
            shutil.copy2(source, dest / name)


def parser() -> argparse.ArgumentParser:
    """``argparse``, like every other script here: ``--help`` exits 0 and a
    malformed command line exits 2 with a usage line, neither of which builds.

    The hand-rolled ``argv.index("--out") + 1`` it replaces raised ``IndexError``
    on a bare ``--out`` and, worse, built on *any* invocation that parsed - so the
    CI probe that runs every workflow script with ``--help`` assembled a real
    package into ``dist/``.
    """
    p = argparse.ArgumentParser(
        prog="build_pi_package.py",
        description=(
            f"assemble the pi package (@nidvue/teamwork) from this repository, writing <out>/{NAME}"
        ),
    )
    p.add_argument(
        "--out",
        default="",
        metavar="DIR",
        help="directory to assemble into (default: <repository>/dist)",
    )
    return p


def tree_bytes(root: Path) -> int:
    """Apparent size of the assembled tree, from the standard library only.

    ``du -sh`` is the compact one-liner, but the build runs in this repository's
    test suite and in the release workflow on every host, and Windows has no
    ``du``: the subprocess raised ``FileNotFoundError`` after the whole package
    had already been copied (T-0002).
    """
    total = 0
    for parent, _directories, files in os.walk(root):
        for name in files:
            path = os.path.join(parent, name)
            if os.path.isfile(path):
                total += os.path.getsize(path)
    return total


def human_size(count: int) -> str:
    """The shape ``du -h`` prints: bytes below 1K, then one decimal below ten units."""
    if count < 1024:
        return str(count)
    units = "KMGTP"
    value = float(count) / 1024
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    return f"{value:.1f}{units[index]}" if value < 10 else f"{value:.0f}{units[index]}"


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    out = Path(args.out) if args.out else ROOT / "dist"
    dest = out / NAME
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    ver = version()
    with Path(dest / "package.json").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(package_json(ver), indent=2, ensure_ascii=False) + "\n")
    copy_skill(dest)
    copy_sibling_skills(dest)
    copy_opencode_plugin(dest, ver)
    copy_docs(dest)
    ship_readme(dest)
    manifest = json.loads((dest / "package.json").read_text(encoding="utf-8"))
    declared = [p for v in manifest["pi"].values() if isinstance(v, list) for p in v]
    absent = [p for p in declared if not (dest / p.lstrip("./")).exists()]
    if absent:
        print(f"missing declared resources: {absent}", file=sys.stderr)
        return 1
    sized = human_size(tree_bytes(dest))
    print(f"built {dest} ({NAME} {ver}, {sized})")
    print("next: npm pack --dry-run --json  (inside the built directory) and pi -e ./dist/" + NAME)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
