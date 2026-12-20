# CI pipeline - Nidvue Teamwork

Owner: Technical Writer.

Related: [Home](../index.md) · [CLI reference](cli.md) · [Architecture](architecture.md)

The same pipeline runs in GitHub Actions and locally. Each step has a `make`
target; the underlying command is shown so it can be run without `make`.

## One-shot

```console
$ make ci
```

Runs lint, blocking `typecheck`, tests, the engine selftest, the skill-sync
check, build/verify, release consistency, privacy scan, docs build, link check
and the commit-identity audit in order, stopping at the first failure. The
target is `release-check`, and `make ci` is its alias - the same recipe, not a
superset.

## Steps and targets

| Target | Underlying command | What it proves |
|---|---|---|
| `make lint` | `ruff check .` + `ruff format --check .` + `python scripts/check_comments.py` | Style, import order, formatting and the no-comment rule. |
| `make ci-fast` | `python-floor` + `lint` + `typecheck` + `prose` + `test-scope` + `teamwork.py links` + `pytest -q tests/unit/test_docs_contracts.py` (+ `ledger verify` and `audit --no-gates` when a team tree exists) | The single local gate the team preflight runs: lint, mypy, prose, changed-path tests, link health, docs contract and team records. Refuses Python below 3.11. |
| `make typecheck` | `mypy src/teamwork scripts` | Blocking type check in CI and `release-check`. |
| `make test` | `pytest -q` | Unit, integration and acceptance tests. |
| `make build` | `python -m build` | An sdist and a wheel are produced. |
| `make verify` | `python scripts/verify_release.py` | The wheel bundles the skill and installs cleanly. |
| `make release-consistency` | `python scripts/check_release_consistency.py` | Every published fact (a tag, a CHANGELOG section, a version token in a document) agrees with `src/teamwork/version.py`. Offline; the online half runs in `release.yml`. |
| `make privacy` | `python scripts/privacy_scan.py --tree --history --stores --allow .github/privacy-allow.txt` | No personal data, credentials, agent-host configuration or local state in the tree, the index, the history or local team memory stores (`--stores`). The allowlist exempts specific committed values by exact literal, each with a written reason; a credential on the same line is still reported. |
| `make docs` | `python -m mkdocs build --strict` | The docs site builds with no warnings. |
| `make links` | `python scripts/teamwork.py links` | No broken links, bare URLs or missing back-links. |
| `make identity` | `python scripts/teamwork.py identity --audit --strict-authors` | Every team commit is authored and committed by the acting role mailbox in the team identity domain (`--strict-authors`; `TEAMWORK_COMMIT_IDENTITY=role`). |
| `make selftest` | `python scripts/teamwork.py selftest` | The installed engine passes its smoke check. |
| `make clean` | - | Remove build output and caches. |

!!! note "Make wrappers"
    The `Makefile` is a convenience wrapper over these commands. If a target is
    not present in your checkout, run the command in the middle column directly.

## Environment setup

```console
$ python -m venv .venv
$ . .venv/bin/activate            # Windows: .venv\Scripts\activate
$ python -m pip install -e ".[dev]"
$ python -m pip install -r docs/requirements.txt
```

The `dev` extra installs `pytest`, `pytest-cov`, `ruff`, `mypy` and `build`;
`docs/requirements.txt` installs `mkdocs-material`.

## What CI runs

`.github/workflows/ci.yml` runs the jobs below. The first column is the job id in
that file:

```text
scope -> identity -> lint -> committer-guard -> typecheck -> test -> build
      -> privacy -> release-consistency -> docs -> docs-contract -> container
```

`scope` is the classifier the rest hang off. The logic lives in
`scripts/ci_scope.py`; the `scope` job runs it with the event, ref and push range,
and it answers two questions: `code` (did anything that ships change?) and `prose`
(did anything in the documentation set below change?). They are separate because a
prose-only push answers them differently - `code=false`, `prose=true` - and the
jobs they gate must be a different set.

* `lint`, `typecheck`, `test`, `build` and `container` follow `code`. A prose-only
  push skips them: nothing they read changed.
* `privacy`, `docs` and `docs-contract` follow `code || prose`. They still run
  when only documentation changed: a documentation leak is still a leak, `docs`
  runs link checks and the strict site build, and `docs-contract` runs the unit
  tests that read prose.
* A pull request and a manual run execute every job.
* A tag push runs only the consistency gate, `identity` and `committer-guard`,
  because the tagged commit already passed the matrix as a `main` push (none of
  those three jobs is filtered by `scope`, so none can be skipped).

Prose is exactly `scripts/ci_scope.py::prose_paths()`: `docs/`, `assets/`, and
these root files - `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`,
`CODE_OF_CONDUCT.md`, `CITATION.cff`, `LICENSE`, `AGENTS.md`, `mkdocs.yml`. There
is no `*.md` wildcard. The `paths:` list of `docs.yml` is pinned to those globs by
`tests/unit/test_ci_scope.py`, so a path that leaves one list without joining the
other fails a test instead of becoming a hole in a gate.

**`SKILL.md` is not prose.** It ships inside the wheel (`pyproject.toml`,
`[tool.hatch.build.targets.wheel.force-include]`: `"SKILL.md" =
"teamwork/data/SKILL.md"`), so a push touching only `SKILL.md` runs the full
matrix - the wheel content changed and has to be rebuilt and verified. The other
root files are outside both lists for the same kind of reason: `Makefile`,
`pyproject.toml` and `release-exceptions.json` are tooling, `NOTICE` ships in the
packaged skill tarball, and `.gitignore`, `.gitattributes` and `.editorconfig`
configure the build. `NOTICE` beside `LICENSE` is the asymmetry to remember:
`LICENSE` is prose, `NOTICE` is not.

| Job | Matrix | Step |
|---|---|---|
| `scope` | ubuntu | `scripts/ci_scope.py` classifies the changed paths and publishes `code=true/false` and `prose=true/false` |
| `identity` | ubuntu | `teamwork.py identity --audit --strict-authors --range ...` then `--guard-committer --range ...` on every push and pull request, including a prose-only push |
| `lint` | ubuntu | `ruff check .`, then `ruff format --check .`, then `python scripts/check_comments.py` (the no-comment rule) |
| `committer-guard` | ubuntu | `teamwork.py identity --guard-committer --range ...` on every push, naming a forge-stamped committer before it reaches `main` |
| `typecheck` | ubuntu | `mypy src/teamwork scripts` (blocking gate on `code` pushes and PRs) |
| `test` | 19 cells: 4 POSIX (`ubuntu` 3.11/3.12/3.13, `macos` 3.13) + 15 Windows `3.13` shards | `pytest -q`, with the coverage gate on `ubuntu` `3.11` only |
| `build` | ubuntu | `make build` then `make verify` |
| `privacy` | ubuntu | `python scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` (local `make privacy` also passes `--stores`); runs when `code` **or** `prose` is true |
| `release-consistency` | ubuntu | `check_release_consistency.py` offline (`R1`..`R10` framework): `R1`, `R2`, `R6`, `R7`, `R9` and `R10` evaluate; `R3`/`R4`/`R5`/`R8` print `SKIP` until `release.yml` runs online |
| `docs` | ubuntu | link health (`teamwork.py links`), then `mkdocs build --strict`; runs when `code` **or** `prose` is true |
| `docs-contract` | ubuntu | runs `test_acceptance_docs.py`, `test_readme_layout.py`, `test_provider_caps.py`, `test_docs_contracts.py` and `test_skill_contracts.py` when `code` **or** `prose` is true (`make prose` runs in `make ci-fast`) |
| `container` | ubuntu | builds multi-arch OCI layout and local `teamwork-agents`/`teamwork-agent` images, runs digest-pinned `hadolint`, scans OCI tarballs with digest-pinned Trivy (`--exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed`), and exercises compose smoke probes |

`docs.yml` builds and deploys the site to GitHub Pages on `main`; `release.yml`
runs on `v*` tags (checking `R1`..`R10` online) and produces the wheel, sdist,
checksums and SBOM; `ghcr.yml` publishes `ghcr.io/nidvue/teamwork` on `v*` tags;
`ci-audit.yml` runs weekly and on manual dispatch.

### Why 19 cells (4 POSIX + 15 Windows shards)

The POSIX leg runs `ubuntu` 3.11 (full suite plus coverage gate), `ubuntu` 3.12
(unit and acceptance), `ubuntu` 3.13 (full suite), and `macos` 3.13 (unit,
acceptance, `test_portability_flow.py` and `test_p19_controlplane.py`). Because Windows spawns test
subprocesses several times slower than POSIX, the Windows `3.13` leg splits the
suite across 15 path-based shards (`unit-a-c-heavy`, `unit-a-c`, `unit-d-f`,
`unit-g-k`, `unit-l`, `unit-m-o`, `unit-p-preflight`, `unit-p`, `unit-q-r`,
`unit-s-z`, `integration-a-l`, `integration-git-heavy`,
`integration-git-mutants`, `integration-m-z-rest`, `acceptance`) so `test_ci_contracts.py`
verifies every test file belongs to a bounded shard and no single shard hits
the timeout cap.

## Reproduce a CI failure locally

1. Check out the same revision.
2. Run the target for the failing job, for example `make test`.
3. Fix, then re-run `make ci` before opening a PR.

The `test` job runs pytest like `make test`; only the ubuntu 3.11 lane adds the
coverage gate, so a coverage failure names that lane. A difference between local
and CI usually means a missing dependency or a platform-specific path.
