"""The sandboxed exporter: package a mechanism only inside a no-network namespace.

Residual risk, stated plainly: ``unshare -Urn`` removes the network, not
filesystem access. The child can still read what the user can read and write
where the user can write, so the ledger, the gate report and the owner approval
are the controls for everything except the network. The exporter restricts its
own writes to ``Runtime/Contributions/`` and refuses a report that is not fully
exportable, but that is code, not kernel isolation.

``export`` proves isolation first: ``unshare -Urn`` must exist and the namespace
must show no non-loopback interface and a failed connect to ``1.1.1.1:80``. Any
unproven step aborts before a byte is written. There is no flag or environment
variable that turns the probe off; tests pass a probe callable instead.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import DIR_RUNTIME
from .contribute import MECHANISM_ID_RE

CONTRIBUTIONS_DIR = "Contributions"
EXPORTABLE_RE = re.compile(r"^exportable: (true|false)$", re.MULTILINE)
PROBE_TIMEOUT = 30
CONNECT_TIMEOUT = 1.0


@dataclass(frozen=True)
class Isolation:
    """The namespace probe's verdict and the command prefix that applies it."""

    ok: bool
    detail: str
    prefix: tuple = ()


def package_parent() -> Path:
    return Path(__file__).resolve().parents[1]


def child_env() -> dict:
    parent = str(package_parent())
    current = os.environ.get("PYTHONPATH", "")
    return dict(os.environ, PYTHONPATH=parent + (os.pathsep + current if current else ""))


def probe_namespace() -> dict:
    """Run inside the namespace: report its interfaces and whether the connect worked."""
    interfaces = [name for _, name in socket.if_nameindex() if name != "lo"]
    reachable = True
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(CONNECT_TIMEOUT)
            probe.connect(("1.1.1.1", 80))
    except OSError:
        reachable = False
    return {"non_loopback": interfaces, "reachable": reachable}


def probe_isolation() -> Isolation:
    """Prove ``unshare -Urn`` gives a network-free namespace, or name what is missing."""
    if sys.platform != "linux":
        return Isolation(False, "unshare -Urn is only available on Linux")
    try:
        done = subprocess.run(
            [
                "unshare",
                "-Urn",
                sys.executable,
                "-m",
                "teamwork.contribute_export",
                "probe",
            ],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT,
            env=child_env(),
        )
    except FileNotFoundError:
        return Isolation(False, "unshare -Urn is not installed")
    except subprocess.TimeoutExpired:
        return Isolation(False, f"unshare -Urn did not answer within {PROBE_TIMEOUT}s")
    if done.returncode != 0:
        reason = (done.stderr or done.stdout).strip().splitlines()
        tail = reason[-1] if reason else f"exit {done.returncode}"
        return Isolation(False, f"unshare -Urn cannot create a user and network namespace ({tail})")
    try:
        verdict = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return Isolation(False, "the namespace probe returned no verdict")
    if verdict.get("non_loopback"):
        interface = verdict["non_loopback"][0]
        return Isolation(False, f"the namespace still has a non-loopback interface {interface}")
    if verdict.get("reachable"):
        return Isolation(False, "a connect to 1.1.1.1:80 still succeeds inside the namespace")
    return Isolation(True, "network: none", ("unshare", "-Urn"))


def exported_verdict(record_path: Path) -> bool:
    match = EXPORTABLE_RE.search(record_path.read_text(encoding="utf-8"))
    return match is not None and match.group(1) == "true"


def child_command(root: Path, mechanism: str) -> list:
    return [
        sys.executable,
        "-m",
        "teamwork.contribute_export",
        "package",
        "--root",
        str(root),
        "--mechanism",
        mechanism,
    ]


def run_export(root: Path, mechanism: str, probe=None) -> int:
    """Check the report, prove isolation, then package inside the namespace."""
    if MECHANISM_ID_RE.fullmatch(mechanism) is None:
        print(f"teamwork: contribute export: invalid mechanism id '{mechanism}'", file=sys.stderr)
        return 1
    contributions = root / DIR_RUNTIME / CONTRIBUTIONS_DIR
    record_path = contributions / f"{mechanism}.yaml"
    if not record_path.is_file():
        print(
            f"teamwork: contribute export: no gate report for {mechanism}; "
            "run contribute propose first",
            file=sys.stderr,
        )
        return 1
    if not exported_verdict(record_path):
        print(
            f"teamwork: contribute export: gate report for {mechanism} is not exportable",
            file=sys.stderr,
        )
        return 1
    isolation = (probe or probe_isolation)()
    if not isolation.ok:
        print(
            f"teamwork: contribute export: isolation unavailable: {isolation.detail}",
            file=sys.stderr,
        )
        return 1
    command = list(isolation.prefix) + child_command(root, mechanism)
    done = subprocess.run(command, capture_output=True, text=True, env=child_env())
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()
        reason = tail[-1] if tail else f"exit {done.returncode}"
        print(f"teamwork: contribute export: packaging failed: {reason}", file=sys.stderr)
        return 1
    if done.stdout:
        sys.stdout.write(done.stdout)
    print(f"contribute export: {mechanism} -> {DIR_RUNTIME}/{CONTRIBUTIONS_DIR}/{mechanism}/")
    return 0


def package(root: Path, mechanism: str) -> int:
    """The child step: write the bundle, and only under Runtime/Contributions."""
    if MECHANISM_ID_RE.fullmatch(mechanism) is None:
        print(f"contribute export: invalid mechanism id '{mechanism}'", file=sys.stderr)
        return 1
    contributions = (root / DIR_RUNTIME / CONTRIBUTIONS_DIR).resolve()
    record_path = contributions / f"{mechanism}.yaml"
    if not record_path.is_file():
        print(f"contribute export: no gate report for {mechanism}", file=sys.stderr)
        return 1
    if not exported_verdict(record_path):
        print(f"contribute export: gate report for {mechanism} is not exportable", file=sys.stderr)
        return 1
    target = (contributions / mechanism).resolve()
    if not target.is_relative_to(contributions) or target == contributions:
        print("contribute export: refusing a bundle outside Runtime/Contributions", file=sys.stderr)
        return 1
    body = record_path.read_text(encoding="utf-8")
    target.mkdir(parents=True, exist_ok=True)
    (target / "mechanism.yaml").write_text(body, encoding="utf-8")
    manifest = {
        "mechanism_id": mechanism,
        "network": "none",
        "files": {"mechanism.yaml": hashlib.sha256(body.encode("utf-8")).hexdigest()},
    }
    (target / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"contribute: packaged {DIR_RUNTIME}/{CONTRIBUTIONS_DIR}/{mechanism}/ (network: none)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="teamwork.contribute_export")
    leaves = parser.add_subparsers(dest="mode", required=True)
    leaves.add_parser("probe")
    package_cmd = leaves.add_parser("package")
    package_cmd.add_argument("--root", required=True)
    package_cmd.add_argument("--mechanism", required=True)
    args = parser.parse_args(argv)
    if args.mode == "probe":
        print(json.dumps(probe_namespace()))
        return 0
    return package(Path(args.root), args.mechanism)


if __name__ == "__main__":
    sys.exit(main())
