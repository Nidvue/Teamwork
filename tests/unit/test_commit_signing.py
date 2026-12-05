"""Commit signing: one resolver, threaded into every engine-made commit."""

from __future__ import annotations

import ast
import os
import subprocess
from pathlib import Path

import pytest

from teamwork import engine, gitutil


def _git(repo: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *argv], capture_output=True, text=True, check=False
    )


def _repo(tmp_path: Path, gpgsign: str | None = None) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Test Lane")
    _git(repo, "config", "user.email", "lane@agents.example")
    _git(repo, "config", "commit.gpgsign", "false")
    if gpgsign is not None:
        _git(repo, "config", "commit.gpgsign", gpgsign)
    return repo


def _commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name, encoding="utf-8")
    _git(repo, "add", "--", name)
    made = _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", name)
    assert made.returncode == 0, made.stderr
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_sign_args_follow_the_repository_when_the_team_says_nothing(tmp_path):
    assert gitutil.sign_args(_repo(tmp_path / "plain")) == []
    assert gitutil.sign_args(_repo(tmp_path / "signed", "true")) == ["-S"]
    assert gitutil.sign_args(_repo(tmp_path / "off", "false")) == []
    assert gitutil.sign_args(_repo(tmp_path / "unset", "off")) == []


def test_the_team_setting_overrides_the_repository_both_ways(tmp_path):
    plain = _repo(tmp_path / "plain")
    assert gitutil.sign_args(plain, "true") == ["-S"]
    assert gitutil.sign_args(plain, "yes") == ["-S"]
    assert gitutil.sign_args(plain, "false") == []
    signed = _repo(tmp_path / "signed", "true")
    assert gitutil.sign_args(signed, "false") == []
    assert gitutil.sign_args(signed, "true") == ["-S"]
    assert gitutil.sign_args(signed, "maybe") == ["-S"]


def test_an_unreadable_team_setting_falls_back_to_the_repository(tmp_path):
    assert engine._sign_args(_repo(tmp_path / "plain")) == []
    assert engine._sign_args(_repo(tmp_path / "signed", "true")) == ["-S"]


def record_commit_calls(source: str) -> list[str]:
    """Every ``git commit -q`` call in ``source``, as the call's own source text.

    The argv is sometimes one list literal (``["commit", "-q", ...]``) and
    sometimes unpacked across several lines (``"commit", "-q", "-F", ...`` inside
    a ``run_git`` call). Reading the call node covers both shapes, so a
    consolidated path cannot hide from the signing guard.

    The scan is bounded: a file without both literals is skipped, and
    ``ast.get_source_segment`` - which splits the whole source per call - runs
    only for a call whose span covers a ``"commit"`` line and a ``"-q"`` line.
    Reading the segment for all 19,991 call nodes took 40 s on this tree, which
    under coverage on py3.11 outlived the 600 s hang watchdog and killed the
    xdist worker (T-0015). Lines split on ``"\\n"`` only, because that is what
    ``ast`` counts: ``str.splitlines`` also splits on form feed, which would
    shift every span after a U+000C inside a string and hide a commit call.
    """
    if '"commit"' not in source or '"-q"' not in source:
        return []
    lines = source.split("\n")
    commit_lines = [index for index, line in enumerate(lines, 1) if '"commit"' in line]
    quiet_lines = {index for index, line in enumerate(lines, 1) if '"-q"' in line}
    calls = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        last = node.end_lineno or node.lineno
        if not any(node.lineno <= line <= last for line in commit_lines):
            continue
        if not any(node.lineno <= line <= last for line in quiet_lines):
            continue
        segment = ast.get_source_segment(source, node) or ""
        if '"commit"' in segment and '"-q"' in segment:
            calls.append(segment)
    return calls


def test_every_engine_record_commit_carries_the_signature_args():
    sources = [
        path.read_text(encoding="utf-8") for path in Path(engine.__file__).parent.rglob("*.py")
    ]
    calls = [call for source in sources for call in record_commit_calls(source)]
    assert len(calls) >= 6, [call.splitlines()[0] for call in calls]
    for call in calls:
        assert "_sign_args(" in call, "a record commit does not pass _sign_args:\n  " + "\n  ".join(
            call.splitlines()[:6]
        )


def test_the_signing_guard_catches_an_unsigned_record_commit():
    """The detector is proved on an unsigned call, not trusted because it is green."""
    signed, *unsigned = record_commit_calls(
        'run_git(here, *_sign_args(here), "commit", "-q", "-F", message)\n'
        'subprocess.run(["git", "commit", "-q", "-F", "-"], input=message)\n'
    )
    assert "_sign_args(" in signed
    assert "_sign_args(" not in unsigned[0]


def test_a_form_feed_inside_a_string_does_not_hide_a_commit_call():
    """AST line numbers count only ``\\n``; ``str.splitlines`` also splits on U+000C."""
    source = (
        'MESSAGE = "page\fbreak"\nrun_git(here, *_sign_args(here), "commit", "-q", "-F", MESSAGE)\n'
    )
    calls = record_commit_calls(source)
    assert len(calls) == 1, calls
    assert "_sign_args(" in calls[0]


def test_audit_reports_an_unsigned_commit_when_signing_is_required(tmp_path, capsys):
    repo = _repo(tmp_path, "true")
    _commit(repo, "one")
    _git(repo, "checkout", "-q", "-b", "lane")
    _commit(repo, "two")
    assert engine._audit_unsigned_commits_on_the_reviewed_range(repo, [], None) == 1
    assert "HIGH signing" in capsys.readouterr().out


def test_audit_stays_quiet_when_signing_is_not_configured(tmp_path, capsys):
    repo = _repo(tmp_path)
    _commit(repo, "one")
    _git(repo, "checkout", "-q", "-b", "lane")
    _commit(repo, "two")
    assert engine._audit_unsigned_commits_on_the_reviewed_range(repo, [], None) == 0
    assert "HIGH signing" not in capsys.readouterr().out


@pytest.mark.skipif(
    os.name == "nt",
    reason="the git shim is a POSIX script; argv threading is covered on every POSIX cell",
)
def test_ensure_repo_threads_the_signature_args_into_its_initial_commit(tmp_path, monkeypatch):
    """The init call site itself, not the source text: a fake git records the argv.

    ``ensure_repo`` is what a fresh project runs first, so a broken argument list
    there breaks ``init`` for every project. The shim logs the argv the engine
    built and then drops ``-S`` before exec'ing the real git, so the commit lands
    on a host with no signing key while the assertion still sees the ``-S``.
    """
    import os
    import shutil

    project = tmp_path / "project"
    project.mkdir()
    (project / "Settings.json").write_text('{"SignCommits": "true"}', encoding="utf-8")
    log = tmp_path / "git-argv.log"
    shim = tmp_path / "shim"
    shim.mkdir()
    real_git = shutil.which("git")
    assert real_git, "git must be on PATH for this test"
    script = shim / "git"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        f"open({str(log)!r}, 'a', encoding='utf-8').write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"os.execv({real_git!r}, [{real_git!r}] + [a for a in sys.argv[1:] if a != '-S'])\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(shim) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("TEAMWORK_STAR_ONCE", "off")

    assert engine.ensure_repo(project, commit=True, quiet=True) == 0
    invocations = log.read_text(encoding="utf-8").splitlines()
    commits = [line.split() for line in invocations if "commit" in line.split()]
    assert commits, invocations
    assert all("-S" in argv for argv in commits), commits


def test_an_unreadable_team_setting_never_refuses_a_commit(tmp_path):
    repo = _repo(tmp_path / "repo", "false")
    (repo / "Settings.json").write_text("{not json", encoding="utf-8")
    assert engine._sign_args(repo) == []
    (repo / "Settings.json").write_text('{"SignCommits": "true"}', encoding="utf-8")
    assert engine._sign_args(repo) == ["-S"]
