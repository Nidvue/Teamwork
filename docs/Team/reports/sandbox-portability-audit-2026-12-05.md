# Sandbox exec boundary portability audit: Windows

Owner: SecurityAuditor. Date: 2026-12-05.
Related: [this report](#sandbox-exec-boundary-portability-audit-windows).

**Task:** T-0001, security audit of the merged sandbox exec boundary.
**Revision audited:** `ab1b6bbb` (`ab1b6bbbe47a5a39b7173e5261e1828230df97f4`).
**Host:** Windows 11 `10.0.26300`, Python 3.13.17, no `podman`, `docker` or `bwrap` on `PATH`.
**Test record:** `security/sandbox-exec` created by this audit.

## 1. Scope and method

The merged sandbox path and its Windows behaviour:

- `src/teamwork/sandbox.py` - `exec_lock`, `EXEC_ENV_ALLOWLIST`, `validate_exec_env`,
  `build_container_argv`, `build_bwrap_argv`, the mount set, `--user` identity,
  timeout cleanup and the state directory mode.
- `src/teamwork/commands/sandboxcmd.py` - the `sandbox probe|run|exec|status|stop` CLI.
- `src/teamwork/io.py` - the portable exclusive lock.
- `src/teamwork/lanes.py` - `child_env`, the bwrap binds, the container session lifecycle.

Method: static read with `path:line` citations, the project privacy scan, the
security-relevant test suites, and a direct Python probe that builds the plans and
calls the guards on this host. The probe used placeholder values only; no
real credential was read.

Not tested live: this host has no container runtime, so `create`, `exec` against a
real container and `rm -f` cleanup were exercised only through the unit fakes.
Claims that need a live runtime are marked `UNVERIFIED`; none is used as evidence
for a finding.

## 2. Threat model on Windows

The container is the data plane: the host agent process runs outside it and only
commands the agent routes through `teamwork sandbox exec` are jailed
(`lanes.py:1514-1532`). Assets outside the boundary: the Windows user profile and
environment, `C:\Users\<user>\.ssh`, the project root, `.pi`, the Podman machine
VM, other lanes, and the Windows kernel.

Windows specifics that matter to this audit:

- `probe_backends` offers `podman` and `docker` on Windows (`sandbox.py:209-210`);
  `PHASE2_BACKENDS` is `("podman", "docker")` (`sandbox.py:971`).
- Both runtimes execute the container in a Linux VM (Podman machine or the Docker
  Desktop VM); mounts cross that VM boundary.
- `bwrap` is Linux-only (`sandbox.py:229-231`), so its behaviour is out of the live
  Windows path and is reviewed as latent.

## 3. Controls that hold at this revision

| Control | Evidence | Verdict |
|---|---|---|
| Exec environment is fixed-allowlist plus project union | `sandbox.py:975-985`, `1143-1160` | pass |
| Denial runs before the allowlist check; `HOME`, `PATH`, `TEAMWORK_*` and credential-shaped names always fail | `sandbox.py:1130-1140`, `tests/unit/test_sandbox_exec_env.py` 11 passed | pass |
| Values are literal; the host environment is never inherited into `exec` | `sandbox.py:1490-1503`; probe: only `CI` crossed | pass |
| Host `HOME` never enters the sandbox; `HOME=/state/home` | `sandbox.py:319-330`, `1285-1298`; probe plan env keys = `HOME`, `PATH`, `TEAMWORK_SANDBOX`, `TMPDIR` | pass |
| Only the worktree and the lane state are mounted; root is read-only | `sandbox.py:382-393`, `1381-1387`; probe mounts = `/workspace`, `/state` only | pass |
| Hardening flags: `--cap-drop=ALL`, `--security-opt=no-new-privileges`, `--network=none`, `--pids-limit`, `--memory`, `--cpus`, `--ulimit nofile` | `sandbox.py:1354-1390` | pass |
| The state path must be `<team>/Runtime/Lanes/<lane>/state` and the worktree must sit under `Runtime/Worktrees` | `sandbox.py:1264-1282` | pass |
| The exec lock file is beside, not inside, the state mount | `sandbox.py:1163-1167`; `tests/unit/test_sandbox_exec_timeout.py:123-141` (fails on Windows, see W-1) | pass on POSIX |
| A timeout force-removes the container, then re-inspects and reports `container-stopped` or raises | `sandbox.py:1506-1519`, `1535-1553`; the timeout file is 8 passed, 1 failed, the failure being the lock test (W-1) | pass on POSIX |
| The board lock in `io.py` is portable: `O_CREAT|O_EXCL`, permission-error retry, stale steal only when owner is dead | `io.py:124-178` | pass |

## 4. Executed checks

### 4.1 Privacy scan

```text
$ python scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt
privacy_scan: PASS - 0 finding(s) in tree, history; allow=.github/privacy-allow.txt refs=37 scope=all+reflog
```

### 4.2 Security-relevant suites on this host

```text
$ python -m pytest tests/unit/test_sandbox_exec_env.py tests/unit/test_sandbox_env_allowlist.py \
    tests/unit/test_sandbox_exec_timeout.py tests/unit/test_sandbox_cli.py -q
10 failed, 38 passed, 1 skipped
```

All 10 failures carry the same traceback, `ModuleNotFoundError: No module named
'fcntl'` at `sandbox.py:1177` (counted: 10 matching tracebacks). Finding W-1.

The skipped test writes a `#!/bin/sh` fake runtime, which Windows cannot execute.

### 4.3 Wider sandbox suite on this host

```text
$ python -m pytest tests/unit/test_sandbox*.py tests/acceptance/test_sandbox_contract.py -q
16 failed, 105 passed, 1 skipped
```

| Cause | Count | Class |
|---|---|---|
| `fcntl` missing (`sandbox.py:1177`) | 10 | product defect, W-1 |
| POSIX-only test assertion (`0o700`; `os.getuid` at `test_sandbox.py:436`; `--user` in the docker plan test; `/` path suffix at `test_sandbox.py:657`) | 4 | test portability, owner Tester |
| `#!/bin/sh` fake runtime not executable on Windows | 1 | test portability, owner Tester |
| `os.pathsep` splits a Linux `PATH` (`sandbox.py:438`) | 1 | product defect, W-6 (unreachable) |
| **Total** | **16** | |

No failure indicates host environment, HOME or credential leakage into the plan.

### 4.4 Direct probe

```text
1. docker plan identity flags (platform=win32):
   has --user: False | has --init: True
   env keys: ['HOME', 'PATH', 'TEAMWORK_SANDBOX', 'TMPDIR']
   mounts: ['...tree,target=/workspace', '...state,target=/state']
2. sandbox run allow_env forwards a credential-named host var:
   argv carries: ['DEMO_TOKEN=<redacted>']
   exec path: DENIED -> the name matches a sensitive credential substring
3. _session_env([AWS_SECRET_ACCESS_KEY]): {..., 'AWS_SECRET_ACCESS_KEY': <redacted>}
4. lane_state_dir mode on this host: 0o777
5. exec_lock on this host: raised ModuleNotFoundError -> No module named 'fcntl'
```

## 5. Findings

| ID | Severity | Finding | Owner |
|---|---|---|---|
| W-1 | **Medium** | `teamwork sandbox exec` raises `ModuleNotFoundError` on Windows because the lock is `fcntl`-only; the exec boundary has no exclusive lock and no working CLI on this platform. | Developer |
| W-2 | Low | `sandbox run --allow-env NAME` forwards a credential-named host variable into the container environment and the host argv; the exec path denies the same name. | Developer |
| W-3 | Low | `_session_env(allowlist)` copies any named host variable, including credentials, with no denial layer. Latent: no CLI path passes an allowlist to `create` today. | Developer |
| W-4 | Low | `lane_state_dir` and `exec_lock` set mode `0700`/`0600`, which Windows does not apply: the probe reads `0o777`. | Developer |
| W-5 | Low | Docker on Windows omits `--user` because `os.getuid` is absent, so the container runs as the image default user. | Developer |
| W-6 | Info | `_bwrap_path` splits a POSIX `PATH` with the host `os.pathsep`; on Windows it joins with `;`. bwrap is Linux-only, so the path is unreachable. | Developer |
| W-7 | Low | `child_env` strips four `TEAMWORK_*` secrets but leaves `TEAMWORK_CAPABILITY_SECRET`, the HMAC key that signs and verifies capability tokens, in every lane process. | Developer |

No high or critical finding is open. W-1 is a P1 fix task, not a P0.

### 5.1 W-1: no exec lock on Windows

`sandbox.py:1177` imports `fcntl` unconditionally inside `exec_lock`:

```python
lock_module: Any = importlib.import_module("fcntl")
```

`fcntl` does not exist on Windows, and `ModuleNotFoundError` is not caught by
`cmd_lane_exec`'s handler (`sandboxcmd.py:336-339`), so every `sandbox exec`
prints a traceback and exits 1.

Command and observed result:

```text
$ python -m pytest tests/unit/test_sandbox_cli.py::test_sandbox_exec_holds_the_host_lock -q
ModuleNotFoundError: No module named 'fcntl'
```

Impact: in `SandboxMode=container`, `_create_lane_sandbox` still starts a
container (`lanes.py:1514-1518`) and the lane packet tells the agent to run every
repository command through `teamwork sandbox exec` (`lanes.py:918-931`). On
Windows that command cannot run, so the lane either blocks or falls back to
executing the command on the host, outside the jail the packet describes. There is
also no exclusivity guarantee: the lock is not merely non-exclusive, it does not
exist.

Fix: use a portable exclusive lock. `io.lock` already implements one with
`O_CREAT|O_EXCL`, permission-error retry and a stale-owner check; reuse the same
mechanism, or `msvcrt.locking` on Windows. Also fail typed before a container is
created when the host cannot lock, so a lane never starts with an exec boundary it
cannot use.

Remediation in flight: developer T-0002 (`bf693485`, PR P-0003, in review) adds an
`msvcrt` lock path and fixes W-6; it is not merged at this revision, so W-1 is open
against `ab1b6bbb`.

### 5.2 W-2: `sandbox run --allow-env` has no sensitive-name denial

`_container_env` (`sandbox.py:319-330`) copies every allowlisted name from the
host without asking `_exec_env_denial` (`sandbox.py:1130-1140`). The probe
forwarded the credential-named `DEMO_TOKEN` into the argv while
`validate_exec_env` denied the same name for `exec`:

```text
$ teamwork sandbox run --allow-env DEMO_TOKEN --dry-run -- true
... -e DEMO_TOKEN=<redacted>
exec path: DENIED -> the name matches a sensitive credential substring
```

Impact: an operator, or a wrapper script, can place a host token in the container
environment and in the host process command line. The value is visible to
same-user processes for the life of the run (`/proc/<pid>/cmdline` on Linux, the
process command line on Windows). The flag is explicit and documented, so this is
hardening rather than a bypass; the asymmetry with `exec` is the defect.

Fix: run the same `_exec_env_denial` over `allow_env` inside `_container_env`, so
one policy governs both `run` and `exec`.

### 5.3 W-3: create-time environment has no denial layer

`_session_env` (`sandbox.py:1285-1298`) reads `os.environ[name]` for every name in
`env_allowlist` and returns it. There is no `_exec_env_denial` call. The probe:

```text
_session_env(["AWS_SECRET_ACCESS_KEY"]) -> {..., 'AWS_SECRET_ACCESS_KEY': <redacted>}
```

Impact: latent. `_create_lane_sandbox` calls `backend.create(...)` without
`env_allowlist` (`lanes.py:1358-1363`), and no CLI verb exposes it, so the path is
reachable only from a direct Python caller. A future caller mirroring
`SandboxExecEnvAllowlist` into `create` would forward credentials.

Fix: apply the same denial function in `_session_env`, or drop the parameter until
a caller needs it.

### 5.4 W-4: state and lock permissions do not apply on Windows

`sandbox.py:1260` calls `os.chmod(state, 0o700)` and `sandbox.py:1176` calls
`os.chmod(path.parent, 0o700)`. On Windows `os.chmod` only toggles the read-only
bit; the probe reads `0o777`:

```text
$ python -m pytest tests/unit/test_sandbox.py::test_lane_state_dir_is_private_and_below_the_team -q
AssertionError: assert '0o777' == '0o700'
```

Impact: on a multi-user Windows host, another local account can read lane state
(`/state` holds the exec home and any agent-written files). The exposure is
bounded: the path is under the user profile (`.pi/...`), where the default ACL is
usually user-scoped, and the same omission affects the lock file.

Fix: set an explicit ACL (owner-only) on the state and lane directories on
Windows, or state in the contract that Windows privacy depends on the profile ACL.

### 5.5 W-5: Docker on Windows runs the container as its default user

`_user_flag` returns `[]` when `os.getuid` is absent (`sandbox.py:333-336`), and
`_OciBackend._identity` does the same for Docker (`sandbox.py:1329-1334`). The
probe on `plan_for("docker", ...)` shows `has --user: False`.

Impact: the container process runs as the image's default user, which is `root`
for the default `python:3.12-slim` image. `--cap-drop=ALL`,
`--security-opt=no-new-privileges`, the read-only root and `--network=none` still
apply, and a bind-mounted file is owned by the host user after Docker Desktop maps
it back, so this is not a host privilege escalation. It is a weaker in-container
identity than the Podman `--userns=keep-id` path documents.

Fix: pass a fixed non-root `--user 1000:1000` (or the image's non-root uid) on
hosts without `getuid`, or document the Docker-on-Windows difference.

### 5.6 W-6: `_bwrap_path` uses the host path separator

`sandbox.py:438` splits `PATH` with `os.pathsep` and `455` rejoins with
`os.pathsep`. On Windows that is `;`, so a Linux `PATH` string is treated as one
entry:

```text
$ python -m pytest tests/unit/test_sandbox_backends.py::test_bwrap_uses_the_nixos_toolchain_and_skips_home_paths -q
AssertionError: '/opt/example' not in '/run/current-system/sw/bin;/bin'
```

Impact: none on Windows, because bwrap is Linux-only and `probe_backends` marks it
unavailable off Linux (`sandbox.py:229-231`). It is a portability defect in a
function that is meant to be host-agnostic.

Fix: split and join with `":"` in `_bwrap_path`, since the value is always a
container-side POSIX `PATH`.

### 5.7 W-7: the capability signing key survives into the lane

`child_env` (`lanes.py:439-459`) removes `TEAMWORK_LEDGER_KEY_ENV`,
`TEAMWORK_WEBHOOK_KEY`, `TEAMWORK_POSTGRES_DSN`, `TEAMWORK_REDIS_URL` and the
variable named by `TEAMWORK_LEDGER_KEY_ENV`. It does not remove
`TEAMWORK_CAPABILITY_SECRET`.

That key signs and verifies capability tokens: `teamwork capability issue` mints
a token for arbitrary scopes (`commands/enterprise.py:604-621`) and
`teamwork capability verify` checks one against a required scope with the same
key (`commands/enterprise.py:316-319`, `624-631`).

Impact: every lane child process inherits the HMAC key, so a lane that reads its
own environment can mint a token for any scope and sign one a verifier accepts.
The key belongs to the operator, not to the agent process. The exposure is latent
rather than an immediate escalation because no in-product action is gated by a
capability token at this revision; the defect is the credential being present in
every lane environment, not the absence of a verifier.

Fix: add `TEAMWORK_CAPABILITY_SECRET` to the pop list, as the ledger key already
is.

## 6. Residual risks

- Shared kernel: a runtime or kernel escape defeats every control. Hostile code
  needs a microVM.
- Windows runtimes share one Linux VM. Podman machine and Docker Desktop run all
  lanes in the same VM, so the per-lane container is the only separation between
  lanes inside it.
- Mutable image tag: `DEFAULT_IMAGE` is still `docker.io/library/python:3.12-slim`
  (`sandbox.py:84`). The existing Medium finding in
  `docs/Team/reports/sandbox-phase3-security-2026-12-04.md` remains open and is not
  re-scored here.
- Agent plane: the host agent process is outside the container and holds the host
  environment minus the stripped secrets. The existing High findings in
  `docs/Team/reports/container-isolation-audit-2026-12-05.md` remain open.
- No live container run on this host: mount, network and cleanup behaviour on a
  real Windows Podman machine or Docker Desktop VM is `UNVERIFIED` by this audit.

## 7. Verdict

**Conditional pass on POSIX; the Windows exec boundary fails closed.**

The controls that protect the host from the code inside the jail hold in the
static review and in the executed checks: no host environment or `HOME` crosses,
only the worktree and the lane state are mounted, credential-shaped exec names are
denied before any runtime call, and a timeout removes the container and re-checks
its state. The privacy scan is clean.

On Windows the exec boundary has no exclusive lock at all (W-1) and the CLI ends
in a traceback, so container mode cannot deliver the command isolation its packet
promises on this platform until W-1 is fixed. W-2 through W-7 are hardening items;
none is high or critical.
