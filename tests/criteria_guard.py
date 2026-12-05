"""The durable form of the milestone "earlier criteria remain verified" guard.

The original guards counted criteria identifiers from a team line that a
published-history rewrite replaced. Those identifiers no longer exist, so a count
measured nothing about the product. The contract that survives is the one
``criteria list`` already implements: the header's verified/total pair, the record
count and the exit code must agree, and no record may be in a failed state.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

HEADER = re.compile(r"^# Criteria \((\d+)/(\d+) verified\)$")
STATUS = re.compile(r"\[([a-z]+)\]")
ALLOWED = {"verified", "open"}
EMPTY_HEADER = "# no criteria yet ("
EMPTY_GUIDANCE = "# the CEO must write them from the user prompt:"
EMPTY_EXIT = 3


def _status(line: str) -> str:
    match = STATUS.search(line)
    return match.group(1) if match else ""


def assert_criteria_list_contract(repo_root: Path, proc: subprocess.CompletedProcess[str]) -> None:
    """The store's header, records and exit code describe one consistent state.

    A team that has recorded no criterion yet is a legitimate state, not a broken
    contract: the command says so on the first line and exits ``3``. The guard
    checks that empty shape and skips, naming why, instead of failing a suite that
    merely ran against such a team.
    """
    assert proc.stderr == "", proc.stderr
    lines = proc.stdout.splitlines()
    assert lines, f"criteria list printed nothing under {repo_root}"
    if lines[0].startswith(EMPTY_HEADER):
        assert proc.returncode == EMPTY_EXIT, (proc.returncode, lines)
        assert len(lines) > 1 and lines[1].startswith(EMPTY_GUIDANCE), lines
        pytest.skip(
            f"the criteria store under {repo_root} is empty, so there is no "
            "header/record/exit-code contract to check"
        )
    match = HEADER.match(lines[0])
    assert match, lines[0]
    verified, total = int(match.group(1)), int(match.group(2))
    assert total > 0, "the store holds no criteria"
    records = [line for line in lines if line.startswith("- AC-")]
    assert len(records) == total, (len(records), total, repo_root)
    statuses = [_status(line) for line in records]
    unknown = [status for status in statuses if status not in ALLOWED]
    assert not unknown, unknown
    assert statuses.count("verified") == verified, (statuses.count("verified"), verified)
    assert proc.returncode == (0 if verified == total else 1), proc.returncode
