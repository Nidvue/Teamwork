"""The acting role commits its own work: audit the author, committer and trailer."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from teamwork import engine

HOSTILE_IDENTITY = ("Hostile Operator", "hostile@example.invalid")
PLACEHOLDER = "[" + "REDACTED" + "_EMAIL_4]"


def _git(repo: Path, *args: str, ident: tuple[str, str] | None = None):
    command = ["git", "-C", str(repo)]
    if ident:
        command += ["-c", f"user.name={ident[0]}", "-c", f"user.email={ident[1]}"]
    return subprocess.run(
        command + list(args),
        env={
            **os.environ,
            "HOME": str(repo.parent),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
        },
        check=True,
        capture_output=True,
        text=True,
    )


def _commit_as(repo: Path, author: tuple[str, str], committer: tuple[str, str], message: str):
    """Commit with distinct author and committer identities, as a host merge does."""
    env = {
        **os.environ,
        "HOME": str(repo.parent),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_AUTHOR_NAME": author[0],
        "GIT_AUTHOR_EMAIL": author[1],
        "GIT_COMMITTER_NAME": committer[0],
        "GIT_COMMITTER_EMAIL": committer[1],
    }
    return subprocess.run(
        ["git", "-C", str(repo), "commit", "--allow-empty", "-m", message],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main", ".")
    _commit(path, "Developer", "developer@agents.nidvue.com", "feat(x): base")
    return path


def _commit(repo: Path, name: str, email: str, subject: str) -> None:
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        f"{subject}\n\nActing role: {name}",
        ident=(name, email),
    )


def _env(repo: Path, **extra: str) -> dict:
    return {
        **os.environ,
        "HOME": str(repo.parent),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        **extra,
    }


def _forge_commit(repo: Path, name: str, email: str, subject: str) -> None:
    """A commit exactly as a forge-side rebase merge produces it.

    The author is the role that did the work; the committer is the host's noreply
    account, which carries no identity of its own.
    """
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "commit",
            "--allow-empty",
            "-q",
            "-m",
            f"{subject}\n\nActing role: {name}",
        ],
        env=_env(
            repo,
            GIT_AUTHOR_NAME=name,
            GIT_AUTHOR_EMAIL=email,
            GIT_COMMITTER_NAME="GitHub",
            GIT_COMMITTER_EMAIL="noreply@github.com",
        ),
        check=True,
        capture_output=True,
        text=True,
    )


def _amend_committer(repo: Path, name: str, email: str) -> None:
    """Rewrite only the committer, as a misbehaving tool would."""
    subprocess.run(
        ["git", "-C", str(repo), "commit", "--amend", "-q", "--allow-empty", "--no-edit"],
        env=_env(repo, GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email),
        check=True,
        capture_output=True,
        text=True,
    )


def _forge_merge_ref(repo: Path, subject: str) -> None:
    """A synthetic pull-request merge ref, exactly as a host creates it.

    Two parents, the host's subject shape, the host as the committer and the
    pull-request author as the author.
    """
    base = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "-q", "-b", "pr-branch"],
        env=_env(repo),
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "pr work"],
        env=_env(
            repo,
            GIT_AUTHOR_NAME="Tester",
            GIT_AUTHOR_EMAIL="tester@agents.nidvue.com",
            GIT_COMMITTER_NAME="Tester",
            GIT_COMMITTER_EMAIL="tester@agents.nidvue.com",
        ),
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "-q", base],
        env=_env(repo),
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "merge", "-q", "--no-ff", "-m", subject, "pr-branch"],
        env=_env(
            repo,
            GIT_AUTHOR_NAME="Pull Requester",
            GIT_AUTHOR_EMAIL="author@example.invalid",
            GIT_COMMITTER_NAME="GitHub",
            GIT_COMMITTER_EMAIL="noreply@github.com",
        ),
        check=True,
        capture_output=True,
    )


def test_role_commit_passes(repo):
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): cover it")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_product_identity_is_rejected(repo):
    _commit(repo, "Teamwork", "teamwork@agents.nidvue.com", "chore: import")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_acting_role_must_match_the_author(repo):
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "test(x): claim another role\n\nActing role: Tester",
        ident=("Developer", "developer@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_missing_trailer_passes(repo):
    """T-0117: no commit needs a trailer, so a role-mailbox author needs none.

    Measured on macOS CI (run 43091318277): a repository that configures no
    identity commits as its role mailbox, and `build_commit_message` writes no
    `Acting role:` line, so demanding one failed every synthetic-repo audit and
    62 tests with it. The mailbox email already names the role.
    """
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "feat(x): no trailer",
        ident=("Developer", "developer@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_a_redaction_placeholder_identity_fails_the_audit(repo):
    """A masked address copied back into `user.email` is a defect, not a stranger.

    Measured on this project's history: twelve commits carried the literal text
    ``[REDACTED_EMAIL_n]`` as author and committer, because the host masks
    addresses in tool output and that text was used as the identity. The audit
    answered "not a role mailbox", then "not the team domain", and skipped the
    commit as an outside contributor - so the one gate that exists to catch a
    wrong identity was the one that waved it through.
    """
    _commit(repo, "ReleaseEngineer", PLACEHOLDER, "fix(ci): install dbus")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_the_machine_pair_never_authors_a_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from teamwork import names

    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    project = tmp_path / "repo"
    project.mkdir()
    _git(project, "init", "-q", "-b", "main", ".")
    _git(project, "config", "user.name", "Ambient Person")
    _git(project, "config", "user.email", "ambient@agents.nidvue.com")

    assert names.commit_identity("developer", project) == (
        "Ambient Person",
        "ambient@agents.nidvue.com",
    )
    assert names.commit_identity("ceo", project) == ("Ambient Person", "ambient@agents.nidvue.com")

    _git(project, "config", "teamwork.identity.name", "Nidvue")
    _git(project, "config", "teamwork.identity.email", "team@example.org")
    assert names.commit_identity("developer", project) == ("Nidvue", "team@example.org")


def test_an_in_domain_personal_pair_is_not_a_canonical_identity(tmp_path: Path) -> None:
    """A local audit must agree with CI about a personal in-domain author.

    ``canonical_identities`` accepted the machine's pair, so a commit authored with
    an in-domain personal address passed ``identity --audit`` locally and failed the
    same audit on the pushed revision. An address on the project's own domain has to
    be a role mailbox; an outside contributor is still accepted. The pair is
    fabricated: a test that hardcodes a real operator's address is the leak it is
    testing for.
    """
    from teamwork import engine

    project = tmp_path / "repo"
    project.mkdir()
    _git(project, "init", "-q", "-b", "main", ".")
    _git(project, "config", "user.name", "Ambient Person")
    _git(project, "config", "user.email", "ambient@agents.nidvue.com")

    canonical = engine.canonical_identities(project)
    assert "ambient@agents.nidvue.com" not in canonical
    assert "developer@agents.nidvue.com" in canonical

    _git(project, "config", "user.name", "Outside Contributor")
    _git(project, "config", "user.email", "outside@example.org")
    assert "outside@example.org" in engine.canonical_identities(project)


def test_bot_dependency_update_is_allowed(repo):
    _commit(
        repo,
        "dependabot[bot]",
        "49699333+" + "dependabot[bot]@users.noreply.github.com",
        "chore: bump",
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_a_rewritten_history_audits_the_tip_instead_of_dying(repo):
    """A force-push leaves the event's before-SHA gone; the tip is still auditable.

    Measured on this repository: rewriting the squash-merge commit that carried a
    personal mailbox (0857bd6 -> 63ccee1) made the CI identity audit exit 2 with
    "Invalid revision range 0857bd6..63ccee1", so the lane went red over a span
    that no longer exists rather than over a real identity defect. A clone made
    after the rewrite has no object for the old revision at all, which a revision
    that does not resolve models exactly.
    """
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): cover it")
    gone = "deadbeef" * 5
    assert engine.rewrite_safe_range(repo, f"{gone}..HEAD") == "HEAD^..HEAD"
    assert engine.audit_commit_identities(repo, f"{gone}..HEAD") == 0


def test_the_narrowed_range_does_not_re_audit_the_whole_history(repo):
    """``HEAD`` alone means every ancestor, which is not the span the event covered.

    Measured on this repository: after a rewrite the first version of the fallback
    returned the tip alone, so the audit walked 337 commits and failed on four
    pre-existing identity blemishes in old history - a red lane for commits the
    push never touched.
    """
    _commit(repo, "Teamwork", "teamwork@agents.nidvue.com", "chore: old blemish")
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): cover it")
    gone = "deadbeef" * 5
    assert engine.audit_commit_identities(repo, f"{gone}..HEAD") == 0


def test_a_bad_tip_still_fails_after_narrowing(repo):
    """Narrowing must not buy silence: the one commit it can measure still counts."""
    _commit(repo, "Teamwork", "teamwork@agents.nidvue.com", "chore: bad tip")
    gone = "deadbeef" * 5
    assert engine.audit_commit_identities(repo, f"{gone}..HEAD") == 1


def test_a_resolvable_range_is_not_narrowed(repo):
    """The rewrite fallback must not quietly shrink an audit that can be walked."""
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): cover it")
    assert engine.rewrite_safe_range(repo, "HEAD~1..HEAD") == "HEAD~1..HEAD"


def test_option_shaped_range_is_rejected(repo):
    assert engine.audit_commit_identities(repo, "--all") == 2


def test_bot_name_with_a_non_noreply_address_fails(repo):
    _commit(repo, "dependabot[bot]", "dependabot@example.com", "chore: bump")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_forge_merge_commit_is_skipped(repo):
    base = _git(repo, "rev-parse", "main").stdout.strip()
    _git(repo, "switch", "-q", "-c", "feature")
    _commit(repo, "Developer", "developer@agents.nidvue.com", "feat(x): branch")
    feature = _git(repo, "rev-parse", "feature").stdout.strip()
    _git(repo, "switch", "-q", "main")
    _git(
        repo,
        "merge",
        "--no-ff",
        "-m",
        f"Merge {feature} into {base}",
        "feature",
        ident=("Private Person", "someone@" + "private-mail.example"),
    )
    assert engine.audit_commit_identities(repo, "HEAD") == 0


def test_a_forge_rebase_merge_keeps_role_authorship_valid(repo):
    """A forge rebase merge stamps `GitHub <noreply@github.com>` as committer.

    Measured: that commit is what a rebase merge produces (author preserved,
    committer rewritten), and the audit used to fail it - so the only forge merge
    method left after squash was disabled would have turned every merge red. The
    author is still a role mailbox, and every other check still runs.
    """
    _forge_commit(repo, "Security Auditor", "securityauditor@agents.nidvue.com", "fix(x): done")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_a_forge_committer_does_not_excuse_a_product_author(repo):
    """The tolerance is for the committer stamp only, never for the author."""
    _forge_commit(repo, "Teamwork", "teamwork@agents.nidvue.com", "chore: import")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_an_unknown_committer_is_still_a_defect(repo):
    """Only the known host stamps are excused, not any committer at all."""
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): cover it")
    _amend_committer(repo, "Someone Else", "someone@example.com")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_the_committer_guard_passes_a_role_committer(repo):
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): cover it")
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 0


def test_the_committer_guard_catches_the_host_merge_stamp(repo):
    """A host merge button writes the signed-in account into the commit.

    Measured on this repository: the rebase button produced a commit whose
    committer was the merging account, and the privacy gate failed on that
    personal mailbox in the history - which failed the whole matrix through the
    acceptance proof that re-runs the gate.
    """
    _forge_commit(repo, "Security Auditor", "securityauditor@agents.nidvue.com", "fix(x): done")
    _amend_committer(repo, "Some One", "personal" + "@" + "example.invalid")
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 1


def test_the_committer_guard_accepts_the_host_noreply_stamp(repo):
    _forge_commit(repo, "Security Auditor", "securityauditor@agents.nidvue.com", "fix(x): done")
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 0


def test_the_committer_guard_accepts_a_bot_dependency_update_from_the_forge(repo):
    """Dependabot authors its own commit; the host commits it as itself.

    Measured on CI run 41402633282 (pull request #31): the commit was authored by
    ``dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>`` and
    committed by ``GitHub <noreply@github.com>``, and the guard failed it - so
    every dependency pull request went red on a commit that carries no personal
    mailbox. ``identity --audit`` already allows that bot, and so does the
    privacy gate; the guard reads the same allowlist.
    """
    _commit(
        repo,
        "dependabot[bot]",
        "49699333+" + "dependabot[bot]@users.noreply.github.com",
        "chore: bump",
    )
    _amend_committer(repo, "GitHub", "noreply@github.com")
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 0


def test_the_committer_guard_accepts_a_published_pre_policy_commit_by_object_id(repo):
    """The guard reads the same exemption the identity audit does, or it contradicts it.

    Measured on CI run 43711376591: the four pre-policy operator commits the audit
    accepts by object id through ``LEGACY_AUTHOR_EXEMPT`` failed the guard on the
    first push that carried them onto ``main``, so one policy produced a green
    audit and a red gate on the same commit.
    """
    _commit(repo, "Some One", "personal" + "@" + "example.invalid", "chore: hand edit")
    sha = engine.run_git(repo, "rev-parse", "HEAD").stdout.strip()
    saved = dict(engine.LEGACY_AUTHOR_EXEMPT)
    engine.LEGACY_AUTHOR_EXEMPT.clear()
    engine.LEGACY_AUTHOR_EXEMPT[sha] = "before the policy, accepted by object id"
    try:
        assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 0
        assert engine.audit_commit_identities(repo, "HEAD~1..HEAD", strict_authors=True) == 0
    finally:
        engine.LEGACY_AUTHOR_EXEMPT.clear()
        engine.LEGACY_AUTHOR_EXEMPT.update(saved)


def test_the_committer_guard_still_fails_a_bot_name_behind_a_personal_committer(repo):
    """The bot allowance excuses the host stamp, never a personal committer."""
    _commit(
        repo,
        "dependabot[bot]",
        "49699333+" + "dependabot[bot]@users.noreply.github.com",
        "chore: bump",
    )
    _amend_committer(repo, "Some One", "personal" + "@" + "example.invalid")
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 1


def test_the_committer_guard_still_fails_a_personal_author_behind_the_forge_stamp(repo):
    """A squash merge keeps the signed-in account as the author: still red.

    The forge committer is accepted only for a role or an allowlisted bot author,
    so widening the bot case must not excuse the account this guard exists for.
    """
    _commit(repo, "Some One", "personal" + "@" + "example.invalid", "feat(x): done")
    _amend_committer(repo, "GitHub", "noreply@github.com")
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 1


def test_the_committer_guard_names_the_repair(repo, capsys):
    _forge_commit(repo, "Security Auditor", "securityauditor@agents.nidvue.com", "fix(x): done")
    address = "personal" + "@" + "example.invalid"
    _amend_committer(repo, "Some One", address)
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 1
    out = capsys.readouterr().out
    assert address in out, "the guard must name the offending committer"
    assert "pr merge" in out, "the guard must print the repair"
    assert "--force-with-lease" in out, "the guard must print the repair for an existing commit"


def test_the_committer_guard_skips_the_forge_pull_request_merge_ref(repo):
    """A pull_request build's merge ref is an artefact of the host, not a push.

    Measured: the guard failed the first pull request it ran on, naming the
    synthetic ref - ``Merge <40-hex> into <40-hex>``, authored by the PR author and
    committed by ``GitHub <noreply@github.com>``. It never lands on the default
    branch, and the identity audit has always skipped it for the same reason.
    """
    _forge_merge_ref(repo, "Merge " + "a" * 40 + " into " + "b" * 40)
    assert engine.guard_committer_identity(repo, "HEAD~1..HEAD") == 0


def test_the_committer_guard_survives_an_unreadable_range(repo, capsys):
    """A range whose base does not resolve is measured on the tip, not refused.

    Measured on this repository's own CI: a pull_request event carries the
    all-zero "before" sha, and the guard exited 2 ("Invalid revision range") -
    a usage error on a range the event never covered.
    """
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): cover it")
    gone = "0" * 40
    assert engine.guard_committer_identity(repo, f"{gone}..HEAD") == 0
    out = capsys.readouterr().out
    assert "unmeasurable" in out, "the guard must say what it could not measure"


def test_the_unreadable_range_fallback_audits_the_tip_and_not_the_ancestry(repo, capsys):
    """An old accepted commit must not fail a pull request that does not touch it.

    Measured on CI run 40789321527: a pull_request event carried a stale
    `github.event.before` (63acff4) that no longer resolved, the workflow fell
    back to a whole-history audit, and the guard failed on 30193e4 - an ancestor
    of main, not a commit the PR introduced.
    """
    _commit(repo, "Some One", "personal" + "@" + "example.invalid", "chore(x): old merge")
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): the new change")
    gone = "0" * 40
    assert engine.guard_committer_identity(repo, f"{gone}..HEAD") == 0
    out = capsys.readouterr().out
    assert "tip commit only" in out, "the fallback must state its scope"
    assert "old merge" not in out, "the fallback must not read the ancestry"


def test_the_unreadable_range_fallback_still_fails_a_foreign_tip(repo):
    """Scoping the fallback must not turn the guard into a pass."""
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): base")
    _commit(repo, "Some One", "personal" + "@" + "example.invalid", "chore(x): bad tip")
    gone = "0" * 40
    assert engine.guard_committer_identity(repo, f"{gone}..HEAD") == 1


def test_the_ci_guard_prefers_the_pull_request_base_over_the_push_before_sha():
    """A pull request is audited on its own change-set, from its base sha.

    `github.event.before` is a push field. Reading it first is what made a PR
    audit all of history when the base tip had moved: the event's `before` no
    longer resolved, so the workflow fell back to the ancestry.
    """
    repo_root = Path(__file__).resolve().parents[2]
    text = (repo_root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    guard = text[text.index("committer-guard:") :]
    assert "BASE_SHA: ${{ github.event.pull_request.base.sha }}" in guard
    pr_arm = guard.index('"${EVENT_NAME}" = "pull_request"')
    before_arm = guard.index('"${BEFORE_SHA}" != "0000000000000000000000000000000000000000"')
    assert pr_arm < before_arm, "the pull_request arm must come before the push arm"
    assert guard.count("--guard-committer") == 1, (
        "the workflow must not re-run the guard on a wider range after a finding"
    )


def test_committer_must_match_the_author(repo):
    env = {
        **os.environ,
        "HOME": str(repo.parent),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_AUTHOR_NAME": "Developer",
        "GIT_AUTHOR_EMAIL": "developer@agents.nidvue.com",
        "GIT_COMMITTER_NAME": "Private Person",
        "GIT_COMMITTER_EMAIL": "someone@" + "private-mail.example",
    }
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "commit",
            "--allow-empty",
            "-m",
            "feat(x): wrong committer\n\nActing role: Developer",
        ],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert engine.audit_commit_identities(repo, "HEAD") == 1


def _commit_as(
    repo: Path,
    author: tuple[str, str],
    committer: tuple[str, str],
    message: str,
) -> None:
    """A commit whose committer is deliberately not its author."""
    subprocess.run(
        ["git", "-C", str(repo), "commit", "--allow-empty", "-q", "-m", message],
        env=_env(
            repo,
            GIT_AUTHOR_NAME=author[0],
            GIT_AUTHOR_EMAIL=author[1],
            GIT_COMMITTER_NAME=committer[0],
            GIT_COMMITTER_EMAIL=committer[1],
        ),
        check=True,
        capture_output=True,
        text=True,
    )


def _merge_branch(
    repo: Path,
    committer: tuple[str, str],
    message: str,
    author: tuple[str, str] | None = None,
) -> None:
    """A two-parent merge contributed by a second branch."""
    _git(repo, "switch", "-q", "-c", "peer-branch")
    _commit(repo, "Tester", "tester@agents.nidvue.com", "test(x): peer work")
    _git(repo, "switch", "-q", "main")
    subprocess.run(
        ["git", "-C", str(repo), "merge", "-q", "--no-ff", "-m", message, "peer-branch"],
        env=_env(
            repo,
            GIT_AUTHOR_NAME=(author or committer)[0],
            GIT_AUTHOR_EMAIL=(author or committer)[1],
            GIT_COMMITTER_NAME=committer[0],
            GIT_COMMITTER_EMAIL=committer[1],
        ),
        check=True,
        capture_output=True,
    )


def test_a_canonical_role_committer_landing_a_peers_work_is_not_a_defect(repo):
    """A lane landing a peer's reviewed work commits as its own role mailbox.

    Measured on this repository: ``identity --audit --range origin/main..main``
    reported 16 problems, 14 of them "committer Reviewer <...> differs from author
    Developer <...>" - the Reviewer merging reviewed Developer work. That is the
    merge policy working, not an identity defect.
    """
    _commit_as(
        repo,
        ("Developer", "developer@agents.nidvue.com"),
        ("Reviewer", "reviewer@agents.nidvue.com"),
        "feat(x): peer work\n\nActing role: Developer",
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_a_personal_committer_that_differs_from_the_author_is_still_a_defect(repo):
    """Only a canonical role mailbox may land a peer's commit.

    A personal address in the committer field is the privacy defect the gate
    exists for, so accepting role committers must not excuse it.
    """
    _commit_as(
        repo,
        ("Developer", "developer@agents.nidvue.com"),
        ("Some One", "personal" + "@" + "example.invalid"),
        "feat(x): peer work\n\nActing role: Developer",
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_role_is_accepted_as_equivalent_to_acting_role(repo):
    """``build_commit_message`` writes both trailers, so either one names the role.

    Measured on this repository: d85f9dd and 10e0e54 carry ``Role: <role>`` and no
    ``Acting role:`` line because they were written by ``build_commit_message``,
    which emits the structured ``Role:`` field above the free-form trailer.
    """
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "feat(x): structured trailer only\n\nTask: T-1\nRole: Developer",
        ident=("Developer", "developer@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "feat(x): claims another role\n\nTask: T-1\nRole: Tester",
        ident=("Developer", "developer@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_a_two_parent_chore_merge_with_an_empty_body_is_exempt(repo):
    """A content-free integration merge has no acting role to name.

    Measured on this repository: 2298f5a is a two-parent
    ``chore(merge): merge of developer-1/t-0009-...`` with a completely empty
    body, committed by the Reviewer. It adds no content of its own.
    """
    _merge_branch(
        repo,
        ("Reviewer", "reviewer@agents.nidvue.com"),
        "chore(merge): merge of tester-1/t-0001-peer-work",
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_a_single_parent_merge_with_a_personal_committer_still_fails(repo):
    """No subject shape excuses a personal address stamping a commit."""
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "chore(merge): merge of tester-1/t-0001-peer-work",
        ident=("Reviewer", "reviewer@agents.nidvue.com"),
    )
    _amend_committer(repo, "Some One", "personal" + "@" + "example.invalid")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_the_audit_prints_who_landed_a_peers_work(repo, capsys):
    """Accepting the case must not hide it: the landing role stays visible."""
    _commit_as(
        repo,
        ("Developer", "developer@agents.nidvue.com"),
        ("Reviewer", "reviewer@agents.nidvue.com"),
        "feat(x): peer work\n\nActing role: Developer",
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0
    out = capsys.readouterr().out
    assert "(landed by Reviewer)" in out, out


def test_a_role_mailbox_with_the_instance_display_form_is_ok(repo):
    """The team commits with ``-c user.name=ProjectManager``, no spaces.

    Measured on this repository on 9491a29: the audit failed five commits with
    "display name 'ProjectManager' does not match role 'Project Manager'" and the
    same for ReleaseEngineer, although every one is a canonical role mailbox.
    """
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "docs(x): record the plan\n\nActing role: ProjectManager",
        ident=("ProjectManager", "projectmanager@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_a_role_mailbox_with_the_spaced_display_form_is_still_ok(repo):
    """Regression guard: the spaced canonical display name keeps passing."""
    _commit(repo, "Project Manager", "projectmanager@agents.nidvue.com", "docs(x): plan")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_an_unknown_display_name_on_a_role_mailbox_still_fails(repo):
    """Tolerance for the two canonical forms must not accept any name at all."""
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "docs(x): plan\n\nActing role: Somebody",
        ident=("Somebody", "projectmanager@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_an_integration_merge_commit_passes(repo):
    """A plain ``git merge`` integration is accepted on its author alone."""
    _merge_branch(
        repo,
        ("Reviewer", "reviewer@agents.nidvue.com"),
        "Merge branch 'main' into projectmanager/t-0002-records",
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_an_integration_merge_with_a_personal_committer_still_fails(repo):
    """Exempting a merge never excuses a personal address stamping it."""
    _merge_branch(
        repo,
        ("Some One", "personal" + "@" + "example.invalid"),
        "Merge branch 'main' into projectmanager/t-0002-records",
        author=("Reviewer", "reviewer@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 1


def test_a_single_parent_commit_without_a_trailer_passes(repo):
    """The subject shape never decides: a merge-shaped subject needs no trailer."""
    _git(
        repo,
        "commit",
        "--allow-empty",
        "-m",
        "Merge branch 'main' into projectmanager/t-0002-records",
        ident=("Reviewer", "reviewer@agents.nidvue.com"),
    )
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0


def test_a_personal_author_is_skipped_by_default_and_fails_when_strict(repo):
    """T-0008: the lenient audit exits 0 on a personal author, strict exits 1."""
    _commit(repo, "Operator", "ping" + "@" + "personal.invalid", "chore: local")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD", strict_authors=True) == 1


def test_every_gate_invocation_asks_for_the_strict_author_audit():
    """A gate without --strict-authors skips the personal author and stays green."""
    root = Path(__file__).resolve().parents[2]
    surfaces = [root / "Makefile", root / ".github" / "workflows" / "ci.yml"]
    invocations = [
        (path, line)
        for path in surfaces
        for line in path.read_text(encoding="utf-8").splitlines()
        if "identity --audit" in line
    ]
    assert invocations
    missing = [
        f"{path.name}: {line.strip()}"
        for path, line in invocations
        if "--strict-authors" not in line
    ]
    assert not missing, missing


def _committable(tmp_path: Path) -> Path:
    """A repository on a lane branch with a hostile ambient identity configured."""
    project = tmp_path / "Repo"
    project.mkdir()
    _git(project, "init", "-q", "-b", "main")
    _git(project, "config", "user.name", HOSTILE_IDENTITY[0])
    _git(project, "config", "user.email", HOSTILE_IDENTITY[1])
    (project / "notes.txt").write_text("work\n", encoding="utf-8")
    _git(project, "add", "notes.txt")
    _git(project, "checkout", "-q", "-b", "developer-1/t-0102")
    return project


def _commit_args(project: Path) -> list:
    return [
        "--project",
        str(project),
        "commit",
        "--role",
        "developer",
        "--type",
        "feat",
        "--area",
        "identity",
        "--paths",
        "notes.txt",
        "--goal",
        "a lane commit carries the role mailbox",
        "--deliverable",
        "the commit identity is the acting role",
        "--why",
        "A-0012: the ambient git identity authored lane commits",
        "--status",
        "implemented",
        "--result",
        "pytest @HEAD -> see this suite",
    ]


def test_a_hostile_exported_identity_never_authors_the_commit(
    tmp_path: Path, cli, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Neither an exported GIT_AUTHOR_* pair nor the machine's config authors it.

    The repository here configures ``Hostile Operator <hostile@example.invalid>``
    and the environment carries a second pair; the commit is still the acting
    role's mailbox, because that is what the identity audit accepts and the tool
    must not produce a commit its own gate refuses.
    """
    project = _committable(tmp_path)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Wrapper Person")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "wrapper@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Wrapper Person")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "wrapper@example.invalid")

    assert cli(*_commit_args(project)) == 0
    expected = f"Developer <developer@{engine.IDENTITY_DOMAIN}>"
    assert _git(project, "log", "-1", "--format=%an <%ae>").stdout.strip() == expected
    assert _git(project, "log", "-1", "--format=%cn <%ce>").stdout.strip() == expected
    printed = capsys.readouterr().out
    assert "committed " in printed and f"as {expected}" in printed


def test_the_role_mailbox_is_the_default_and_the_opt_in_agrees(
    tmp_path: Path, cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``TEAMWORK_COMMIT_IDENTITY=role`` and no flag produce the same identity."""
    expected = f"Developer <developer@{engine.IDENTITY_DOMAIN}>"
    for value in ("role", None):
        case = tmp_path / (value or "unset")
        case.mkdir()
        project = _committable(case)
        if value is None:
            monkeypatch.delenv("TEAMWORK_COMMIT_IDENTITY", raising=False)
        else:
            monkeypatch.setenv("TEAMWORK_COMMIT_IDENTITY", value)
        assert cli(*_commit_args(project)) == 0
        assert _git(project, "log", "-1", "--format=%an <%ae>").stdout.strip() == expected
        assert _git(project, "log", "-1", "--format=%cn <%ce>").stdout.strip() == expected


def test_the_message_carries_the_subject_and_seven_fields() -> None:
    """Decision: every commit message is the subject line plus seven fields.

    ``Role``, ``Producers``, ``Goal``, ``Deliverable``, ``Why``, ``Status`` and
    ``Result`` are the record the commit is. No field names an instance - the role
    mailbox is the identity - and a field with nothing recorded says so instead of
    inventing a value.
    """
    message = engine.build_commit_message(
        "developer",
        {
            "type": "feat",
            "area": "identity",
            "task": "T-0115",
            "producers": "Developer-2",
            "goal": "no agent in history",
            "deliverable": "the message style loses the role lines",
            "why": "published history is the project's",
            "status": "implemented",
            "result": "pytest @HEAD -> see this suite",
        },
    )
    assert message.startswith("feat(identity): "), message
    subject, _, block = message.partition("\n\n")
    assert "\n" not in subject.strip(), "the subject stays one scannable line"
    assert len(subject) <= 72, subject
    assert block.strip().splitlines()[0] == "Role: Developer", block
    for label in engine.COMMIT_FIELDS:
        assert f"{label}: " in block, label
    assert "Acting role" not in message and "Task:" not in message
    assert "Developer-2" not in message, "no field names an instance"
    assert "pytest @HEAD -> see this suite" in block, "the measured result is kept verbatim"


def test_a_field_with_nothing_recorded_says_so() -> None:
    """An empty field is a statement, not an invitation to invent one.

    The history rewrite had to fill 988 commits that carry no recorded evidence;
    writing a plausible result there would have made the audit trail lie, so the
    builder writes the absence and a reader can tell the two apart.
    """
    message = engine.build_commit_message(
        "developer",
        {"type": "chore", "area": "x", "goal": "something", "deliverable": "a file"},
    )
    block = message.partition("\n\n")[2]
    for label in ("Why", "Status", "Result"):
        assert f"{label}: not recorded at this revision" in block, (label, block)


def test_the_declared_preset_pair_authors_only_under_the_ambient_override(
    tmp_path: Path, cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A declared pair is config, so a task commit uses the role mailbox.

    ``TEAMWORK_COMMIT_IDENTITY=ambient`` is the one escape back to the old
    resolution, where the declared pair wins over the machine's config.
    """
    project = _committable(tmp_path)
    _git(project, "config", "teamwork.identity.name", "Ops Person")
    _git(project, "config", "teamwork.identity.email", "ops@example.com")
    monkeypatch.setenv("GIT_AUTHOR_NAME", HOSTILE_IDENTITY[0])
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", HOSTILE_IDENTITY[1])
    monkeypatch.delenv("TEAMWORK_COMMIT_IDENTITY", raising=False)

    assert cli(*_commit_args(project)) == 0
    assert _git(project, "log", "-1", "--format=%an <%ae>").stdout.strip() == (
        f"Developer <developer@{engine.IDENTITY_DOMAIN}>"
    )

    (project / "notes.txt").write_text("more\n", encoding="utf-8")
    monkeypatch.setenv("TEAMWORK_COMMIT_IDENTITY", "ambient")
    assert cli(*_commit_args(project)) == 0
    assert _git(project, "log", "-1", "--format=%an <%ae>").stdout.strip() == (
        "Ops Person <ops@example.com>"
    )


def test_commit_refuses_an_identity_it_cannot_pin(
    tmp_path: Path, cli, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The guard fires before anything is committed when git ignores the environment."""
    project = _committable(tmp_path)
    monkeypatch.setattr(
        engine, "_git_author", lambda *a, **k: ("Wrapper Person", "wrapper@example.invalid")
    )
    assert cli(*_commit_args(project)) == 2
    assert "refusing to commit" in capsys.readouterr().err
    head = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    assert head.returncode != 0, "nothing landed"


def test_the_host_account_may_be_the_committer_when_the_author_is_the_role(repo):
    """A host merge button stamps the signed-in account as committer.

    Measured on the Drive repository: two pull requests merged with GitHub's rebase
    button wrote the account as the committer of six commits whose author is the
    acting role's mailbox. The account's primary address is not the machine's git
    identity, so it is recorded once as ``teamwork.forge.*``; accepting it must not
    let the account become the *author*.
    """
    account = ("Forge Account", "account@example.invalid")
    role = ("Developer", "developer@agents.nidvue.com")
    _git(repo, "config", "teamwork.forge.name", account[0])
    _git(repo, "config", "teamwork.forge.email", account[1])

    _commit_as(repo, role, account, "feat(x): landed by the host\n\nActing role: Developer")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD") == 0

    _commit_as(repo, account, account, "feat(x): the account is not a role")
    assert engine.audit_commit_identities(repo, "HEAD~1..HEAD", strict_authors=True) == 1


PERSONAL_IDENTITY = ("Personal Operator", "personal.operator@example.invalid")
_RE_ROLE_MAILBOX = re.compile(r"^[^<>]+ <[a-z][a-z0-9-]*@agents\.nidvue\.com>$")
_RE_PERSONAL = re.compile(r"@(?!agents\.nidvue\.com)[a-z0-9.-]+\.[a-z]{2,}$")


def _personal_project(tmp_path: Path) -> Path:
    """A repository whose local git config is a person, as a developer machine is."""
    project = tmp_path / "Repo"
    project.mkdir()
    _git(project, "init", "-q", "-b", "main")
    _git(project, "config", "user.name", PERSONAL_IDENTITY[0])
    _git(project, "config", "user.email", PERSONAL_IDENTITY[1])
    return project


def _task_project(tmp_path: Path, cli) -> Path:
    """A bootstrapped workspace with one developer task, ready for a task commit."""
    project = _personal_project(tmp_path)
    assert cli("--project", str(project), "init") == 0
    assert (
        cli(
            "--project",
            str(project),
            "task",
            "add",
            "--mandate",
            "explicit",
            "developer",
            "probe",
        )
        == 0
    )
    (project / "notes.txt").write_text("work\n", encoding="utf-8")
    return project


def _task_commit_args(project: Path) -> list:
    return [*_commit_args(project), "--task", "T-0001", "--allow-main"]


def _ledger_commit_rows(project: Path) -> list:
    rows = []
    for path in (*project.glob(".tw/**/Ledger.jsonl"), *project.glob(".pi/**/Ledger.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if row.get("action") == "commit":
                    rows.append(row)
    return rows


def _identity(project: Path, fmt: str) -> str:
    return _git(project, "log", "-1", f"--format={fmt}").stdout.strip()


def test_a_task_commit_carries_the_role_mailbox_not_the_personal_config(
    tmp_path: Path, cli
) -> None:
    """The defect: a task commit authored as the operator and re-authored by hand.

    The repository configures a personal pair, which ``commit --role`` used to
    read; the commit then failed ``tests/unit/test_personal_identity.py``, the
    lane re-authored it, and the append-only ledger kept the pre-amend SHA. The
    role mailbox is the identity for both author and committer, and the ledger
    row names the SHA git shows.
    """
    project = _task_project(tmp_path, cli)
    assert cli(*_task_commit_args(project)) == 0

    expected = f"Developer <developer@{engine.IDENTITY_DOMAIN}>"
    author = _identity(project, "%an <%ae>")
    committer = _identity(project, "%cn <%ce>")
    assert author == committer == expected
    assert _RE_ROLE_MAILBOX.match(author), author
    assert not _RE_PERSONAL.search(author), author

    head = _git(project, "rev-parse", "--short", "HEAD").stdout.strip()
    rows = _ledger_commit_rows(project)
    assert rows, "the commit row is recorded"
    assert rows[-1]["rev"] == head
    assert rows[-1]["actor"] == "Developer"


def test_the_ambient_override_restores_the_personal_pair(
    tmp_path: Path, cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``TEAMWORK_COMMIT_IDENTITY=ambient`` is the one escape to the old resolution."""
    project = _task_project(tmp_path, cli)
    monkeypatch.setenv("TEAMWORK_COMMIT_IDENTITY", "ambient")
    assert cli(*_task_commit_args(project)) == 0

    expected = f"{PERSONAL_IDENTITY[0]} <{PERSONAL_IDENTITY[1]}>"
    assert _identity(project, "%an <%ae>") == expected
    assert _identity(project, "%cn <%ce>") == expected


def test_an_inherited_git_author_cannot_override_the_role(
    tmp_path: Path, cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exported pair wins over every git config scope; it must not win here."""
    project = _task_project(tmp_path, cli)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Wrapper Person")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "wrapper@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Wrapper Person")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "wrapper@example.invalid")
    assert cli(*_task_commit_args(project)) == 0

    expected = f"Developer <developer@{engine.IDENTITY_DOMAIN}>"
    assert _identity(project, "%an <%ae>") == expected
    assert _identity(project, "%cn <%ce>") == expected
