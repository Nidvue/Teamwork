"""Git plumbing used by the branch/PR/merge flow."""

from __future__ import annotations

import math
import os
import re
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

from .io import write_lf
from .names import slugify

DEFAULT_BASE = "main"
_STDLIB_SUBPROCESS_RUN = subprocess.run


def relative_gitfile(worktree: Path) -> None:
    """Make a worktree's ``.git`` pointer portable across host and container mounts.

    ``git worktree add`` writes an absolute path. A relative ``gitdir:`` resolves
    the same on the host and under a bind mount (the agent container mounts the
    project at ``/project``), so a worktree created inside the container stays
    usable on the host and the reverse. A non-file ``.git`` (the main checkout)
    is left alone.
    """
    gitfile = Path(worktree) / ".git"
    try:
        text = gitfile.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return
    prefix = "gitdir:"
    if not text.startswith(prefix):
        return
    target = Path(text[len(prefix) :].strip())
    resolved_target = target if target.is_absolute() else (gitfile.parent / target).resolve()
    if target.is_absolute():
        rel = os.path.relpath(target, gitfile.parent).replace("\\", "/")
        _rewrite_pointer(gitfile, f"{prefix} {rel}\n")
    registration = resolved_target / "gitdir"
    try:
        recorded = registration.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return
    if Path(recorded).is_absolute():
        back = os.path.relpath(recorded, registration.parent).replace("\\", "/")
        _rewrite_pointer(registration, back + "\n")


def _rewrite_pointer(path: Path, text: str) -> None:
    """Rewrite a git pointer file, including the hidden ``.git`` file on Windows.

    Python's ``open(..., "w")`` is refused on a hidden file on Windows, and git
    marks a worktree's ``.git`` file hidden. Write a sibling and replace it, which
    keeps the content and drops only the cosmetic hidden bit.
    """
    try:
        write_lf(path, text)
        return
    except PermissionError:
        pass
    temporary = path.with_name(path.name + ".teamwork-tmp")
    write_lf(temporary, text)
    os.replace(temporary, path)


GIT_TIMEOUT_SECONDS = 120.0
GIT_TIMEOUT_ENV = "TEAMWORK_GIT_TIMEOUT"
GIT_TIMEOUT_EXIT = 124
_SAFE_GIT_WORD = re.compile(r"[a-z][a-z-]*")
_VALUE_TAKING_OPTIONS = frozenset(
    {"-c", "-C", "-P", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
)


def git_timeout() -> float:
    """The default budget one git call gets, in seconds.

    Read on every call rather than at import: a bad ``TEAMWORK_GIT_TIMEOUT``
    (unparsable, infinite, zero or negative) falls back to :data:`GIT_TIMEOUT_SECONDS`
    instead of failing the command at import time, because the seam is imported
    by every entry point and a typo in a local variable must not make
    ``teamwork`` unrunnable.
    """
    raw = os.environ.get(GIT_TIMEOUT_ENV, "").strip()
    if not raw:
        return GIT_TIMEOUT_SECONDS
    try:
        limit = float(raw)
    except ValueError:
        return GIT_TIMEOUT_SECONDS
    return limit if math.isfinite(limit) and limit > 0 else GIT_TIMEOUT_SECONDS


def _git_verb(argv: tuple[str, ...]) -> str:
    """The subcommand, for the error text - never the arguments.

    A git argument carries the remote URL, and a URL carries credentials
    (``https://<token>@host/repo``); the timeout message is printed and stored
    by the callers, so it names the verb and nothing else. The global options
    that precede the verb are skipped with their values (``-c http.proxy=`` is
    not the verb), and only a plain lowercase word may be echoed.
    """
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in _VALUE_TAKING_OPTIONS:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        return token if _SAFE_GIT_WORD.fullmatch(token) else "command"
    return "command"


def _timeout_failure(
    command: list[str], argv: tuple[str, ...], limit: float, stdout: str, stderr: str
) -> subprocess.CompletedProcess:
    """The failed ``CompletedProcess`` a timed-out call returns.

    Returning it instead of raising keeps every caller's existing
    ``returncode != 0`` handling intact, and the message is the last line of
    ``stderr`` because the callers report ``stderr.splitlines()[-1]``.
    """
    captured = stderr.strip()
    message = (
        f"git {_git_verb(argv)} timed out after {limit:g}s: the remote did not answer "
        f"(raise the limit with ${GIT_TIMEOUT_ENV} or run_git(timeout=...))"
    )
    reason = f"{captured}\n{message}\n" if captured else f"{message}\n"
    return subprocess.CompletedProcess(command, GIT_TIMEOUT_EXIT, stdout, reason)


LFS_PATTERNS = (
    "*.png",
    "*.jpg",
    "*.jpeg",
    "*.gif",
    "*.webp",
    "*.ico",
    "*.bmp",
    "*.tif",
    "*.tiff",
    "*.psd",
    "*.ai",
    "*.sketch",
    "*.fig",
    "*.mp4",
    "*.mov",
    "*.webm",
    "*.mkv",
    "*.avi",
    "*.mp3",
    "*.wav",
    "*.flac",
    "*.ogg",
    "*.pdf",
    "*.zip",
    "*.tar",
    "*.tar.gz",
    "*.tgz",
    "*.gz",
    "*.bz2",
    "*.7z",
    "*.rar",
    "*.whl",
    "*.so",
    "*.dylib",
    "*.dll",
    "*.a",
    "*.o",
    "*.jar",
    "*.wasm",
    "*.onnx",
    "*.pt",
    "*.pth",
    "*.safetensors",
    "*.ckpt",
    "*.bin",
    "*.gguf",
    "*.parquet",
    "*.arrow",
    "*.feather",
    "*.sqlite",
    "*.db",
    "*.ttf",
    "*.otf",
    "*.woff",
    "*.woff2",
    "*.glb",
    "*.gltf",
    "*.obj",
    "*.fbx",
    "*.blend",
    "*.exr",
    "*.hdr",
    "*.unitypackage",
)


TRUTHY = frozenset({"true", "yes", "1", "on"})
FALSY = frozenset({"false", "no", "0", "off"})


def _signing_boolean(raw: str) -> bool | None:
    """A git-style boolean, or None when the value says nothing usable."""
    value = (raw or "").strip().lower()
    if value in TRUTHY:
        return True
    if value in FALSY:
        return False
    return None


def repo_signs_commits(project) -> bool:
    """Whether the repository itself asks for signed commits (``commit.gpgsign``)."""
    result = run_git(project, "config", "--get", "commit.gpgsign")
    if result.returncode != 0:
        return False
    return _signing_boolean(result.stdout) is True


def sign_args(project, setting: str = "") -> list:
    """The ``-S`` an engine-made commit carries, decided once for every call site.

    The team setting wins when it names a boolean, so a team can sign its own
    records in a repository that does not require it, and can decline in one that
    does. Otherwise the repository decides, which makes an engine commit signed
    exactly when an agent's commit would be. Signing is never forced on: an unset
    setting in a repository with no ``commit.gpgsign`` yields no ``-S``, so the
    gate adds no requirement a project did not already have.
    """
    declared = _signing_boolean(setting)
    if declared is not None:
        return ["-S"] if declared else []
    return ["-S"] if repo_signs_commits(project) else []


def run_git(
    project: Path,
    *argv: str,
    timeout: float | None = None,
    env: dict | None = None,
    stdin_text: str | None = None,
):
    """Run git in ``project`` with a bounded wall clock.

    ``refresh`` (``fetch``/``clone``), ``push`` and every other git call goes
    through here, so this is where a stalled remote or an unanswerable
    credential prompt has to stop: without a bound, one dead remote parks a lane
    forever with no output and nothing to interrupt. ``timeout`` defaults to
    :func:`git_timeout` (``$TEAMWORK_GIT_TIMEOUT``, 120s) and a caller that owns a
    genuinely long operation - a large clone, a slow link - passes a larger one.

    A timed-out call is not an exception: it returns a ``CompletedProcess`` with
    ``returncode == 124`` (the ``timeout(1)`` convention) and the reason on the
    last line of ``stderr``, so the caller reports it exactly as it reports any
    other git refusal.

    The child writes into temporary files rather than into pipes, and the whole
    process group is killed, because ``subprocess.run(..., timeout=...)`` cannot
    bound a call that leaves a helper behind: it kills the direct child only and,
    on Windows, then calls ``communicate()`` again, which waits for every writer
    to close the pipe - ``git fetch`` against a stalled remote leaves
    ``git-remote-http`` holding it, so the call never returns (measured: a 43
    minute hang in CI). A regular file cannot block that way, and
    ``taskkill /T`` / ``killpg`` end the helper too, so a lane is never parked by
    a git call.
    """
    limit = git_timeout() if timeout is None else float(timeout)
    command = ["git", "-C", str(project), *argv]
    with (
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out,
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err,
    ):
        if stdin_text is not None:
            with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as inp:
                inp.write(stdin_text)
                inp.flush()
                inp.seek(0)
                process = _spawn(command, out, err, env, stdin=inp)
                try:
                    process.wait(timeout=limit)
                except subprocess.TimeoutExpired:
                    _kill_tree(process)
                    return _timeout_failure(command, argv, limit, _drain(out), _drain(err))
                return subprocess.CompletedProcess(
                    command, process.returncode, _drain(out), _drain(err)
                )
        process = _spawn(command, out, err, env)
        try:
            process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            return _timeout_failure(command, argv, limit, _drain(out), _drain(err))
        return subprocess.CompletedProcess(command, process.returncode, _drain(out), _drain(err))


def _spawn(command: list[str], out, err, env: dict | None = None, stdin=None) -> subprocess.Popen:
    """Start ``git`` in its own process group, with file output.

    Its own group is what makes the timeout killable as a tree: a git call that
    reaches the network execs a remote helper as a child, and killing the leader
    alone leaves the helper running. ``stdin`` defaults to ``DEVNULL`` so an
    unanswerable credential prompt fails instead of consuming the lane's input; a
    caller that has to feed git a patch passes its own file instead.
    """
    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL if stdin is None else stdin,
        stdout=out,
        stderr=err,
        start_new_session=True,
        env=env,
    )


def _kill_tree(process: subprocess.Popen) -> None:
    """End the leader and everything it started, then reap it.

    POSIX names are looked up dynamically: ``os.killpg``, ``os.getpgid`` and
    ``signal.SIGKILL`` are absent from the Windows stubs, so a direct reference
    fails ``mypy --platform win32`` even behind an ``os.name`` check.
    """
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                check=False,
                timeout=10,
            )
        except subprocess.TimeoutExpired:
            pass
    else:
        killpg = getattr(os, "killpg", None)
        getpgid = getattr(os, "getpgid", None)
        sigkill = getattr(signal, "SIGKILL", None)
        if killpg is not None and getpgid is not None and sigkill is not None:
            try:
                killpg(getpgid(process.pid), sigkill)
            except (ProcessLookupError, PermissionError):
                pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _drain(handle) -> str:
    """Everything the child wrote so far, read from the start."""
    handle.flush()
    handle.seek(0)
    return handle.read()


def patch_id(project: Path, base: str, rev: str) -> str:
    """The stable patch-id of the change ``rev`` carries on top of ``base``.

    The diff is taken from the **merge base** of ``base`` and ``rev``, not from
    ``base`` itself, so it is the branch's own change and nothing else: a branch
    rebased onto a moved base and the same branch before the rebase produce the
    same patch, which is what makes a verdict survive a rebase. A patch-id is
    computed from the diff alone, so it also survives a reword or an amend that
    only moves the commit. Returns "" whenever git cannot answer - no such
    revision, no merge base, an empty diff, a patch-id too old to know
    ``--stable`` - and every caller treats "" as "not the same patch", never as a
    pass.
    """
    fork = run_git(project, "merge-base", base, rev)
    start = fork.stdout.strip() if fork.returncode == 0 else ""
    if not start:
        return ""
    diff = run_git(project, "diff", "--no-color", "--no-ext-diff", start, rev)
    if diff.returncode != 0 or not diff.stdout.strip():
        return ""
    limit = git_timeout()
    command = ["git", "-C", str(project), "patch-id", "--stable"]
    with (
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out,
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err,
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as feed,
    ):
        feed.write(diff.stdout)
        feed.flush()
        feed.seek(0)
        process = _spawn(command, out, err, None, feed)
        try:
            process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            return ""
        if process.returncode != 0:
            return ""
        text = _drain(out).strip()
    return text.split()[0] if text else ""


def ignored_files(project: Path) -> set[str]:
    """Every path git ignores: local state, never repository content.

    `audit` charged `.coverage` - 1.1 MB of local coverage data - to the LFS
    rule, so the operator was told to route a build cache through Git LFS. An
    ignored path is never committed, so LFS cannot apply to it; the batched
    `ls-files` keeps the check to one git call.
    """
    result = run_git(project, "ls-files", "-o", "-i", "--exclude-standard", "-z")
    if result.returncode != 0:
        return set()
    return {path for path in result.stdout.split("\0") if path}


def is_git_repo(project: Path) -> bool:
    r = run_git(project, "rev-parse", "--is-inside-work-tree")
    return r.returncode == 0 and r.stdout.strip() == "true"


def current_branch(project: Path) -> str:
    return run_git(project, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def branch_exists(project: Path, branch: str) -> bool:
    r = run_git(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    return r.returncode == 0


def branch_merged(project: Path, branch: str, base: str = DEFAULT_BASE) -> bool:
    if not branch or not branch_exists(project, branch):
        return False
    r = run_git(project, "branch", "--merged", base)
    return any(line.strip().lstrip("*+ ").strip() == branch for line in r.stdout.splitlines())


def branch_worktree(project: Path, branch: str):
    """The worktree that has ``branch`` checked out, or ``None``."""
    current = ""
    for line in run_git(project, "worktree", "list", "--porcelain").stdout.splitlines():
        if line.startswith("worktree "):
            current = line.split(" ", 1)[1].strip()
        elif line.strip() == f"branch refs/heads/{branch}" and current:
            return Path(current)
    return None


class HooksDirUnresolved(RuntimeError):
    """git could not answer ``rev-parse --git-path hooks`` for this work tree.

    This exception is the *single* hooks-directory contract: it is raised here and
    each caller chooses what a failure means for it. ``hooks.hooks_dir`` (the
    installer) hands the message to ``die``, so the operator sees the same text as
    before; ``harness.hooks_dir`` (a report, which must never abort a listing)
    catches it and returns ``None``. Two divergent implementations of the same
    ``rev-parse`` made the report disagree with the installer about both resolution
    and failure - one function, two policies, is the fix.
    """

    def __init__(self, project: Path, stderr: str) -> None:
        self.project = project
        self.stderr = stderr
        super().__init__(f"cannot resolve the git hooks directory for {project}: {stderr}")


def hooks_dir(project: Path) -> Path:
    """``<git-dir>/hooks``, resolved, so a linked worktree finds the shared one.

    ``git rev-parse --git-path hooks`` prints a path relative to ``project``; it is
    resolved here because inside a worktree the answer is the *common* git
    directory, which is not under ``project`` at all. Raises
    :class:`HooksDirUnresolved` when git cannot answer - the callers decide whether
    that is fatal (installer) or a reported absence (harness).
    """
    result = run_git(project, "rev-parse", "--git-path", "hooks")
    if result.returncode != 0 or not result.stdout.strip():
        raise HooksDirUnresolved(project, result.stderr.strip())
    located = Path(result.stdout.strip())
    return (located if located.is_absolute() else project / located).resolve()


def ensure_longpaths(project: Path) -> bool:
    """Turn on ``core.longpaths`` so git can stat a path past MAX_PATH.

    A team worktree is deep by construction
    (``Runtime/Worktrees/<Instance>/<T-id>/...``), and on Windows a path over 260
    characters makes a rebase die with "fatal: failed to stat ...: Filename too
    long" (T-0094). The key is inert off Windows, so it is written unconditionally:
    one repository config, no host branch to get wrong. Returns True when it was
    the write that set it.
    """
    current = run_git(project, "config", "--get", "core.longpaths").stdout.strip()
    if current.lower() == "true":
        return False
    run_git(project, "config", "core.longpaths", "true")
    return True


def ensure_lfs(project: Path, quiet: bool = False) -> dict:
    """Enable Git LFS locally and keep .gitattributes in sync.

    ``installed`` and ``install_error`` are the readable status the caller (and a
    test) can act on: a failed ``git lfs install`` used to be swallowed while the
    probe above warned, which left a repository whose ``.gitattributes`` names LFS
    filters that git has never been told about - every large binary then committed
    as a plain blob, silently.
    """
    result = {"available": False, "installed": False, "install_error": "", "patterns_added": 0}
    probe = subprocess.run(
        ["git", "lfs", "version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=git_timeout(),
    )
    if probe.returncode != 0:
        if not quiet:
            print(
                "teamwork: WARNING git-lfs is not installed; large binaries will be"
                " committed as plain blobs. Install git-lfs for archival."
            )
        return result
    result["available"] = True
    inst = subprocess.run(
        ["git", "-C", str(project), "lfs", "install", "--local"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=git_timeout(),
    )
    result["installed"] = inst.returncode == 0
    if not result["installed"]:
        result["install_error"] = (inst.stderr.strip() or inst.stdout.strip())[:500]
        if not quiet:
            print(
                "teamwork: WARNING `git lfs install --local` failed; large binaries will"
                " be committed as plain blobs. Run it by hand to enable archival"
                f" ({result['install_error'] or 'no output'})."
            )

    path = project / ".gitattributes"
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    have = {line.split()[0] for line in existing if line.strip() and not line.startswith("#")}
    missing = [pat for pat in LFS_PATTERNS if pat not in have]
    if missing:
        lines = list(existing)
        if not any("teamwork: LFS" in line for line in lines):
            lines += ["", "# --- teamwork: Git LFS tracked content ---"]
        lines += [f"{pat} filter=lfs diff=lfs merge=lfs -text" for pat in missing]
        write_lf(path, "\n".join(lines).rstrip() + "\n")
        result["patterns_added"] = len(missing)
    if not quiet:
        print(
            f"teamwork: git-lfs ready (local install={result['installed']}, "
            f"{result['patterns_added']} pattern(s) added to .gitattributes)"
        )
    return result


BINARY_SNIFF_BYTES = 8192


def is_binary_content(path: Path) -> bool:
    """True when the file's CONTENT is binary, the way git decides it.

    The LFS threshold is a binary threshold (Architecture 11.10): a text record
    that grows past it is still a document, so the gates must not refuse it. The
    test reads the bytes, never the name, because a name can be defeated - a
    real binary renamed ``.md`` is still a binary, and a genuine binary dropped
    into ``docs/Team/`` is still a binary. Git makes the same call from the
    bytes (``git diff --numstat`` prints ``-  -`` for a binary), so this is the
    model the repository already trusts.

    Only the head is read (``BINARY_SNIFF_BYTES``); ``is_binary_bytes`` holds the
    decision and takes a head directly, so a caller holding the bytes it is about
    to commit - the staged path - asks the same question without a work-tree file
    to read.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(BINARY_SNIFF_BYTES)
    except OSError:
        return False
    return is_binary_bytes(head)


def is_binary_bytes(head: bytes) -> bool:
    """True when this content HEAD is binary, the way git decides it.

    A NUL byte in the first 8 KiB is the discriminator, with one exception: a
    UTF-16 document also contains NUL bytes, so a head that decodes as UTF-16
    into printable text is text and stays exempt.

    The exception is bounded by NUL DENSITY, and it has to be: a UTF-16 file that
    contains NUL bytes at all is a mostly-ASCII document, because a NUL byte IS
    the high half of an ASCII unit - so such a head is at least a quarter NULs.
    (A CJK-only UTF-16 document carries almost no NULs, and it is already text
    above, before this branch is reached.) Without the density bound a single
    leading NUL followed by a run of ``x`` bytes decodes as printable CJK and a
    real 1 MiB blob passes every LFS gate - the gate would be vacuous exactly
    where it matters. `tests/unit/test_audit_evidence_sources.py::
    test_a_large_binary_is_still_an_lfs_candidate` pins that case.
    """
    if not head:
        return False
    nul_ratio = head.count(b"\x00") / len(head)
    if not nul_ratio:
        return False
    if nul_ratio < 0.25:
        return True
    for encoding in ("utf-16-le", "utf-16-be"):
        try:
            candidate = head.decode(encoding)
        except UnicodeDecodeError:
            continue
        if candidate and all(ch.isprintable() or ch in "\n\r\t" for ch in candidate):
            return False
    return True


_GITATTR_CACHE: dict[Path, tuple[int, int, tuple[tuple[str, tuple[str, ...]], ...]]] = {}


def _gitattributes_rules(path: Path) -> tuple[tuple[str, tuple[str, ...]], ...]:
    resolved = path.resolve()
    try:
        st = resolved.stat()
    except OSError:
        _GITATTR_CACHE.pop(resolved, None)
        return ()
    cached = _GITATTR_CACHE.get(resolved)
    if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    parsed: list[tuple[str, tuple[str, ...]]] = []
    try:
        raw_lines = resolved.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ()
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        parsed.append((parts[0], tuple(parts[1:])))
    rules = tuple(parsed)
    _GITATTR_CACHE[resolved] = (st.st_mtime_ns, st.st_size, rules)
    return rules


def _attr_matches(pattern: str, rel: str, name: str) -> bool:
    """Whether a .gitattributes pattern covers this path."""
    norm_rel = rel.replace("\\", "/")
    if pattern.startswith("*."):
        return name.endswith(pattern[1:])
    return bool(Path(norm_rel).match(pattern))


def lfs_tracked(project: Path, rel: str) -> bool:
    """Whether a .gitattributes pattern would route this file into Git LFS.

    The LAST matching line wins, as git reads it: a later ``-filter`` opt-out
    cancels an earlier ``filter=lfs`` pattern. The opt-out matters because
    `.gitattributes` opts the small social-preview PNG and the brand assets OUT
    of LFS, and a check that ignored the opt-out would report them as LFS
    files - and, for a text file, would report a misconfiguration that does not
    exist.
    """
    path = project / ".gitattributes"
    rules = _gitattributes_rules(path)
    if not rules:
        return False
    norm_rel = rel.replace("\\", "/")
    name = Path(norm_rel).name
    tracked = False
    for pattern, attrs in rules:
        if not _attr_matches(pattern, norm_rel, name):
            continue
        if "filter=lfs" in attrs:
            tracked = True
        elif "-filter" in attrs or "-filter=lfs" in attrs or "!filter" in attrs:
            tracked = False
    return tracked


def staged_blob_meta(project: Path, rel: str):
    """``(size, head)`` of the INDEX entry for ``rel``, or ``None`` when it has none.

    The pre-commit gate reads ``git diff --cached --name-only``, which names an
    INDEX path - so the size and the content it must judge are the staged ones.
    A work-tree ``stat()`` answers a different question: a blob staged at 2 MiB
    and truncated to one byte afterwards still commits 2 MiB, and text staged then
    overwritten with binary bytes still commits text. ``:rel`` is git's stage-0
    index spec; a deletion has no entry, which is why the caller may fall back to
    the work tree only when this returns ``None``.
    """
    timeout = git_timeout()
    size = subprocess.run(
        ["git", "-C", str(project), "cat-file", "-s", f":{rel}"],
        capture_output=True,
        timeout=timeout,
    )
    if size.returncode != 0:
        return None
    try:
        length = int(size.stdout.strip())
    except ValueError:
        return None
    if subprocess.run is not _STDLIB_SUBPROCESS_RUN:
        blob = subprocess.run(
            ["git", "-C", str(project), "cat-file", "blob", f":{rel}"],
            capture_output=True,
            timeout=timeout,
        )
        if blob.returncode != 0:
            return None
        return length, blob.stdout[:BINARY_SNIFF_BYTES]
    proc = subprocess.Popen(
        ["git", "-C", str(project), "cat-file", "blob", f":{rel}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=(os.name != "nt"),
    )
    timed_out = False

    def _abort() -> None:
        nonlocal timed_out
        timed_out = True
        _kill_tree(proc)

    timer = threading.Timer(timeout, _abort)
    timer.start()
    try:
        assert proc.stdout is not None
        head = proc.stdout.read(BINARY_SNIFF_BYTES)
    finally:
        timer.cancel()
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
    if timed_out:
        raise subprocess.TimeoutExpired(
            ["git", "-C", str(project), "cat-file", "blob", f":{rel}"],
            timeout,
        )
    if length <= BINARY_SNIFF_BYTES:
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            raise
        if rc != 0:
            return None
    else:
        _kill_tree(proc)
    return length, head


def lfs_text_mismatch(project: Path, rel: str) -> bool:
    """True when a TEXT file is captured by an LFS pattern - a misconfiguration.

    ``.gitattributes`` routes a file into Git LFS BY NAME. A name is not
    evidence, so a text file can be routed into LFS by accident: a record
    written to ``assets/movie.bin`` is a 126-byte POINTER in the tree, and the
    document is gone for every reader without an LFS client. LFS is for
    binaries; a document in LFS is broken.

    The size threshold is not the discriminator here and must not be: a text
    file in LFS is broken at ANY size, so this check is size-independent. It
    asks two questions of the same file - is the content text (the shared
    ``is_binary_content``) and does a pattern capture the name (the shared
    ``lfs_tracked``) - and both answers are reused by the three gates, so the
    gates cannot disagree about which files are misconfigured.

    The WORK-TREE file is the right source here, unlike the commit gate: when the
    ``lfs`` filter is installed, staging a pattern-matched file replaces it with a
    pointer, so the index holds the pointer and only the working copy still holds
    the content whose kind decides whether the capture was a mistake. Reading the
    index here would call every properly LFS-tracked binary a text file.
    """
    if not lfs_tracked(project, rel):
        return False
    return not is_binary_content(project / rel)


def branch_name(instance: str, task_id: str, title: str) -> str:
    who = re.sub(r"[^a-z0-9]+", "-", (instance or "agent").lower()).strip("-")
    return f"{who}/{task_id.lower()}-{slugify(title)}"
