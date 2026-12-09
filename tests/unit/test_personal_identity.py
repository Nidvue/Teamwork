"""No personal identity may exist in this repository, in a display or in the bytes.

The needles below are assembled at run time on purpose: a test that greps for a
string must not contain the string it looks for.

The operator's own name and address were published on 21 commits before the
role-mailbox rule took effect, and an allowlist entry accepted them instead of
removing them. A `.mailmap` hid the display, but a map that names the pair is itself
a copy of it, so the requirement is stronger than a map: the raw author and
committer fields, the commit bodies and every tracked file must carry only a role
mailbox. The rewrite is what makes that true; this module is what keeps it true.

A dependency-update branch is not a person either: the forge authors it as
``dependabot[bot]`` and stamps ``GitHub <noreply@github.com>`` as committer. Both
gates already allow that pair (``engine.bot_identity`` and
``engine.forge_committer``), so a checkout of a bot branch must not read as a
privacy regression - while a personal address, in-domain or not, still fails.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from teamwork import engine
from teamwork.names import personal_name_needles

ROOT = Path(__file__).resolve().parents[2]

_RE_ROLE_MAILBOX = re.compile(r"^[^<>]+ <[a-z][a-z0-9-]*@agents\.nidvue\.com>$")
_RE_PERSONAL = re.compile(r"@(?!agents\.nidvue\.com)[a-z0-9.-]+\.[a-z]{2,}$")


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(ROOT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def _head_identities() -> list[tuple[str, str, str, str]]:
    """``(author name, author email, committer name, committer email)`` per commit.

    HEAD, not --all: the rule is about the history that ships. A full checkout
    also carries remote refs for bot branches; the pair is read together because
    the host stamp is only allowed on an author the team or a bot wrote.
    """
    pairs = []
    for line in _git("log", "HEAD", "--format=%an%x1f%ae%x1f%cn%x1f%ce").splitlines():
        if not line.strip():
            continue
        author, author_email, committer, committer_email = line.split("\x1f")
        pairs.append((author, author_email, committer, committer_email))
    return pairs


def _organisation_identity(name: str, email: str) -> bool:
    """True when the field is a role mailbox, an allowlisted bot or a host stamp."""
    if _RE_ROLE_MAILBOX.match(f"{name} <{email}>"):
        return True
    return engine.bot_identity(name, email) or engine.forge_committer(email)


def _identity_problem(author: str, author_email: str, committer: str, committer_email: str) -> str:
    """The reason a raw identity pair is refused, or ``""`` when it is accepted."""
    author_accepted = _organisation_identity(author, author_email) and not (
        engine.forge_committer(author_email)
    )
    if not author_accepted:
        return f"author is not a role mailbox: {author} <{author_email}>"
    if _organisation_identity(committer, committer_email):
        return ""
    return f"committer is not a role mailbox: {committer} <{committer_email}>"


def test_no_raw_author_or_committer_is_a_personal_identity() -> None:
    for author, author_email, committer, committer_email in _head_identities():
        for name, email in ((author, author_email), (committer, committer_email)):
            if _organisation_identity(name, email):
                continue
            assert not _RE_PERSONAL.search(email), (
                f"an identity still stores a personal address: {name} <{email}>"
            )
            assert not any(
                word in (name + " " + email).lower() for word in personal_name_needles()
            ), f"an identity still stores a personal name: {name} <{email}>"


def test_every_author_and_committer_is_a_role_mailbox_or_bot() -> None:
    for author, author_email, committer, committer_email in _head_identities():
        problem = _identity_problem(author, author_email, committer, committer_email)
        assert problem == "", (
            f"{problem}. `teamwork.py commit` builds the role identity; a commit made "
            "by hand inherits the ambient one."
        )


def test_a_dependabot_commit_is_accepted() -> None:
    bot = "dependabot[bot]"
    email = "49699333+" + bot + "@users." + "noreply.github.com"
    assert engine.bot_identity(bot, email)
    assert _identity_problem(bot, email, "GitHub", "noreply@" + "github.com") == ""


def test_the_old_role_only_rule_is_what_the_bot_allowlist_relaxes() -> None:
    """Red at the old assertion: the role pattern alone refuses the bot pair."""
    bot = "dependabot[bot]"
    email = "49699333+" + bot + "@users." + "noreply.github.com"
    assert not _RE_ROLE_MAILBOX.match(f"{bot} <{email}>")
    assert _identity_problem(bot, email, "GitHub", "noreply@gitlab.com") == ""


def test_a_personal_in_domain_address_is_still_refused() -> None:
    needles = personal_name_needles()
    name = needles[0].title()
    email = needles[1] + "@nidvue.com"
    assert "not a role mailbox" in _identity_problem(name, email, name, email)


def test_a_personal_address_outside_the_domain_is_still_refused() -> None:
    needles = personal_name_needles()
    address = needles[2] + "@" + "personal.example"
    assert "not a role mailbox" in _identity_problem(
        "Outside Contributor", address, "Outside Contributor", address
    )


def test_a_personal_address_behind_the_forge_noreply_is_refused() -> None:
    needles = personal_name_needles()
    address = needles[1] + "@users." + "noreply.github.com"
    assert "not a role mailbox" in _identity_problem(
        "Jane Doe", address, "GitHub", "noreply@github.com"
    )


def test_a_role_author_with_a_foreign_committer_is_refused() -> None:
    assert "committer is not a role mailbox" in _identity_problem(
        "Developer", "developer@agents.nidvue.com", "Outside Contributor", "outside@example.org"
    )


def test_no_commit_message_names_a_person() -> None:
    bodies = _git("log", "--all", "--format=%B").lower()
    for word in personal_name_needles():
        assert word not in bodies, f"a commit message still names a person: {word}"


def test_no_tracked_file_names_a_person() -> None:
    tracked = _git("ls-files").split()
    offenders = []
    for rel in tracked:
        try:
            text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            continue
        if any(word in text for word in personal_name_needles()):
            offenders.append(rel)
    assert offenders == [], f"tracked files name a person: {offenders}"
