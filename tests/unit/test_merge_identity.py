"""Every commit a pass lands is authored and committed by a role mailbox.

The audit caught three commits on main (`323a9161`, `a45c7496`, `a78a9c35`)
whose committer was the operator's ambient pair while the author was a role. A
merge and its generated records are engine-made commits, so they use
`task_commit_identity` and the same role mailbox that authored the task.
"""

from __future__ import annotations

from pathlib import Path

from test_review_merges_on_pass import pass_review, ship

from teamwork import engine


def test_the_merge_and_its_records_use_role_mailboxes(cli, project: Path, capsys) -> None:
    ship(cli, project)
    before = engine.run_git(project, "rev-parse", "main").stdout.strip()
    capsys.readouterr()

    pass_review(cli, project)
    output = capsys.readouterr().out
    assert "# merged P-0001" in output, output

    log = engine.run_git(project, "log", "--format=%H|%ae|%ce", f"{before}..main").stdout
    rows = [line for line in log.splitlines() if line.strip()]
    assert rows, output
    for row in rows:
        _sha, author, committer = row.split("|", 2)
        assert author.endswith("@agents.nidvue.com"), (row, output)
        assert committer.endswith("@agents.nidvue.com"), (row, output)
