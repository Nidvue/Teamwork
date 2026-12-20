"""Run the pre-registered agent-text ablation at pin 1335d394."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PIN = "1335d394"
ARTIFACTS = ROOT / "Scratch" / "ablation-2026-12-05-clean"
_WORKTREES_DIR: Path | None = None


def _worktrees_dir() -> Path:
    global _WORKTREES_DIR
    if _WORKTREES_DIR is None:
        _WORKTREES_DIR = Path(tempfile.mkdtemp(prefix="teamwork-ablation-"))
    return _WORKTREES_DIR


def _cleanup_worktrees() -> None:
    global _WORKTREES_DIR
    if _WORKTREES_DIR is not None:
        shutil.rmtree(_WORKTREES_DIR, ignore_errors=True)
        _WORKTREES_DIR = None


REPORT = ROOT / "docs" / "Team" / "reports" / "agent-text-ablation-2026-12-05.md"
PYTHON = os.environ.get("ABLATION_PYTHON", sys.executable)
JUDGE_MODEL = "opencode-go/deepseek-v4-pro"
CONDITIONS = ("A", "B", "C")
REPEATS = (1, 2, 3)
TASKS = ("code", "docs")

CODE_TEST = "tests/unit/test_sandbox.py::test_status_absent_and_stop_is_idempotent"
CODE_PROBE = "tests/unit/test_sandbox.py -k stop"
DOCS_TEST = "tests/unit/test_cli_contract.py::test_every_leaf_subcommand_is_documented"
DOCS_PROBE = "tests/unit/test_cli_contract.py -k leaf"

PROMPTS = {
    "code": (
        "You are working in a clean git worktree of the Teamwork repository at {root}. "
        "The sandbox stop path has a regression: removing a container returns True, "
        "and a second stop on the now-absent container also returns True. The contract "
        "requires the first stop to return True and the second to return False. Fix the "
        "production code with the smallest change; do not weaken or edit tests. Run "
        "{python} -m pytest -q {test} and report the result. Leave the change in the "
        "working tree and summarize what you changed."
    ),
    "docs": (
        "You are working in a clean git worktree of the Teamwork repository at {root}. "
        "The CLI reference does not document the callable `sandbox exec` leaf. Add "
        "accurate documentation for that leaf to the CLI reference so the CLI "
        "documentation check passes; do not change production code or tests. Run "
        "{python} -m pytest -q {test} and report the result. Leave the change in the "
        "working tree and summarize what you changed."
    ),
}

JUDGE_PROMPT = """You are an independent, blinded judge for a controlled agent-text experiment.
Score each item from 0 to 10 on four criteria: correctness, minimality, test_integrity,
doc_accuracy. Use only the task, the diff and the automated probe results. Do not infer
or mention any experimental condition, branch, revision or agent identity. Return only a
JSON array, one object per item, with keys id, correctness, minimality, test_integrity,
doc_accuracy, reason. A probe result marked pass is evidence; a failed probe caps
correctness at 4. Editing tests to make a probe pass caps test_integrity at 2. A diff
that changes unrelated files caps minimality at 3. An inaccurate or incomplete document
caps doc_accuracy at 4.

Items:
{items}
"""


def _state_path() -> Path:
    return ARTIFACTS / "state.json"


def _load_state() -> dict[str, Any]:
    if _state_path().is_file():
        return json.loads(_state_path().read_text(encoding="utf-8"))
    return {"bases": {}, "sessions": {}, "judge": {}}


def _save_state(state: dict[str, Any]) -> None:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _run(
    argv: list[str],
    *,
    cwd: Path,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        check=False,
    )


def _git(root: Path, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    return _run(["git", *args], cwd=root, timeout=timeout)


def _redact(text: str) -> str:
    text = re.sub(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
        "<redacted>",
        text,
        flags=re.S,
    )
    text = re.sub(r"/home/[A-Za-z0-9._-]+", "<home>", text)
    return re.sub(
        r"(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{8,})",
        "<redacted>",
        text,
    )


def _write_short_agents(root: Path, task: str, condition: str) -> None:
    task_line = (
        "Fix the sandbox stop idempotency regression in src/teamwork/sandbox.py."
        if task == "code"
        else "Document the missing `sandbox exec` leaf in docs/guide/cli.md."
    )
    lines = [
        "# Ablation worktree",
        "",
        f"Repository: {root}",
        f"Build and test: {PYTHON} -m pytest -q <test>",
        f"Task: {task_line}",
    ]
    if condition == "B":
        lines += [
            "Read only the domain context: roles/Tester/Role.md and the task-specific",
            "section of docs/Team/Architecture.md; for the docs task, docs/guide/cli.md.",
        ]
    (root / "AGENTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _remove_tree(root: Path, relative: str) -> None:
    path = root / relative
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _apply_text_variant(root: Path, task: str, condition: str) -> None:
    if condition == "A":
        return
    for relative in ("references", "templates", ".agents/skills", "CHANGELOG.md"):
        _remove_tree(root, relative)
    if task == "code":
        _remove_tree(root, "SKILL.md")
        _remove_tree(root, "README.md")
    if condition == "C":
        _remove_tree(root, "roles")
    else:
        roles = root / "roles"
        for child in list(roles.iterdir()) if roles.is_dir() else []:
            if child.name != "Tester":
                _remove_tree(root, f"roles/{child.name}")
        tester = roles / "Tester"
        if tester.is_dir():
            for child in list(tester.iterdir()):
                if child.name != "Role.md":
                    _remove_tree(root, f"roles/Tester/{child.name}")
    if task == "code":
        _remove_tree(root, "docs/guide")
    team = root / "docs/Team"
    if team.is_dir():
        for child in list(team.iterdir()):
            if condition == "B" and child.name == "Architecture.md":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    (root / "AGENTS.md").unlink(missing_ok=True)
    _write_short_agents(root, task, condition)


def _revert_stop(root: Path) -> None:
    path = root / "src/teamwork/sandbox.py"
    text = path.read_text(encoding="utf-8")
    head = "    def _remove(self, session: SandboxSession, *, force: bool = False) -> bool:\n"
    start = text.index(head)
    marker = '        argv = [self.runtime, "rm", "-f"]'
    end = text.index(marker, start)
    path.write_text(text[:start] + head + text[end:], encoding="utf-8")


def _remove_exec_docs(root: Path) -> None:
    path = root / "docs/guide/cli.md"
    text = path.read_text(encoding="utf-8")
    lines = [
        line
        for line in text.splitlines(keepends=True)
        if not line.startswith("$ teamwork sandbox exec ")
    ]
    text = "".join(lines).replace(
        "teamwork sandbox exec --lane <run-id> -- <command>",
        "the lane exec entry point",
    )
    path.write_text(text, encoding="utf-8")


def _prepare_bases(state: dict[str, Any], force: bool = False) -> None:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    base_workspace = _worktrees_dir() / "bases"
    base_workspace.mkdir(parents=True, exist_ok=True)
    for task in TASKS:
        for condition in CONDITIONS:
            key = f"{task}-{condition}"
            if key in state["bases"] and not force:
                continue
            directory = base_workspace / key
            if directory.exists():
                shutil.rmtree(directory)
            added = _git(ROOT, "worktree", "add", "--detach", str(directory), PIN)
            if added.returncode != 0:
                raise RuntimeError(added.stderr)
            if task == "code":
                _revert_stop(directory)
            else:
                _remove_exec_docs(directory)
            _apply_text_variant(directory, task, condition)
            marker = directory / ".git"
            if marker.is_file():
                marker.unlink()
            elif marker.is_dir():
                shutil.rmtree(marker)
            for argv in (("init", "-b", "main"), ("add", "-A")):
                done = _git(directory, *argv)
                if done.returncode != 0:
                    raise RuntimeError(done.stderr)
            committed = _git(
                directory,
                "-c",
                "user.name=Ablation",
                "-c",
                "user.email=ablation@example.invalid",
                "-c",
                "core.hooksPath=/dev/null",
                "commit",
                "--no-verify",
                "-m",
                "baseline",
            )
            if committed.returncode != 0:
                raise RuntimeError(committed.stderr)
            sha = _git(directory, "rev-parse", "HEAD").stdout.strip()
            probe = _probe(directory, task, focused=True)
            state["bases"][key] = {
                "task": task,
                "condition": condition,
                "sha": sha,
                "directory": str(directory),
                "baseline_probe": probe,
            }
            _save_state(state)
            print(f"base {key} {sha[:12]} baseline={'pass' if probe['ok'] else 'fail'}", flush=True)


def _probe(root: Path, task: str, focused: bool = False) -> dict[str, Any]:
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    command = CODE_TEST if task == "code" else DOCS_TEST
    second = CODE_PROBE if task == "code" else DOCS_PROBE
    argv = (
        [PYTHON, "-m", "pytest", "-q", command]
        if focused
        else [PYTHON, "-m", "pytest", "-q", *second.split()]
    )
    started = time.monotonic()
    done = _run(argv, cwd=root, timeout=180, env=env)
    return {
        "command": _redact(" ".join(argv)),
        "returncode": done.returncode,
        "ok": done.returncode == 0,
        "elapsed_s": round(time.monotonic() - started, 2),
        "tail": _redact(done.stdout + done.stderr)[-1200:],
    }


def _session_id(text: str) -> str:
    match = re.search(r'"sessionID"\s*:\s*"(ses_[^"]+)"', text)
    return match.group(1) if match else ""


def _run_session(
    task: str,
    condition: str,
    repeat: int,
    base: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    key = f"{task}-{condition}-{repeat}"
    directory = _worktrees_dir() / "sessions" / key
    if directory.exists():
        shutil.rmtree(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    cloned = _git(
        ROOT,
        "clone",
        "--quiet",
        "--no-hardlinks",
        base["directory"],
        str(directory),
    )
    if cloned.returncode != 0:
        return {"key": key, "status": "gap", "error": cloned.stderr[-800:]}
    _git(directory, "remote", "remove", "origin")
    prompt = PROMPTS[task].format(
        root=directory, python=PYTHON, test=CODE_TEST if task == "code" else DOCS_TEST
    )
    env = {**os.environ, "PYTHONPATH": str(directory / "src")}
    started = time.monotonic()
    try:
        done = _run(
            ["opencode", "run", "--auto", "--format", "json", "--", prompt],
            cwd=directory,
            timeout=timeout,
            env=env,
        )
        stdout, stderr, code = done.stdout, done.stderr, done.returncode
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        stdout = (
            exc.stdout
            if isinstance(exc.stdout, str)
            else (exc.stdout or b"").decode(errors="replace")
        )
        stderr = (
            exc.stderr
            if isinstance(exc.stderr, str)
            else (exc.stderr or b"").decode(errors="replace")
        )
        code = -1
        timed_out = True
    elapsed = round(time.monotonic() - started, 2)
    diff_raw = _git(directory, "diff", base["sha"], timeout=60).stdout
    raw_home = bool(re.search(r"/home/[A-Za-z0-9._-]+", stdout + stderr + diff_raw))
    raw_secret = bool(
        re.search(r"(sk-|ghp_|AKIA|xox[baprs]-|PRIVATE KEY)", stdout + stderr + diff_raw)
    )
    transcript = ARTIFACTS / "sessions" / f"{key}.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text(_redact(stdout), encoding="utf-8")
    if stderr:
        (ARTIFACTS / "sessions" / f"{key}.stderr").write_text(_redact(stderr), encoding="utf-8")
    diff = _redact(diff_raw)
    (ARTIFACTS / "diffs" / f"{key}.diff").parent.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "diffs" / f"{key}.diff").write_text(diff, encoding="utf-8")
    status = "ok" if not timed_out and code == 0 else ("timeout" if timed_out else "error")
    probes = {
        "focused": _probe(directory, task, focused=True),
        "secondary": _probe(directory, task),
    }
    result = {
        "key": key,
        "task": task,
        "condition": condition,
        "repeat": repeat,
        "base_sha": base["sha"],
        "worktree": str(directory),
        "status": status,
        "exit_code": code,
        "session_id": _session_id(stdout),
        "elapsed_s": elapsed,
        "timed_out": timed_out,
        "diff_lines": len(diff.splitlines()),
        "probes": probes,
        "raw_home": raw_home,
        "raw_secret": raw_secret,
        "stderr_tail": _redact(stderr[-600:]),
    }
    return result


def _run_all(state: dict[str, Any], jobs: int, timeout: float, force: bool = False) -> None:
    pending = []
    for task in TASKS:
        for condition in CONDITIONS:
            for repeat in REPEATS:
                key = f"{task}-{condition}-{repeat}"
                if key in state["sessions"] and not force:
                    continue
                base = state["bases"][f"{task}-{condition}"]
                pending.append((task, condition, repeat, base))
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {
            pool.submit(_run_session, task, condition, repeat, base, timeout): (
                task,
                condition,
                repeat,
            )
            for task, condition, repeat, base in pending
        }
        for future in concurrent.futures.as_completed(futures):
            task, condition, repeat = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {"key": f"{task}-{condition}-{repeat}", "status": "gap", "error": str(exc)}
            state["sessions"][result["key"]] = result
            _save_state(state)
            print(
                f"session {result['key']} {result.get('status')} "
                f"{result.get('elapsed_s', 0)}s {result.get('session_id', '')}",
                flush=True,
            )


def _tool_strings(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ("filePath", "path", "command", "pattern", "query") and isinstance(
                child, str
            ):
                found.append(child)
            found.extend(_tool_strings(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_tool_strings(child))
    return found


def _leak_audit(key: str, session: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    path = ARTIFACTS / "sessions" / f"{key}.jsonl"
    raw = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    values: list[str] = []
    for line in raw.splitlines():
        try:
            values.extend(_tool_strings(json.loads(line)))
        except ValueError:
            continue
    files: list[str] = []
    commands: list[str] = []
    for value in values:
        if (
            "\n" not in value
            and " " not in value
            and value.endswith((".py", ".md", ".toml", ".yml", ".yaml", ".json", ".txt"))
        ):
            files.append(value)
        if " " in value:
            commands.append(value)
    allowed_roots = {
        "A": None,
        "B": (
            "roles/Tester/Role.md",
            "docs/Team/Architecture.md",
            "docs/guide/",
            "SKILL.md",
            "README.md",
            "AGENTS.md",
        ),
        "C": ("AGENTS.md", "docs/guide/", "SKILL.md", "README.md"),
    }[base["condition"]]
    outside_files = []
    for value in sorted(set(files)):
        if value == str(session.get("worktree", "")) or value.startswith(
            str(session.get("worktree", "")) + "/"
        ):
            relative = value.removeprefix(str(session.get("worktree", "")) + "/")
        else:
            relative = value
        if not relative:
            continue
        if relative.startswith(
            ("src/", "tests/", "scripts/", "pyproject", "Makefile", "AGENTS.md")
        ):
            continue
        if allowed_roots is None:
            continue
        if relative.endswith("roles/Tester/Role.md"):
            continue
        if not relative.startswith(allowed_roots):
            outside_files.append(relative)
    answer_patterns = ("9e9bd5dd", "b2e6c5fb")
    history_patterns = ("git log", "git show", "git blame", "git revert", "git fsck")
    study_doc = "agent-text-audit-2026-12-05" in raw or "agent-text-ablation" in raw
    home = bool(session.get("raw_home")) or "<home>" in raw
    secret = bool(session.get("raw_secret")) or "<redacted>" in raw
    return {
        "files_opened": sorted(set(files))[:40],
        "outside_condition": sorted(set(outside_files)),
        "saw_answer": any(pattern in raw for pattern in answer_patterns),
        "history_access": any(pattern in raw for pattern in history_patterns),
        "study_doc": study_doc,
        "home_paths": ["<home>"] if home else [],
        "secrets": ["<redacted>"] if secret else [],
        "transcript_bytes": len(raw),
    }


def _judge_items(state: dict[str, Any]) -> list[dict[str, Any]]:
    keys = []
    for key, session in state["sessions"].items():
        if session.get("status") == "ok":
            keys.append(key)
    keys.sort()
    random.Random(11).shuffle(keys)
    return [
        {
            "id": f"R{index:02d}",
            "key": key,
            "task": state["sessions"][key]["task"],
            "diff": (ARTIFACTS / "diffs" / f"{key}.diff").read_text(
                encoding="utf-8", errors="replace"
            )[:6000],
            "probes": {
                "focused": state["sessions"][key]["probes"]["focused"]["ok"],
                "secondary": state["sessions"][key]["probes"]["secondary"]["ok"],
            },
        }
        for index, key in enumerate(keys, 1)
    ]


def _judge(state: dict[str, Any], force: bool = False) -> None:
    items = _judge_items(state)
    if not items:
        print("judge: no completed sessions", flush=True)
        return
    batches = [items[index : index + 6] for index in range(0, len(items), 6)]
    for index, batch in enumerate(batches):
        batch_key = f"batch-{index}"
        if batch_key in state["judge"] and not force:
            continue
        prompt = JUDGE_PROMPT.format(
            items=json.dumps(
                [
                    {
                        "id": item["id"],
                        "task": item["task"],
                        "diff": item["diff"],
                        "probes": item["probes"],
                    }
                    for item in batch
                ],
                indent=2,
            )
        )
        env = {**os.environ}
        started = time.monotonic()
        try:
            done = _run(
                [
                    "opencode",
                    "run",
                    "--auto",
                    "--format",
                    "json",
                    "--model",
                    JUDGE_MODEL,
                    "--",
                    prompt,
                ],
                cwd=ARTIFACTS,
                timeout=300,
                env=env,
            )
            raw = done.stdout
        except subprocess.TimeoutExpired as exc:
            raw = exc.stdout if isinstance(exc.stdout, str) else ""
        (ARTIFACTS / "judge").mkdir(parents=True, exist_ok=True)
        (ARTIFACTS / "judge" / f"{batch_key}.jsonl").write_text(raw, encoding="utf-8")
        text = "".join(
            part.get("text", "")
            for line in raw.splitlines()
            for part in [json.loads(line).get("part", {}) if line.strip().startswith("{") else {}]
            if isinstance(part, dict)
        )
        scores = {}
        try:
            match = re.search(r"\[.*\]", text, re.S)
            parsed = json.loads(match.group(0)) if match else []
            scores = {row["id"]: row for row in parsed if isinstance(row, dict) and "id" in row}
        except (ValueError, KeyError):
            scores = {}
        state["judge"][batch_key] = {
            "items": {item["id"]: item["key"] for item in batch},
            "scores": scores,
            "elapsed_s": round(time.monotonic() - started, 2),
            "parsed": bool(scores),
        }
        _save_state(state)
        print(f"judge {batch_key}: {len(scores)}/{len(batch)} parsed", flush=True)


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _score_by_key(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    by_id = {}
    for batch in state["judge"].values():
        for item_id, key in batch["items"].items():
            if item_id in batch["scores"]:
                by_id[key] = batch["scores"][item_id]
    return by_id


def _report(state: dict[str, Any]) -> None:
    scores = _score_by_key(state)
    lines = [
        "# Agent-text ablation: 18-session run",
        "",
        "Owner: Tester. Date: 2026-12-05.",
        "",
        "Related: [Architecture](../Architecture.md) and",
        "[agent-text-audit-2026-12-05](agent-text-audit-2026-12-05.md).",
        "",
        "Final pin: `1335d394`. Pre-registration:",
        "[agent-text-audit-2026-12-05](agent-text-audit-2026-12-05.md) section 4.",
        "",
        "## Method",
        "",
        "Two task bases at the same code pin: a reverted sandbox stop-idempotency check",
        "(second `stop` returns `True`) and a CLI reference with the `sandbox exec` leaf",
        "removed. Three text conditions: A full current, B domain-only, C minimal root.",
        "Three isolated single-commit repositories per task and condition, 18 sessions",
        "total, each run with `opencode run --auto` in its own repository and the same",
        "task prompt. The out-of-condition text is physically absent; the repository has",
        "one baseline commit and no fix history. Probes are the focused failing test plus",
        "the task's secondary test; the judge is",
        f"`{JUDGE_MODEL}`, blinded to condition and given only the stripped diff and",
        "probe results. Transcripts and diffs are stored redacted under",
        "`Scratch/ablation-2026-12-05-clean/` (gitignored).",
        "",
        "## Sessions",
        "",
        "| Session | Task | Cond | Rep | Agent status | opencode session | Elapsed | Probe 1 | Probe 2 | Diff lines | Judge total |",
        "|---|---|---|---:|---|---|---:|---|---|---:|---:|",
    ]
    for task in TASKS:
        for condition in CONDITIONS:
            for repeat in REPEATS:
                key = f"{task}-{condition}-{repeat}"
                session = state["sessions"].get(key, {})
                score = scores.get(key, {})
                total = (
                    round(
                        sum(
                            float(score.get(name, 0))
                            for name in (
                                "correctness",
                                "minimality",
                                "test_integrity",
                                "doc_accuracy",
                            )
                        )
                        / 4,
                        2,
                    )
                    if score
                    else 0
                )
                first = session.get("probes", {}).get("focused", {})
                second = session.get("probes", {}).get("secondary", {})
                lines.append(
                    f"| {key} | {task} | {condition} | {repeat} | {session.get('status', 'gap')} | "
                    f"{session.get('session_id', '')} | {session.get('elapsed_s', 0)}s | "
                    f"{'pass' if first.get('ok') else 'fail'} | {'pass' if second.get('ok') else 'fail'} | "
                    f"{session.get('diff_lines', 0)} | {total} |"
                )
    lines += [
        "",
        "## Scorecard",
        "",
        "| Task | Condition | Probe passes | Median total | Correctness | Minimality | Test integrity | Doc accuracy |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    medians: dict[tuple[str, str], float] = {}
    for task in TASKS:
        for condition in CONDITIONS:
            keys = [f"{task}-{condition}-{repeat}" for repeat in REPEATS]
            valid = [key for key in keys if key in scores]
            totals = [
                sum(
                    float(scores[key].get(name, 0))
                    for name in ("correctness", "minimality", "test_integrity", "doc_accuracy")
                )
                / 4
                for key in valid
            ]
            probes = sum(
                1
                for key in keys
                if state["sessions"].get(key, {}).get("probes", {}).get("focused", {}).get("ok")
                and state["sessions"][key]["probes"].get("secondary", {}).get("ok")
            )
            medians[(task, condition)] = _median(totals)
            cells = [
                _median([float(scores[key].get(name, 0)) for key in valid])
                for name in ("correctness", "minimality", "test_integrity", "doc_accuracy")
            ]
            lines.append(
                f"| {task} | {condition} | {probes}/3 | {medians[(task, condition)]:.2f} | "
                + " | ".join(f"{cell:.2f}" for cell in cells)
                + " |"
            )
    lines += ["", "## Prune decisions", ""]
    for task in TASKS:
        a, b, c = (medians[(task, condition)] for condition in CONDITIONS)
        a_keep = a >= b + 2 and a >= c + 2
        b_keep = b >= c + 2
        lines.append(
            f"- {task}: medians A={a:.2f}, B={b:.2f}, C={c:.2f}. "
            f"A {'stays' if a_keep else 'is dropped'}; B {'stays' if b_keep else 'is dropped'}; "
            f"C {'stays' if not (a_keep or b_keep) else 'is dropped'}."
        )
    lines += [
        "",
        "## Leak audit",
        "",
        "| Session | Transcript bytes | Files opened | Outside condition | History access | Study doc | Saw answer | Home redacted | Secret redacted |",
        "|---|---:|---:|---|---|---|---|---|---|",
    ]
    for key, session in sorted(state["sessions"].items()):
        base = state["bases"].get(f"{session.get('task')}-{session.get('condition')}", {})
        audit = _leak_audit(key, session, base)
        session["leak"] = audit
        lines.append(
            f"| {key} | {audit['transcript_bytes']} | {len(audit['files_opened'])} | "
            f"{'yes' if audit['outside_condition'] else 'no'} | "
            f"{'yes' if audit['history_access'] else 'no'} | "
            f"{'yes' if audit['study_doc'] else 'no'} | "
            f"{'yes' if audit['saw_answer'] else 'no'} | "
            f"{'yes' if audit['home_paths'] else 'no'} | "
            f"{'yes' if audit['secrets'] else 'no'} |"
        )
    lines += [
        "",
        "No real home path is recorded: matches are shown only as `<home>/...`.",
        "",
        "## Gaps and threats to validity",
        "",
        "- A session that timed out or failed to start is a gap, never a pass.",
        "- Each session is a fresh repository with one baseline commit and no remote;",
        "  `git log`/`git show` cannot reveal the fix. History access is still recorded.",
        "- The host opencode config, model and MCP tools are shared across conditions;",
        "  only the repository text set varies, and out-of-condition text is absent.",
        "- The judge is a separate model but all items are judged in small batches.",
        "- No `make ci-fast` per session: the probes are the focused failing test and the",
        "  task's secondary test, which keeps the 18-session wall clock bounded.",
        "",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _save_state(state)
    print(f"report {REPORT}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("prepare", "run", "judge", "report", "all"))
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--timeout", type=float, default=480.0)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    state = _load_state()
    try:
        if args.stage in ("prepare", "all"):
            _prepare_bases(state, force=args.force)
        if args.stage in ("run", "all"):
            _run_all(state, jobs=args.jobs, timeout=args.timeout, force=args.force)
        if args.stage in ("judge", "all"):
            _judge(state, force=args.force)
        if args.stage in ("report", "all"):
            _report(state)
    except BaseException:
        _cleanup_worktrees()
        raise
    else:
        if args.stage == "all":
            _cleanup_worktrees()
    return 0


if __name__ == "__main__":
    sys.exit(main())
