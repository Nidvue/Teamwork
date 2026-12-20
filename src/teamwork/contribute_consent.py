"""Consent, keygen, revoke, audit and the signed orphan-branch bundle.

An export leaves the host only after a person approved it. The approval names the
mechanism, the deployment public key and a reason; the exporter refuses without
it, refuses once the id is revoked, and refuses a signed bundle whose commits are
not authored and committed by the role mailbox. Signing is OpenSSH Ed25519
(``ssh-keygen -Y sign -n tw-contribution``), stdlib-only on this repository's
side: no shared secret and no HMAC dressed up as a signature.

The orphan repository is built outside the project history, from the mechanism
record (and its optional ``<id>.patch/`` files) only, so the contribution carries
no project author, path or date. Nothing here pushes, fetches or opens a socket.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .config import DIR_RUNTIME
from .contribute import MECHANISM_ID_RE
from .names import identity_string, resolve_role

CONTRIBUTIONS_DIR = "Contributions"
POLICY_FILE = "ContributionPolicy.json"
KEY_DIR = "key"
KEY_NAME = "contribution"
CONSENT_DIR = "consent"
REVOKED_SUFFIX = ".revoked.json"
SIGN_NAMESPACE = "tw-contribution"
MANIFEST_SIGN_NAMESPACE = "teamwork-manifest"
MANIFEST_VERSION = 2
POLICY_VERSION = 1
DEFAULT_POLICY = {
    "mode": "off",
    "k": 3,
    "approver": "owner",
    "upstream": "",
    "role": "developer",
}
_POLICY_MODES = ("off", "mechanisms")
_IDENTITY_RE = re.compile(r"^(?P<name>.+) <(?P<email>[^<>]+)>$")
_PRINCIPAL_RE = re.compile(r"^[A-Za-z0-9._@-]+$")
_ACTOR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._@'()-]{0,79}$")


def _valid_actor(value: str) -> bool:
    cleaned = value.strip()
    return bool(cleaned) and _ACTOR_RE.fullmatch(cleaned) is not None


class Refused(RuntimeError):
    """The export may not proceed; the message names the missing condition."""


def contributions(root: Path) -> Path:
    return root / DIR_RUNTIME / CONTRIBUTIONS_DIR


def policy_path(root: Path) -> Path:
    return root / POLICY_FILE


def load_policy(root: Path) -> dict:
    """One loader: a missing file is the off policy, a malformed one is refused."""
    path = policy_path(root)
    policy = dict(DEFAULT_POLICY)
    if not path.is_file():
        return policy
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{POLICY_FILE} must be a JSON object")
    policy.update({key: value for key, value in data.items() if key in DEFAULT_POLICY})
    if policy["mode"] not in _POLICY_MODES:
        raise ValueError(f"{POLICY_FILE} mode must be one of {', '.join(_POLICY_MODES)}")
    if isinstance(policy["k"], bool) or not isinstance(policy["k"], int) or policy["k"] < 1:
        raise ValueError(f"{POLICY_FILE} k must be a positive integer")
    for key in ("approver", "upstream", "role"):
        if not isinstance(policy[key], str):
            raise ValueError(f"{POLICY_FILE} {key} must be a string")
    return policy


def key_paths(root: Path) -> tuple:
    base = contributions(root) / KEY_DIR / KEY_NAME
    return base, Path(str(base) + ".pub")


def public_key_hash(root: Path) -> str:
    _, public = key_paths(root)
    return hashlib.sha256(public.read_bytes()).hexdigest()


def consent_path(root: Path, mechanism: str) -> Path:
    return contributions(root) / CONSENT_DIR / f"{mechanism}.json"


def revocation_path(root: Path, mechanism: str) -> Path:
    return contributions(root) / CONSENT_DIR / f"{mechanism}{REVOKED_SUFFIX}"


def load_consent(root: Path, mechanism: str) -> dict | None:
    path = consent_path(root, mechanism)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def is_revoked(root: Path, mechanism: str) -> bool:
    return revocation_path(root, mechanism).is_file()


def role_identity(role: str) -> tuple:
    match = _IDENTITY_RE.match(identity_string(resolve_role(role)))
    if match is None:
        raise Refused(f"cannot derive the role identity for {role!r}")
    return match.group("name"), match.group("email")


def check_ready(root: Path, mechanism: str) -> tuple:
    """Every pre-condition of an export, in one place for parent and child."""
    if MECHANISM_ID_RE.fullmatch(mechanism) is None:
        raise Refused(f"invalid mechanism id '{mechanism}'")
    try:
        policy = load_policy(root)
    except (OSError, ValueError) as exc:
        raise Refused(str(exc)) from exc
    if policy["mode"] != "mechanisms":
        raise Refused(f"policy mode is {policy['mode']}")
    record = contributions(root) / f"{mechanism}.yaml"
    if not record.is_file():
        raise Refused(f"no gate report for {mechanism}; run contribute propose first")
    from .contribute_export import exported_verdict

    if not exported_verdict(record):
        raise Refused(f"gate report for {mechanism} is not exportable")
    consent = load_consent(root, mechanism)
    if consent is None:
        raise Refused(f"no approved consent record for {mechanism}")
    if consent.get("mechanism_id") != mechanism:
        raise Refused(f"consent record for {mechanism} names another mechanism")
    if is_revoked(root, mechanism):
        raise Refused(f"{mechanism} is revoked")
    key, public = key_paths(root)
    if not key.is_file() or not public.is_file():
        raise Refused("no contribution key; run contribute keygen")
    if consent.get("deployment_public_key") != public_key_hash(root):
        raise Refused("the consent record was approved for another public key")
    if shutil.which("ssh-keygen") is None:
        raise Refused("ssh-keygen is not installed")
    return policy, consent, key


def keygen(root: Path) -> int:
    key, public = key_paths(root)
    if key.exists() or public.exists():
        print(f"teamwork: contribute keygen: {key} already exists", file=sys.stderr)
        return 1
    if shutil.which("ssh-keygen") is None:
        print("teamwork: contribute keygen: ssh-keygen is not installed", file=sys.stderr)
        return 1
    key.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        [
            "ssh-keygen",
            "-q",
            "-t",
            "ed25519",
            "-N",
            "",
            "-C",
            "tw-contribution",
            "-f",
            str(key),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode != 0 or not public.is_file():
        print(
            "teamwork: contribute keygen: ssh-keygen failed: "
            + (done.stderr.strip() or f"exit {done.returncode}"),
            file=sys.stderr,
        )
        return 1
    os.chmod(key, 0o600)
    print(f"contribute keygen: {key} (mode 0600) and {public}")
    return 0


def approve(root: Path, mechanism: str, by: str, reason: str) -> int:
    if MECHANISM_ID_RE.fullmatch(mechanism) is None:
        print(f"teamwork: contribute approve: invalid mechanism id '{mechanism}'", file=sys.stderr)
        return 1
    if not by.strip() or not reason.strip():
        print("teamwork: contribute approve: --by and --reason are required", file=sys.stderr)
        return 1
    if not _valid_actor(by):
        print(f"teamwork: contribute approve: invalid actor {by!r}", file=sys.stderr)
        return 1
    actor = by.strip()
    key, public = key_paths(root)
    if not key.is_file() or not public.is_file():
        print("teamwork: contribute approve: run contribute keygen first", file=sys.stderr)
        return 1
    record = contributions(root) / f"{mechanism}.yaml"
    if not record.is_file():
        print(f"teamwork: contribute approve: no gate report for {mechanism}", file=sys.stderr)
        return 1
    from .contribute_export import exported_verdict

    if not exported_verdict(record):
        print(
            f"teamwork: contribute approve: gate report for {mechanism} is not exportable",
            file=sys.stderr,
        )
        return 1
    data = {
        "mechanism_id": mechanism,
        "deployment_public_key": public_key_hash(root),
        "approved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "approved_by": actor,
        "reason": reason,
        "policy_version": POLICY_VERSION,
    }
    target = consent_path(root, mechanism)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    from . import engine

    engine.ledger_append(
        root,
        "contribute.approve",
        actor=actor,
        target=mechanism,
        detail=f"approved by {actor}: {reason}",
    )
    print(f"contribute approve: {mechanism} -> {target}")
    return 0


def revoke(root: Path, mechanism: str, reason: str, by: str = "") -> int:
    if MECHANISM_ID_RE.fullmatch(mechanism) is None:
        print(f"teamwork: contribute revoke: invalid mechanism id '{mechanism}'", file=sys.stderr)
        return 1
    if not reason.strip():
        print("teamwork: contribute revoke: --reason is required", file=sys.stderr)
        return 1
    raw_actor = by.strip() if by else os.environ.get("TEAMWORK_AGENT", "").strip()
    if not raw_actor:
        try:
            raw_actor = str(load_policy(root).get("approver") or "owner").strip()
        except (OSError, ValueError):
            raw_actor = "owner"
    if not _valid_actor(raw_actor):
        print(f"teamwork: contribute revoke: invalid actor {raw_actor!r}", file=sys.stderr)
        return 1
    data = {
        "mechanism_id": mechanism,
        "revoked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "revoked_by": raw_actor,
        "reason": reason,
    }
    target = revocation_path(root, mechanism)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    from . import engine

    engine.ledger_append(
        root,
        "contribute.revoke",
        actor=raw_actor,
        target=mechanism,
        detail=f"revoked by {raw_actor}: {reason}",
    )
    print(f"contribute revoke: {mechanism} withdrawn -> {target}")
    return 0


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sign_file(key: Path, path: Path) -> Path:
    """Sign LF-normalised bytes so Windows and Linux sign the same content."""
    payload = re.sub(rb"\r+\n", b"\n", Path(path).read_bytes())
    Path(path).write_bytes(payload)
    done = subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", SIGN_NAMESPACE, str(path)],
        capture_output=True,
    )
    signature = Path(str(path) + ".sig")
    if done.returncode != 0 or not signature.is_file():
        reason = done.stderr.decode("utf-8", "replace").strip() or f"exit {done.returncode}"
        raise Refused("ssh-keygen signing failed: " + reason)
    signature.write_bytes(re.sub(rb"\r+\n", b"\n", signature.read_bytes()))
    return signature


def _verify_ssh_bytes(
    public: Path,
    payload: bytes,
    sig_bytes: bytes,
    principal: str,
    namespace: str,
) -> bool:
    if (
        not isinstance(principal, str)
        or not principal
        or principal.startswith("-")
        or _PRINCIPAL_RE.fullmatch(principal) is None
    ):
        return False
    if not isinstance(namespace, str) or not namespace or namespace.startswith("-"):
        return False
    if shutil.which("ssh-keygen") is None:
        return False
    try:
        pub_text = public.read_text(encoding="utf-8").strip()
        if not pub_text or "\n" in pub_text or "\r" in pub_text:
            return False
    except (OSError, UnicodeError):
        return False
    line = f"{principal} {pub_text}\n"
    allowed: Path | None = None
    sig_tmp: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("wb", suffix=".allowed", delete=False) as handle:
            handle.write(line.encode("utf-8"))
            allowed = Path(handle.name)
        with tempfile.NamedTemporaryFile("wb", suffix=".sig", delete=False) as handle:
            handle.write(sig_bytes)
            sig_tmp = Path(handle.name)
        done = subprocess.run(
            [
                "ssh-keygen",
                "-Y",
                "verify",
                "-f",
                str(allowed),
                "-I",
                principal,
                "-n",
                namespace,
                "-s",
                str(sig_tmp),
            ],
            input=payload,
            capture_output=True,
        )
    except OSError:
        return False
    finally:
        if allowed is not None:
            allowed.unlink(missing_ok=True)
        if sig_tmp is not None:
            sig_tmp.unlink(missing_ok=True)
    return done.returncode == 0


def verify_file(public: Path, path: Path, signature: Path, principal: str) -> bool:
    try:
        payload = re.sub(rb"\r+\n", b"\n", path.read_bytes())
        sig_bytes = re.sub(rb"\r+\n", b"\n", signature.read_bytes())
    except OSError:
        return False
    return _verify_ssh_bytes(public, payload, sig_bytes, principal, SIGN_NAMESPACE)


def canonical_manifest_bytes(manifest: dict) -> bytes:
    """Return canonical LF-free UTF-8 JSON bytes of ``manifest`` excluding ``manifest_sig``."""
    body = {k: v for k, v in manifest.items() if k != "manifest_sig"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def sign_manifest(key: Path, manifest: dict) -> str:
    """Sign canonical manifest bytes with ``ssh-keygen -Y sign -n teamwork-manifest``."""
    payload = canonical_manifest_bytes(manifest)
    with tempfile.TemporaryDirectory(prefix="tw-manifest-sign-") as tmp:
        data_path = Path(tmp) / "manifest.json"
        data_path.write_bytes(payload)
        done = subprocess.run(
            [
                "ssh-keygen",
                "-Y",
                "sign",
                "-f",
                str(key),
                "-n",
                MANIFEST_SIGN_NAMESPACE,
                str(data_path),
            ],
            capture_output=True,
        )
        sig_path = Path(str(data_path) + ".sig")
        if done.returncode != 0 or not sig_path.is_file():
            reason = done.stderr.decode("utf-8", "replace").strip() or f"exit {done.returncode}"
            raise Refused("ssh-keygen manifest signing failed: " + reason)
        sig_bytes = re.sub(rb"\r+\n", b"\n", sig_path.read_bytes())
        return sig_bytes.decode("utf-8")


def verify_manifest_signature(
    public: Path,
    manifest: dict,
    signature: str,
    principal: str,
) -> bool:
    """Verify ``manifest_sig`` against canonical manifest bytes using ``teamwork-manifest``."""
    payload = canonical_manifest_bytes(manifest)
    sig_bytes = re.sub(rb"\r+\n", b"\n", signature.encode("utf-8"))
    return _verify_ssh_bytes(public, payload, sig_bytes, principal, MANIFEST_SIGN_NAMESPACE)


def _git_env() -> dict:
    env = dict(os.environ)
    for key in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
    ):
        env.pop(key, None)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    return env


def _git(repo: Path, *argv: str, identity: tuple | None = None) -> subprocess.CompletedProcess:
    command = ["git", "-C", str(repo)]
    if identity is not None:
        command.extend(
            [
                "-c",
                f"user.name={identity[0]}",
                "-c",
                f"user.email={identity[1]}",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "user.useConfigOnly=true",
            ]
        )
    command.extend(argv)
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_git_env(),
    )


def _commit_message(mechanism: str) -> str:
    return "\n".join(
        [
            f"feat(gates): contribute {mechanism}",
            "",
            "Role: developer",
            "Producers: not recorded at this revision",
            "Goal: ship one mechanism that a deployment observed",
            "Deliverable: the mechanism record and its patch",
            "Why: the check generalises beyond one project",
            "Status: proposed for independent review upstream",
            "Result: not recorded at this revision",
            "",
        ]
    )


def _copy_patch_files(source: Path, repo: Path) -> None:
    for path in sorted(source.rglob("*")):
        if path.is_symlink() or not path.is_file():
            raise Refused(f"refusing a non-regular patch file {path.name}")
        relative = path.relative_to(source)
        if relative.parts[0] == "mechanism.yaml":
            raise Refused("a patch file may not replace mechanism.yaml")
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def audit_orphan(repo: Path) -> bool:
    """The shipped identity audit, with ambient git config neutralised.

    The orphan repository has no operator and no team config; only role mailboxes
    are legitimate. Reading the host's global ``user.*`` here would let the
    operator pair count as an accepted identity, so the audit runs with the global
    config disabled and sees the role mailboxes alone.
    """
    from unittest.mock import patch

    from . import engine

    with patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}):
        return engine.audit_commit_identities(repo, "HEAD", strict_authors=True) == 0


def build_orphan(
    root: Path,
    mechanism: str,
    identity: tuple | None = None,
) -> tuple:
    """Build the orphan repo and return (repo, patch bytes), or raise Refused.

    The committer is the role mailbox unless a caller injects an identity, which
    the E8 test does to prove a personal author is refused.
    """
    repo = Path(tempfile.mkdtemp(prefix=f"tw-{mechanism}-"))
    record = contributions(root) / f"{mechanism}.yaml"
    shutil.copyfile(record, repo / "mechanism.yaml")
    extra = contributions(root) / f"{mechanism}.patch"
    if extra.is_dir():
        _copy_patch_files(extra, repo)
    policy = load_policy(root)
    author = identity or role_identity(policy["role"])
    if _git(repo, "init", "-q").returncode != 0:
        raise Refused("git init failed for the orphan repository")
    if _git(repo, "add", "-A").returncode != 0:
        raise Refused("git add failed for the orphan repository")
    message = _commit_message(mechanism).replace("Role: developer", f"Role: {policy['role']}")
    commit = _git(repo, "commit", "--quiet", "-m", message, "--no-gpg-sign", identity=author)
    if commit.returncode != 0:
        raise Refused("the orphan commit failed: " + commit.stderr.strip())
    if not audit_orphan(repo):
        raise Refused("E8: the orphan commit is not authored and committed by a role mailbox")
    shaped = _git(repo, "format-patch", "--root", "--stdout")
    if shaped.returncode != 0:
        raise Refused("git format-patch failed for the orphan repository")
    return repo, shaped.stdout.encode("utf-8")


def export_bundle(root: Path, mechanism: str, identity: tuple | None = None) -> int:
    """Write the signed bundle, staging it so a refusal leaves the final path empty."""
    try:
        policy, consent, key = check_ready(root, mechanism)
    except Refused as exc:
        print(f"teamwork: contribute export: {exc}", file=sys.stderr)
        return 1
    base = contributions(root)
    final = base / mechanism
    staging = base / f".staging-{mechanism}"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        repo, patch = build_orphan(root, mechanism, identity=identity)
    except Refused as exc:
        print(f"teamwork: contribute export: {exc}", file=sys.stderr)
        return 1
    try:
        staging.mkdir(parents=True)
        (staging / "mechanism.yaml").write_bytes((base / f"{mechanism}.yaml").read_bytes())
        patch_path = staging / "contribution.patch"
        patch_path.write_bytes(patch)
        _, public = key_paths(root)
        shutil.copyfile(public, staging / "public_key.pub")
        shutil.copyfile(consent_path(root, mechanism), staging / "consent.json")
        signature = sign_file(key, patch_path)
        if signature.parent != staging:
            raise Refused("the signature landed outside the bundle")
        files = (
            "consent.json",
            "contribution.patch",
            "contribution.patch.sig",
            "mechanism.yaml",
            "public_key.pub",
        )
        manifest = {
            "manifest_version": MANIFEST_VERSION,
            "mechanism_id": mechanism,
            "network": "none",
            "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "role": policy["role"],
            "files": {name: sha256_file(staging / name) for name in files},
        }
        manifest["manifest_sig"] = sign_manifest(key, manifest)
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        if final.exists():
            shutil.rmtree(final)
        staging.rename(final)
    except (OSError, Refused) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        print(f"teamwork: contribute export: {exc}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(repo, ignore_errors=True)
    print(f"contribute export: {mechanism} -> {DIR_RUNTIME}/{CONTRIBUTIONS_DIR}/{mechanism}/")
    return 0


def audit(root: Path) -> int:
    """List drafts and exports with a hash and a date."""
    base = contributions(root)
    rows = []
    for record in sorted(base.glob("tw-m-*.yaml")):
        rows.append(
            (
                record.stat().st_mtime,
                f"- draft {record.stem} sha256={sha256_file(record)} "
                f"date={datetime.fromtimestamp(record.stat().st_mtime).date().isoformat()}",
            )
        )
    for manifest_path in sorted(base.glob("tw-m-*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        mechanism = str(manifest.get("mechanism_id", manifest_path.parent.name))
        state = "revoked" if is_revoked(root, mechanism) else "approved"
        rows.append(
            (
                manifest_path.stat().st_mtime,
                f"- export {mechanism} sha256={sha256_file(manifest_path)} "
                f"date={manifest.get('exported_at', '?')} {state}",
            )
        )
    for _, line in sorted(rows, key=lambda row: (row[0], row[1])):
        print(line)
    print(f"# contribute: {len(rows)} record(s)")
    return 0
