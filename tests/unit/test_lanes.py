"""The engine's own lane runtime: spawn, supervise, wave, retry, review, stop.

Why these tests exist: the six host operations used to be borrowed from whichever
plugin the host shipped, so a host without that plugin had no parallelism. They are
now the engine's own: a detached child process, a JSON record under
``Runtime/Lanes/``, a packet under ``Agents/<Instance>/Runs/``, a provider lease,
and a supervisor that computes every wave from the board.

A fake launcher keeps the tests offline and deterministic: ``TEAMWORK_LANE_CMD``
is a template split without a shell, so the tests exercise the real spawn, the real
records, the real budgets and the real wave planner while the "agent" is three
lines of Python. What must never regress: a lane outlives the CLI call, its state
is read from an outcome file rather than guessed, a dead lane is reconciled and its
slot released, a lane that makes no progress is retried inside the budget and then
left to the CEO, and a review ready on the board becomes a Reviewer lane in the
next wave.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import types
from collections.abc import Iterator
from pathlib import Path

import pytest

from teamwork import engine, lanes, layout, sandbox

ROSTER = "ceo,developer-1,developer-2,tester-1,reviewer-1,reviewer-2"
_TRACKED_ROOTS: list[Path] = []


@pytest.fixture(autouse=True)
def _cleanup_live_lanes() -> Iterator[None]:
    _TRACKED_ROOTS.clear()
    try:
        yield
    finally:
        for root in list(_TRACKED_ROOTS):
            if not root.exists():
                continue
            try:
                for run in lanes.live_runs(root):
                    pid = run.get("pid")
                    if isinstance(pid, int) and pid > 0:
                        lanes.terminate(pid)
            except OSError:
                pass
        _TRACKED_ROOTS.clear()


def _wait_until(predicate, timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def init(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", ROSTER, "--no-git") == 0
    root = team_root(project)
    _TRACKED_ROOTS.append(root)
    return root


def test_the_all_roles_pointer_is_true_so_the_lane_gets_the_rules(cli, project: Path) -> None:
    """A charter that says "read it in your packet" must be telling the truth.

    Regression: the compaction moved hard rules - no blanket `noqa`, never commit
    build output, delete scratch copies, CI warnings count - into the shared file
    and told every charter the packet carried them, while `build_packet` injected
    only memory and lessons. A lane was told it already had a rule it had never
    been given, which is worse than the duplication the move removed.
    """
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "ceo", "a task", "--priority", "P1") == 0
    task = engine.parse_tasks(layout.task_file(root, "ceo"))[0]
    packet = lanes.build_packet(
        root,
        [lanes.Assignment("CEO", "ceo", task["id"], task["title"])],
        "L-0001",
        1,
        2,
        25,
        16,
        "pi",
        "",
        "default",
    )
    for rule in (
        "no blanket `noqa`",
        "Never commit build output",
        "scratch copies, superseded drafts",
        "deprecation notices count as warnings",
    ):
        assert rule in packet, f"the lane packet does not carry the all-roles rule {rule!r}"
    assert len(packet.encode()) < lanes.MAX_PROMPT_BYTES, len(packet.encode())


def fake_lane(tmp_path: Path, name: str = "fake_lane.py", body: str = "") -> Path:
    script = tmp_path / name
    script.write_text(
        "import sys, time\n" + (body or "print('LANE-RESULT: ok fake lane finished')\n"),
        encoding="utf-8",
    )
    return script


def launcher(monkeypatch: pytest.MonkeyPatch, script: Path, *args: str) -> None:
    template = " ".join([shlex.quote(sys.executable), shlex.quote(str(script)), *args])
    monkeypatch.setenv("TEAMWORK_LANE_CMD", template)
    monkeypatch.setenv("TEAMWORK_LANE_POLL", "0.05")


def add_task(cli, project: Path, role: str, title: str, *flags: str) -> None:
    assert cli("--project", project, "task", "add", role, title, *flags) == 0


def runs(root: Path) -> list:
    return lanes.load_runs(root)


def review_ready(root: Path) -> None:
    task_file = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(task_file)
    tasks[0]["status"] = "review"
    tasks[0]["self_check"] = "passed"
    tasks[0]["claimed_by"] = "Developer-1"
    engine.write_tasks(task_file, tasks, "developer")


def test_a_lane_outlives_the_cli_call_and_records_its_result(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    launcher(
        monkeypatch,
        fake_lane(
            tmp_path,
            body=(
                "import os\nprint('cwd', os.getcwd())\nprint('LANE-RESULT: ok landed at abc123')\n"
            ),
        ),
        "{packet}",
    )
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0

    run = runs(root)[0]
    assert run["id"] == "L-0001"
    assert run["state"] == lanes.EXITED
    assert run["result"] == {"verdict": "ok", "note": "landed at abc123"}
    assert run["task"] == "T-0001"
    log = Path(run["log"]).read_text(encoding="utf-8")
    assert str(project) in log, "the lane runs in the project, not in the team tree"
    assert "T-0001" in Path(run["packet"]).read_text(encoding="utf-8")


def test_lane_starts_in_the_task_worktree_not_the_project_root(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "repo") == 0
    add_task(cli, project, "developer", "produce the contract")
    assert (
        cli(
            "--project",
            project,
            "branch",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--worktree",
        )
        == 0
    )
    launcher(
        monkeypatch,
        fake_lane(
            tmp_path,
            body=(
                "import os\nprint('cwd', os.getcwd())\nprint('LANE-RESULT: ok landed at abc123')\n"
            ),
        ),
        "{packet}",
    )
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0

    run = runs(root)[0]
    worktree = engine.lane_worktree(root, "Developer-1", "T-0001")
    assert Path(run["cwd"]).resolve() == worktree.resolve()
    log = Path(run["log"]).read_text(encoding="utf-8")
    assert str(worktree) in log
    assert "cwd " + str(worktree) in log


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="bwrap is not installed")
def test_bwrap_lane_runs_the_agent_in_the_jail(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "repo") == 0
    add_task(cli, project, "developer", "produce the contract")
    assert (
        cli(
            "--project",
            project,
            "branch",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--worktree",
        )
        == 0
    )
    worktree = engine.lane_worktree(root, "Developer-1", "T-0001")
    script = worktree / "fake.sh"
    script.write_text(
        "#!/bin/sh\nset -eu\nout=/state/evidence.txt\n"
        '{ echo "pwd=$(pwd)"; echo "home=$HOME"; '
        "echo \"pid1=$(tr '\\\\0' ' ' < /proc/1/cmdline)\"; } > \"$out\"\n"
        'echo "LANE-RESULT: ok bwrap"\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("TEAMWORK_SANDBOX_MODE", "bwrap")
    monkeypatch.setenv("TEAMWORK_LANE_CMD", "/bin/sh /workspace/fake.sh {packet} {log}")
    monkeypatch.setenv("TEAMWORK_LANE_POLL", "0.05")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0

    run = runs(root)[0]
    assert run["sandbox_backend"] == "bwrap"
    assert run["state"] == lanes.EXITED
    evidence = Path(run["sandbox_state"]) / "evidence.txt"
    text = evidence.read_text(encoding="utf-8")
    assert "pwd=/workspace" in text
    assert "home=/state/home" in text
    assert "bwrap" in text
    assert (Path(run["sandbox_state"]) / "outcome.json").is_file()


def test_the_packet_names_the_work_the_charter_the_budget_and_the_result_contract(
    cli, project: Path
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--print",
        )
        == 0
    )
    packet = Path(lanes.packet_path(root, "Developer-1", "L-0001")).read_text(encoding="utf-8")
    assert "T-0001" in packet
    assert "Roles/Developer/Role.md" in packet
    assert f"- `{layout.shown_path(layout.role_dir(root, 'Developer') / 'Role.md')}`" in packet
    assert "LANE-RESULT:" in packet
    assert "teamwork selfcheck developer T-0001" in packet
    assert "Never merge your own work" in packet
    assert "16 tool calls and 25 minutes" in packet
    assert "teamwork branch start --agent Developer-1 --task T-0001 --worktree" in packet
    assert "injected below" in packet
    assert "Do not re-read them with `teamwork load`" in packet
    assert "## Memory pack for this assignment (injected)" in packet
    assert "# pack:" in packet


def test_the_packet_injects_the_open_lessons_without_a_second_read(cli, project: Path) -> None:
    """The correction the team already paid for reaches the lane, once.

    Measured: a Reviewer packet was 7.4 kB and told the lane to run `teamwork load`, whose
    output is 18 kB and repeats the pack injected in the same packet. The lessons
    were the one part of `load` the packet did not carry, so the packet now injects
    their rules and tells the lane not to re-read them.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "a unit")
    assert (
        cli(
            "--project",
            project,
            "lesson",
            "add",
            "--by",
            "Developer-1",
            "--mistake",
            "submitted a stale count",
            "--cause",
            "pasted an old run",
            "--rule",
            "re-run the command at the revision you name",
            "--evidence",
            "pytest @abc1234 -> 3 passed",
        )
        == 0
    )
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--print",
        )
        == 0
    )
    packet = Path(lanes.packet_path(root, "Developer-1", "L-0001")).read_text(encoding="utf-8")
    assert "## Open lessons (developer) - do not repeat these" in packet
    assert "re-run the command at the revision you name" in packet
    assert "Do not re-read them with `teamwork load`" in packet


def test_a_path_is_printed_with_forward_slashes_on_every_host() -> None:
    """T-0120: Windows rendered `Roles\\Developer\\Role.md` into the packet.

    The packet is read by an agent that types the path into a POSIX shell, so the
    separator is normalised at the source instead of in the reader.
    """
    assert layout.shown_path(r"Roles\Developer\Role.md") == "Roles/Developer/Role.md"
    assert layout.shown_path(Path("Roles") / "Developer" / "Role.md") == ("Roles/Developer/Role.md")


def _packet_commands(packet: str) -> list:
    """Every `teamwork ...` command in a packet, with its line continuations joined."""
    lines = packet.splitlines()
    out: list = []
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line.startswith("teamwork "):
            continue
        while line.endswith("\\") and index < len(lines):
            line = line[:-1].rstrip() + " " + lines[index].strip()
            index += 1
        out.append(line)
    return out


def _concrete_argv(command: str) -> list:
    """Replace the packet's <placeholders> with values the parser accepts."""
    argv = []
    for token in shlex.split(command)[1:]:
        if "<" in token:
            token = re.sub(r"<[^>]*>", "x", token)
        argv.append(token)
    return argv


def test_every_command_the_packet_teaches_parses_with_the_real_parser(cli, project: Path) -> None:
    """A packet that teaches a flag the CLI does not accept strands the lane.

    Measured on the 2026-11-08 waves: two lanes spent their budget on
    `teamwork commit ... --summary` (unrecognized) and left their fix uncommitted, and a
    Reviewer packet taught `review <role> <T-id> pass --by ...`, which is not the
    CLI shape. Every command the packet prints must parse.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    review_ready(root)
    parser = engine.build_parser()

    packets = []
    for agent, extra in (
        ("developer-1", ()),
        ("reviewer-1", ("--review-owner", "developer")),
    ):
        assert (
            cli(
                "--project",
                project,
                "lane",
                "start",
                "--agent",
                agent,
                "--task",
                "T-0001",
                *extra,
                "--print",
            )
            == 0
        )
        written = sorted((Path(lanes.agent_dir(root, agent)) / "Runs").glob("*.md"))
        assert written, f"no packet was written for {agent}"
        packets.append(written[-1])
    for packet in packets:
        text = packet.read_text(encoding="utf-8")
        commands = _packet_commands(text)
        assert commands, "the packet teaches no command at all"
        for command in commands:
            try:
                parser.parse_args(_concrete_argv(command))
            except SystemExit as exc:  # pragma: no cover
                raise AssertionError(
                    f"the packet teaches a command the CLI refuses (exit {exc.code}): {command}"
                ) from None


def test_a_reviewer_packet_carries_the_review_flow_not_the_produce_flow(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    review_ready(root)
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "reviewer-1",
            "--task",
            "T-0001",
            "--review-owner",
            "developer",
            "--print",
        )
        == 0
    )
    packet = Path(lanes.packet_path(root, "Reviewer-1", "L-0001")).read_text(encoding="utf-8")
    assert "teamwork review developer T-0001 --claim --by Reviewer-1" in packet
    assert "teamwork branch start" not in packet


def test_an_unknown_task_is_refused_before_anything_starts(cli, project: Path) -> None:
    init(cli, project)
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0404")
        == 2
    )


def test_an_unknown_agent_is_refused(cli, project: Path) -> None:
    init(cli, project)
    assert cli("--project", project, "lane", "start", "--agent", "developer-9", "--print") == 1


def test_no_launcher_for_the_host_names_the_escape_hatch(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init(cli, project)
    monkeypatch.delenv("TEAMWORK_LANE_CMD", raising=False)
    monkeypatch.setenv("TEAMWORK_AGENT_HOST", "some-host-nobody-supports")
    assert cli("--project", project, "lane", "start", "--agent", "developer-1") == 2


def test_the_launcher_template_is_split_without_a_shell_and_the_packet_is_an_argument(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    launcher(
        monkeypatch,
        fake_lane(tmp_path, body="import sys\nprint('ARGV', sys.argv[1:])\n"),
        "one {agent}",
        "{packet}",
        "{provider}",
    )
    assert cli("--project", project, "lane", "start", "--agent", "developer-1") == 0
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0
    log = Path(runs(root)[0]["log"]).read_text(encoding="utf-8")
    assert "'one', 'Developer-1'" in log, log
    assert "default" in log, "no model is configured, so the lease bucket is the default one"


def test_the_pi_launcher_never_passes_a_provider_without_a_model(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Why: pi answers `--provider requires --model`, so a lane started with a
    provider lease and no configured model used to die in its first second.

    The provider stays a lease bucket; it reaches the command line only beside the
    model it scopes.
    """
    init(cli, project)
    monkeypatch.delenv("TEAMWORK_LANE_CMD", raising=False)
    monkeypatch.setenv("TEAMWORK_AGENT_HOST", "pi")

    bare = lanes._builtin_argv("pi", "pi", "the packet", "", "ollama-cloud", "")
    assert bare == ["pi", "-p", "--no-session", "the packet"]

    scoped = lanes._builtin_argv("pi", "pi", "the packet", "m", "ollama-cloud", "")
    assert scoped == [
        "pi",
        "-p",
        "--no-session",
        "--provider",
        "ollama-cloud",
        "--model",
        "m",
        "the packet",
    ]

    resumed = lanes._builtin_argv("pi", "pi", "the packet", "", "", "teamwork-x")
    assert resumed == ["pi", "-p", "--session-id", "teamwork-x", "the packet"]

    assert cli("--project", project, "lane", "start", "--agent", "developer-1", "--print") == 0
    printed = capsys.readouterr().out.split("# argv:", 1)[1]
    assert "--provider" not in printed, printed


@pytest.mark.slow
def test_the_provider_cap_refuses_a_second_lane_and_leaves_it_queued(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    (root / engine.F_SETTINGS).write_text(json.dumps({"default": 1}), encoding="utf-8")
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    assert cli("--project", project, "lane", "start", "--agent", "developer-1") == 0
    assert cli("--project", project, "lane", "start", "--agent", "developer-2") == 3
    assert [run["agent"] for run in runs(root)] == ["Developer-1"]
    assert cli("--project", project, "lane", "stop", "L-0001") == 0
    assert runs(root)[0]["state"] == lanes.STOPPED


def test_a_lane_past_its_deadline_is_killed_by_the_supervisor(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "the unit that overran its clock")
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    record = runs(root)[0]
    record["deadline"] = time.time() - 1
    lanes.write_run(root, record)
    assert cli("--project", project, "lane", "status", "L-0001") == 0
    assert _wait_until(lambda: not lanes.live_runs(root))
    finished = runs(root)[0]
    assert finished["state"] == lanes.TIMEOUT
    assert finished["cause"] == "budget"
    assert not lanes.live_runs(root)
    causes = [
        t
        for t in engine.parse_tasks(engine.task_file(root, "developer"))
        if "Root cause" in t["title"]
    ]
    assert len(causes) == 1, causes
    assert causes[0]["priority"] == "P1"
    assert "T-0001" in causes[0]["title"] and "budget" in causes[0]["title"]
    items = engine.open_attention(engine.parse_attention(engine.attention_path(root)))
    assert [item["task"] for item in items] == ["T-0001"]
    assert "L-0001" in items[0]["text"] and "timed out" in items[0]["text"]


def test_a_lane_alive_but_silent_dies_at_a_third_of_its_budget(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "a unit that says nothing")
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    record = runs(root)[0]
    silent_since = time.time() - lanes.silence_seconds(3) - 1
    record["minutes"] = 3
    record["created"] = silent_since
    record["deadline"] = time.time() + 600
    tick = lanes.child_cpu(record["pid"])
    if tick is None:
        assert not lanes.cpu_observable()
    else:
        record["activity_cpu"] = tick + 1000
    lanes.write_run(root, record)
    os.utime(record["log"], (silent_since, silent_since))
    assert cli("--project", project, "lane", "status", "L-0001") == 0
    if tick is None:
        _wait_until(lambda: bool(runs(root)[0].get("silence")), timeout=0.5)
    else:
        assert _wait_until(lambda: runs(root)[0]["state"] == lanes.TIMEOUT)
    finished = runs(root)[0]
    if tick is None:
        assert finished["state"] != lanes.TIMEOUT
        assert "no per-process CPU time" in str(finished["silence"])
        return
    assert finished["state"] == lanes.TIMEOUT
    assert finished["cause"] == "silent"
    assert "silent" in finished["error"]
    assert finished["cause_opened"] is True
    items = engine.open_attention(engine.parse_attention(engine.attention_path(root)))
    assert [item["task"] for item in items] == ["T-0001"]
    assert "silent" in items[0]["text"]


def test_a_lane_that_exits_naming_only_an_aborted_request_is_not_a_crash(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "reviewer", "land one approved revision")
    launcher(
        monkeypatch,
        fake_lane(
            tmp_path,
            name="abort_lane.py",
            body="print('Request was aborted')\n",
        ),
        "{packet}",
    )
    assert (
        cli("--project", project, "lane", "start", "--agent", "reviewer-1", "--task", "T-0001") == 0
    )
    cli("--project", project, "lane", "wait", "L-0001", "--timeout", "20")
    settled = runs(root)[0]
    assert settled["state"] == lanes.FAILED
    assert settled["cause"] == "request aborted"
    assert "crash" not in str(settled["error"])
    assert "goes back smaller" in str(settled["error"])


def test_a_lane_that_only_reports_an_aborted_request_names_that_cause(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "reviewer", "land one approved revision")
    launcher(
        monkeypatch,
        fake_lane(
            tmp_path,
            body="print('Request was aborted')\nimport time\ntime.sleep(30)\n",
        ),
        "{packet}",
    )
    assert (
        cli("--project", project, "lane", "start", "--agent", "reviewer-1", "--task", "T-0001") == 0
    )
    record = runs(root)[0]
    record["deadline"] = time.time() + 600
    lanes.write_run(root, record)
    Path(record["log"]).write_text("Request was aborted\n", encoding="utf-8")
    refreshed = lanes.refresh(root, runs(root)[0])
    assert refreshed["state"] == lanes.FAILED
    assert refreshed["cause"] == "request aborted"
    assert "goes back smaller" in str(refreshed["error"])
    assert cli("--project", project, "lane", "status", "L-0001") == 0
    settled = runs(root)[0]
    assert settled["cause_opened"] is True
    causes = [
        t
        for t in engine.parse_tasks(engine.task_file(root, "reviewer"))
        if "Root cause" in t["title"]
    ]
    assert len(causes) == 1, causes
    assert "request aborted" in causes[0]["title"]
    items = engine.open_attention(engine.parse_attention(engine.attention_path(root)))
    assert "request aborted" in items[-1]["text"]


def test_a_lane_without_a_cpu_signal_is_never_called_silent(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "a unit on a host with no /proc")
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    monkeypatch.setattr(lanes, "child_cpu", lambda pid: None)
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    record = runs(root)[0]
    silent_since = time.time() - lanes.silence_seconds(3) - 1
    record["minutes"] = 3
    record["created"] = silent_since
    record["deadline"] = time.time() + 600
    record["activity_cpu"] = 0.0
    lanes.write_run(root, record)
    os.utime(record["log"], (silent_since, silent_since))
    refreshed = lanes.refresh(root, runs(root)[0])
    assert refreshed["state"] != lanes.TIMEOUT
    assert "no per-process CPU time" in str(refreshed["silence"])
    assert cli("--project", project, "lane", "stop", "L-0001") == 0


def test_a_buffered_log_is_not_silence_while_the_child_burns_cpu(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 0-byte log is what pi leaves all run: CPU activity is the liveness signal."""
    root = init(cli, project)
    add_task(cli, project, "developer", "a unit whose transcript pi buffers")
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    record = runs(root)[0]
    silent_since = time.time() - lanes.silence_seconds(3) - 1
    record["minutes"] = 3
    record["created"] = silent_since
    record["deadline"] = time.time() + 600
    record["activity_cpu"] = 1.0
    lanes.write_run(root, record)
    os.utime(record["log"], (silent_since, silent_since))
    monkeypatch.setattr(lanes, "child_cpu", lambda pid: 2.0)
    assert cli("--project", project, "lane", "status", "L-0001") == 0
    _wait_until(lambda: runs(root)[0]["state"] not in lanes.LIVE, timeout=0.2)
    still = runs(root)[0]
    assert still["state"] in lanes.LIVE, still
    assert not still.get("cause"), still


def test_a_tick_burned_in_an_earlier_poll_is_not_silence_now(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tick that proves liveness lands on one poll, not on every poll (T-0098)."""
    root = init(cli, project)
    add_task(cli, project, "developer", "a unit waiting on provider I/O")
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    record = runs(root)[0]
    silent_since = time.time() - lanes.silence_seconds(3) - 1
    record["minutes"] = 3
    record["created"] = silent_since
    record["deadline"] = time.time() + 600
    record["activity_cpu"] = 2.0
    record["activity_at"] = time.time()
    lanes.write_run(root, record)
    os.utime(record["log"], (silent_since, silent_since))
    monkeypatch.setattr(lanes, "child_cpu", lambda pid: 2.0)
    assert cli("--project", project, "lane", "status", "L-0001") == 0
    _wait_until(lambda: runs(root)[0]["state"] not in lanes.LIVE, timeout=0.2)
    still = runs(root)[0]
    assert still["state"] in lanes.LIVE, still
    assert not still.get("cause"), still


def test_a_lane_that_writes_keeps_its_budget(cli, project: Path, tmp_path: Path) -> None:
    """A lane whose log is fresh is not silent, however long it has been alive."""
    root = init(cli, project)
    record = {
        "id": "L-0001",
        "agent": "Developer-1",
        "role": "developer",
        "task": "T-0001",
        "state": lanes.RUNNING,
        "pid": 999999,
        "minutes": 3,
        "created": time.time() - 3600,
        "deadline": time.time() + 60,
        "log": str(lanes.log_path(root, "Developer-1", "L-0001")),
    }
    assert lanes.silence_seconds(3) == 60
    assert lanes.last_activity(record) >= record["created"]
    record["log"] = str(tmp_path / "fresh.log")
    Path(record["log"]).write_text("still working\n", encoding="utf-8")
    assert time.time() - lanes.last_activity(record) < 60


def test_a_timed_out_unit_is_not_retried_with_the_same_shape(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "unfinished work")
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["status"] = "doing"
    tasks[0]["claimed_by"] = "Developer-1"
    tasks[0]["review_status"] = "failed"
    tasks[0]["review_fails"] = "1"
    engine.write_tasks(path, tasks, "developer")
    record = {
        "id": "L-0001",
        "agent": "Developer-1",
        "role": "developer",
        "task": tasks[0]["id"],
        "attempt": 1,
        "attempts": 2,
        "state": lanes.TIMEOUT,
        "minutes": 25,
        "created": time.time(),
        "log": str(lanes.log_path(root, "Developer-1", "L-0001")),
    }
    lanes.write_run(root, record)
    assert lanes.retry_plan(root) == [], "a timeout is a root-cause job, not a retry"
    assert lanes.adopted_plan(root) == [], "the rework round is not adopted again"
    record["state"] = lanes.FAILED
    lanes.write_run(root, record)
    assert [a.task for a in lanes.retry_plan(root)] == [tasks[0]["id"]]


def test_a_lane_that_died_without_an_outcome_is_reconciled_and_its_slot_released(
    cli, project: Path
) -> None:
    root = init(cli, project)
    record = {
        "id": "L-0001",
        "agent": "Developer-1",
        "role": "developer",
        "task": "T-0001",
        "state": lanes.RUNNING,
        "pid": 999999,
        "provider": "ollama-cloud",
        "log": str(lanes.log_path(root, "Developer-1", "L-0001")),
    }
    lanes.write_run(root, record)
    lanes.acquire_slot(root, "Developer-1", "ollama-cloud", "T-0001")
    assert lanes.slot_holders(root, "ollama-cloud") == ["Developer-1"]

    assert cli("--project", project, "lane", "reap") == 0
    reaped = runs(root)[0]
    assert reaped["state"] == lanes.LOST
    assert lanes.slot_holders(root, "ollama-cloud") == []


def test_swarm_dry_run_names_the_next_wave_and_starts_nothing(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "first")
    add_task(cli, project, "developer", "second")
    assert cli("--project", project, "swarm", "run", "--dry-run") == 0
    assert runs(root) == []


def test_a_swarm_wave_reports_the_dream_findings(cli, project: Path, capsys) -> None:
    """The maintenance pass needs a trigger: a wave prints what it would consolidate."""
    init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    assert (
        cli(
            "--project",
            project,
            "knowledge",
            "add",
            "--by",
            "Developer-1",
            "--topic",
            "pack note",
            "--statement",
            "a note the wave should count",
            "--evidence",
            "true @rev -> ok",
        )
        == 0
    )
    capsys.readouterr()
    assert cli("--project", project, "swarm", "run", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "# memory:" in out and "record(s)" in out
    assert "nothing was written" in out or "nothing to consolidate" in out


def test_swarm_refuses_to_dispatch_when_the_accept_mode_is_not_auto(cli, project: Path) -> None:
    root = init(cli, project)
    (root / engine.F_SETTINGS).write_text(json.dumps({"PulseMode": "observe"}), encoding="utf-8")
    add_task(cli, project, "developer", "first")
    assert cli("--project", project, "swarm", "run") == 2
    assert runs(root) == []


def test_swarm_fans_two_ready_tasks_out_to_two_lanes_in_one_wave(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "first")
    add_task(cli, project, "developer", "second")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "swarm", "run", "--waves", "1", "--minutes", "2") == 0
    started = {run["agent"] for run in runs(root)}
    assert started == {"Developer-1", "Developer-2"}
    assert len({run["task"] for run in runs(root)}) == 2


def test_swarm_retries_unfinished_work_once_and_then_leaves_it_to_the_ceo(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "unfinished work")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "swarm", "run", "--waves", "4", "--minutes", "2") == 0
    attempts = [(run["attempt"], run["state"]) for run in lanes.load_runs(root)]
    assert attempts == [(1, lanes.EXITED), (2, lanes.EXITED)], attempts
    assert lanes.load_runs(root)[0]["retried"] is True
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert task["status"] == "blocked", "an exhausted claim is released, never left stalled"
    assert task["claimed_by"] == ""
    assert "released by reconcile" in task["findings"]


def test_swarm_hands_a_ready_review_to_a_reviewer_lane(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    review_ready(root)
    launcher(
        monkeypatch, fake_lane(tmp_path, body="print('LANE-RESULT: ok reviewed')\n"), "{packet}"
    )
    assert cli("--project", project, "swarm", "run", "--waves", "1", "--minutes", "2") == 0
    run = lanes.load_runs(root)[0]
    assert (run["agent"], run["role"], run["review_owner"]) == (
        "Reviewer-1",
        "reviewer",
        "developer",
    )
    claimed = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert claimed.get("review_claim") == "Reviewer-1"


def test_a_held_review_claim_is_adopted_without_crashing_the_wave(
    cli, project: Path, capsys
) -> None:
    """A claim the engine records as a 4-tuple must not be unpacked as a pair.

    Regression for the reviewer's F-1 at 555ce44: adopted_plan read
    engine.held_review_items as (owner, task) while it returns
    (owner_role, task, lane, age), so `swarm run --dry-run` raised
    "too many values to unpack (expected 2, got 4)" on any board holding a claim.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    review_ready(root)
    task_file = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(task_file)
    tasks[0]["review_claim"] = "Reviewer-2"
    tasks[0]["review_claim_ts"] = engine.claim_stamp()
    engine.write_tasks(task_file, tasks, "developer")
    held = engine.held_review_items(root)
    assert [(owner, task["id"], lane) for owner, task, lane, _age in held] == [
        ("developer", "T-0001", "Reviewer-2")
    ]
    adopted = lanes.adopted_plan(root)
    assert [(item.instance, item.task, item.review_owner) for item in adopted] == [
        ("Reviewer-2", "T-0001", "developer")
    ]
    assert lanes.measure(root, 8).adopted >= 1
    capsys.readouterr()
    assert cli("--project", project, "swarm", "run", "--dry-run") in (0, 3)
    assert "too many values" not in capsys.readouterr().out


def test_the_runner_records_a_timeout_instead_of_hanging(tmp_path: Path) -> None:
    from teamwork import lanerun

    run_path = tmp_path / "L-0001.json"
    run_path.write_text("{}", encoding="utf-8")
    code = lanerun.run(run_path, 0.2, [sys.executable, "-c", "import time; time.sleep(30)"])
    outcome = json.loads(lanerun.outcome_path(run_path).read_text(encoding="utf-8"))
    assert code == lanerun.TIMEOUT_EXIT
    assert outcome["state"] == "timeout"


def test_an_unwritable_launcher_records_its_failure(tmp_path: Path) -> None:
    from teamwork import lanerun

    run_path = tmp_path / "L-0001.json"
    run_path.write_text("{}", encoding="utf-8")
    code = lanerun.run(run_path, 5, [str(tmp_path / "not-a-binary")])
    outcome = json.loads(lanerun.outcome_path(run_path).read_text(encoding="utf-8"))
    assert code == lanerun.MISSING_BINARY_EXIT
    assert outcome["state"] == "failed"


STUBBORN_LAUNCHER = (
    "import pathlib, signal, sys, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "pathlib.Path(sys.argv[1]).write_text('ready', encoding='utf-8')\n"
    "time.sleep(30)\n"
)


class _InterruptOnce:
    """A real child whose first wait is the operator's Ctrl-C."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self._proc = proc
        self._raised = False

    def __getattr__(self, name: str):
        return getattr(self._proc, name)

    def wait(self, timeout: float | None = None) -> int:
        if not self._raised:
            self._raised = True
            raise KeyboardInterrupt
        return self._proc.wait(timeout=timeout)


def _start_when_ready(real, sentinel: Path):
    """Start the real child, then wait until it has installed its SIG_IGN."""

    def start(argv, **kwargs):
        proc = real(argv, **kwargs)
        deadline = time.time() + 20
        while not sentinel.exists() and time.time() < deadline:
            time.sleep(0.01)
        assert sentinel.exists(), "the launcher never became ready"
        return _InterruptOnce(proc)

    return start


def test_a_timeout_kills_a_launcher_that_ignores_the_grace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SIGTERM is a request: a launcher that ignores it must still be stopped."""
    from teamwork import lanerun

    monkeypatch.setattr(lanerun, "TERMINATE_GRACE", 0.2)
    sentinel = tmp_path / "ready"
    run_path = tmp_path / "L-0001.json"
    run_path.write_text("{}", encoding="utf-8")
    started = time.time()
    code = lanerun.run(run_path, 1, [sys.executable, "-c", STUBBORN_LAUNCHER, str(sentinel)])
    elapsed = time.time() - started
    outcome = json.loads(lanerun.outcome_path(run_path).read_text(encoding="utf-8"))
    assert code == lanerun.TIMEOUT_EXIT
    assert outcome["state"] == "timeout"
    assert outcome["exit"] == (1 if os.name == "nt" else -9)
    assert elapsed < 15


def test_an_interrupted_runner_stops_a_launcher_that_ignores_the_grace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl-C must not hang the wrapper on a launcher that ignores SIGTERM."""
    from teamwork import lanerun

    monkeypatch.setattr(lanerun, "TERMINATE_GRACE", 0.2)
    sentinel = tmp_path / "ready"
    monkeypatch.setattr(
        lanerun,
        "subprocess",
        types.SimpleNamespace(
            Popen=_start_when_ready(subprocess.Popen, sentinel),
            DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired,
        ),
    )
    run_path = tmp_path / "L-0001.json"
    run_path.write_text("{}", encoding="utf-8")
    started = time.time()
    code = lanerun.run(run_path, 0, [sys.executable, "-c", STUBBORN_LAUNCHER, str(sentinel)])
    elapsed = time.time() - started
    outcome = json.loads(lanerun.outcome_path(run_path).read_text(encoding="utf-8"))
    assert code == lanerun.INTERRUPTED_EXIT
    assert outcome["state"] == "interrupted"
    assert elapsed < 15


def test_the_runner_cli_refuses_no_launcher(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from teamwork import lanerun

    assert lanerun.main(["--run", str(tmp_path / "L-0001.json")]) == 2
    assert "no launcher command given" in capsys.readouterr().err


def test_the_runner_cli_strips_the_argument_separator(tmp_path: Path) -> None:
    from teamwork import lanerun

    run_path = tmp_path / "L-0001.json"
    code = lanerun.main(["--run", str(run_path), "--", sys.executable, "-c", "print(1)"])
    outcome = json.loads(lanerun.outcome_path(run_path).read_text(encoding="utf-8"))
    assert code == 0
    assert outcome["state"] == "exited"


@pytest.mark.slow
def test_a_lane_that_cannot_start_releases_the_claim_it_took(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A claim with no process behind it looks like a busy lane forever."""
    root = init(cli, project)
    (root / engine.F_SETTINGS).write_text(json.dumps({"default": 1}), encoding="utf-8")
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    assert cli("--project", project, "lane", "start", "--agent", "developer-1") == 0
    add_task(cli, project, "developer", "queued behind the cap")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-2", "--task", "T-0001")
        == 3
    )
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert (task["status"], task.get("claimed_by")) == ("todo", "")
    assert cli("--project", project, "lane", "stop", "L-0001") == 0


@pytest.mark.slow
def test_one_lane_per_instance_is_refused_not_shared(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    launcher(monkeypatch, fake_lane(tmp_path, body="import time\ntime.sleep(30)\n"), "{packet}")
    assert cli("--project", project, "lane", "start", "--agent", "developer-1") == 0
    assert cli("--project", project, "lane", "start", "--agent", "developer-1") == 3
    assert len(runs(root)) == 1
    assert cli("--project", project, "lane", "stop", "L-0001") == 0


def test_the_lane_count_follows_the_measured_weight(cli, project: Path) -> None:
    """One prose task is one lane; six code tasks are four, because weight is 2 each."""
    root = init(cli, project)
    add_task(cli, project, "developer", "prose", "--review-profile", "fast")
    assert lanes.measure(root).lanes == 1
    assert lanes.measure(root).band == "trivial"
    for index in range(5):
        add_task(cli, project, "developer", f"code {index}")
    measurement = lanes.measure(root)
    assert measurement.score == 1 + 5 * 2
    assert measurement.lanes == 4
    assert measurement.band == "complex"


def test_a_bug_and_a_deep_unit_weigh_more_than_their_profile(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "security fix", "--tags", "security")
    add_task(cli, project, "developer", "broken thing", "--bug")
    measurement = lanes.measure(root)
    assert measurement.profiles == {"fast": 0, "standard": 1, "deep": 1}
    assert measurement.score == 3 + 2 + 1, "the bug costs one more cycle"


def test_free_slots_and_lane_max_cap_the_policy(cli, project: Path) -> None:
    root = init(cli, project)
    for index in range(6):
        add_task(cli, project, "developer", f"code {index}")
    crowded = {"ollama-cloud": 2, "deepseek": 0, "openai": 0, "anthropic": 0}
    (root / engine.F_SETTINGS).write_text(json.dumps(crowded), encoding="utf-8")
    capped = lanes.measure(root)
    assert capped.lanes == 2
    assert capped.capped_by == "free provider slots"
    (root / engine.F_SETTINGS).write_text(json.dumps({**crowded, "LaneMax": 1}), encoding="utf-8")
    assert lanes.measure(root).lanes == 1


def test_the_packet_budget_follows_the_unit_profile(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "prose", "--review-profile", "fast")
    add_task(cli, project, "developer", "security fix", "--tags", "security")
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--print",
        )
        == 0
    )
    fast_packet = Path(lanes.packet_path(root, "Developer-1", "L-0001")).read_text(encoding="utf-8")
    assert "at most 10 tool calls and 10 minutes" in fast_packet
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0002",
            "--print",
        )
        == 0
    )
    deep_packet = Path(lanes.packet_path(root, "Developer-1", "L-0001")).read_text(encoding="utf-8")
    assert "at most 24 tool calls and 40 minutes" in deep_packet


def test_the_lane_tool_budget_setting_overrides_the_profile_table(
    cli, project: Path, capsys
) -> None:
    """The documented ``LaneToolBudget`` key must reach the packet (F-2).

    The profile table (10/16/24) is the default; the setting is the operator
    override every other lane budget already has. Before the fix the key was read
    by a function nothing called, so a configured budget changed nothing.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "prose", "--review-profile", "fast")
    (root / engine.F_SETTINGS).write_text(json.dumps({"LaneToolBudget": 31}), encoding="utf-8")
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--print",
        )
        == 0
    )
    packet = Path(lanes.packet_path(root, "Developer-1", "L-0001")).read_text(encoding="utf-8")
    assert "at most 31 tool calls" in packet, packet
    assert lanes.measure(root).tool_budget_override == 31

    capsys.readouterr()
    assert cli("--project", project, "swarm", "run", "--dry-run") == 0
    policy = capsys.readouterr().out
    assert "budget per unit: 31 call(s)" in policy, policy
    assert "LaneToolBudget overrides the profile table" in policy, policy


def test_dry_run_reports_the_complexity_policy(cli, project: Path, capsys) -> None:
    init(cli, project)
    add_task(cli, project, "developer", "one code task")
    assert cli("--project", project, "swarm", "run", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "## complexity (score 2 -> simple)" in out
    assert "policy: up to 1 lane(s)" in out
    assert "profile standard" in out


def test_fixed_mode_turns_the_policy_off(cli, project: Path, tmp_path: Path, monkeypatch) -> None:
    root = init(cli, project)
    for index in range(3):
        add_task(cli, project, "developer", f"code {index}")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "swarm", "run", "--fixed", "--lanes", "1", "--waves", "1") == 0
    assert len([run for run in lanes.load_runs(root) if run["state"] != lanes.STOPPED]) == 1


def test_pulse_spawn_adopts_the_assignments_it_just_committed(
    cli, project: Path, tmp_path: Path, monkeypatch
) -> None:
    """`pulse --commit` claims work no process owns; the swarm must adopt it, not idle."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    add_task(cli, project, "developer", "beta")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "pulse", "--commit", "--spawn") == 0
    runs = lanes.load_runs(root)
    assert runs, "the swarm adopted the claims and started lanes"
    assert all(run["profile"] == "standard" for run in runs)
    assert {run["task"] for run in runs} == {"T-0001", "T-0002"}


def test_pulse_commit_runs_the_swarm_without_being_asked(
    cli, project: Path, tmp_path: Path, monkeypatch
) -> None:
    """Swarm is the default mode: a bare `pulse --commit` starts the measured wave."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "pulse", "--commit") == 0
    assert lanes.load_runs(root), "--commit alone started the lane"


def test_no_spawn_keeps_the_pulse_a_report(cli, project: Path, tmp_path: Path, monkeypatch) -> None:
    """The opt-out: `--no-spawn` claims the plan and starts no lane."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "pulse", "--commit", "--no-spawn") == 0
    assert lanes.load_runs(root) == []


def test_an_exhausted_assignment_is_not_adopted_again(
    cli, project: Path, tmp_path: Path, monkeypatch
) -> None:
    """The measured defect: unlimited adoption re-planned one task for 783 waves."""
    root = init(cli, project)
    add_task(cli, project, "developer", "stuck")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "swarm", "run", "--wait", "--minutes", "2") == 0
    attempts = sorted(run["attempt"] for run in lanes.load_runs(root))
    assert attempts == [1, 2], attempts


def _review_failed_claim(root: Path, fails: int = 1, runs: int = 1) -> None:
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0].update(
        status="doing",
        claimed_by="Developer-1",
        self_check="passed",
        pr="P-0001",
        review_status="failed",
        review_fails=str(fails),
        review_fail_rev="a" * 40,
        findings="detects: x | y",
    )
    engine.write_tasks(path, tasks, "developer")
    for index in range(runs):
        lanes.write_run(
            root,
            {
                "id": f"L-{index + 1:04d}",
                "agent": "Developer-1",
                "role": "developer",
                "task": "T-0001",
                "attempt": index + 1,
                "state": "failed",
                "profile": "standard",
            },
        )


def test_a_review_failed_claim_is_adopted_for_its_idle_lane(cli, project: Path) -> None:
    """The measured defect: the claim held the work and no wave ever dispatched it."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _review_failed_claim(root)
    plan = lanes.adopted_plan(root)
    assert [(item.instance, item.task, item.attempt) for item in plan] == [
        ("Developer-1", "T-0001", 2)
    ]


def test_the_dry_run_reports_the_adopted_claim(cli, project: Path, capsys) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _review_failed_claim(root)
    capsys.readouterr()
    assert cli("--project", project, "swarm", "run", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "T-0001 attempt 2/2 profile standard (adopted claim)" in out, out
    assert "nothing runnable" not in out, out


def _stalled_claim(root: Path, runs: int = 2) -> None:
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0].update(status="doing", claimed_by="Developer-1")
    for field in ("self_check", "pr", "review_status", "review_fails"):
        tasks[0].pop(field, None)
    engine.write_tasks(path, tasks, "developer")
    for index in range(runs):
        lanes.write_run(
            root,
            {
                "id": f"L-{index + 1:04d}",
                "agent": "Developer-1",
                "role": "developer",
                "task": "T-0001",
                "attempt": index + 1,
                "state": "failed",
                "profile": "standard",
            },
        )


def test_a_stalled_claim_is_restarted_while_an_attempt_remains(cli, project: Path) -> None:
    """T-0089: a doing claim whose lane died was skipped and stayed stalled."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _stalled_claim(root, runs=1)
    assert [(item.instance, item.task, item.attempt) for item in lanes.adopted_plan(root)] == [
        ("Developer-1", "T-0001", 2)
    ]


def test_a_stalled_claim_is_released_once_the_attempts_are_spent(cli, project: Path) -> None:
    """The other outcome of a reconcile: the task goes back as blocked, the claim clears."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _stalled_claim(root, runs=2)
    assert lanes.adopted_plan(root) == []
    assert lanes.reconcile_stalled(root) == ["Developer-1/T-0001"]
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert task["status"] == "blocked"
    assert task["claimed_by"] == ""
    assert "2 lane attempt(s) spent" in task["findings"]
    ledger = (root / "Ledger.jsonl").read_text(encoding="utf-8")
    assert '"action": "task.release"' in ledger or "task.release" in ledger
    assert lanes.reconcile_stalled(root) == []


def test_a_report_only_wake_releases_no_stalled_claim(cli, project: Path) -> None:
    """T-0089: mutate=False is the report path - it must not release or write."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _stalled_claim(root, runs=2)
    ledger = root / "Ledger.jsonl"
    before = ledger.read_text(encoding="utf-8") if ledger.exists() else ""
    engine._foldable_instances(root, keep_required=True, mutate=False)
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert task["status"] == "doing"
    assert task["claimed_by"] == "Developer-1"
    assert (ledger.read_text(encoding="utf-8") if ledger.exists() else "") == before
    assert engine._foldable_instances(root, keep_required=True, mutate=True)
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert task["status"] == "blocked"


def test_a_live_lane_is_never_reconciled(cli, project: Path) -> None:
    """A seat with a running lane keeps its claim: reconcile touches only dead ones."""
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _stalled_claim(root, runs=2)
    run = lanes.load_runs(root)[0]
    run["state"] = "running"
    lanes.write_run(root, run)
    assert lanes.reconcile_stalled(root) == []
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert task["status"] == "doing"
    assert task["claimed_by"] == "Developer-1"


def test_one_round_is_adopted_per_fail(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _review_failed_claim(root, fails=2, runs=1)
    assert [item.attempt for item in lanes.adopted_plan(root)] == [2]


def test_the_attempt_budget_bounds_the_review_rounds(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "alpha")
    _review_failed_claim(root, fails=2, runs=2)
    assert lanes.lane_attempts(root) == 2
    assert lanes.adopted_plan(root) == []


@pytest.mark.slow
def test_swarm_dispatches_a_wave_and_returns_without_waiting(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default is streaming: start the lanes, return, let them run independently.

    A blocking supervisor serialised the whole board behind one process. The async
    pass starts every lane the work justifies and returns at once, so the next wake
    (or the CEO) reconciles; nothing waits on a specific lane.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "a long unit")
    add_task(cli, project, "developer", "a second unit")
    launcher(monkeypatch, fake_lane(tmp_path, body="time.sleep(30)"), "{packet}")
    began = time.monotonic()
    assert cli("--project", project, "swarm", "run") == 0
    elapsed = time.monotonic() - began
    assert elapsed < 15, f"swarm run blocked for {elapsed:.1f}s instead of returning"
    live = [run for run in lanes.load_runs(root) if run["state"] in lanes.LIVE]
    assert len(live) == 2, [run["state"] for run in lanes.load_runs(root)]
    for run in live:
        assert cli("--project", project, "lane", "stop", run["id"], "--reason", "test cleanup") == 0


@pytest.mark.slow
def test_pulse_spawn_is_async_too(cli, project: Path, tmp_path: Path, monkeypatch) -> None:
    """One CEO wake dispatches and returns; it never waits for the lanes it started."""
    root = init(cli, project)
    add_task(cli, project, "developer", "a long unit")
    launcher(monkeypatch, fake_lane(tmp_path, body="time.sleep(30)"), "{packet}")
    began = time.monotonic()
    assert cli("--project", project, "pulse", "--commit", "--spawn") == 0
    elapsed = time.monotonic() - began
    assert elapsed < 15, f"pulse --spawn blocked for {elapsed:.1f}s"
    live = [run for run in lanes.load_runs(root) if run["state"] in lanes.LIVE]
    assert live, [run["state"] for run in lanes.load_runs(root)]
    for run in live:
        assert cli("--project", project, "lane", "stop", run["id"], "--reason", "test cleanup") == 0


def test_group_launches_keeps_one_lane_per_instance_and_prefers_the_retry() -> None:
    retry = lanes.Assignment(
        "Developer-1", "developer", "T-0001", "one", attempt=2, source_run="L-0001"
    )
    adopted = lanes.Assignment("Developer-1", "developer", "T-0001", "one", attempt=1, adopted=True)
    second = lanes.Assignment("Developer-1", "developer", "T-0002", "two")
    third = lanes.Assignment("Developer-1", "developer", "T-0003", "three")
    groups = lanes.group_launches([retry, adopted, second, third])
    assert len(groups) == 1
    assert [item.task for item in groups[0]] == ["T-0001", "T-0002"]
    assert groups[0][0].source_run == "L-0001"


def test_the_lane_table_is_available_as_json_for_a_host_ui(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A host UI renders the engine's reconciliation; it never re-implements it."""
    import json as _json

    init(cli, project)
    add_task(cli, project, "developer", "produce the contract")
    capsys.readouterr()
    assert cli("--project", project, "lane", "list", "--json") in (0, 3)
    assert _json.loads(capsys.readouterr().out) == []

    launcher(monkeypatch, fake_lane(tmp_path, body="print('LANE-RESULT: ok done')\n"))
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--minutes",
            "1",
        )
        == 0
    )
    capsys.readouterr()
    assert cli("--project", project, "lane", "list", "--all", "--json") == 0
    rows = _json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    row = rows[0]
    for field in (
        "id",
        "agent",
        "role",
        "task",
        "state",
        "live",
        "elapsed_seconds",
        "minutes",
        "attempt",
        "attempts",
        "verdict",
        "log",
    ):
        assert field in row, (field, sorted(row))
    assert row["agent"] == "Developer-1"
    assert row["task"] == "T-0001"
    assert row["minutes"] == 1


def test_reap_recycles_the_finished_instances_seat(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finished job retires its instance and lane; the evidence follows the move.

    The slot is released at exit, but the seat (the instance directory) stayed until
    the next prune. `lane reap` now recycles it: move-only to `Runtime/Retired/`,
    and the lane record's packet/log are repointed so `lane logs` still works.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "one unit")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-2", "--task", "T-0001")
        == 0
    )
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0
    assert engine.agent_dir(root, "developer-2").is_dir()

    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["status"] = "done"
    tasks[0]["self_check"] = "passed"
    tasks[0]["review_status"] = "passed"
    engine.write_tasks(path, tasks, "developer")

    assert cli("--project", project, "lane", "reap") == 0

    assert not engine.agent_dir(root, "developer-2").is_dir()
    retired = root / "Runtime" / "Retired" / "Developer-2"
    assert (retired / "Runs" / "L-0001.log").is_file()
    run = lanes.load_runs(root)[0]
    assert str(retired) in run["log"], "the record follows the instance into Retired"
    assert Path(run["log"]).is_file(), "lane logs must still resolve after the move"


def test_reap_keeps_an_instance_that_still_holds_work(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "one unit")
    add_task(cli, project, "developer", "the next unit")
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0
    assert cli("--project", project, "task", "next", "developer-1") == 0

    assert cli("--project", project, "lane", "reap") == 0
    assert engine.agent_dir(root, "developer-1").is_dir(), "a claimed task is not finished"

    assert cli("--project", project, "lane", "reap", "--keep") == 0
    assert engine.agent_dir(root, "developer-1").is_dir()


def test_reap_never_recycles_the_ceo_seat(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CEO is the only voice to the user: a finished lane never folds it (F1)."""
    root = init(cli, project)
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "lane", "start", "--agent", "ceo", "--prompt", "work") == 0
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0

    assert cli("--project", project, "lane", "reap") == 0

    assert engine.agent_dir(root, "ceo").is_dir(), "the CEO seat is never recycled"


def test_reap_keeps_the_last_instance_of_a_gate_role(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One Reviewer is the gate: its own finished lane must not leave the role empty (F2)."""
    root = init(cli, project)
    launcher(monkeypatch, fake_lane(tmp_path), "{packet}")
    assert cli("--project", project, "lane", "start", "--agent", "reviewer-1", "--prompt", "x") == 0
    assert cli("--project", project, "lane", "wait", "L-0001", "--timeout", "30") == 0

    assert cli("--project", project, "lane", "reap") == 0

    assert engine.agent_dir(root, "reviewer-1").is_dir(), "the last gate seat stays staffed"


def test_a_retried_unit_carries_the_failing_check_and_its_scope(cli, project: Path) -> None:
    """A re-dispatched author used to get the task and nothing else.

    The review's findings lived on the record the reviewer wrote, and reached the
    reviewer's next packet; the lane that had to *fix* it never saw them. It now
    opens with the finding and the scope, because an unscoped repair fixes the bug
    plus the two things the agent noticed nearby.
    """
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "ceo", "a task", "--priority", "P1") == 0
    path = layout.task_file(root, "ceo")
    tasks = engine.parse_tasks(path)
    tasks[0]["findings"] = (
        "detects: empty file crashes the parser | pytest -q @a1b2c3d -> 1 failed "
        "| scope: src/parse.py only"
    )
    engine.write_tasks(path, tasks, "ceo")
    packet = lanes.build_packet(
        root,
        [lanes.Assignment("CEO", "ceo", tasks[0]["id"], tasks[0]["title"], attempt=2)],
        "L-0001",
        2,
        2,
        50,
        40,
        "pi",
        "",
        "default",
    )
    assert "## Why this came back: the unit, not the batch" in packet
    assert "1 failed" in packet
    assert "- fix src/parse.py only and nothing else." in packet
    assert lanes.scope_of(tasks[0]["findings"]) == "src/parse.py only"
    assert lanes.scope_of("detects: x | no scope here") == ""


def test_a_dead_lane_s_review_claim_is_released_without_waiting_out_the_lease(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lease protects a slow review from being stolen, not a dead lane's hold.

    L-0002 timed out at minute 25 of a 40-minute standard lease and the deliverable
    stayed blocked for the remaining 15 with no process behind the claim; the queue
    could not be re-dispatched until someone released it by hand.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "ship the contract")
    review_ready(root)
    launcher(monkeypatch, fake_lane(tmp_path))
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "reviewer-1",
            "--review-owner",
            "developer",
            "--task",
            "T-0001",
        )
        == 0
    )
    assert engine.review_claim_state(engine.parse_tasks(engine.task_file(root, "developer"))[0])[0]
    record = runs(root)[0]
    record["deadline"] = time.time() - 1
    lanes.write_run(root, record)
    assert cli("--project", project, "lane", "status", "L-0001") == 0
    assert _wait_until(lambda: not lanes.live_runs(root))
    assert not lanes.live_runs(root)

    released = lanes.release_dead_review_claims(root)

    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert released == ["developer/T-0001"], released
    assert not task.get("review_claim"), task.get("review_claim")
    assert task["status"] == "review", "the deliverable stays where the holder left it"


def test_a_claim_with_no_run_at_all_is_not_released(cli, project: Path) -> None:
    """A claim with no lane yet is a lane about to start, not a dead one."""
    root = init(cli, project)
    add_task(cli, project, "developer", "ship the contract")
    review_ready(root)
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["review_claim"] = "Reviewer-1"
    tasks[0]["review_claim_ts"] = engine.claim_stamp()
    engine.write_tasks(path, tasks, "developer")

    assert lanes.release_dead_review_claims(root) == []
    assert engine.parse_tasks(path)[0]["review_claim"] == "Reviewer-1"


def test_a_lane_that_changes_the_engine_runs_the_branch_s_engine(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lane runs the engine from the base checkout, so a fix to the engine was
    judged by the engine it replaces: a false closed-lane refusal from main's unfixed
    grades.py cost one review lane its entire 25-minute budget.
    """
    root = init(cli, project)
    git = engine.run_git
    assert git(project, "init", "-q", "-b", "main").returncode == 0
    git(project, "config", "user.name", "Developer")
    git(project, "config", "user.email", "developer@nidvue.test")
    (project / "README.md").write_text("base\n", encoding="utf-8")
    (project / "scripts").mkdir(exist_ok=True)
    (project / "scripts" / "teamwork.py").write_text("# engine\n", encoding="utf-8")
    assert git(project, "add", "-A").returncode == 0
    assert git(project, "commit", "-q", "-m", "base").returncode == 0
    add_task(cli, project, "developer", "fix the classifier")
    assert (
        cli(
            "--project",
            project,
            "branch",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--worktree",
        )
        == 0
    )
    tree = engine.task_worktree(root, engine.parse_tasks(engine.task_file(root, "developer"))[0])
    assert tree is not None and Path(tree).is_dir(), tree
    target = Path(tree) / "src" / "teamwork"
    target.mkdir(parents=True, exist_ok=True)
    (target / "grades.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert engine.run_git(Path(tree), "add", "-A").returncode == 0
    assert engine.run_git(Path(tree), "commit", "-q", "-m", "fix the classifier").returncode == 0

    packet = lanes.build_packet(
        root,
        [lanes.Assignment("Developer-1", "developer", "T-0001", "fix the classifier")],
        "L-0001",
        1,
        2,
        25,
        16,
        "pi",
        "",
        "default",
    )

    assert "changes the engine" in packet, packet
    assert str(Path(tree) / "scripts" / "teamwork.py") in packet, packet


def test_a_lane_that_changes_only_docs_runs_the_base_engine(
    cli, project: Path, tmp_path: Path
) -> None:
    """Only a branch that touches the engine switches the CLI; everything else does not."""
    root = init(cli, project)
    add_task(cli, project, "developer", "write the guide")
    packet = lanes.build_packet(
        root,
        [lanes.Assignment("Developer-1", "developer", "T-0001", "write the guide")],
        "L-0001",
        1,
        2,
        25,
        16,
        "pi",
        "",
        "default",
    )

    assert "changes the engine" not in packet, packet


def test_a_lost_lane_that_recorded_no_task_still_releases_its_claim(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A prompt lane holds the claim its whole job was about, and records no task id.

    A Reviewer-2 lane was lost mid-review: the run recorded an empty task, so a
    matcher keyed on the id left the claim held until its 40-minute lease ran out and
    the queue could not be re-dispatched. Found in the wild, not in a test.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "ship the contract")
    review_ready(root)
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["review_claim"] = "Reviewer-1"
    tasks[0]["review_claim_ts"] = engine.claim_stamp()
    engine.write_tasks(path, tasks, "developer")
    lanes.write_run(
        root,
        {
            "id": "L-0001",
            "agent": "Reviewer-1",
            "task": "",
            "state": lanes.LOST,
            "started": engine.claim_stamp(),
        },
    )

    assert lanes.release_dead_review_claims(root) == ["developer/T-0001"]
    assert not engine.parse_tasks(path)[0].get("review_claim")


def test_stale_empty_task_history_does_not_release_a_fresh_claim(cli, project: Path) -> None:
    """A prompt lane from an earlier review must not release a claim taken after it.

    Matching an empty-task run on "no recorded task" alone released a fresh claim
    before its own lane had started, which permits a duplicate review of a live
    deliverable. The run has to have started at or after the claim it releases.
    """
    root = init(cli, project)
    add_task(cli, project, "developer", "ship the contract")
    review_ready(root)
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["review_claim"] = "Reviewer-1"
    tasks[0]["review_claim_ts"] = "2999-01-01T00:00"
    engine.write_tasks(path, tasks, "developer")
    lanes.write_run(
        root,
        {
            "id": "L-0001",
            "agent": "Reviewer-1",
            "task": "",
            "state": lanes.LOST,
            "started": "2020-01-01T00:00:00",
        },
    )

    assert lanes.release_dead_review_claims(root) == []
    assert engine.parse_tasks(path)[0]["review_claim"] == "Reviewer-1"


def test_the_container_packet_carries_the_exact_exec_hint(cli, project: Path) -> None:
    root = init(cli, project)
    add_task(cli, project, "developer", "a container task")
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")
    task = engine.parse_tasks(layout.task_file(root, "developer"))[0]
    packet = lanes.build_packet(
        root,
        [lanes.Assignment("Developer-1", "developer", task["id"], task["title"])],
        "L-0001",
        1,
        2,
        25,
        16,
        "pi",
        "",
        "default",
    )
    expected = (
        f"Sandbox: container {sandbox.container_name(root.name, 'L-0001')}. "
        "Run every repository command through: "
        "teamwork sandbox exec --lane L-0001 -- <command>"
    )
    assert expected in packet


def test_the_local_packet_has_no_exec_hint(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_SANDBOX_MODE", raising=False)
    root = init(cli, project)
    add_task(cli, project, "developer", "a local task")
    task = engine.parse_tasks(layout.task_file(root, "developer"))[0]
    packet = lanes.build_packet(
        root,
        [lanes.Assignment("Developer-1", "developer", task["id"], task["title"])],
        "L-0001",
        1,
        2,
        25,
        16,
        "pi",
        "",
        "default",
    )
    assert "Sandbox: container" not in packet


def test_child_env_drops_the_capability_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_CAPABILITY_SECRET", "cap_fixture")
    monkeypatch.setenv("TEAMWORK_CAPABILITY_KEY", "legacy_fixture")

    env = lanes.child_env(tmp_path, "Developer-1", "L-0001")

    assert "TEAMWORK_CAPABILITY_SECRET" not in env
    assert "TEAMWORK_CAPABILITY_KEY" not in env
    assert env["TEAMWORK_LANE"] == "L-0001"
    assert env["TEAMWORK_AGENT"] == "Developer-1"


def test_terminate_falls_back_to_the_pid_when_the_group_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:

        def missing_group(pid: int, sig: int) -> None:
            raise ProcessLookupError

        monkeypatch.setattr(os, "killpg", missing_group, raising=False)

        assert lanes.terminate(proc.pid) is True
        proc.wait(timeout=5)
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_a_review_lane_runs_from_the_project_root(cli, project: Path) -> None:
    """A worktree cwd makes every team path external to the lane sandbox.

    L-0003 ran with the author's worktree as cwd; the host then refused
    /project/.pi as an external directory and the lane could not read its own
    charter. A review lane only reads and records, so it runs from the project
    root where every team path is inside the workspace.
    """
    root = init(cli, project)
    assert lanes._lane_cwd(root, "Reviewer-1", "T-0001", review_owner="developer") == project
