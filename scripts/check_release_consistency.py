#!/usr/bin/env python3
"""check_release_consistency.py - the release gate: published facts vs local facts.

Why this exists: an npm tarball, a git tag, a GitHub Release and a sentence in
``README.md`` are four independent claims about "what version is out". Nothing in
the repository compared them, so a tarball built from a commit that was never
tagged shipped as a release while the docs still named an older version. This
checker makes that state fail a gate instead of being found by a reader.

It implements `docs/Team/Architecture.md` section 11 (the frozen release
consistency contract). It is read-only - it never tags, publishes, pushes or
writes - it runs offline by default, and a missing or unreadable input is an
error (exit 2), never a pass.

Public surface
--------------
Entry point and contract callables (section 11.1)::

    main(argv: Optional[Sequence[str]] = None) -> int
    payload_digest(root: Path, rev: Optional[str]) -> str   # 11.3
    _http_get_json(url: str) -> object                      # 11.1.4 network seam

One function per rule, each taking explicit inputs and no hidden global state so
a unit test can point it at a fixture tree::

    rule_r1_tagged_version(repo_root) -> RuleResult
    rule_r2_head_is_newer(repo_root, head_is_default_branch=True) -> RuleResult
    rule_r3_npm_payloads(repo_root, exceptions=(), fetch=None, fetch_bytes=None)
    rule_r4_releases_have_tags(repo_root, fetch=None)
    rule_r5_tags_have_releases(repo_root, fetch=None)
    rule_r6_markdown_versions(repo_root) -> RuleResult
    rule_r7_changelog(repo_root) -> RuleResult
    rule_r8_install_channels(repo_root, fetch=None) -> RuleResult
    rule_r9_markdown_tags(repo_root) -> RuleResult
    rule_r10_licence_grant(repo_root) -> RuleResult

``fetch=None`` is what makes a rule offline: R3, R4, R5 and R8 print a ``SKIP``
whose detail says why, and R1, R2, R3, R6, R7, R9 and R10 evaluate from the
tree. Passing ``fetch`` (and for R3 ``fetch_bytes``) is ``--online``.

Supporting helpers a test may use directly::

    load_exceptions(path: Path) -> list[dict[str, str]]
    markdown_paths(repo_root: Path) -> list[str]
    RuleResult          # rule, status, detail, findings, fatal
    InputError          # an input could not be read -> exit 2
    HttpError           # an HTTP status came back -> exit 2 (or R8's 404 case)

Design notes
------------
* Python 3.11+, standard library only, no third-party import, no ``shell=True``.
* Every HTTP call funnels through one seam, ``_http_get``; ``_http_get_json`` is
  the JSON face of it and ``_http_get_bytes`` the binary face (an npm ``.tgz`` is
  not JSON, so section 11.2.3's tarball download cannot ride a JSON function).
  Tests monkeypatch ``_http_get_json``/``_http_get_bytes``; R3/R4/R5/R8 take them
  as parameters so a monkeypatch is not even required.
* Status literals are exactly ``ok``, ``DRIFT``, ``SKIP`` and ``PENDING``. Exit code
  precedence is ``2 > 1 > 0``: a run that finds drift *and* cannot read an input
  exits ``2``. ``PENDING`` carries no finding and exits ``0``: it marks a pending
  release window (R2 after the tag, before the next bump) so an honest matrix row
  stays green without ever reporting ``ok``.
* R9 matches the ``vX.Y.Z`` form only. Section 11.2.4 says "the token regex is
  R6's without the project-context condition", but its DRIFT clause is about "a
  ``vX.Y.Z`` token": a bare ``3.12.13`` in ``python: 3.12.13`` names a Python
  version, not a tag, and turning it into "missing tag v3.12.13" would be a
  defect rather than a finding. R6 owns bare version prose.
* R10 (the licence-surface rule, added under T-0009 for risk R-23) makes the
  contract ten rules. Section 11 froze nine; the Architect amended it in P-0037
  (T-0002): 11.1.2 now fixes the RULE-ID as "`R` plus the rule number, so it is
  two characters for R1..R9 and three for R10 ... the format is not narrowed to
  keep a single-digit parser green", 11.2 is "the ten rules" in `R1..R10` order,
  and 11.2.5 freezes what this rule does. This file edits no frozen document.
  The rule reads the licence grant from every surface that states one and reports
  a disagreement, because nothing compared them and `CITATION.cff` could claim
  ``AGPL-3.0-only`` while the tree granted "or-later". It cannot weaken R1..R9:
  it touches no other rule, reads only files those rules never judge for a
  licence, and its two pins are a fixture that must fail naming both values and
  this repository, which must pass.

Measurement behind ``TARBALL_LAYOUT`` (11.2.3): the npm tarball does *not* keep
payload-relative paths. ``build_pi_package.copy_skill`` stages ``skills/tw/``
and ``prompts/`` (= the tag tree's ``templates/pi-package/``). Hashing the tarball where it sits produces a
digest a tag can never reproduce, so the shipped subtrees are re-laid out under
their payload paths before hashing. The retired ``skills/teamwork-pi/`` layer stays in
the map: every tarball published before 1.5.12 ships it, so dropping the entry made
R3 report drift for all 11 of them, while a tarball that no longer ships the layer
skips it on ``if not base.is_dir()``. Measured on the published tarballs:
``1.1.2`` -> ``a01d9f0cbee641c3`` = payload of ``2c14b71``; ``1.1.0`` ->
``ebfc2538e3d3d605`` = payload of ``v1.1.0`` (identical once
``scripts/build_pi_package.py`` is excluded, which is 11.5 example 3);
``1.1.1`` -> ``726bc547afc41ead``, which matches no commit reachable from
``git rev-list --all`` - 11.5 example 2. The commit count is deliberately not
stated: the measurement is over every reachable commit, and a number that rots
in a comment is exactly the defect class this gate removes.

Measurement behind the commit-only payload (11.3): the digest must be a
function of the revision, so the payload is read from a **git object**
(``git archive``) and never from the working tree. Reviewer-3 measured the two
paths disagreeing on one tree with a single committed link, and a digest that
moved when only ``.git/config`` changed - the working tree can hold a link
into ``.git``, and those bytes then land in the digest and in the printed
output. So ``rev=None`` means the commit ``HEAD`` names, both code paths are
the one path, and a link whose target leaves the repository is refused on
every path.

Exit-code policy for an input that cannot be read (11.1.1): section 11 makes a
missing or unreadable input exit ``2``, and 11.1.4 names a non-200 response, a
URL error and a timeout as that failed API call. Section 11.2.4 carves out one
case - R8's PyPI ``404`` means "the distribution is unpublished", which is a
fact about the release, not a failed read. R3 has the same shape: an HTTP
``404`` on a version's ``dist.tarball`` is treated like a ``vX.Y.Z`` tag that
does not exist - DRIFT - because the tarball the registry advertises is absent,
which is exactly what the gate exists to report. Every other transport/status
failure (``5xx``, timeout, URL error) is *unreadable input*: ``fatal=True``,
exit ``2``, never a DRIFT finding. A network flake must be distinguishable from
a release defect, so 5xx/timeout can never share an exit code with drift.

R2's scope (11.2.2.1, amendment [D-20261029-Architect]): the rule asks whether
the version this checkout **publishes** is ahead of the newest release on its
line of history. A pull-request merge ref, a feature branch and a lane work tree
publish nothing, so ``main()`` carries that fact in
``--head-is-default-branch {yes,no}`` (default ``yes``), and a forge-built
pull-request merge ref is recognised from its own shape (two parents, ``Merge <sha>
into <sha>``) and skipped, exactly as the identity audit and the committer guard
already skip it, and
``rule_r2_head_is_newer(..., head_is_default_branch=False)`` returns ``SKIP`` -
never ``ok`` - *before* it reads HEAD's version or the tag set. The default is
fail-closed: a run that says nothing evaluates the frozen rule, so the scope
cannot turn a gate green by omission, and ``S = A - O``, the strictly-greater
comparison and every detail string of 11.2.2 are untouched.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Any

__all__ = [
    "HttpError",
    "InputError",
    "RuleResult",
    "load_exceptions",
    "main",
    "markdown_paths",
    "payload_digest",
    "rule_r1_tagged_version",
    "rule_r2_head_is_newer",
    "rule_r3_npm_payloads",
    "rule_r4_releases_have_tags",
    "rule_r5_tags_have_releases",
    "rule_r6_markdown_versions",
    "rule_r7_changelog",
    "rule_r8_install_channels",
    "rule_r9_markdown_tags",
    "rule_r10_licence_grant",
]

VERSION_PATH = "src/teamwork/version.py"

PAYLOAD_FILES = ("SKILL.md", "AGENTS.md")
PAYLOAD_TREES = ("extensions", "references", "roles", "templates", "scripts", "src")
PAYLOAD_EXCLUDES = frozenset({"scripts/build_pi_package.py"})

TARBALL_LAYOUT = (
    ("skills/teamwork", ""),
    ("skills/tw", ""),
    ("skills/teamwork-pi", "templates/pi-package/skills/teamwork-pi"),
    ("prompts", "templates/pi-package/prompts"),
    ("extensions", "extensions"),
)

GITHUB_BEARER_ENV = ("GITHUB_TOKEN", "GH_TOKEN")
GITHUB_BEARER_HOSTS = ("api.github.com",)

NPM_REGISTRY = "https://registry.npmjs.org/@nidvue%2Fteamwork"
GITHUB_RELEASES = "https://api.github.com/repos/Nidvue/Teamwork/releases"
GITHUB_RELEASES_PAGE = GITHUB_RELEASES + "?per_page=100&page={page}"
PYPI_JSON = "https://pypi.org/pypi/teamwork-agents/json"
USER_AGENT = "teamwork-release-consistency/1.0 (+https://github.com/Nidvue/Teamwork)"
HTTP_TIMEOUT = 20
HTTP_TOTAL_DEADLINE = 30
HTTP_RESPONSE_MAX_BYTES = 32 * 1024 * 1024

ILLUSTRATIVE = "<!-- release-consistency: illustrative -->"
CHANNEL_UNAVAILABLE = "<!-- release-consistency: channel-unavailable -->"

EXCEPTION_KEYS = ("version", "reason", "evidence", "recorded")
REDACTION_KEYS = (
    "version",
    "file",
    "published_sha256",
    "tag_sha256",
    "reason",
    "evidence",
    "recorded",
)
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")

R2_NOT_THE_DEFAULT_BRANCH = "not the default branch: the published line is evaluated on main only"
R2_HOST_MERGE_REF = (
    "a pull-request merge ref: the host built this commit, so it publishes nothing; "
    "the branch commits are audited by the workflow's base..head range"
)
R2_EQUAL_VERSION = re.compile(r"^HEAD version (\S+) is not greater than tag v(\S+)$")
PENDING_RELEASE_MAX_DAYS = 7.0
PENDING_RELEASE = "PENDING"

SCAN_EXCLUDED = "docs/Team/Archive.md"
SCAN_EXCLUDED_DIR = "docs/Team/Archive/"
ARCHIVE_SHARD = re.compile(r"\d{4}-\d{2}-\d+\.md")
BOARD_PATH = "docs/Team/Board.md"
BOARD_IN_FLIGHT_HEAD = "## In flight"

R6_GLOBS = ("README.md", "docs/index.md", "docs/Team/Release.md", "docs/guide/*.md")

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
PUBLISHED_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
VERSION_TAG = re.compile(r"^v(\d+\.\d+\.\d+)$")
VERSION_ASSIGN = re.compile(r"""__version__\s*=\s*["']([^"']+)["']""")
DIST_NAME_ASSIGN = re.compile(r"""DIST_NAME\s*=\s*["']([^"']+)["']""")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VERSION_TOKEN = re.compile(r"(?<![\w./-])v?(\d+\.\d+\.\d+)(?![\w./-])")
RELEASE_ASSET_TAG = re.compile(r"(?<=releases/download/)v?(\d+\.\d+\.\d+)(?=/)")
TAGGED_TOKEN = re.compile(
    r"(?:(?<![\w./-])v"
    r"|(?<![\w./-])(?:--(?:branch|tag|ref)[\s=]+|git\s+(?:checkout|switch)\s+"
    r"|releases/tag/|compare/)v?)"
    r"(\d+\.\d+\.\d+)(?![-/\w])(?!\.\w)"
)
PROJECT_CONTEXT = re.compile(r"(?i)teamwork")
PIN_VERSION = re.compile(
    r"(?<![\w./-])(?:--(?:branch|tag|ref)[\s=]+|git\s+(?:checkout|switch)\s+)"
    r"v?(\d+\.\d+\.\d+)(?![-/\w])(?!\.\w)"
)
FOREIGN_VERSION = re.compile(r"(?i)\b(?:python3?|cpython|node|npm|pi)\s*[:=]\s*v?(\d+\.\d+\.\d+)")
CHANGELOG_HEADING = re.compile(r"^## \[(\d+\.\d+\.\d+)\]")
FENCE_OPEN = re.compile(r"^(`{3,}|~{3,})")
PIP_PLAIN = re.compile(r"\bpip3?\s+install\s+(\S+)")
PROSE_STOPWORDS = frozenset(
    {"into", "the", "a", "an", "on", "from", "with", "and", "or", "to", "for"}
)
PIP_MODULE = re.compile(r"\b(?:python3?|py)\s+-m\s+pip3?\s+install\s+(\S+)")
PIPX = re.compile(r"\bpipx\s+install\s+(\S+)")
UVX_FROM = re.compile(r"\buvx\s+--from\s+(\S+)")
PIPX_RUN = re.compile(r"\bpipx\s+run\s+--spec\s+(\S+)")
ARGUMENT = re.compile(r"[ \t]+([^\s`]+)")
SCRIPT_WORD = re.compile(r"[A-Za-z0-9_-](?:[A-Za-z0-9_.-]*[A-Za-z0-9_-])?")
SCRIPT_TERMINATOR = re.compile(r"(?:[ \t]+-{1,2}\S|[ \t]*[`\"')\]]|[ \t]*$)")
NEGATED_CHANNEL = re.compile(
    r"(?i)\b(no|not|never|without)\s+(?:a\s+|an\s+|any\s+)?"
    r"`?(?:pip3?|pipx|uvx|uv)`?\s+(?:install|run|--from)"
)
WARNING_CONTEXT = re.compile(
    r"(?i)\b(?:"
    r"(?:wrong|other|different|another|not\s+this|someone\s+else)\s+"
    r"(?:project|package|distribution|tool|software|module)"
    r"|name\b[^.]{0,30}?\btaken\b"
    r"|\b(?:taken|unrelated)\b[^.]{0,40}\bname\b"
    r"|belongs\s+to\s+(?:another\s+|some\s+|someone\s+else\s+|a\s+|an\s+|the\s+)?"
    r"(?:project|package|distribution|tool|software|module|company|organisation"
    r"|organization|team|owner)"
    r")"
)

LICENCE_FAMILIES = (
    ("AGPL", r"agpl|gnu\s+affero\s+general\s+public\s+licen[cs]e"),
    ("LGPL", r"lgpl|gnu\s+(?:lesser|library)\s+general\s+public\s+licen[cs]e"),
    ("GPL", r"gpl|gnu\s+general\s+public\s+licen[cs]e"),
)
LICENCE_OR_LATER = re.compile(
    r"(?i)(?:-or-later\b|-\s*or\s+later\b|\bor\s+later\b"
    r"|\b(?:any|a)\s+later\s+version\b|\bor\s*\(\s*at\s+your\s+option\s*\)"
    r"|v\d+(?:\.\d+)?\+|(?<=[0-9])\+)"
)
CITATION_LICENSE = re.compile(r"^\s*licen[cs]e\s*:\s*(\S.*?)\s*$")
PYPROJECT_LICENCE_STRING = re.compile(r'^\s*license\s*=\s*"([^"]+)"\s*$')
PYPROJECT_LICENCE_TEXT = re.compile(r'^\s*license\s*=\s*\{\s*text\s*=\s*"([^"]+)"')
PYPROJECT_LICENCE_CLASSIFIER = re.compile(r'^\s*"(License\s*::[^"]*)"\s*,?\s*$')
NPM_LICENCE_FIELD = re.compile(r'^\s*"license"\s*:\s*"([^"]+)"')
README_LICENCE_BULLET = re.compile(r"(?i)^\s*[-*+]\s+(?:\*\*|__)?licen[cs]e(?:\*\*|__)?\b")
MARKDOWN_LINK = re.compile(r"\[(?P<label>[^\]]*)\]\((?P<target>[^)]*)\)")
LICENCE_TEXT_PARAGRAPH = re.compile(r"(?i)\bfree software\b[^.]*\bunder the terms of\b")


class InputError(RuntimeError):
    """An input could not be read; the run must exit 2 rather than pass."""


class HttpError(InputError):
    """An HTTP call returned a status other than 200.

    ``status`` is kept so R8 can read the 404 that 11.2.4 makes a DRIFT
    ("the distribution is unpublished") instead of the blanket exit 2 of 11.1.4.
    """

    def __init__(self, url: str, status: int | None) -> None:
        self.url = url
        self.status = status
        super().__init__(f"{url}: HTTP {status}")


@dataclass(frozen=True)
class RuleResult:
    """One rule's verdict: a table line, plus the findings behind it."""

    rule: str
    status: str
    detail: str
    findings: tuple[str, ...] = ()
    fatal: bool = False


def _drift(rule: str, findings: Sequence[str], notes: Sequence[str] = ()) -> RuleResult:
    findings = tuple(_one_line(text) for text in findings)
    detail = "; ".join(list(findings) + list(notes))
    return RuleResult(rule, "DRIFT", detail, findings)


def _ok(rule: str, detail: str) -> RuleResult:
    return RuleResult(rule, "ok", _one_line(detail))


def _skip(rule: str, detail: str, fatal: bool = False) -> RuleResult:
    return RuleResult(rule, "SKIP", _one_line(detail), fatal=fatal)


def _unreadable(
    rule: str,
    findings: Sequence[str],
    notes: Sequence[str],
    reason: str,
) -> RuleResult:
    """An input could not be read (11.1.1): exit 2, and every DRIFT finding kept.

    The status stays ``DRIFT`` when there is one, so ``problems`` in ``--json``
    still names it; ``fatal=True`` makes the exit code ``2`` win over ``1``.
    With no drift it is the ``SKIP`` that carries the reason.
    """
    if findings:
        detail = "; ".join([*findings, f"unreadable input: {reason}", *notes])
        return RuleResult(rule, "DRIFT", _one_line(detail), tuple(findings), fatal=True)
    return _skip(rule, "; ".join([f"unreadable input: {reason}", *notes]), fatal=True)


def _one_line(text: str) -> str:
    """A detail is never empty and never contains a newline (11.1.2)."""
    flat = " ".join(str(text).split())
    return flat or "(no detail)"


_GITHUB_BEARER: str | None = None
_BEARER_RESOLVED = False


def _github_bearer_from_env() -> str | None:
    """The bearer in the environment, or ``None`` when there is none."""
    for name in GITHUB_BEARER_ENV:
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip()
    return None


def _set_github_bearer(bearer: str | None) -> None:
    """Fix the bearer for this process; ``None`` clears it (anonymous again)."""
    global _GITHUB_BEARER, _BEARER_RESOLVED
    _GITHUB_BEARER = bearer.strip() if bearer and bearer.strip() else None
    _BEARER_RESOLVED = True


def _current_github_bearer() -> str | None:
    """The bearer of this run, resolving it from the environment at most once."""
    if not _BEARER_RESOLVED:
        _set_github_bearer(_github_bearer_from_env())
    return _GITHUB_BEARER


def _is_github_host(url: str) -> bool:
    """Whether ``url`` names the GitHub API host a token may be sent to.

    The host is taken from the **URL**, never from a global flag: the same
    process fetches the npm registry and the PyPI JSON API, and only HTTPS
    requests to ``api.github.com`` may carry the credential.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme.lower() == "https" and host == "api.github.com"


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80 if scheme == "http" else None
    return (scheme, host, port)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Redirect handler that blocks HTTPS downgrades and strips cross-origin credentials."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        try:
            new_parsed = urllib.parse.urlsplit(newurl)
            new_origin = _origin(newurl)
            old_origin = _origin(req.full_url)
        except ValueError as exc:
            raise urllib.error.URLError(f"refusing invalid redirect URL {newurl}") from exc
        if new_parsed.scheme.lower() != "https":
            raise urllib.error.URLError(f"refusing non-https redirect to {newurl}")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None
        if old_origin != new_origin:
            for hdr_dict in (redirected.headers, redirected.unredirected_hdrs):
                for name in list(hdr_dict):
                    if name.lower() in ("authorization", "cookie"):
                        del hdr_dict[name]
        return redirected


def _redact(text: str) -> str:
    """Strip any ``Authorization`` header value out of a message.

    Nothing in this file quotes request headers today; this is the belt to
    that braces, so a future error message cannot carry the token into the
    output.
    """
    return re.sub(r"(?i)(authorization\s*[:=]\s*)(\S+)", r"\1<redacted>", str(text))


def _request_headers(url: str) -> dict[str, str]:
    """The headers of one request, with the token only where it may go."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, */*"}
    bearer = _current_github_bearer()
    if bearer and _is_github_host(url):
        headers["Authorization"] = f"Bearer {bearer}"
    return headers


def _http_get(url: str) -> bytes:
    request = urllib.request.Request(url, headers=_request_headers(url))
    deadline = time.monotonic() + HTTP_TOTAL_DEADLINE
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    try:
        with opener.open(request, timeout=HTTP_TIMEOUT) as response:
            status = getattr(response, "status", 200)
            chunks: list[bytes] = []
            total = 0
            while True:
                if time.monotonic() >= deadline:
                    raise InputError(f"{url}: response exceeded {HTTP_TOTAL_DEADLINE}s")
                chunk = response.read(min(64 * 1024, HTTP_RESPONSE_MAX_BYTES + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > HTTP_RESPONSE_MAX_BYTES:
                    raise InputError(f"{url}: response larger than {HTTP_RESPONSE_MAX_BYTES} bytes")
            body = b"".join(chunks)
    except urllib.error.HTTPError as exc:
        raise HttpError(url, exc.code) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise InputError(f"{url}: {_redact(str(exc))}") from exc
    if status != 200:
        raise HttpError(url, status)
    return body


def _http_get_json(url: str) -> object:
    """The single JSON network seam of 11.1.4. 20 s.

    The request carries a GitHub token when one is in the environment and the
    URL names a GitHub host; without a token the request is exactly the
    anonymous request it always was.
    """
    body = _http_get(url)
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InputError(f"{url}: non-JSON body: {exc}") from exc


def _http_get_bytes(url: str) -> bytes:
    """Binary twin of the seam: an npm ``.tgz`` is not a JSON document."""
    return _http_get(url)


_GIT_PINNED = ("git", "-c", "core.autocrlf=false")


def _git_cmd(repo_root: Path, *args: str) -> list[str]:
    """The argv for a git call whose output must not depend on the host."""
    return [*_GIT_PINNED, "-C", str(repo_root), *args]


def _git_root(explicit: str | None) -> Path | None:
    """Resolve ``--repo-root`` and require it to be the work tree top level."""
    start = Path(explicit) if explicit else Path.cwd()
    try:
        proc = subprocess.run(
            _git_cmd(start, "rev-parse", "--show-toplevel"),
            capture_output=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    top = Path(proc.stdout.decode("utf-8", "replace").strip())
    try:
        if top.resolve() != start.resolve():
            return None
        return top.resolve()
    except OSError:
        return None


def _git(repo_root: Path, *args: str, missing_ok: bool = False) -> str | None:
    try:
        proc = subprocess.run(
            _git_cmd(repo_root, *args),
            capture_output=True,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError(f"git {args[0]}: {exc}") from exc
    if proc.returncode != 0:
        if missing_ok:
            return None
        message = proc.stderr.decode("utf-8", "replace").strip()
        raise InputError(f"git {' '.join(args)} failed: {message or proc.returncode}")
    return proc.stdout.decode("utf-8", "replace")


def _git_bytes(repo_root: Path, *args: str) -> bytes:
    try:
        proc = subprocess.run(
            _git_cmd(repo_root, *args),
            capture_output=True,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError(f"git {args[0]}: {exc}") from exc
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", "replace").strip()
        raise InputError(f"git {' '.join(args)} failed: {message or proc.returncode}")
    return proc.stdout


def _payload_skip(rel: Path) -> bool:
    """Mirror ``teamwork.bundle._skip``: build noise is not payload."""
    if "__pycache__" in rel.parts:
        return True
    if any(part.endswith(".egg-info") for part in rel.parts):
        return True
    return rel.suffix in (".pyc", ".pyo")


def _extract_tar(archive: tarfile.TarFile, destination: Path) -> None:
    """Write every member of ``archive`` into ``destination`` without a link.

    11.3 says symlinks are **resolved** and that a file which cannot be read is
    drift, not a skip. So a link is materialised as a regular file holding the
    bytes of its target: the extracted tree then contains exactly what the
    working tree reads, and ``git archive`` and the npm tarball agree on the same
    tree instead of one of them failing on any tracked link at all.

    A link is refused - ``InputError``, exit 2 - when its target is absolute,
    escapes the tree, or cannot be read *inside the tree*. A *self-referential
    or cyclic* link has no bytes to resolve to and the frozen text does not say
    what it means, so it is refused too rather than guessed at.

    The refusal message names the link's own path and never its target: a link
    to ``../.git/config`` must not put that name into the digest or into the
    printed output, where a remote URL carrying a token would leak.

    Members are extracted one by one rather than with ``extractall``: ``filter=``
    does not exist before 3.12, and on 3.12+ the unfiltered call raises a
    ``DeprecationWarning`` that this repository turns into a test failure
    (``pyproject.toml`` sets ``filterwarnings = ["error"]``).
    """
    regular: list[tarfile.TarInfo] = []
    links: list[tarfile.TarInfo] = []
    for member in archive.getmembers():
        parts = Path(member.name).parts
        if member.name.startswith(("/", "\\")) or ".." in parts:
            raise InputError(f"archive member escapes the temporary tree: {member.name}")
        if member.isdir():
            (destination / member.name).mkdir(parents=True, exist_ok=True)
        elif member.isreg():
            regular.append(member)
        elif member.issym() or member.islnk():
            links.append(member)
        else:
            raise InputError(f"archive member is not a regular file: {member.name}")
    for member in regular:
        target = destination / member.name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            source = archive.extractfile(member)
        except (KeyError, OSError, tarfile.TarError) as exc:
            raise InputError(f"archive member cannot be read: {member.name}: {exc}") from exc
        if source is None:
            raise InputError(f"archive member cannot be read: {member.name}")
        with source, open(target, "wb") as handle:
            handle.write(source.read())
    _materialise_links(links, destination)


def _link_target(member: tarfile.TarInfo, destination: Path) -> Path:
    """Where ``member``'s link points, or ``InputError`` if that is outside.

    The target is never echoed: the refusal must not carry the name of a file
    outside the tree (``../.git/config``) into the digest or the output.
    """
    linkname = member.linkname
    if not linkname:
        raise InputError(f"archive member is a link with no target: {member.name}")
    if linkname.startswith(("/", "\\")) or Path(linkname).is_absolute():
        raise InputError(f"archive member links to an absolute path: {member.name}")
    base = destination if member.islnk() else (destination / member.name).parent
    target = Path(os.path.normpath(str(base / linkname)))
    try:
        target.relative_to(destination)
    except ValueError:
        raise InputError(f"archive member links outside the tree: {member.name}") from None
    if ".git" in target.parts:
        raise InputError(f"archive member links into the git directory: {member.name}")
    return target


def _materialise_links(links: Sequence[tarfile.TarInfo], destination: Path) -> None:
    """Replace every link in ``destination`` with its resolved target's bytes.

    Repeated in rounds so a link to another link resolves once that one does; a
    round that resolves nothing is a broken, directory or cyclic target (or a
    link to itself), which is refused.
    """
    pending = list(links)
    while pending:
        deferred: list[tarfile.TarInfo] = []
        for member in pending:
            target = _link_target(member, destination)
            if not target.is_file():
                deferred.append(member)
                continue
            try:
                data = target.read_bytes()
            except OSError as exc:
                raise InputError(f"archive link target unreadable: {member.name}: {exc}") from exc
            path = destination / member.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if len(deferred) == len(pending):
            names = ", ".join(member.name for member in deferred)
            raise InputError(
                f"archive link does not resolve to a readable file (broken, cyclic "
                f"or self-referential): {names}"
            )
        pending = deferred


def _digest_of_tree(root: Path, exclude: Iterable[str] = ()) -> str:
    """The 11.3 digest of the payload found at ``root``."""
    return _digest_of_files(_payload_paths(root), root, exclude)


def _payload_paths(root: Path) -> list[Path]:
    paths: list[Path] = []
    for name in PAYLOAD_FILES:
        candidate = root / name
        if candidate.is_file():
            paths.append(candidate)
    for tree in PAYLOAD_TREES:
        base = root / tree
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            try:
                is_file = path.is_file()
            except OSError as exc:
                raise InputError(f"{path}: {exc}") from exc
            if is_file:
                paths.append(path)
    return paths


def _digest_of_files(paths: Sequence[Path], root: Path, exclude: Iterable[str] = ()) -> str:
    excluded = frozenset(exclude)
    lines: list[str] = []
    for path in paths:
        rel = path.relative_to(root)
        if rel.as_posix() in PAYLOAD_EXCLUDES or rel.as_posix() in excluded or _payload_skip(rel):
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise InputError(f"{rel.as_posix()}: unreadable payload file: {exc}") from exc
        lines.append(f"{digest}  {rel.as_posix()}")
    lines.sort()
    joined = "\n".join(lines) + "\n"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def payload_digest(root: Path, rev: str | None, exclude: Iterable[str] = ()) -> str:
    """Digest of the bundled payload of a *commit* (11.3).

    The payload is always read from a git object: ``git archive <rev>`` is
    extracted into a temporary directory and the tree is never checked out. The
    working tree contributes no byte, so the digest is a function of the
    revision alone and the two paths cannot disagree.

    ``rev=None`` therefore means the commit ``HEAD`` names, not the working
    tree. 11.3's sentence "with ``rev=None`` the working tree is read in place"
    is not implementable safely - a working tree can hold a link into ``.git``,
    and those bytes then reach the digest and the printed output (measured: the
    digest moved when only ``.git/config`` changed) - so the clause is read as
    "the commit the caller means", and the Architect is asked to amend 11.3
    against that measurement.
    """
    root = Path(root)
    revision = "HEAD" if rev is None else str(rev)
    blob = _git_bytes(root, "archive", revision)
    with tempfile.TemporaryDirectory(prefix="release-consistency-") as tmp:
        archive_path = Path(tmp) / "payload.tar"
        archive_path.write_bytes(blob)
        destination = Path(tmp) / "tree"
        destination.mkdir()
        try:
            with tarfile.open(archive_path) as archive:
                _extract_tar(archive, destination)
        except (tarfile.TarError, OSError) as exc:
            raise InputError(f"git archive {rev}: {exc}") from exc
        return _digest_of_tree(destination, exclude)


def _tarball_payload_digest(blob: bytes, exclude: Iterable[str] = ()) -> str:
    """Digest of an npm tarball's shipped payload, on the payload's own paths.

    11.2.3 publishes the tarball as ``package/skills/tw/`` and
    ``package/prompts/`` (see ``build_pi_package.copy_skill``). Tarballs published
    before the skill rename carry ``package/skills/teamwork/`` instead, and the
    layout maps both so historical releases stay verifiable; a tarball carrying
    both lets the current ``tw`` path win. A tag tree keeps
    ``prompts/`` under ``templates/pi-package/``. The paths are therefore *mapped back* to the
    repository's payload layout before hashing - without the map a tag tree and a
    tarball can never share a digest, and 11.5's worked examples would be
    unreachable. Everything outside the mapping (``package/package.json``,
    ``package/README.md``, the notices) is not bundled payload and is ignored.
    """
    with tempfile.TemporaryDirectory(prefix="release-npm-") as tmp:
        archive_path = Path(tmp) / "package.tgz"
        archive_path.write_bytes(blob)
        destination = Path(tmp) / "unpacked"
        destination.mkdir()
        try:
            with tarfile.open(archive_path) as archive:
                _extract_tar(archive, destination)
        except (tarfile.TarError, OSError) as exc:
            raise InputError(f"npm tarball: {exc}") from exc
        package = destination / "package"
        if not package.is_dir():
            raise InputError("npm tarball: no package/ subtree")
        staged = Path(tmp) / "payload"
        staged.mkdir()
        excluded = frozenset(exclude)
        mapped = 0
        for source_prefix, payload_prefix in TARBALL_LAYOUT:
            base = package / source_prefix
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if not path.is_file():
                    continue
                rel = (Path(payload_prefix) / path.relative_to(base)).as_posix()
                if rel in excluded:
                    continue
                target = staged / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
                mapped += 1
        if not mapped:
            raise InputError("npm tarball: none of the shipped payload paths are present")
        return _digest_of_tree(staged)


def _tarball_payload_file_bytes(blob: bytes, rel: str) -> bytes | None:
    """The published bytes at one payload path, using 11.3.1's reverse map."""
    with tempfile.TemporaryDirectory(prefix="release-npm-file-") as tmp:
        archive_path = Path(tmp) / "package.tgz"
        archive_path.write_bytes(blob)
        destination = Path(tmp) / "unpacked"
        destination.mkdir()
        try:
            with tarfile.open(archive_path) as archive:
                _extract_tar(archive, destination)
        except (tarfile.TarError, OSError) as exc:
            raise InputError(f"npm tarball: {exc}") from exc
        package = destination / "package"
        for source_prefix, payload_prefix in TARBALL_LAYOUT:
            if payload_prefix:
                tail = rel.removeprefix(payload_prefix.rstrip("/") + "/")
                if tail == rel:
                    continue
            else:
                tail = rel
            candidate = package / source_prefix / tail
            if candidate.is_file():
                return candidate.read_bytes()
    return None


def _version_tuple(version: str) -> tuple[int, int, int] | None:
    match = SEMVER.match(version)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _read_version(repo_root: Path, rev: str | None = None) -> str | None:
    """``__version__`` at ``rev``, or in the working tree when ``rev`` is None."""
    if rev is None:
        try:
            text = (Path(repo_root) / VERSION_PATH).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise InputError(f"{VERSION_PATH}: {exc}") from exc
    else:
        shown = _git(repo_root, "show", f"{rev}:{VERSION_PATH}", missing_ok=True)
        if shown is None:
            return None
        text = shown
    match = VERSION_ASSIGN.search(text)
    return match.group(1) if match else None


def _dist_name(repo_root: Path) -> str | None:
    text: str | None = None
    try:
        text = (Path(repo_root) / VERSION_PATH).read_text(encoding="utf-8")
    except OSError:
        text = None
    if text is not None:
        match = DIST_NAME_ASSIGN.search(text)
        if match:
            return match.group(1)
    return _pyproject_name(repo_root)


def _pyproject_section(repo_root: Path, section: str) -> list[str]:
    try:
        text = (Path(repo_root) / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return []
    lines: list[str] = []
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            inside = stripped == section
            continue
        if inside and stripped and not stripped.startswith("#"):
            lines.append(stripped)
    return lines


def _pyproject_name(repo_root: Path) -> str | None:
    inside = False
    for line in _pyproject_section(repo_root, "[project]"):
        if inside:
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            return value or None
        if line.startswith("name") and "=" in line:
            inside = True
    return None


def _console_scripts(repo_root: Path) -> list[str]:
    scripts: list[str] = []
    for line in _pyproject_section(repo_root, "[project.scripts]"):
        if "=" not in line:
            continue
        name = line.split("=", 1)[0].strip().strip('"').strip("'")
        if name:
            scripts.append(name)
    return scripts


def _version_tags(repo_root: Path) -> list[str]:
    listed = _git(repo_root, "tag", "-l") or ""
    tags = [line.strip() for line in listed.splitlines() if VERSION_TAG.match(line.strip())]

    def sort_key(tag: str) -> tuple[int, int, int]:
        return _version_tuple(tag[1:]) or (0, 0, 0)

    return sorted(tags, key=sort_key)


def _is_ancestor(repo_root: Path, tag: str, rev: str = "HEAD") -> bool:
    """``git merge-base --is-ancestor <tag> <rev>`` - exit 0 means reachable."""
    try:
        proc = subprocess.run(
            _git_cmd(repo_root, "merge-base", "--is-ancestor", tag, rev),
            capture_output=True,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError(f"git merge-base --is-ancestor {tag} {rev}: {exc}") from exc
    return proc.returncode == 0


def _reachable_version_tags(repo_root: Path) -> list[str]:
    """The version tags whose commit is reachable from HEAD (11.2.2, set ``A``)."""
    return [tag for tag in _version_tags(repo_root) if _is_ancestor(repo_root, tag, "HEAD")]


def _tags_at_head(repo_root: Path) -> set[str]:
    """The version tags that point at HEAD (11.2.2, set ``O``)."""
    listed = _git(repo_root, "tag", "--points-at", "HEAD") or ""
    return {line.strip() for line in listed.splitlines() if VERSION_TAG.match(line.strip())}


def _complete_tag_set_error(repo_root: Path) -> str | None:
    """Why the tag set cannot be trusted, or ``None`` when it can (11.2.2).

    The complete tag set is a **required input**: a shallow clone cannot see
    the tags, and a checkout with no version tag at all cannot be distinguished
    from a blind one. Either is an input error (exit ``2``), never a pass.
    """
    shallow = (_git(repo_root, "rev-parse", "--is-shallow-repository") or "").strip()
    if shallow == "true":
        return (
            "shallow clone: the complete tag set is required "
            "(git rev-parse --is-shallow-repository is true)"
        )
    if _version_tags(repo_root):
        return None
    remotes = [
        line.strip() for line in (_git(repo_root, "remote") or "").splitlines() if line.strip()
    ]
    if not remotes:
        return None
    carrying = _remote_carries_version_tags(repo_root, remotes)
    if carrying is False:
        return None
    if carrying is None:
        return (
            "no version tag in the local checkout while a remote is configured "
            f"({', '.join(remotes)}): the complete tag set is required and cannot be confirmed"
        )
    return (
        "no version tag in the local checkout while a remote is configured "
        f"({', '.join(remotes)}): the complete tag set is required and cannot be confirmed"
    )


def _remote_carries_version_tags(repo_root: Path, remotes: Sequence[str]) -> bool | None:
    """Whether a remote carries version tags, or ``None`` when it cannot be told.

    Only a **local** remote is asked (``git ls-remote --tags``), so the checker
    never opens a socket for this: for a network remote the answer cannot be
    confirmed offline, and an unconfirmed answer is reported as such by
    ``_complete_tag_set_error`` instead of being guessed.
    """
    checked = False
    for remote in remotes:
        url = (_git(repo_root, "remote", "get-url", remote) or "").strip()
        if not url:
            continue
        local = url[len("file://") :] if url.startswith("file://") else url
        if not Path(local).exists():
            continue
        checked = True
        try:
            proc = subprocess.run(
                _git_cmd(repo_root, "ls-remote", "--tags", remote),
                capture_output=True,
                timeout=300,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode != 0:
            continue
        for line in proc.stdout.decode("utf-8", "replace").splitlines():
            ref = line.split()[-1] if line.split() else ""
            if ref.startswith("refs/tags/") and VERSION_TAG.match(ref[len("refs/tags/") :]):
                return True
    return False if checked else None


def _all_tags(repo_root: Path) -> list[str]:
    """Every tag name, unfiltered - R4 compares release names against this."""
    listed = _git(repo_root, "tag", "-l") or ""
    return [line.strip() for line in listed.splitlines() if line.strip()]


def _is_historical_record(rel: str) -> bool:
    """Whether ``rel`` is an archive record: the index or one of its shards.

    The ADR D-20261102-Architect-ADR moved archive entries unchanged from
    ``docs/Team/Archive.md`` into ``docs/Team/Archive/<YYYY-MM>-<n>.md``. The
    quoted evidence in those shards is the same unauthored text that was masked
    at the old path, so the exclusion moves with the entries. The exact shard
    name is required: a prose file inside the directory is authored and stays
    in scope, which is the same boundary ``strip_quoted_evidence`` and the
    privacy scanner use.
    """
    if rel == SCAN_EXCLUDED:
        return True
    if not rel.startswith(SCAN_EXCLUDED_DIR):
        return False
    name = rel[len(SCAN_EXCLUDED_DIR) :]
    return "/" not in name and bool(ARCHIVE_SHARD.fullmatch(name))


def markdown_paths(repo_root: Path, globs: Sequence[str] = ("*.md",)) -> list[str]:
    """Tracked markdown, read from the working tree, minus historical evidence.

    Every archive record - the index and its ``<YYYY-MM>-<n>.md`` shards - is
    out of scope for every scanner (11.2.4), and a tracked path that no longer
    exists on disk is skipped rather than drifted.
    """
    listed = _git(repo_root, "ls-files", "--", *globs) or ""
    found: list[str] = []
    for line in listed.splitlines():
        rel = line.strip()
        if not rel or _is_historical_record(rel):
            continue
        if globs != ("*.md",) and not any(fnmatch.fnmatchcase(rel, glob) for glob in globs):
            continue
        if not (Path(repo_root) / rel).is_file():
            continue
        found.append(rel)
    return found


@dataclass(frozen=True)
class _MarkedLine:
    number: int
    text: str
    exempted: bool
    block: str


def _marked_lines(text: str, marker: str = ILLUSTRATIVE) -> list[_MarkedLine]:
    """Split text into lines, resolving the fence-aware marker reach of 11.2.4.

    A marker on a physical line exempts that line; a marker standing on a line of
    its own immediately above the opening fence exempts the whole fenced block.
    """
    raw = text.splitlines()
    blocks: dict[int, tuple[int, int]] = {}
    index = 0
    while index < len(raw):
        opened = FENCE_OPEN.match(raw[index].lstrip())
        if not opened:
            index += 1
            continue
        fence = opened.group(1)
        end = index
        for probe in range(index + 1, len(raw)):
            closing = FENCE_OPEN.match(raw[probe].lstrip())
            if closing and closing.group(1)[0] == fence[0] and len(closing.group(1)) >= len(fence):
                end = probe
                break
        else:
            end = len(raw) - 1
        for line_no in range(index, end + 1):
            blocks[line_no] = (index, end)
        index = end + 1

    marked: list[_MarkedLine] = []
    for line_no, line in enumerate(raw):
        block = ""
        exempted = marker in line
        if line_no in blocks:
            start, end = blocks[line_no]
            block = "\n".join(raw[start : end + 1])
            if start > 0 and raw[start - 1].strip() == marker:
                exempted = True
        marked.append(_MarkedLine(line_no + 1, line, exempted, block))
    return marked


def load_exceptions(path: Path) -> list[dict[str, str]]:
    """Read and validate ``release-exceptions.json``; any problem is exit 2."""
    where = str(path)
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise InputError(f"{where}: missing (the initial state is an empty array)") from exc
    except OSError as exc:
        raise InputError(f"{where}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(f"{where}: invalid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise InputError(f"{where}: top level must be a JSON array")
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, entry in enumerate(data):
        label = f"{where}: entry {index}"
        if not isinstance(entry, dict):
            raise InputError(f"{label}: must be a JSON object")
        keys = set(entry)
        extra = sorted(keys - set(EXCEPTION_KEYS))
        missing = [key for key in EXCEPTION_KEYS if key not in keys]
        if extra:
            raise InputError(f"{label}: unknown key(s) {', '.join(extra)}")
        if missing:
            raise InputError(f"{label}: missing key(s) {', '.join(missing)}")
        version = entry["version"]
        if not isinstance(version, str) or not PUBLISHED_VERSION.match(version):
            raise InputError(
                f"{label}: version {version!r} is not an npm version (X.Y.Z, optionally "
                f"with a -prerelease/+build tail)"
            )
        if version in seen:
            raise InputError(f"{label}: duplicate version {version}")
        seen.add(version)
        for key in ("reason", "evidence"):
            value = entry[key]
            if not isinstance(value, str) or not value.strip():
                raise InputError(f"{label}: {key} is empty - a reviewer cannot judge it")
        recorded = entry["recorded"]
        if not isinstance(recorded, str) or not ISO_DATE.match(recorded):
            raise InputError(f"{label}: recorded {recorded!r} is not YYYY-MM-DD")
        entries.append({key: str(entry[key]) for key in EXCEPTION_KEYS})
    return entries


def load_redactions(path: Path) -> list[dict[str, str]]:
    """Read the recorded post-publication redactions; any problem is exit 2.

    A redaction admits exactly one file of one published version whose bytes
    were changed in the source tree after publication. Both sides' full SHA-256
    values are pinned, so the allowance cannot hide any other content change.
    """
    where = str(path)
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise InputError(f"{where}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(f"{where}: invalid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise InputError(f"{where}: top level must be a JSON array")
    entries: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for index, entry in enumerate(data):
        label = f"{where}: entry {index}"
        if not isinstance(entry, dict):
            raise InputError(f"{label}: must be a JSON object")
        keys = set(entry)
        extra = sorted(keys - set(REDACTION_KEYS))
        missing = [key for key in REDACTION_KEYS if key not in keys]
        if extra:
            raise InputError(f"{label}: unknown key(s) {', '.join(extra)}")
        if missing:
            raise InputError(f"{label}: missing key(s) {', '.join(missing)}")
        version = entry["version"]
        if not isinstance(version, str) or not PUBLISHED_VERSION.match(version):
            raise InputError(f"{label}: version {version!r} is not an npm version")
        file = entry["file"]
        if (
            not isinstance(file, str)
            or not file
            or file.startswith("/")
            or any(part in ("", ".", "..") for part in file.split("/"))
        ):
            raise InputError(f"{label}: file {file!r} is not a relative payload path")
        for key in ("published_sha256", "tag_sha256"):
            value = entry[key]
            if not isinstance(value, str) or not SHA256_HEX.match(value):
                raise InputError(f"{label}: {key} {value!r} is not a full sha256 hex digest")
        for key in ("reason", "evidence"):
            value = entry[key]
            if not isinstance(value, str) or not value.strip():
                raise InputError(f"{label}: {key} is empty - a reviewer cannot judge it")
        recorded = entry["recorded"]
        if not isinstance(recorded, str) or not ISO_DATE.match(recorded):
            raise InputError(f"{label}: recorded {recorded!r} is not YYYY-MM-DD")
        pair = (version, file)
        if pair in seen:
            raise InputError(f"{label}: duplicate redaction for {version} {file}")
        seen.add(pair)
        entries.append({key_: str(entry[key_]) for key_ in REDACTION_KEYS})
    return entries


def _exception_notes(exceptions: Iterable[dict[str, str]]) -> list[str]:
    return [f"{entry['version']} admitted by exception ({entry['reason']})" for entry in exceptions]


def _stale_exceptions(exceptions: Iterable[dict[str, str]], tags: Sequence[str]) -> list[str]:
    """An exception for a version that *is* traceable is drift, not a pass."""
    findings: list[str] = []
    tag_set = set(tags)
    for entry in exceptions:
        version = entry["version"]
        if f"v{version}" in tag_set:
            findings.append(
                f"{version}: exception names a traceable version, tag v{version} exists; "
                f"remove the entry"
            )
    return findings


def rule_r1_tagged_version(repo_root: Path) -> RuleResult:
    """Every ``vX.Y.Z`` tag must carry that version in ``version.py`` at its commit."""
    error = _complete_tag_set_error(repo_root)
    if error is not None:
        raise InputError(error)
    tags = _version_tags(repo_root)
    findings: list[str] = []
    agreed = 0
    for tag in tags:
        wanted = tag[1:]
        actual = _read_version(repo_root, tag)
        if actual is None:
            findings.append(f"{tag}: {VERSION_PATH} missing at the tag or has no __version__")
        elif _version_tuple(actual) is None:
            findings.append(f"{tag}: __version__ {actual!r} is not X.Y.Z")
        elif actual != wanted:
            findings.append(f"{tag}: __version__ {actual} != tag version {wanted}")
        else:
            agreed += 1
    if findings:
        return _drift("R1", findings)
    return _ok("R1", f"{agreed} tag(s) agree with version.py")


def _host_merge_ref(repo_root: Path) -> bool:
    """Is HEAD the pull-request merge ref the forge builds?

    Two parents and a ``Merge <sha> into <sha>`` subject: the commit is the host's,
    not the team's, and ``engine.guard_committer_identity`` and
    ``engine.audit_commit_identities`` already skip that pair for the same reason.
    11.2.2.1 says such a checkout publishes nothing, so R2 is a SKIP here even
    under the fail-closed default - the alternative is a red gate on every
    contribution, which measures nothing.
    """
    if _git(repo_root, "symbolic-ref", "-q", "HEAD", missing_ok=True):
        return False
    line = _git(repo_root, "log", "-1", "--format=%p%x1f%s", "HEAD", missing_ok=True) or ""
    parents, _, subject = line.partition("\x1f")
    if len(parents.split()) < 2:
        return False
    return bool(re.match(r"^Merge [0-9a-f]{40} into [0-9a-f]{40}$", subject.strip()))


def rule_r2_head_is_newer(repo_root: Path, head_is_default_branch: bool = True) -> RuleResult:
    """HEAD must be strictly newer than every tag in ``S`` (11.2.2).

    ``S = A - O``: the version tags **reachable from HEAD** (``A``) minus those
    that **point at HEAD** (``O``). A tag that is not an ancestor of HEAD is
    invisible to R2 - it says nothing about whether this checkout is ahead of
    its own history - so a maintenance branch is not permanently red and the
    count is never negative.

    ``head_is_default_branch=False`` is 11.2.2.1: a checkout that publishes
    nothing (a pull-request merge ref, a feature branch, a lane work tree) gets
    a ``SKIP`` that names the scope, returned before any input is read. It is
    never ``ok`` - nothing was proved - and the default ``True`` keeps the
    frozen rule as the fail-closed answer for a run that says nothing.
    """
    if not head_is_default_branch:
        return _skip("R2", R2_NOT_THE_DEFAULT_BRANCH)
    if _host_merge_ref(repo_root):
        return _skip("R2", R2_HOST_MERGE_REF)
    error = _complete_tag_set_error(repo_root)
    if error is not None:
        raise InputError(error)
    head = _read_version(repo_root)
    if head is None:
        raise InputError(f"{VERSION_PATH}: no __version__ at HEAD")
    head_tuple = _version_tuple(head)
    if head_tuple is None:
        raise InputError(f"{VERSION_PATH}: __version__ {head!r} is not X.Y.Z")
    reachable = _reachable_version_tags(repo_root)
    at_head = _tags_at_head(repo_root)
    comparable = [tag for tag in reachable if tag not in at_head]
    findings: list[str] = []
    for tag in comparable:
        tagged = _version_tuple(tag[1:])
        if tagged is not None and not head_tuple > tagged:
            findings.append(f"HEAD version {head} is not greater than tag {tag}")
    if findings:
        return _drift("R2", findings)
    return _ok("R2", f"HEAD {head} is newer than {len(comparable)} tag(s)")


def classify_pending_release(
    result: RuleResult,
    repo_root: Path,
    max_days: float = PENDING_RELEASE_MAX_DAYS,
    now: float | None = None,
) -> RuleResult:
    """Name the post-tag window instead of hiding it, and bound it in time.

    R2 itself is unchanged: ``rule_r2_head_is_newer`` still reports ``DRIFT`` for
    a HEAD version that is not strictly greater than a reachable tag, so the
    frozen rule (11.2.2) and every direct caller keep their teeth. This layer is
    the gate's reading of the one shape that is *expected* between a tag and the
    next bump: HEAD equals the newest reachable tag, that tag is not at HEAD, and
    nothing else is behind. It becomes ``PENDING`` with no finding - visible in
    every run, never ``ok`` - and the run keeps exit 0 so an honest matrix row is
    not called red for a release that has not been bumped yet.

    Real drift is untouched: a HEAD version *below* any reachable tag, two tags
    behind HEAD, or a pending window older than ``max_days`` stays ``DRIFT``. The
    age bound is what replaces a silent forever-green: past the window the gate
    fails and names the bump, and the red CI run routes to the release-engineer
    under the push policy, so the window cannot stay open unnoticed. The bound is
    evaluated only when the gate runs, so an idle repository is not observed between
    runs; the scheduled check that trips an idle window is filed as T-0017, CEO scope.
    """
    if result.rule != "R2" or result.status != "DRIFT" or len(result.findings) != 1:
        return result
    matched = R2_EQUAL_VERSION.match(result.findings[0])
    if matched is None or matched.group(1) != matched.group(2):
        return result
    version = matched.group(1)
    reachable = _reachable_version_tags(repo_root)
    ranked = sorted(
        (tag for tag in reachable if _version_tuple(tag[1:]) is not None),
        key=lambda tag: _version_tuple(tag[1:]) or (0, 0, 0),
    )
    if not ranked or ranked[-1] != f"v{version}":
        return result
    stamped = _git(repo_root, "log", "-1", "--format=%ct", f"v{version}", missing_ok=True) or ""
    try:
        tagged_at = float(stamped.strip())
    except ValueError:
        return _drift("R2", [f"{result.findings[0]}: tag v{version} has no readable commit date"])
    age_days = ((time.time() if now is None else now) - tagged_at) / 86400
    if age_days > max_days:
        return _drift(
            "R2",
            [
                f"{result.findings[0]}: the post-tag bump is {age_days:.1f} days old, past the "
                f"{max_days:g}-day pending-release window; bump version.py to the next patch"
            ],
        )
    return RuleResult(
        "R2",
        PENDING_RELEASE,
        f"pending-release: {result.findings[0]}; {age_days:.1f} day(s) into a "
        f"{max_days:g}-day window, bump version.py to the next patch",
    )


def _is_valid_npm_tarball_url(url: str) -> bool:
    """Only allow HTTPS tarballs hosted on registry.npmjs.org or *.npmjs.org."""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host == "registry.npmjs.org" or host.endswith(".npmjs.org")


def rule_r3_npm_payloads(
    repo_root: Path,
    exceptions: Sequence[dict[str, str]] = (),
    fetch: Callable[[str], Any] | None = None,
    fetch_bytes: Callable[[str], bytes] | None = None,
    redactions: Sequence[dict[str, str]] = (),
) -> RuleResult:
    """Every npm version must equal a tagged payload digest, or be admitted (11.2.3)."""
    tags = _version_tags(repo_root)
    admitted = {entry["version"] for entry in exceptions}
    notes = _exception_notes(exceptions)
    findings = _stale_exceptions(exceptions, tags)
    by_version: dict[str, list[dict[str, str]]] = {}
    for entry in redactions:
        by_version.setdefault(entry["version"], []).append(entry)
    notes += [
        f"{entry['version']} {entry['file']} redacted after publication ({entry['reason']})"
        for entry in redactions
    ]

    if fetch is None:
        notes = ["offline: npm registry not queried"] + notes
        if findings:
            return _drift("R3", findings, notes)
        return _skip("R3", "; ".join(notes))

    try:
        data = fetch(NPM_REGISTRY)
    except InputError as exc:
        return _skip("R3", f"online: npm registry unreadable: {exc}", fatal=True)
    versions = data.get("versions") if isinstance(data, dict) else None
    if not isinstance(versions, dict):
        return _skip("R3", f"online: {NPM_REGISTRY} has no versions object", fatal=True)

    get_bytes = fetch_bytes if fetch_bytes is not None else _http_get_bytes
    matched = 0
    unreadable: list[str] = []
    for version in sorted(versions, key=lambda item: _version_tuple(str(item)) or (0, 0, 0)):
        if version in admitted:
            continue
        if _version_tuple(str(version)) is None:
            findings.append(
                f"{version}: not X.Y.Z, so no vX.Y.Z tag can carry it, and no "
                f"release-exceptions.json entry admits it"
            )
            continue
        info = versions[version]
        dist = info.get("dist") if isinstance(info, dict) else None
        tarball = dist.get("tarball") if isinstance(dist, dict) else None
        if not isinstance(tarball, str) or not tarball:
            findings.append(f"{version}: npm record has no dist.tarball")
            continue
        if not _is_valid_npm_tarball_url(tarball):
            findings.append(
                f"{version}: dist.tarball URL rejected (must be https on npmjs.org): {tarball}"
            )
            continue
        try:
            blob = get_bytes(tarball)
        except HttpError as exc:
            if exc.status == 404:
                findings.append(f"{version}: tarball {tarball} is missing: {exc}")
            else:
                unreadable.append(f"{version}: tarball unreadable: {exc}")
            continue
        except InputError as exc:
            unreadable.append(f"{version}: tarball unreadable: {exc}")
            continue
        tag = f"v{version}"
        if tag not in tags:
            try:
                digest = _tarball_payload_digest(blob)
            except InputError as exc:
                unreadable.append(f"{version}: {exc}")
                continue
            findings.append(f"{version}: no tag {tag} to compare; tarball payload digest {digest}")
            continue
        exclude: set[str] = set()
        for entry in by_version.get(str(version), ()):
            rel = entry["file"]
            published = _tarball_payload_file_bytes(blob, rel)
            if (
                published is None
                or hashlib.sha256(published).hexdigest() != entry["published_sha256"]
            ):
                findings.append(f"{version}: recorded redaction does not match the published {rel}")
                continue
            try:
                tagged = _git_bytes(repo_root, "show", f"{tag}:{rel}")
            except InputError as exc:
                findings.append(
                    f"{version}: recorded redaction file {rel} is absent at {tag}: {exc}"
                )
                continue
            if hashlib.sha256(tagged).hexdigest() != entry["tag_sha256"]:
                findings.append(f"{version}: recorded redaction does not match the tagged {rel}")
                continue
            exclude.add(rel)
        try:
            digest = _tarball_payload_digest(blob, exclude)
            local = payload_digest(repo_root, tag, exclude)
        except InputError as exc:
            unreadable.append(f"{version}: {exc}")
            continue
        if local == digest:
            matched += 1
        else:
            findings.append(
                f"{version}: tarball payload digest {digest} != payload {local} at {tag}"
            )
    if unreadable:
        return _unreadable("R3", findings, notes, "; ".join(unreadable))
    if findings:
        return _drift("R3", findings, notes)
    return _ok(
        "R3",
        "; ".join([f"{matched} npm version(s) match a tagged payload digest"] + notes),
    )


def _github_release_names(data: object) -> list[str]:
    if not isinstance(data, list):
        raise InputError("GitHub releases: response is not a JSON array")
    names: list[str] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        for key in ("tag_name", "name"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                names.append(value.strip())
                break
    return names


def _all_github_release_names(fetch: Callable[[str], Any]) -> list[str]:
    """Every release name, across the API's pages.

    The releases endpoint returns 30 items unless asked otherwise; with 31
    releases the oldest was invisible and every release reported a false drift.
    """
    names: list[str] = []
    page = 1
    while True:
        batch = fetch(GITHUB_RELEASES_PAGE.format(page=page))
        names.extend(_github_release_names(batch))
        if len(batch) < 100:
            return names
        page += 1


def rule_r4_releases_have_tags(
    repo_root: Path, fetch: Callable[[str], Any] | None = None
) -> RuleResult:
    """Every GitHub Release must name a tag the repository has.

    The comparison set is the whole of ``git tag -l``, not the ``vX.Y.Z`` subset:
    11.2.4's version-tag filter is R1/R2/R5's, and a pre-release tag such as
    ``v1.1.3-rc1`` is a tag a release may legitimately carry. Filtering it out
    here would report an existing tag as missing.
    """
    error = _complete_tag_set_error(repo_root)
    if error is not None:
        raise InputError(error)
    tags = _all_tags(repo_root)
    if fetch is None:
        return _skip("R4", f"offline: GitHub releases API not queried; {len(tags)} tag(s) local")
    try:
        names = _all_github_release_names(fetch)
    except InputError as exc:
        return _skip("R4", f"online: GitHub API unreadable: {exc}", fatal=True)
    tag_set = set(tags)
    findings = [
        f"release {name} has no tag {name} in git tag -l" for name in names if name not in tag_set
    ]
    if findings:
        return _drift("R4", findings)
    return _ok("R4", f"{len(names)} release(s) name an existing tag")


def rule_r5_tags_have_releases(
    repo_root: Path, fetch: Callable[[str], Any] | None = None
) -> RuleResult:
    """Every tag must have exactly the GitHub Release that publishes it."""
    error = _complete_tag_set_error(repo_root)
    if error is not None:
        raise InputError(error)
    tags = _version_tags(repo_root)
    if fetch is None:
        return _skip(
            "R5",
            f"offline: GitHub releases API not queried; cannot confirm {len(tags)} tag(s) are released",
        )
    try:
        names = set(_all_github_release_names(fetch))
    except InputError as exc:
        return _skip("R5", f"online: GitHub API unreadable: {exc}", fatal=True)
    findings = [f"tag {tag} has no GitHub Release" for tag in tags if tag not in names]
    if findings:
        return _drift("R5", findings)
    return _ok("R5", f"{len(tags)} tag(s) have a GitHub Release")


def _channel_claims(line: str) -> list[tuple[str, str | None]]:
    """``(distribution, executable-or-None)`` claims on one line (11.2.4)."""
    if _negated_install(line):
        return []
    claims: list[tuple[str, str | None]] = []
    for pattern in (PIP_MODULE, PIP_PLAIN, PIPX):
        for match in pattern.finditer(line):
            name = _clean_distribution(match.group(1))
            if name:
                claims.append((name, None))
    for pattern in (UVX_FROM, PIPX_RUN):
        for match in pattern.finditer(line):
            name = _clean_distribution(match.group(1))
            if name:
                claims.append((name, _trailing_script(line, match.end())))
    return claims


def _trailing_script(line: str, start: int) -> str | None:
    """The console script after ``uvx --from <dist>`` / ``pipx run --spec <dist>``.

    The script is the first *positional* argument. Intermediate ``--flag value``
    pairs are skipped first (a flag whose next token is another flag has no
    value), so ``uvx --from teamwork-agents --python 3.12 teamwork --version``
    reads ``teamwork`` rather than nothing.

    Only a real argument counts: ``uvx --from teamwork-agents is the fastest way
    to try it`` continues as prose, and reading ``is`` as an executable would
    report a drift the text never claimed. The positional must therefore also
    end the command - a flag, a closing quote/bracket or the end of the line.

    An inline-code command ends at its closing backtick, which ``ARGUMENT``
    leaves out of the token and ``SCRIPT_TERMINATOR`` accepts, so
    `` `uvx --from X wrongscript` `` names the script ``wrongscript``.
    """
    tokens = [(match.group(1), match.start(1)) for match in ARGUMENT.finditer(line, start)]
    index = 0
    while index < len(tokens):
        text, offset = tokens[index]
        if text.startswith("-"):
            has_value = index + 1 < len(tokens) and not tokens[index + 1][0].startswith("-")
            index += 2 if has_value else 1
            continue
        if not SCRIPT_WORD.fullmatch(text):
            return None
        if not SCRIPT_TERMINATOR.match(line, offset + len(text)):
            return None
        return text
    return None


def _clean_distribution(token: str) -> str | None:
    """Reduce a pip/pipx/uvx package token to a distribution name, or ``None``.

    A local path (``pip install .``, ``pip install -e ".[dev]"``), a URL, a flag
    (``pip install --upgrade``) and a placeholder (``pip install <wheel>``) name
    no published distribution, so they are not channel claims. Neither is an
    English word: ``pip install into the system interpreter`` continues as
    prose, and ``into`` is not a distribution (``PROSE_STOPWORDS``). What
    survives is a PEP 503 name.
    """
    name = token.strip().strip("\"'`").strip()
    for stop in ("==", ">=", "<=", "!=", "~=", "[", ";", ","):
        name = name.split(stop, 1)[0]
    name = name.strip().strip("\"'`")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        return None
    if name.lower() in PROSE_STOPWORDS:
        return None
    return name


def _warned_claim(line: str, name: str, dist_name: str | None) -> bool:
    """A claim of a *foreign* distribution on a hazard line is not an ad.

    11.2.4 scopes R8 to an **advertised** channel. A line that ties a
    distribution to another project names it in order to warn against it, so
    that name is exempt. The exemption is per claim, not per line: a line
    that both warns and advertises keeps the shipped name under the normal
    check, including the ``[project.scripts]`` lookup.
    """
    if dist_name is None or name == dist_name:
        return False
    return bool(WARNING_CONTEXT.search(line))


def _negated_install(line: str) -> bool:
    """A sentence that says there is *no* install channel advertises nothing.

    11.2.4 scopes R8 to markdown that *advertises* a channel; ``there is no pip
    install and no venv`` (CHANGELOG.md, SKILL.md) states the opposite, and so
    does ``no uvx --from ...`` or ``never pipx run ...``.
    """
    return bool(NEGATED_CHANNEL.search(line))


def rule_r8_install_channels(
    repo_root: Path, fetch: Callable[[str], Any] | None = None
) -> RuleResult:
    """Install-channel prose must name what this repository ships (11.2.4)."""
    dist_name = _dist_name(repo_root)
    scripts = _console_scripts(repo_root)
    findings: list[str] = []
    claimed = 0
    marked = 0
    unmarked_lines: list[str] = []
    for rel in markdown_paths(repo_root):
        try:
            text = (Path(repo_root) / rel).read_text(encoding="utf-8")
        except OSError as exc:
            raise InputError(f"{rel}: {exc}") from exc
        for line in _marked_lines(text, CHANNEL_UNAVAILABLE):
            if line.exempted and _channel_claims(line.text):
                marked += 1
            for name, executable in _channel_claims(line.text):
                claimed += 1
                where = f"{rel}:{line.number}"
                if _warned_claim(line.text, name, dist_name):
                    continue
                if dist_name is None:
                    findings.append(
                        f"{where}: cannot verify {name}, no DIST_NAME in {VERSION_PATH}"
                    )
                elif name != dist_name:
                    findings.append(f"{where}: channel names {name}, the project ships {dist_name}")
                elif executable and executable not in scripts:
                    findings.append(
                        f"{where}: channel runs {executable}, which is not a "
                        f"[project.scripts] entry"
                    )
                elif not line.exempted:
                    unmarked_lines.append(where)

    if fetch is None:
        notes = [
            f"offline: PyPI not queried; {claimed} channel line(s), "
            f"{marked} marked channel-unavailable"
        ]
        if findings:
            return _drift("R8", findings, notes)
        if dist_name is None:
            return _skip(
                "R8", f"cannot read DIST_NAME from {VERSION_PATH}; channel names unverifiable"
            )
        return _skip("R8", "; ".join(notes))

    try:
        fetch(PYPI_JSON)
        published = True
        reason = "HTTP 200"
    except HttpError as exc:
        if exc.status == 404:
            published = False
            reason = "HTTP 404"
        else:
            return _skip("R8", f"online: PyPI unreadable: {exc}", fatal=True)
    except InputError as exc:
        return _skip("R8", f"online: PyPI unreadable: {exc}", fatal=True)
    if published:
        if findings:
            return _drift("R8", findings, [f"PyPI {reason}"])
        return _ok(
            "R8",
            f"PyPI {reason}; {claimed} channel line(s) resolve, {marked} marked",
        )
    for where in unmarked_lines:
        findings.append(f"{where}: PyPI {reason}, the channel does not resolve and is unmarked")
    if findings:
        return _drift("R8", findings)
    return _ok("R8", f"PyPI {reason}; {marked} channel line(s) marked channel-unavailable")


def _project_tokens(text: str) -> list[tuple[re.Match[str], str]]:
    """``(token, kind)`` claims naming this project (11.2.4); kind is prose/asset.

    A bare token is a claim, a token inside a URL is not - except the tag of a
    ``releases/download/<tag>/`` asset link, which names the release the install
    command downloads. Those are read by ``RELEASE_ASSET_TAG`` in addition to
    ``VERSION_TOKEN``; the two never overlap, because the ``/`` that hides a
    token from ``VERSION_TOKEN`` is exactly the path the lookbehind requires.

    The kind is returned because the three kinds are judged against *different*
    baselines: prose may name any version up to HEAD, while a released asset or a
    pin can only name a tag - and between releases ``version.py`` leads the
    newest tag.
    """
    foreign = {match.span(1) for match in FOREIGN_VERSION.finditer(text)}
    claims = [(match, "prose") for match in VERSION_TOKEN.finditer(text)]
    claims += [(match, "asset") for match in RELEASE_ASSET_TAG.finditer(text)]
    found = [claim for claim in claims if claim[0].span(1) not in foreign]
    return sorted(found, key=lambda claim: claim[0].start())


def _pinned_tokens(text: str) -> list[tuple[re.Match[str], str]]:
    """``(token, "pin")`` claims in a ``--branch``/``--tag``/checkout context.

    Not gated on ``PROJECT_CONTEXT``: a pin names a revision of *this* project by
    construction, and the install guide's own tag pin sits in a console block that
    never spells the project name. A version in prose that is not a pin - a
    measurement, a drill, an interpreter version - is still not read here.
    """
    return [(match, "pin") for match in PIN_VERSION.finditer(text)]


def rule_r6_markdown_versions(repo_root: Path) -> RuleResult:
    """Prose must not print a stale project version (11.2.4).

    Two baselines, because there are two kinds of claim. Prose names a version
    of this project, so anything older than HEAD is stale. A
    ``releases/download/<tag>/`` link names a *released asset*, and a
    ``--branch``/``--tag``/``git checkout`` version names a *released pin*, so
    both are stale only when a newer tag exists - judging them against HEAD would
    call the newest release command wrong for the whole window between a release
    and the next bump, which is where this repository sits now (HEAD ``1.1.3``,
    newest tag ``v1.1.2``). A pin that names no tag at all is drift, because the
    install command it documents cannot resolve.

    The pin shape has its own small pattern (``PIN_VERSION``) instead of reusing
    R9's ``TAGGED_TOKEN``: R6 must stay blind to a bare ``vX.Y.Z`` in prose (a
    measurement, a drill) and to the ``releases/tag/`` and ``compare/`` shapes it
    reads the other way, while a pin is a claim whatever the line says about the
    project - which is exactly the gate that hid ``install.md``'s tag pin.
    """
    head = _read_version(repo_root)
    if head is None:
        raise InputError(f"{VERSION_PATH}: no __version__ at HEAD")
    head_tuple = _version_tuple(head)
    if head_tuple is None:
        raise InputError(f"{VERSION_PATH}: __version__ {head!r} is not X.Y.Z")
    tags = _version_tags(repo_root)
    tag_tuples = {parsed for tag in tags if (parsed := _version_tuple(tag[1:])) is not None}
    newest = tags[-1] if tags else None
    newest_tuple = _version_tuple(newest[1:]) if newest is not None else None
    findings: list[str] = []
    illustrative = 0
    for rel in markdown_paths(repo_root, R6_GLOBS):
        try:
            text = (Path(repo_root) / rel).read_text(encoding="utf-8")
        except OSError as exc:
            raise InputError(f"{rel}: {exc}") from exc
        for line in _marked_lines(text):
            about_project = bool(
                PROJECT_CONTEXT.search(line.text) or PROJECT_CONTEXT.search(line.block)
            )
            tokens = _pinned_tokens(line.text)
            tokens += _project_tokens(line.text) if about_project else []
            tokens.sort(key=lambda claim: claim[0].start())
            if tokens and line.exempted:
                illustrative += 1
                continue
            for match, kind in tokens:
                printed = _version_tuple(match.group(1))
                if printed is None:
                    continue
                if kind == "prose":
                    if printed < head_tuple:
                        findings.append(
                            f"{rel}:{line.number}: prints {match.group(0)}, older than HEAD {head}"
                        )
                elif printed not in tag_tuples:
                    findings.append(
                        f"{rel}:{line.number}: "
                        + (
                            f"pins {match.group(0)}, but git tag -l has no such tag"
                            if kind == "pin"
                            else f"installs the {match.group(0)} release asset, "
                            "but git tag -l has no such tag"
                        )
                    )
                elif newest_tuple is not None and printed < newest_tuple:
                    findings.append(
                        f"{rel}:{line.number}: "
                        + (
                            f"pins {match.group(0)}, older than the newest tag {newest}"
                            if kind == "pin"
                            else f"installs the {match.group(0)} release asset, "
                            f"older than the newest tag {newest}"
                        )
                    )
    if findings:
        return _drift("R6", findings, [f"{illustrative} illustrative"])
    return _ok("R6", f"no version older than {head}; {illustrative} illustrative")


def rule_r7_changelog(repo_root: Path) -> RuleResult:
    """Every tagged version needs exactly one ``## [X.Y.Z]`` section in CHANGELOG.md."""
    path = Path(repo_root) / "CHANGELOG.md"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise InputError("CHANGELOG.md: missing") from None
    except OSError as exc:
        raise InputError(f"CHANGELOG.md: {exc}") from exc
    counts: dict[str, int] = {}
    for line in text.splitlines():
        match = CHANGELOG_HEADING.match(line)
        if match:
            counts[match.group(1)] = counts.get(match.group(1), 0) + 1
    findings: list[str] = []
    covered = 0
    for tag in _version_tags(repo_root):
        version = tag[1:]
        found = counts.get(version, 0)
        if found == 0:
            findings.append(f"{tag} has no '## [{version}]' section")
        elif found > 1:
            findings.append(f"{tag} has {found} '## [{version}]' sections")
        else:
            covered += 1
    if findings:
        return _drift("R7", findings)
    return _ok("R7", f"{covered} tagged version(s) have exactly one CHANGELOG.md section")


def _planned_title_lines(text: str) -> set[int]:
    """1-based line numbers inside the generated board's In-flight table.

    That table is a projection of the *open* tasks, and its task cell carries the
    task's title verbatim. A release task titled "cut the v1.5.9 release" names the
    tag it will create, not a tag that exists, so R9 read the plan as a false
    claim and no release could be tagged from a CI-green main while its own row was
    rendered (measured on 1.5.9 at 8e1d01bb: "R9 DRIFT: docs/Team/Board.md:219:
    names v1.5.9, which is not a tag").

    The exemption is one generated table, not the file and not the rule: the same
    token in the task table, in any other heading of the board, or in any other
    markdown is still a claim and still fails. The row leaves In flight when the
    task closes, so a title cannot outlive the plan it states.
    """
    planned: set[int] = set()
    inside = False
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            inside = stripped == BOARD_IN_FLIGHT_HEAD
            continue
        if inside and stripped.startswith("|"):
            planned.add(number)
    return planned


def rule_r9_markdown_tags(repo_root: Path) -> RuleResult:
    """Every ``vX.Y.Z`` token in committed markdown must name a real tag (11.2.4)."""
    tag_names = {line.strip() for line in (_git(repo_root, "tag", "-l") or "").splitlines()}
    findings: list[str] = []
    illustrative = 0
    for rel in markdown_paths(repo_root):
        try:
            text = (Path(repo_root) / rel).read_text(encoding="utf-8")
        except OSError as exc:
            raise InputError(f"{rel}: {exc}") from exc
        planned = _planned_title_lines(text) if rel == BOARD_PATH else set()
        for line in _marked_lines(text):
            tokens = list(TAGGED_TOKEN.finditer(line.text))
            if line.number in planned and tokens:
                continue
            if line.exempted and tokens:
                illustrative += 1
                continue
            for match in tokens:
                tag = f"v{match.group(1)}"
                if tag not in tag_names:
                    findings.append(f"{rel}:{line.number}: names {tag}, which is not a tag")
    if findings:
        return _drift("R9", findings, [f"{illustrative} illustrative"])
    return _ok("R9", f"every vX.Y.Z token names a tag; {illustrative} illustrative")


@dataclass(frozen=True)
class LicenceClaim:
    """One surface's licence statement: where it is and what it grants."""

    file: str
    line: int
    value: str


def _dot_version(version: str) -> str:
    """``3`` is ``3.0``: SPDX writes ``AGPL-3.0`` and both spellings are one grant."""
    return version if "." in version else f"{version}.0"


def _gnu_version(alternative: str, flat: str) -> str | None:
    """The version the text attaches to the family named by ``alternative``.

    Two spellings carry it: the compact one (``AGPL-3.0``, ``AGPLv3``, ``License
    v3``) and the licence's own prose (``version 3 of the License``). Both must be
    read because the NOTICE grant sentence names its version in the second way and
    its family in the first, and the classifier names both. More than one version
    is ambiguous, so it is refused rather than guessed.
    """
    found: set[str] = set()
    attached = re.compile(rf"(?i)(?<![\w-])(?:{alternative})[- ]?v?(\d+(?:\.\d+)?)")
    for match in attached.finditer(flat):
        found.add(_dot_version(match.group(1)))
    for match in re.finditer(r"(?i)\bversion\s+(\d+(?:\.\d+)?)", flat):
        found.add(_dot_version(match.group(1)))
    if len(found) != 1:
        return None
    return found.pop()


def _licence_grant(text: str) -> str | None:
    """The one GNU licence grant ``text`` states, as an SPDX-shaped id.

    ``None`` means "this text states no grant": a bare mention of the family
    without a version (``not covered by the AGPL grant for the code``) is prose
    about the licence, not a statement of which one applies. Only the GNU family
    is read - this project is AGPL, and a licence this rule cannot read is an
    input error rather than a pass, so a relensing fails loudly instead of
    turning the gate green.
    """
    flat = " ".join(str(text).split())
    for family, alternative in LICENCE_FAMILIES:
        if not re.search(rf"(?i)\b(?:{alternative})", flat):
            continue
        version = _gnu_version(alternative, flat)
        if version is None:
            return None
        grant = "or-later" if LICENCE_OR_LATER.search(flat) else "only"
        return f"{family}-{version}-{grant}"
    return None


def _surface_lines(repo_root: Path, rel: str) -> list[str] | None:
    """The surface's lines, or ``None`` when the tree does not carry that file."""
    try:
        return (Path(repo_root) / rel).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise InputError(f"{rel}: {exc}") from exc


def _claim(rel: str, number: int, statement: str) -> LicenceClaim:
    value = _licence_grant(statement)
    if value is None:
        raise InputError(
            f"{rel}:{number}: cannot read a licence grant from {_one_line(statement)!r}"
        )
    return LicenceClaim(rel, number, value)


def _citation_claims(rel: str, lines: Sequence[str]) -> list[LicenceClaim]:
    for number, line in enumerate(lines, 1):
        match = CITATION_LICENSE.match(line)
        if match:
            return [_claim(rel, number, match.group(1))]
    return []


def _pyproject_claims(rel: str, lines: Sequence[str]) -> list[LicenceClaim]:
    """The inline licence id and every ``License ::`` classifier.

    ``license = { file = "LICENSE" }`` states no grant - it points at the licence
    text - so it is skipped, which is why the classifier is read as well: a tree
    that only points at LICENSE would otherwise carry no machine-readable claim.
    """
    claims: list[LicenceClaim] = []
    for number, line in enumerate(lines, 1):
        match = PYPROJECT_LICENCE_STRING.match(line) or PYPROJECT_LICENCE_TEXT.match(line)
        if match:
            claims.append(_claim(rel, number, match.group(1)))
            continue
        match = PYPROJECT_LICENCE_CLASSIFIER.match(line)
        if match:
            claims.append(_claim(rel, number, match.group(1)))
    return claims


def _npm_metadata_claims(rel: str, lines: Sequence[str]) -> list[LicenceClaim]:
    """The ``license`` field of the package.json the pi build writes."""
    for number, line in enumerate(lines, 1):
        match = NPM_LICENCE_FIELD.match(line)
        if match:
            return [_claim(rel, number, match.group(1))]
    return []


def _notice_claims(rel: str, lines: Sequence[str]) -> list[LicenceClaim]:
    """The grant paragraph: the licence's own "This program is free software" text.

    Read as a paragraph, not a line, because the grant wraps across five lines and
    its version sits in the last one. The first paragraph that states a grant is
    the claim; the trademark paragraph below it mentions the family without a
    version and so is not one.
    """
    start = 0
    for number, line in enumerate([*lines, ""], 1):
        if line.strip():
            continue
        paragraph = " ".join(lines[start : number - 1]).strip()
        claim = _licence_grant(paragraph) if paragraph else None
        if claim is not None:
            return [LicenceClaim(rel, start + 1, claim)]
        start = number
    raise InputError(f"{rel}: no licence grant sentence")


def _readme_claims(rel: str, lines: Sequence[str]) -> list[LicenceClaim]:
    """The licence bullet, not the comparison table around it.

    A table row is how the README compares *other* projects' licences (``| CrewAI
    | ... | MIT |``); reading it as this project's grant would make any comparison
    table a drift. Only a bullet that opens with the licence label is read, which
    is the shape the README's "Contributing, security and license" section uses.

    The bullet carries two statements - the link's SPDX id and the prose's own
    wording ("version 3 of the AGPL or any later version") - so both are read.
    Reading only the joined text ORs them into one grant, and a surface whose link
    says ``-only`` while its prose says "or later" would pass the rule while
    publishing two grants in one sentence (the review's M2). A bullet that states
    no grant at all is still unreadable rather than silently absent.
    """
    claims: list[LicenceClaim] = []
    for number, line in enumerate(lines, 1):
        if not README_LICENCE_BULLET.match(line):
            continue
        linked = 0
        for match in MARKDOWN_LINK.finditer(line):
            value = _licence_grant(match.group("label")) or _licence_grant(match.group("target"))
            if value is not None:
                claims.append(LicenceClaim(rel, number, value))
                linked += 1
        prose = MARKDOWN_LINK.sub(" ", line)
        value = _licence_grant(prose)
        if value is not None:
            claims.append(LicenceClaim(rel, number, value))
        elif not linked:
            raise InputError(
                f"{rel}:{number}: cannot read a licence grant from {_one_line(line)!r}"
            )
    return claims


def _licence_file_claims(rel: str, lines: Sequence[str]) -> list[LicenceClaim]:
    """The grant in the LICENSE text, read from the licence's own notice template.

    The full file restates the family and its version many times - the preamble
    names version 3 without an "or later", the "new versions" section names
    later versions without a version number - so joining the whole file would
    mix statements that belong to different clauses. Only the paragraph that
    grants the software "under the terms of" a named licence is read, and the
    normaliser turns that one statement into the SPDX-shaped id. A LICENSE that
    states no readable grant is an input error, never a silent skip of a file
    that exists.
    """
    start = 0
    for number, line in enumerate([*lines, ""], 1):
        if line.strip():
            continue
        paragraph = " ".join(lines[start : number - 1]).strip()
        if LICENCE_TEXT_PARAGRAPH.search(paragraph):
            claim = _licence_grant(paragraph)
            if claim is not None:
                return [LicenceClaim(rel, start + 1, claim)]
        start = number
    raise InputError(f"{rel}: no licence grant sentence")


LICENCE_READERS = (
    ("CITATION.cff", _citation_claims),
    ("pyproject.toml", _pyproject_claims),
    ("scripts/build_pi_package.py", _npm_metadata_claims),
    ("NOTICE", _notice_claims),
    ("README.md", _readme_claims),
    ("LICENSE", _licence_file_claims),
)


def rule_r10_licence_grant(repo_root: Path) -> RuleResult:
    """Every surface that states a licence must state the same one.

    R-23: `CITATION.cff` could claim ``AGPL-3.0-only`` while the tree granted
    "or-later" and no gate read the field, so the repository published two
    different grants. The rule reads each surface that carries a statement -
    CITATION's ``license:``, pyproject's inline id and its classifiers, the
    ``license`` field of the package.json the pi build writes, NOTICE's grant
    sentence, the README's licence bullet (its link and its prose as two
    statements) and the grant paragraph in the LICENSE text - and reports every
    surface whose grant differs from the most common one, naming the file, both
    values and the line of each.

    A surface that states nothing is not compared: a fixture without a NOTICE
    proves nothing about NOTICE. With fewer than two surfaces there is nothing
    to disagree, so the rule is a ``SKIP`` that says so - never an ``ok`` that
    would claim agreement it did not measure.
    """
    claims: list[LicenceClaim] = []
    for rel, reader in LICENCE_READERS:
        lines = _surface_lines(repo_root, rel)
        if lines is None:
            continue
        claims.extend(reader(rel, lines))
    if not claims:
        return _skip("R10", "no licence surface in this tree: nothing to compare")
    counts = Counter(claim.value for claim in claims)
    best = max(counts.values())
    reference = next(claim for claim in claims if counts[claim.value] == best)
    findings = [
        f"{claim.file}:{claim.line}: licence {claim.value}, "
        f"but {reference.file}:{reference.line} says {reference.value}"
        for claim in claims
        if claim.value != reference.value
    ]
    if findings:
        return _drift("R10", findings)
    surfaces = len({claim.file for claim in claims})
    if surfaces == 1:
        return _skip(
            "R10", f"one licence surface: {reference.file}:{reference.line} {reference.value}"
        )
    return _ok("R10", f"{surfaces} licence surface(s) agree on {reference.value}")


def _all_skip(reason: str) -> list[RuleResult]:
    return [
        _skip(rule, reason, fatal=True)
        for rule in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10")
    ]


def _run_rule(rule: str, call: Callable[[], RuleResult]) -> RuleResult:
    try:
        return call()
    except InputError as exc:
        return _skip(rule, str(exc), fatal=True)
    except (OSError, ValueError) as exc:
        return _skip(rule, f"{type(exc).__name__}: {exc}", fatal=True)


def _emit(results: Sequence[RuleResult], as_json: bool) -> int:
    problems = [
        {"rule": result.rule, "detail": finding}
        for result in results
        for finding in result.findings
        if result.status == "DRIFT"
    ]
    pending = [
        {"rule": result.rule, "detail": result.detail}
        for result in results
        if result.status == PENDING_RELEASE
    ]
    exit_code = 2 if any(result.fatal for result in results) else (1 if problems else 0)
    if as_json:
        payload = {
            "problems": problems,
            "rules": [
                {"id": result.rule, "status": result.status, "detail": result.detail}
                for result in results
            ],
            "exit_code": exit_code,
        }
        json.dump(payload, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return exit_code
    for result in results:
        print(f"{result.rule} {result.status} {result.detail}")
    summary = f"# release consistency: {len(problems)} problem(s)"
    if pending:
        summary += f", {len(pending)} pending-release"
    print(summary)
    return exit_code


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_release_consistency.py",
        description="Prove that every published version claim agrees with the local one. "
        "Read-only; runs offline unless --online is given.",
    )
    parser.add_argument(
        "--offline", action="store_true", help="open no socket (the default when no flag is given)"
    )
    parser.add_argument(
        "--online",
        action="store_true",
        help="query npm, the GitHub API and PyPI for the published half of R3/R4/R5/R8",
    )
    parser.add_argument("--json", action="store_true", help="emit the JSON object of 11.1.3")
    parser.add_argument(
        "--exceptions",
        metavar="PATH",
        default=None,
        help="exception record (default: <repo-root>/release-exceptions.json)",
    )
    parser.add_argument(
        "--redactions",
        metavar="PATH",
        default=None,
        help="recorded post-publication redactions (default: <repo-root>/release-redactions.json)",
    )
    parser.add_argument(
        "--repo-root",
        metavar="PATH",
        default=None,
        help="git work tree top level to check (default: current directory)",
    )
    parser.add_argument(
        "--head-is-default-branch",
        choices=("yes", "no"),
        default="yes",
        help="whether this checkout is the default branch, i.e. whether its version is a "
        "published claim (11.2.2.1); `no` makes R2 report SKIP instead of being "
        "evaluated (default: yes)",
    )
    parser.add_argument(
        "--pending-max-days",
        type=float,
        default=PENDING_RELEASE_MAX_DAYS,
        metavar="DAYS",
        help="how long the post-tag window may stay unbumped before R2 is DRIFT again "
        f"(default: {PENDING_RELEASE_MAX_DAYS:g})",
    )
    parser.add_argument(
        "--now",
        type=float,
        default=None,
        metavar="EPOCH",
        help="evaluate the pending-release window at this epoch second instead of the "
        "wall clock, so two runs over one fixture agree",
    )
    args = parser.parse_args(argv)

    if args.offline and args.online:
        print(
            "# check_release_consistency: --offline and --online are mutually exclusive",
            file=sys.stderr,
        )
        return 2

    repo_root = _git_root(args.repo_root)
    if repo_root is None:
        reason = (
            f"not a git work tree top level: {args.repo_root or Path.cwd()} "
            f"(git rev-parse --show-toplevel does not normalise to it)"
        )
        return _emit(_all_skip(reason), args.json)

    exceptions_path = (
        Path(args.exceptions)
        if args.exceptions and Path(args.exceptions).is_absolute()
        else repo_root / (args.exceptions or "release-exceptions.json")
    )
    exceptions: list[dict[str, str]] = []
    exceptions_error: str | None = None
    try:
        exceptions = load_exceptions(exceptions_path)
    except InputError as exc:
        exceptions_error = str(exc)

    redactions_path = (
        Path(args.redactions)
        if args.redactions and Path(args.redactions).is_absolute()
        else repo_root / (args.redactions or "release-redactions.json")
    )
    redactions: list[dict[str, str]] = []
    try:
        redactions = load_redactions(redactions_path)
    except InputError as exc:
        exceptions_error = f"{exceptions_error}; {exc}" if exceptions_error else str(exc)

    if args.online:
        _set_github_bearer(_github_bearer_from_env())
    fetch = _http_get_json if args.online else None
    fetch_bytes = _http_get_bytes if args.online else None

    results: list[RuleResult] = [
        _run_rule("R1", lambda: rule_r1_tagged_version(repo_root)),
        _run_rule(
            "R2",
            lambda: classify_pending_release(
                rule_r2_head_is_newer(
                    repo_root, head_is_default_branch=args.head_is_default_branch == "yes"
                ),
                repo_root,
                args.pending_max_days,
                args.now,
            ),
        ),
        _run_rule(
            "R3",
            lambda: (
                _skip(
                    "R3",
                    f"{exceptions_error}; npm versions cannot be admitted or compared",
                    fatal=True,
                )
                if exceptions_error
                else rule_r3_npm_payloads(repo_root, exceptions, fetch, fetch_bytes, redactions)
            ),
        ),
        _run_rule("R4", lambda: rule_r4_releases_have_tags(repo_root, fetch)),
        _run_rule("R5", lambda: rule_r5_tags_have_releases(repo_root, fetch)),
        _run_rule("R6", lambda: rule_r6_markdown_versions(repo_root)),
        _run_rule("R7", lambda: rule_r7_changelog(repo_root)),
        _run_rule("R8", lambda: rule_r8_install_channels(repo_root, fetch)),
        _run_rule("R9", lambda: rule_r9_markdown_tags(repo_root)),
        _run_rule("R10", lambda: rule_r10_licence_grant(repo_root)),
    ]
    return _emit(results, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
