#!/usr/bin/env python3
"""Audit GitHub Actions history into a deterministic, classified report."""

import argparse
import base64
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.parse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")

SCHEMA_VERSION = 2

TAXONOMY = (
    "infra-runner",
    "config",
    "dependency-cve",
    "release-drift",
    "identity-bot",
    "identity-committer",
    "privacy",
    "docs-contract",
    "platform",
    "flaky-test",
    "code-defect",
    "unknown",
)

PRECEDENCE = (
    "infra-runner",
    "config",
    "dependency-cve",
    "release-drift",
    "identity-bot",
    "identity-committer",
    "privacy",
    "docs-contract",
    "platform",
    "flaky-test",
    "code-defect",
)

FAIL_CONCLUSIONS = frozenset({"failure", "timed_out", "cancelled"})

SCHEMA_KEYS = (
    "schema_version",
    "generated_at",
    "source",
    "window",
    "months",
    "workflows",
    "jobs",
    "classes",
    "failures",
    "commits",
    "releases",
    "backlog",
)

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
TOKEN_RE = re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")
SUBJECT_RE = re.compile(r"^(?P<kind>[a-zA-Z]+)(?:\((?P<scope>[^)]*)\))?!?:")
TEST_ID_RE = re.compile(r"\b(test_[A-Za-z0-9_]+)\b")

RUNNER_ANNOTATION_RE = re.compile(
    r"(not acquired by Runner of type|no runner matching the specified labels"
    r"|received no communication|runner.*offline)",
    re.IGNORECASE,
)
WORKFLOW_INVALID_RE = re.compile(
    r"(Invalid workflow file|Unrecognized named-value"
    r"|Resource not accessible by integration|Missing required secret)"
)
RELEASE_DRIFT_RE = re.compile(
    r'(release consistency: \d+ problem|AC-2[01]|status (==|!=) "(ok|DRIFT)")'
)
PRIVACY_FINDING_RE = re.compile(
    r"\[(high|critical)/(personal-email|private-domain|secret|token|account-id)\]"
)
PLATFORM_RE = re.compile(
    r"(No module named '(fcntl|pwd|grp|resource)'|UnicodeDecodeError|\[WinError"
    r"|subprocess\.TimeoutExpired)"
)
PLATFORM_TEST_PREFIXES = (
    "test_p20_",
    "test_sandbox",
    "test_encoding",
    "test_git_reads",
    "test_personal_identity",
)
ERROR_LINE_RE = re.compile(r"(AssertionError|^\w*Error:)", re.MULTILINE)

EVIDENCE_PATTERNS = {
    "infra-runner": r"(not acquired by Runner|no runner matching|received no communication|offline)",
    "config": r"(Invalid workflow file|named-value|Resource not accessible|Missing required secret)",
    "dependency-cve": r"(CVE-\d{4}-\d{4,}|Total: \d+ \()",
    "release-drift": r"(release consistency|AC-2[01]|DRIFT)",
    "identity-bot": r"identity is not a role mailbox",
    "identity-committer": r"identity is not a role mailbox",
    "privacy": r"\[(high|critical)/",
    "docs-contract": r"(test_readme_layout|test_prose|test_docs_contract|docs contract)",
    "platform": r"(No module named|UnicodeDecodeError|WinError|TimeoutExpired)",
    "flaky-test": r"(AssertionError|Error:)",
    "code-defect": r"(AssertionError|Error:)",
}

OWNERS = {
    "infra-runner": "release-engineer",
    "config": "release-engineer",
    "dependency-cve": "release-engineer",
    "release-drift": "release-engineer",
    "identity-bot": "developer",
    "identity-committer": "developer",
    "privacy": "release-engineer",
    "docs-contract": "technical-writer",
    "platform": "developer",
    "flaky-test": "tester",
    "code-defect": "developer",
    "unknown": "architect",
}

NEXT_ACTIONS = {
    "infra-runner": "align runner labels or retry policy",
    "config": "repair the workflow file, permission or secret",
    "dependency-cve": "bump the base image or pinned dependency",
    "release-drift": "reconcile the version claim with the tag state",
    "identity-bot": "accept the bot account in the canonical identity set",
    "identity-committer": "fix the commit identity and the guard",
    "privacy": "redact the offending value and fix its source",
    "docs-contract": "restore the prose layout contract",
    "platform": "add a portability seam or fix the test",
    "flaky-test": "isolate the test or its timing",
    "code-defect": "fix the code under test",
    "unknown": "add a signature rule or attach the missing log",
}


def _utc(value):
    if not value:
        return ""
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seconds(value):
    if not value:
        return 0.0
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()


def _redact(text):
    text = EMAIL_RE.sub("<redacted-email>", text)
    return TOKEN_RE.sub("<redacted-token>", text)


def _tail(text):
    data = text.encode("utf-8")[-65536:]
    lines = data.decode("utf-8", "replace").splitlines()[-200:]
    return "\n".join(lines)


def _domain(address):
    if "@" not in address:
        return ""
    return address.rsplit("@", 1)[1].strip().lower()


def _normalise_run(raw):
    return {
        "run_id": int(raw["run_id"]),
        "workflow": raw.get("workflow") or "",
        "event": raw.get("event") or "",
        "branch": raw.get("branch") or "",
        "sha": (raw.get("sha") or "").lower(),
        "created_at": _utc(raw.get("created_at")),
        "conclusion": raw.get("conclusion") or "",
        "attempt": int(raw.get("attempt") or 1),
        "actor": raw.get("actor") or "",
        "pr_number": raw.get("pr_number"),
        "pr_author": raw.get("pr_author"),
    }


def _normalise_job(raw):
    steps = []
    for step in raw.get("steps") or []:
        steps.append(
            {
                "name": step.get("name") or "",
                "number": step.get("number"),
                "conclusion": step.get("conclusion") or "",
            }
        )
    return {
        "run_id": int(raw["run_id"]),
        "job_id": int(raw["job_id"]),
        "name": raw.get("name") or "",
        "conclusion": raw.get("conclusion") or "",
        "started_at": _utc(raw.get("started_at")),
        "completed_at": _utc(raw.get("completed_at")),
        "runner": raw.get("runner"),
        "labels": list(raw.get("labels") or []),
        "steps": steps,
        "annotation": raw.get("annotation") or "",
    }


def _normalise_commit(raw):
    return {
        "sha": (raw.get("sha") or "").lower(),
        "parents": list(raw.get("parents") or []),
        "author_name": raw.get("author_name") or "",
        "author_email": raw.get("author_email") or "",
        "committer_name": raw.get("committer_name") or "",
        "committer_email": raw.get("committer_email") or "",
        "subject": raw.get("subject") or "",
        "committed_at": _utc(raw.get("committed_at")),
    }


def _normalise_ref(raw):
    return {
        "tag": raw.get("tag") or "",
        "tag_sha": (raw.get("tag_sha") or "").lower(),
        "tag_date": _utc(raw.get("tag_date")),
        "version": raw.get("version"),
        "release": raw.get("release"),
        "ghcr": raw.get("ghcr"),
    }


def _fixture_hash(base):
    digest = hashlib.sha256()
    for path in sorted(base.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(base).as_posix().encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _load_dir(path, fetch_logs=True):
    base = Path(path)
    runs_raw = json.loads((base / "runs.json").read_text(encoding="utf-8"))
    commits_path = base / "commits.json"
    refs_path = base / "refs.json"
    commits_raw = (
        json.loads(commits_path.read_text(encoding="utf-8")) if commits_path.exists() else []
    )
    refs_raw = json.loads(refs_path.read_text(encoding="utf-8")) if refs_path.exists() else []

    runs = [_normalise_run(raw) for raw in runs_raw]
    jobs_by_run = {}
    jobs_dir = base / "jobs"
    if jobs_dir.exists():
        for job_path in sorted(jobs_dir.glob("*.json")):
            payload = json.loads(job_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                payload = payload.get("jobs", [])
            jobs_by_run[int(job_path.stem)] = [_normalise_job(raw) for raw in payload]

    logs: dict[tuple[int, int], str | None] = {}
    log_errors = {}
    for run_id, jobs in jobs_by_run.items():
        for job in jobs:
            key = (run_id, job["job_id"])
            log_path = base / "logs" / str(run_id) / f"{job['job_id']}.txt"
            if not fetch_logs:
                logs[key] = None
                log_errors[key] = NO_LOG_REASON
            elif log_path.exists():
                logs[key] = _tail(log_path.read_text(encoding="utf-8", errors="replace"))
            else:
                logs[key] = None
                log_errors[key] = "log unavailable: fixture log missing"
    return runs, jobs_by_run, logs, log_errors, commits_raw, refs_raw


TRANSIENT_STATUSES = ("http 429", "http 502", "http 503")

RETRY_DELAYS = (0.25, 0.5, 1.0)

GH_TIMEOUT_SECONDS = 60.0


class _TransientError(ValueError):
    pass


def _gh_raw(path, *, paginate=False, slurp=False):
    command = ["gh", "api"]
    if paginate:
        command.append("--paginate")
    if slurp:
        command.append("--slurp")
    command.append(path)
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=GH_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise _TransientError(f"timeout after {GH_TIMEOUT_SECONDS}s") from exc
    if result.returncode != 0:
        message = result.stderr.strip() or "gh api failed"
        lowered = message.lower()
        if "rate limit" in lowered:
            raise _TransientError(f"rate limit exceeded: {message}")
        if any(token in lowered for token in TRANSIENT_STATUSES):
            raise _TransientError(message)
        raise ValueError(message)
    return result.stdout


def _gh_retry(path, *, paginate=False, slurp=False):
    attempt = 0
    while True:
        try:
            return _gh_raw(path, paginate=paginate, slurp=slurp)
        except _TransientError as exc:
            if attempt >= len(RETRY_DELAYS):
                raise ValueError(f"{path}: {exc}") from exc
            time.sleep(RETRY_DELAYS[attempt])
            attempt += 1


def _gh_json(path, *, paginate=False, slurp=False):
    output = _gh_retry(path, paginate=paginate, slurp=slurp)
    return json.loads(output) if output.strip() else None


def _gh_pages(path):
    payload = _gh_json(path, paginate=True, slurp=True) or []
    if isinstance(payload, dict):
        return [payload]
    return list(payload)


def _gh_items(path):
    items = []
    for page in _gh_pages(path):
        if isinstance(page, list):
            items.extend(page)
        elif isinstance(page, dict):
            for value in page.values():
                if isinstance(value, list):
                    items.extend(value)
                    break
    return items


def _gh_log(repo, job_id):
    try:
        text = _gh_retry(f"repos/{repo}/actions/jobs/{job_id}/logs")
    except ValueError as exc:
        return None, f"log unavailable: {exc}"
    if text:
        return _tail(text), ""
    return None, "log unavailable: empty response"


def _gh_commit(raw):
    commit = raw.get("commit") or {}
    author = commit.get("author") or {}
    committer = commit.get("committer") or {}
    return {
        "sha": raw.get("sha") or "",
        "parents": [parent.get("sha") for parent in raw.get("parents") or [] if parent.get("sha")],
        "author_name": author.get("name") or "",
        "author_email": author.get("email") or "",
        "committer_name": committer.get("name") or "",
        "committer_email": committer.get("email") or "",
        "subject": (commit.get("message") or "").splitlines()[0],
        "committed_at": committer.get("date"),
    }


def _validate_repo(repo: str) -> str:
    if not repo or not _REPO_RE.fullmatch(repo):
        raise ValueError("--repo must match OWNER/REPO")
    owner, name = repo.split("/", 1)
    if owner in (".", "..") or name in (".", ".."):
        raise ValueError("--repo must match OWNER/REPO")
    return repo


def _gh_version(repo, tag):
    try:
        encoded = urllib.parse.quote(str(tag), safe="")
        payload = _gh_json(f"repos/{repo}/contents/src/teamwork/version.py?ref={encoded}")
        content = base64.b64decode(payload.get("content") or "").decode("utf-8", "replace")
    except (ValueError, json.JSONDecodeError, AttributeError, KeyError):
        return None
    match = re.search(r'__version__\s*=\s*"([^"]+)"', content)
    return match.group(1) if match else None


NO_LOG_REASON = "log unavailable: --no-logs (log fetch skipped)"


def _load_gh(repo, since, until, fetch_logs=True):
    if not repo:
        raise ValueError("--input gh requires --repo OWNER/REPO")
    _validate_repo(repo)
    since_utc = _utc(since)
    until_utc = _utc(until)
    commits_query = "per_page=100"
    if since_utc:
        commits_query += f"&since={since_utc}"
    if until_utc:
        commits_query += f"&until={until_utc}"
    runs_query = "per_page=100"
    if since_utc and until_utc:
        runs_query += "&created=" + urllib.parse.quote(f"{since_utc}..{until_utc}", safe="")
    elif since_utc:
        runs_query += "&created=" + urllib.parse.quote(f">={since_utc}", safe="")
    elif until_utc:
        runs_query += "&created=" + urllib.parse.quote(f"<={until_utc}", safe="")
    runs_raw: list[dict[str, Any]] = []
    for page in _gh_pages(f"repos/{repo}/actions/runs?{runs_query}"):
        runs_raw.extend(page.get("workflow_runs") or [])
    runs = []
    for raw in runs_raw:
        pulls = raw.get("pull_requests") or []
        runs.append(
            _normalise_run(
                {
                    "run_id": raw.get("id"),
                    "workflow": raw.get("name"),
                    "event": raw.get("event"),
                    "branch": raw.get("head_branch"),
                    "sha": raw.get("head_sha"),
                    "created_at": raw.get("created_at"),
                    "conclusion": raw.get("conclusion"),
                    "attempt": raw.get("run_attempt"),
                    "actor": (raw.get("actor") or {}).get("login"),
                    "pr_number": pulls[0].get("number") if pulls else None,
                }
            )
        )
    runs = [
        r
        for r in runs
        if (not since_utc or not r["created_at"] or r["created_at"] >= since_utc)
        and (not until_utc or not r["created_at"] or r["created_at"] <= until_utc)
    ]

    def _fetch_jobs(run):
        try:
            jobs_raw = _gh_items(f"repos/{repo}/actions/runs/{run['run_id']}/jobs?per_page=100")
            jobs = [
                _normalise_job(
                    {
                        "run_id": run["run_id"],
                        "job_id": raw.get("id"),
                        "name": raw.get("name"),
                        "conclusion": raw.get("conclusion"),
                        "started_at": raw.get("started_at"),
                        "completed_at": raw.get("completed_at"),
                        "runner": raw.get("runner_name"),
                        "labels": raw.get("labels"),
                        "steps": raw.get("steps"),
                    }
                )
                for raw in jobs_raw
            ]
            return jobs, None
        except ValueError as exc:
            jobs = [
                _normalise_job(
                    {
                        "run_id": run["run_id"],
                        "job_id": 0,
                        "name": "<jobs unavailable>",
                        "conclusion": "failure",
                        "started_at": run["created_at"],
                        "completed_at": None,
                        "runner": None,
                        "labels": [],
                        "steps": [],
                    }
                )
            ]
            return jobs, f"log unavailable: jobs unavailable: {exc}"

    if len(runs) > 1:
        with ThreadPoolExecutor(max_workers=8) as executor:
            job_results = list(executor.map(_fetch_jobs, runs))
    else:
        job_results = [_fetch_jobs(run) for run in runs]

    jobs_by_run = {}
    logs: dict[tuple[int, int], str | None] = {}
    log_errors = {}
    pending_logs = []
    for run, (jobs, error) in zip(runs, job_results, strict=True):
        if error is not None:
            key = (run["run_id"], 0)
            logs[key] = None
            log_errors[key] = error
        jobs_by_run[run["run_id"]] = jobs
        for job in jobs:
            if job["conclusion"] in FAIL_CONCLUSIONS:
                key = (run["run_id"], job["job_id"])
                if key in logs:
                    continue
                if fetch_logs:
                    logs[key] = None
                    log_errors[key] = ""
                    pending_logs.append((key, job["job_id"]))
                else:
                    logs[key] = None
                    log_errors[key] = NO_LOG_REASON

    unique_job_ids = list(dict.fromkeys(job_id for _, job_id in pending_logs))
    if len(runs) > 1 and len(unique_job_ids) > 1:
        with ThreadPoolExecutor(max_workers=8) as executor:
            fetched_logs = list(executor.map(lambda job_id: _gh_log(repo, job_id), unique_job_ids))
    else:
        fetched_logs = [_gh_log(repo, job_id) for job_id in unique_job_ids]
    log_by_job_id = dict(zip(unique_job_ids, fetched_logs, strict=True))
    for key, job_id in pending_logs:
        logs[key], log_errors[key] = log_by_job_id[job_id]

    commits_raw = []
    for page in _gh_pages(f"repos/{repo}/commits?{commits_query}"):
        commits_raw.extend(page)
    commits_raw = [_gh_commit(raw) for raw in commits_raw]

    refs_raw = []
    tags = _gh_items(f"repos/{repo}/tags?per_page=100")
    v_tags = [tag for tag in tags if (tag.get("name") or "").startswith("v")]
    releases_by_tag = {}
    if v_tags:
        try:
            releases_raw = _gh_items(f"repos/{repo}/releases?per_page=100")
        except (ValueError, json.JSONDecodeError):
            releases_raw = []
        for raw_release in releases_raw:
            if isinstance(raw_release, dict) and raw_release.get("tag_name"):
                releases_by_tag[raw_release["tag_name"]] = raw_release

    def _fetch_tag_meta(tag):
        name = tag.get("name") or ""
        sha = ((tag.get("commit") or {}).get("sha") or "").lower()
        try:
            commit = _gh_json(f"repos/{repo}/commits/{sha}")
        except (ValueError, json.JSONDecodeError):
            commit = None
        return commit, _gh_version(repo, name)

    if len(v_tags) > 1:
        with ThreadPoolExecutor(max_workers=8) as executor:
            tag_meta = list(executor.map(_fetch_tag_meta, v_tags))
    else:
        tag_meta = [_fetch_tag_meta(tag) for tag in v_tags]

    for tag, (commit, version) in zip(v_tags, tag_meta, strict=True):
        name = tag.get("name") or ""
        sha = ((tag.get("commit") or {}).get("sha") or "").lower()
        tag_date = ((commit or {}).get("commit") or {}).get("committer", {}).get("date")
        raw_release = releases_by_tag.get(name)
        release = None
        if isinstance(raw_release, dict):
            release = {
                "published_at": raw_release.get("published_at"),
                "draft": bool(raw_release.get("draft")),
                "prerelease": bool(raw_release.get("prerelease")),
                "target_sha": sha,
            }
        ghcr = None
        for run in runs:
            if run["sha"] == sha and re.search(
                r"(?i)(ghcr|container|image|publish)", run["workflow"]
            ):
                ghcr = {
                    "run_id": run["run_id"],
                    "conclusion": run["conclusion"],
                    "image_names": [],
                    "image_digest": None,
                }
                break
        refs_raw.append(
            {
                "tag": name,
                "tag_sha": sha,
                "tag_date": tag_date,
                "version": version,
                "release": release,
                "ghcr": ghcr,
            }
        )
    return runs, jobs_by_run, logs, log_errors, commits_raw, refs_raw


def _test_ids(text):
    return sorted(set(TEST_ID_RE.findall(text or "")))


def _failing_step_names(job):
    return [step["name"] for step in job["steps"] if step["conclusion"] in FAIL_CONCLUSIONS]


def _identity_names(context, state):
    names = []
    commit = state["commits"].get(context["run"]["sha"])
    if commit:
        names.append(commit.get("author_name") or "")
    if context["run"].get("pr_author"):
        names.append(context["run"]["pr_author"])
    return names


def _match_runner(context, state):
    job = context["job"]
    if job["conclusion"] not in {"cancelled", "timed_out"}:
        return False
    if not job["steps"]:
        return True
    return bool(RUNNER_ANNOTATION_RE.search(job.get("annotation") or ""))


def _match_config(context, state):
    if context["run"]["conclusion"] in {"startup_failure", "action_required"}:
        return True
    return bool(WORKFLOW_INVALID_RE.search(context["log"]))


def _match_cve(context, state):
    names = " ".join(_failing_step_names(context["job"]))
    if not re.search(r"(?i)scan", names):
        return False
    return bool(re.search(r"CVE-\d{4}-\d{4,}", context["log"])) and bool(
        re.search(r"Total: \d+ \((HIGH|CRITICAL)", context["log"])
    )


def _match_release(context, state):
    text = context["log"]
    named = bool(re.search(r"(?i)release consistency", context["job"]["name"]))
    test_named = "test_release_consistency" in _test_ids(text)
    return bool((named or test_named) and RELEASE_DRIFT_RE.search(text))


def _match_identity_bot(context, state):
    text = context["log"]
    if re.search(r"identity is not a role mailbox: .*\[bot\]@users\.noreply\.github\.com", text):
        return True
    if "identity is not a role mailbox" not in text:
        return False
    return any((name or "").endswith("[bot]") for name in _identity_names(context, state))


def _match_identity_committer(context, state):
    if re.search(r"(?i)committer guard", context["job"]["name"]):
        return True
    return "identity is not a role mailbox" in context["log"] and not _match_identity_bot(
        context, state
    )


def _match_privacy(context, state):
    names = " ".join(_failing_step_names(context["job"]))
    if not re.search(r"(?i)privacy", names):
        return False
    return bool(PRIVACY_FINDING_RE.search(context["log"]))


def _match_docs(context, state):
    if re.search(r"(?i)docs contract", context["job"]["name"]):
        return True
    return any(
        test_id == "test_readme_layout"
        or test_id.startswith("test_prose")
        or test_id.startswith("test_docs_contract")
        for test_id in _test_ids(context["log"])
    )


def _match_platform(context, state):
    if not PLATFORM_RE.search(context["log"]):
        return False
    return any(test_id.startswith(PLATFORM_TEST_PREFIXES) for test_id in _test_ids(context["log"]))


def _match_flaky(context, state):
    run = context["run"]
    job = context["job"]
    if not _test_ids(context["log"]):
        return False
    key = (run["sha"], run["workflow"], job["name"])
    return bool(state["successful"].get(key, set()) - {run["run_id"]})


def _match_code(context, state):
    if not ERROR_LINE_RE.search(context["log"]):
        return False
    for test_id in _test_ids(context["log"]):
        if len(state["runners"].get((context["run"]["sha"], test_id), set())) >= 2:
            return True
    return False


RULES = (
    ("S-RUNNER-NOT-ACQUIRED", "infra-runner", _match_runner),
    ("S-WORKFLOW-INVALID", "config", _match_config),
    ("S-CVE-SCAN", "dependency-cve", _match_cve),
    ("S-RELEASE-DRIFT", "release-drift", _match_release),
    ("S-IDENTITY-BOT", "identity-bot", _match_identity_bot),
    ("S-IDENTITY-COMMITTER", "identity-committer", _match_identity_committer),
    ("S-PRIVACY-FINDING", "privacy", _match_privacy),
    ("S-DOCS-CONTRACT", "docs-contract", _match_docs),
    ("S-PLATFORM", "platform", _match_platform),
    ("S-FLAKY-TEST", "flaky-test", _match_flaky),
    ("S-CODE-DEFECT", "code-defect", _match_code),
)


def _evidence(context, primary):
    if primary == "unknown" and context["unavailable"]:
        return _redact(context["reason"])[:300]
    pattern = EVIDENCE_PATTERNS.get(primary)
    if pattern:
        for line in context["log"].splitlines():
            if re.search(pattern, line, re.IGNORECASE):
                return _redact(line.strip())[:300]
    for line in context["log"].splitlines():
        if line.strip():
            return _redact(line.strip())[:300]
    fallback = context["job"].get("annotation") or context["reason"] or "no step log"
    return _redact(fallback)[:300]


def _classify(context, state):
    matches = [(signature, name) for signature, name, rule in RULES if rule(context, state)]
    if not matches and context["unavailable"]:
        return {
            "class": "unknown",
            "matched": ["unknown"],
            "signature": "S-NONE",
            "evidence": _redact(context["reason"])[:300],
            "confidence": "unknown",
        }
    if not matches:
        return {
            "class": "unknown",
            "matched": ["unknown"],
            "signature": "S-NONE",
            "evidence": _evidence(context, "unknown"),
            "confidence": "unknown",
        }
    primary_signature, primary = matches[0]
    matched = [primary]
    for _, name in matches[1:]:
        if name not in matched:
            matched.append(name)
    confidence = "heuristic" if primary in {"flaky-test", "code-defect"} else "proven"
    return {
        "class": primary,
        "matched": matched,
        "signature": primary_signature,
        "evidence": _evidence(context, primary),
        "confidence": confidence,
    }


def _episodes_for_class(name, records, ordered_runs):
    by_run = defaultdict(list)
    for record in records:
        by_run[record["run_id"]].append(record)
    episodes: list[dict[str, Any]] = []
    current = None
    for run in ordered_runs:
        run_records = by_run.get(run["run_id"])
        if run_records:
            if current is None:
                current = {
                    "class": name,
                    "episode_id": f"{name}#{len(episodes) + 1}",
                    "status": "open",
                    "opened_at": run["created_at"],
                    "opening_run_id": run["run_id"],
                    "opening_sha": run["sha"],
                    "closed_at": None,
                    "closing_run_id": None,
                    "closing_sha": None,
                    "last_failure_at": run["created_at"],
                    "failure_count": len(run_records),
                    "run_count": 1,
                    "duration_hours": None,
                    "reopened_from": None if not episodes else episodes[-1]["episode_id"],
                    "signatures": {record["signature"] for record in run_records},
                    "evidence": [record["evidence"] for record in run_records],
                    "_workflow": run["workflow"],
                    "_order": (run["created_at"], run["run_id"]),
                }
                continue
            current["failure_count"] += len(run_records)
            current["run_count"] += 1
            current["last_failure_at"] = run["created_at"]
            current["signatures"].update(record["signature"] for record in run_records)
            current["evidence"].extend(record["evidence"] for record in run_records)
            current["_order"] = (run["created_at"], run["run_id"])
        elif (
            current is not None
            and run["conclusion"] == "success"
            and run["workflow"] == current["_workflow"]
            and (run["created_at"], run["run_id"]) > current["_order"]
        ):
            current["status"] = "closed"
            current["closed_at"] = run["created_at"]
            current["closing_run_id"] = run["run_id"]
            current["closing_sha"] = run["sha"]
            current["duration_hours"] = round(
                (_seconds(run["created_at"]) - _seconds(current["opened_at"])) / 3600, 1
            )
            episodes.append(current)
            current = None
    if current is not None:
        episodes.append(current)
    for episode in episodes:
        episode["signatures"] = sorted(episode.pop("signatures"))
        episode["evidence"] = episode.pop("evidence")[:3]
        episode.pop("_workflow")
        episode.pop("_order")
    return episodes


def _rate(failed, total):
    return round(failed / total, 4) if total else 0.0


def _median(values):
    ordered = sorted(values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def build_document(
    runs, jobs_by_run, logs, log_errors, commits_raw, refs_raw, source, since, until, now
):
    commits = [_normalise_commit(raw) for raw in commits_raw]
    refs = [_normalise_ref(raw) for raw in refs_raw]

    window_since = _utc(since) if since else ""
    window_until = _utc(until) if until else ""

    selected = []
    for run in runs:
        created = run["created_at"]
        if window_since and created < window_since:
            continue
        if window_until and created > window_until:
            continue
        selected.append(run)
    selected.sort(key=lambda run: (run["created_at"], run["run_id"]))

    if not window_since:
        window_since = min((run["created_at"] for run in selected), default="")
    if not window_until:
        window_until = max((run["created_at"] for run in selected), default="")

    contexts = []
    for run in selected:
        for job in jobs_by_run.get(run["run_id"], []):
            if job["conclusion"] not in FAIL_CONCLUSIONS:
                continue
            key = (run["run_id"], job["job_id"])
            log = logs.get(key)
            contexts.append(
                {
                    "run": run,
                    "job": job,
                    "log": log or "",
                    "unavailable": log is None,
                    "reason": log_errors.get(key, "log unavailable: unknown reason"),
                }
            )

    state = {
        "commits": {commit["sha"]: commit for commit in commits},
        "successful": defaultdict(set),
        "runners": defaultdict(set),
    }
    for run in selected:
        for job in jobs_by_run.get(run["run_id"], []):
            if run["conclusion"] == "success" and job["conclusion"] == "success":
                state["successful"][(run["sha"], run["workflow"], job["name"])].add(run["run_id"])
    for context in contexts:
        if context["job"].get("runner") and not context["unavailable"]:
            for test_id in _test_ids(context["log"]):
                state["runners"][(context["run"]["sha"], test_id)].add(context["job"]["runner"])

    failures = []
    for context in contexts:
        classified = _classify(context, state)
        run = context["run"]
        job = context["job"]
        failures.append(
            {
                "run_id": run["run_id"],
                "job_id": job["job_id"],
                "workflow": run["workflow"],
                "job": job["name"],
                "sha": run["sha"],
                "created_at": run["created_at"],
                "class": classified["class"],
                "matched": classified["matched"],
                "signature": classified["signature"],
                "evidence": classified["evidence"],
                "confidence": classified["confidence"],
            }
        )
    failures.sort(key=lambda item: (item["created_at"], item["run_id"], item["job_id"]))

    failed_run_ids = {failure["run_id"] for failure in failures}
    incomplete_jobs = sum(
        1
        for failure in failures
        if failure["class"] == "unknown" and failure["evidence"].startswith("log unavailable")
    )

    month_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "failed": 0})
    workflow_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "failed": 0})
    job_stats: dict[tuple[str, str], dict[str, int]] = defaultdict(
        lambda: {"executions": 0, "failed": 0}
    )
    for run in selected:
        month_stats[run["created_at"][:7]]["runs"] += 1
        workflow_stats[run["workflow"]]["runs"] += 1
        if run["run_id"] in failed_run_ids:
            month_stats[run["created_at"][:7]]["failed"] += 1
            workflow_stats[run["workflow"]]["failed"] += 1
        for job in jobs_by_run.get(run["run_id"], []):
            job_stats[(run["workflow"], job["name"])]["executions"] += 1
    for failure in failures:
        job_stats[(failure["workflow"], failure["job"])]["failed"] += 1

    months = []
    for month in sorted(month_stats):
        stats = month_stats[month]
        months.append(
            {
                "month": month,
                "runs": stats["runs"],
                "failed": stats["failed"],
                "failure_rate": _rate(stats["failed"], stats["runs"]),
            }
        )
    workflows = []
    for workflow in sorted(workflow_stats):
        stats = workflow_stats[workflow]
        workflows.append(
            {
                "workflow": workflow,
                "runs": stats["runs"],
                "failed": stats["failed"],
                "failure_rate": _rate(stats["failed"], stats["runs"]),
            }
        )
    jobs = []
    for workflow, job_name in sorted(job_stats):
        stats = job_stats[(workflow, job_name)]
        jobs.append(
            {
                "workflow": workflow,
                "job": job_name,
                "executions": stats["executions"],
                "failed": stats["failed"],
                "failure_rate": _rate(stats["failed"], stats["executions"]),
            }
        )

    ordered_runs = sorted(selected, key=lambda run: (run["created_at"], run["run_id"]))

    by_class = defaultdict(list)
    observed = set()
    for failure in failures:
        by_class[failure["class"]].append(failure)
        observed.add(failure["class"])
        observed.update(failure["matched"])

    classes = []
    backlog = []
    episodes = []
    for name in TAXONOMY:
        if name not in observed:
            continue
        records = by_class.get(name, [])
        class_episodes = _episodes_for_class(name, records, ordered_runs)
        episodes.extend(class_episodes)
        closed = [
            _seconds(episode["closed_at"]) - _seconds(episode["opened_at"])
            for episode in class_episodes
            if episode["status"] == "closed"
        ]
        open_failures = sum(
            episode["failure_count"] for episode in class_episodes if episode["status"] == "open"
        )
        weeks = {
            datetime.strptime(record["created_at"], "%Y-%m-%dT%H:%M:%SZ").isocalendar()[:2]
            for record in records
        }
        examples = []
        for record in records:
            if record["run_id"] not in examples:
                examples.append(record["run_id"])
            if len(examples) == 3:
                break
        classes.append(
            {
                "class": name,
                "failures": len(records),
                "runs": len({record["run_id"] for record in records}),
                "first_seen": records[0]["created_at"] if records else None,
                "last_seen": records[-1]["created_at"] if records else None,
                "recurrence_weeks": len(weeks),
                "episodes": len(class_episodes),
                "mttr_seconds": round(sum(closed) / len(closed), 4) if closed else None,
                "examples": examples,
            }
        )
        if open_failures:
            backlog.append(
                {
                    "class": name,
                    "open": open_failures,
                    "owner": OWNERS.get(name, "architect"),
                    "next_action": NEXT_ACTIONS.get(name, "triage the class"),
                }
            )

    backlog.sort(key=lambda item: (-item["open"], item["class"]))

    kind_counts: Counter[tuple[str, str]] = Counter()
    fix_commits = 0
    identity_counts: Counter[tuple[str, str]] = Counter()
    for commit in commits:
        parsed = SUBJECT_RE.match(commit["subject"])
        if parsed and parsed.group("kind").lower() in {"fix", "test", "revert"}:
            kind = parsed.group("kind").lower()
            scope = parsed.group("scope") or ""
            kind_counts[(kind, scope)] += 1
            if kind == "fix":
                fix_commits += 1
        author_domain = _domain(commit["author_email"])
        if author_domain:
            identity_counts[("author", author_domain)] += 1
        committer_domain = _domain(commit["committer_email"])
        if committer_domain:
            identity_counts[("committer", committer_domain)] += 1

    releases = []
    for ref in refs:
        release = ref["release"]
        release_ok = bool(release) and not release.get("draft", False)
        if release and release.get("target_sha") not in (None, "", ref["tag_sha"]):
            release_ok = False
        ghcr = ref["ghcr"]
        ghcr_out = None
        if ghcr:
            ghcr_out = {
                "run_id": ghcr.get("run_id"),
                "conclusion": ghcr.get("conclusion") or "",
                "image_digest": ghcr.get("image_digest"),
            }
        releases.append(
            {
                "tag": ref["tag"],
                "tag_sha": ref["tag_sha"],
                "version": ref["version"],
                "release_ok": release_ok,
                "ghcr": ghcr_out,
            }
        )
    releases.sort(key=lambda item: item["tag"])

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _utc(now) if now else None,
        "source": source,
        "window": {
            "since": window_since or None,
            "until": window_until or None,
            "runs": len(selected),
            "failed_runs": len(failed_run_ids),
            "failed_jobs": len(failures),
            "incomplete_jobs": incomplete_jobs,
        },
        "months": months,
        "workflows": workflows,
        "jobs": jobs,
        "classes": classes,
        "episodes": sorted(
            episodes,
            key=lambda item: (item["class"], item["opened_at"], item["opening_run_id"]),
        ),
        "failures": failures,
        "commits": {
            "total": len(commits),
            "fix_commits": fix_commits,
            "by_kind": [
                {"kind": kind, "scope": scope, "count": count}
                for (kind, scope), count in sorted(kind_counts.items())
            ],
            "identities": [
                {"kind": kind, "domain": domain, "count": count}
                for (kind, domain), count in sorted(identity_counts.items())
            ],
        },
        "releases": releases,
        "backlog": backlog,
    }


def _md_cell(value: object) -> str:
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "<br>").replace("|", "\\|")


def _table(headers, rows):
    lines = [
        "| " + " | ".join(_md_cell(h) for h in headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    lines.extend("| " + " | ".join(_md_cell(cell) for cell in row) + " |" for row in rows)
    return lines


def _section(lines, title, rows):
    lines.append(f"## {title}")
    lines.append("")
    if rows:
        lines.extend(rows)
    else:
        lines.append("none in this window")
    lines.append("")


def render_markdown(document):
    lines = ["# CI reliability history", ""]
    window = document["window"]
    source = document["source"]
    coverage = [
        f"- window: {window['since']} to {window['until']}",
        f"- runs: {window['runs']}",
        f"- failed runs: {window['failed_runs']}",
        f"- failed jobs: {window['failed_jobs']}",
        f"- incomplete jobs: {window['incomplete_jobs']} (UNVERIFIED)",
        f"- tags: {len(document['releases'])}",
        f"- commits: {document['commits']['total']}",
        f"- source: {source['mode']} {source['repository']}",
    ]
    _section(lines, "1. Window and coverage", coverage if window["runs"] else [])
    _section(
        lines,
        "2. Failure rate by month",
        _table(
            ["month", "runs", "failed", "failure rate"],
            [
                [item["month"], item["runs"], item["failed"], f"{item['failure_rate']:.1%}"]
                for item in document["months"]
            ],
        ),
    )
    workflow_rows = _table(
        ["workflow", "runs", "failed", "failure rate"],
        [
            [item["workflow"], item["runs"], item["failed"], f"{item['failure_rate']:.1%}"]
            for item in document["workflows"]
        ],
    )
    job_headers = ["workflow", "job", "executions", "failed", "failure rate"]
    ranked_jobs = sorted(
        document["jobs"],
        key=lambda item: (-item["failed"], item["workflow"], item["job"]),
    )
    top_job_rows = _table(
        job_headers,
        [
            [
                item["workflow"],
                item["job"],
                item["executions"],
                item["failed"],
                f"{item['failure_rate']:.1%}",
            ]
            for item in ranked_jobs[:20]
        ],
    )
    all_job_rows = _table(
        job_headers,
        [
            [
                item["workflow"],
                item["job"],
                item["executions"],
                item["failed"],
                f"{item['failure_rate']:.1%}",
            ]
            for item in document["jobs"]
        ],
    )
    _section(
        lines,
        "3. Failure rate by workflow and job",
        workflow_rows + [""] + top_job_rows + [""] + all_job_rows,
    )
    _section(
        lines,
        "4. Classes",
        _table(
            [
                "class",
                "failures",
                "runs",
                "first seen",
                "last seen",
                "recurrence weeks",
                "examples",
            ],
            [
                [
                    item["class"],
                    item["failures"],
                    item["runs"],
                    item["first_seen"] or "n/a",
                    item["last_seen"] or "n/a",
                    item["recurrence_weeks"],
                    ", ".join(map(str, item["examples"])),
                ]
                for item in document["classes"]
            ],
        ),
    )
    episode_rows = []
    for name in [item["class"] for item in document["classes"]]:
        class_episodes = [episode for episode in document["episodes"] if episode["class"] == name]
        if not class_episodes:
            continue
        closed_hours = [
            episode["duration_hours"] for episode in class_episodes if episode["status"] == "closed"
        ]
        median = _median(closed_hours)
        open_hours = []
        if document["generated_at"] is not None:
            open_hours = sorted(
                (_seconds(document["generated_at"]) - _seconds(episode["opened_at"])) / 3600
                for episode in class_episodes
                if episode["status"] == "open"
            )
            open_hours.reverse()
        episode_rows.append(
            [
                name,
                len(class_episodes),
                f"{sum(1 for item in class_episodes if item['status'] == 'open')} / "
                f"{len(closed_hours)}",
                "n/a" if median is None else f"{median:.1f}",
                "n/a" if not closed_hours else f"{max(closed_hours):.1f}",
                "n/a" if not open_hours else ", ".join(f"{hours:.1f}" for hours in open_hours),
                sum(1 for item in class_episodes if item["reopened_from"] is not None),
                sum(item["failure_count"] for item in class_episodes),
            ]
        )
    _section(
        lines,
        "5. Recurrence and MTTR",
        _table(
            [
                "class",
                "episodes",
                "open / closed",
                "median closed hours",
                "longest closed hours",
                "open age hours",
                "recurrences",
                "failures covered",
            ],
            episode_rows,
        ),
    )
    _section(
        lines,
        "6. Release outcomes",
        _table(
            ["tag", "version", "release", "ghcr conclusion", "image digest"],
            [
                [
                    item["tag"],
                    item["version"],
                    "ok" if item["release_ok"] else "missing",
                    (item["ghcr"] or {}).get("conclusion", "n/a"),
                    (item["ghcr"] or {}).get("image_digest") or "n/a",
                ]
                for item in document["releases"]
            ],
        ),
    )
    _section(
        lines,
        "7. Commit fix history",
        _table(
            ["kind", "scope", "count"],
            [
                [item["kind"], item["scope"], item["count"]]
                for item in document["commits"]["by_kind"]
            ],
        )
        + [""]
        + _table(
            ["identity", "domain", "count"],
            [
                [item["kind"], item["domain"], item["count"]]
                for item in document["commits"]["identities"]
            ],
        ),
    )
    _section(
        lines,
        "8. Backlog",
        _table(
            ["class", "open", "owner", "next action"],
            [
                [item["class"], item["open"], item["owner"], item["next_action"]]
                for item in document["backlog"]
            ],
        ),
    )
    _section(
        lines,
        "9. Gaps",
        _table(
            ["run", "job", "reason"],
            [
                [failure["run_id"], failure["job"], failure["evidence"]]
                for failure in document["failures"]
                if failure["class"] == "unknown"
            ],
        ),
    )
    return "\n".join(lines).rstrip("\n") + "\n"


def _parse_args(argv):
    parser = argparse.ArgumentParser(description="Audit GitHub Actions run history.")
    parser.add_argument("--input", choices=("gh", "dir"), default="gh")
    parser.add_argument("--dir")
    parser.add_argument("--repo", default="Nidvue/Teamwork")
    parser.add_argument("--since")
    parser.add_argument("--until")
    parser.add_argument("--json")
    parser.add_argument("--md")
    parser.add_argument("--now")
    parser.add_argument("--fail-on-unknown", action="store_true")
    parser.add_argument("--no-logs", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        _validate_repo(args.repo)
        if args.input == "dir":
            if not args.dir:
                raise ValueError("--input dir requires --dir")
            runs, jobs, logs, log_errors, commits, refs = _load_dir(
                args.dir, fetch_logs=not args.no_logs
            )
            source = {
                "mode": "dir",
                "repository": args.repo,
                "fixture_sha256": _fixture_hash(Path(args.dir)),
            }
        else:
            runs, jobs, logs, log_errors, commits, refs = _load_gh(
                args.repo, args.since, args.until, fetch_logs=not args.no_logs
            )
            source = {"mode": "gh", "repository": args.repo, "fixture_sha256": None}
        document = build_document(
            runs,
            jobs,
            logs,
            log_errors,
            commits,
            refs,
            source,
            args.since,
            args.until,
            args.now,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"ci_history: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(document, sort_keys=True, indent=2) + "\n"
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")
    if args.md:
        Path(args.md).write_text(render_markdown(document), encoding="utf-8")
    if not args.json and not args.md:
        sys.stdout.write(text)
    if args.fail_on_unknown and any(
        failure["class"] == "unknown" for failure in document["failures"]
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
