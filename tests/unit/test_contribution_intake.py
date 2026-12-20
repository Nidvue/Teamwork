"""Moderated intake and k-anonymous outcomes.

Bundles are built from real git patches so the checks see what a received
contribution sees: a root commit, a two-commit deletion, a Makefile edit and a
personal author. The outcome case names a path where a key hash belongs and must
be refused, and the retirement case proves a second intake is blocked at K.

Owner: developer. Layer: unit. Area: gates.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from teamwork import contribute, contribute_consent, contribute_intake, engine

ROLE = ("Developer", "developer@agents.nidvue.com")
CLEAN_DRAFT = {
    "invariant": "A missing check lets a defect pass silently.",
    "trigger": "a guard is absent",
    "check": "the guard is asserted",
    "preconditions": ["a python runtime"],
    "boundary": {
        "empty": "an empty input returns no rows",
        "duplicate": "a repeated call returns the same rows",
        "concurrent": "two writers keep one owner",
        "failure": "a failed call writes nothing",
    },
    "price": "one assertion and no latency",
    "security": "the boundary fails closed",
    "falsifier": "the guard passes a planted defect",
    "observed_in": {"deployments": 3, "domains": ["web"], "stacks": ["python"]},
    "replaces": "none",
    "synthetic_repro": "a synthetic defect is refused",
    "consent": {
        "deployment": "key-abc123",
        "granted_at": "2026-12-03",
        "policy_version": 1,
    },
}
CLEAN_RECORD = contribute.validate(CLEAN_DRAFT)
MECHANISM = CLEAN_RECORD["mechanism_id"]


def team_root(project: Path) -> Path:
    return project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)


def prepare(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", "ceo,developer-1") == 0
    root = team_root(project)
    (root / "Knowledge.md").write_text("# Knowledge\n\nlocal facts only\n", encoding="utf-8")
    return root


def git_env() -> dict:
    env = dict(os.environ)
    for key in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
    ):
        env.pop(key, None)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    return env


def make_patch(work: Path, steps: list, identity: tuple = ROLE) -> str:
    repo = work / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, env=git_env())
    for index, step in enumerate(steps):
        for relative, content in step.items():
            target = repo / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if content is None:
                target.unlink()
            else:
                target.write_text(content, encoding="utf-8", newline="\n")
        subprocess.run(
            ["git", "-C", str(repo), "add", "-A"], check=True, env=git_env(), capture_output=True
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                f"user.name={identity[0]}",
                "-c",
                f"user.email={identity[1]}",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "--quiet",
                "--no-gpg-sign",
                "-m",
                f"step {index}",
            ],
            check=True,
            env=git_env(),
            capture_output=True,
        )
    done = subprocess.run(
        ["git", "-C", str(repo), "format-patch", "--root", "--stdout"],
        check=True,
        capture_output=True,
        env=git_env(),
    )
    return done.stdout.decode("utf-8").replace("\r\n", "\n")


def _sign_bundle_patch(patch_bytes: bytes, bundle: Path) -> None:
    if shutil.which("ssh-keygen") is None:
        pytest.skip("ssh-keygen is not installed")
    with tempfile.TemporaryDirectory(prefix="tw-intake-key-") as key_dir:
        key_path = Path(key_dir) / "contribution"
        subprocess.run(
            [
                "ssh-keygen",
                "-q",
                "-t",
                "ed25519",
                "-N",
                "",
                "-C",
                "tw-contribution",
                "-f",
                str(key_path),
            ],
            check=True,
            capture_output=True,
        )
        pub_path = Path(str(key_path) + ".pub")
        (bundle / "public_key.pub").write_bytes(pub_path.read_bytes())
        scratch_patch = Path(key_dir) / "contribution.patch"
        scratch_patch.write_bytes(re.sub(rb"\r+\n", b"\n", patch_bytes))
        sig_path = contribute_consent.sign_file(key_path, scratch_patch)
        (bundle / "contribution.patch.sig").write_bytes(sig_path.read_bytes())


def write_manifest(bundle: Path, mechanism: str = MECHANISM, names: tuple | None = None) -> None:
    listed = names or contribute_intake.REQUIRED_BUNDLE_FILES
    manifest = {
        "mechanism_id": mechanism,
        "network": "none",
        "files": {
            name: hashlib.sha256((bundle / name).read_bytes()).hexdigest() for name in listed
        },
    }
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def make_bundle(root: Path, patch: str, mechanism: str = MECHANISM) -> Path:
    bundle = root / "Runtime" / "Contributions" / mechanism
    bundle.mkdir(parents=True)
    record = dict(CLEAN_RECORD)
    record["mechanism_id"] = mechanism
    (bundle / "mechanism.yaml").write_text(contribute.render(record, True), encoding="utf-8")
    patch_bytes = patch.encode("utf-8")
    (bundle / "contribution.patch").write_bytes(patch_bytes)
    _sign_bundle_patch(patch_bytes, bundle)
    key_hash = hashlib.sha256((bundle / "public_key.pub").read_bytes()).hexdigest()
    (bundle / "consent.json").write_text(
        json.dumps({"mechanism_id": mechanism, "deployment_public_key": key_hash}),
        encoding="utf-8",
    )
    write_manifest(bundle, mechanism)
    return bundle


def intake(cli, project: Path, bundle: Path, *extra: str) -> int:
    return cli("--project", project, "contribute", "intake", bundle, *extra)


def intake_row(root: Path, mechanism: str = MECHANISM) -> Path:
    return root / "Runtime" / "Contributions" / "intake" / f"{mechanism}.json"


def assert_no_row(root: Path) -> None:
    assert not intake_row(root).exists()


def test_a_patch_that_deletes_a_test_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [
            {
                "tests/test_x.py": (
                    "def test_keep():\n    assert True\n\n\ndef test_gone():\n    assert True\n"
                )
            },
            {"tests/test_x.py": "def test_keep():\n    assert True\n"},
        ],
    )
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "deletes a test function without a replacement: test_gone" in capsys.readouterr().err
    assert not (root / "Runtime" / "Contributions" / "intake" / f"{MECHANISM}.json").exists()


def test_a_patch_touching_the_makefile_needs_an_authorization(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [
            {"Makefile": "all:\n\t@true\n"},
            {"Makefile": "all:\n\t@true\n# a contributed line\n"},
        ],
    )
    bundle = make_bundle(root, patch)

    assert intake(cli, project, bundle) == 1
    assert "touches a gate surface" in capsys.readouterr().err
    assert not (root / "Runtime" / "Contributions" / "intake" / f"{MECHANISM}.json").exists()

    assert intake(cli, project, bundle, "--authorize", "Owner: release fix") == 0
    record = json.loads(
        (root / "Runtime" / "Contributions" / "intake" / f"{MECHANISM}.json").read_text(
            encoding="utf-8"
        )
    )
    assert record["authorization"] == "Owner: release fix"


def test_a_personal_patch_author_is_refused_by_e8(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [{"src/mechanism_guard.py": "def check():\n    return True\n"}],
        identity=("Operator", "operator@example.com"),
    )
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "E8: the patch author or committer is not a role mailbox" in capsys.readouterr().err
    assert not (root / "Runtime" / "Contributions" / "intake" / f"{MECHANISM}.json").exists()


def test_an_outcome_naming_a_deployment_path_is_refused(cli, project, capsys):
    root = prepare(cli, project)

    code = cli(
        "--project",
        project,
        "contribute",
        "outcome",
        MECHANISM,
        "--result",
        "helped",
        "--deployments",
        "2",
        "--key",
        "/home/operator/deployments/one",
    )

    assert code == 1
    assert "a deployment is named only by its public key hash" in capsys.readouterr().err
    assert not (root / "Runtime" / "Contributions" / "outcomes" / f"{MECHANISM}.json").exists()


def test_a_valid_bundle_writes_an_intake_record(cli, project, tmp_path):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)

    assert intake(cli, project, bundle) == 0

    record = json.loads(
        (root / "Runtime" / "Contributions" / "intake" / f"{MECHANISM}.json").read_text(
            encoding="utf-8"
        )
    )
    assert record["mechanism_id"] == MECHANISM
    assert record["verdict"] == "accepted"


def test_no_effect_at_k_retires_the_mechanism_and_blocks_intake(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    assert intake(cli, project, bundle) == 0

    code = cli(
        "--project",
        project,
        "contribute",
        "outcome",
        MECHANISM,
        "--result",
        "none",
        "--deployments",
        "3",
        "--key",
        "b" * 64,
    )

    assert code == 0
    assert (root / "Runtime" / "Contributions" / "retired" / f"{MECHANISM}.json").is_file()
    assert intake(cli, project, bundle) == 1
    assert "retired and cannot be taken again" in capsys.readouterr().err


def test_a_deleted_file_is_refused_even_without_an_authorization(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/old.py": "x = 1\n"}, {"src/old.py": None}])
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle, "--authorize", "Owner: unrelated")

    assert code == 1
    assert "the patch deletes a file: src/old.py" in capsys.readouterr().err
    assert_no_row(root)


def test_a_patch_with_a_deleted_file_mode_header_is_refused(cli, project, capsys):
    root = prepare(cli, project)
    patch = (
        "From 0123456789abcdef0123456789abcdef01234567 Mon Sep 17 00:00:00 2001\n"
        "From: Developer <developer@agents.nidvue.com>\n"
        "Date: Wed, 3 Dec 2026 12:00:00 +0000\n"
        "Subject: [PATCH] remove old\n\n---\n"
        "diff --git a/src/old.py b/src/old.py\n"
        "deleted file mode 100644\n"
        "index 1234567..0000000\n"
        "--- a/src/old.py\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-x = 1\n"
        "-- \n"
        "2.40.0\n"
    )
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch deletes a file: src/old.py" in capsys.readouterr().err
    assert_no_row(root)


def test_an_unpinned_requirements_txt_entry_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"requirements.txt": "requests\n"}])
    assert "dependencies = [" not in changed_section(patch)
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch adds an unpinned dependency: requests" in capsys.readouterr().err
    assert_no_row(root)


def test_an_inline_dependencies_entry_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [{"pyproject.toml": '[project]\nname = "x"\ndependencies = ["requests"]\n'}],
    )
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch adds an unpinned dependency: requests" in capsys.readouterr().err
    assert_no_row(root)


def test_an_optional_dependencies_entry_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    header = '[project]\nname = "x"\n\n[project.optional-dependencies]\ndev = ["pytest>=8"]\n'
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": header},
            {"pyproject.toml": header + 'test = ["requests"]\n'},
        ],
    )
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch adds an unpinned dependency: requests" in capsys.readouterr().err
    assert_no_row(root)


def test_a_downgrade_that_removes_a_version_bound_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": ('[project]\nname = "x"\ndependencies = ["requests>=2.0"]\n')},
            {"pyproject.toml": '[project]\nname = "x"\ndependencies = ["requests"]\n'},
        ],
    )
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch removes a version bound: requests" in capsys.readouterr().err
    assert_no_row(root)


def deps_pyproject(entries: list, indent: str = "    ") -> str:
    lines = ["[project]", 'name = "x"', "dependencies = ["]
    lines.extend(f"{indent}{entry}," for entry in entries)
    lines.append("]")
    return "\n".join(lines) + "\n"


def changed_section(patch: str) -> str:
    body = patch.rsplit("diff --git ", 1)[-1]
    return "\n".join(line for line in body.splitlines() if not line.startswith("@@"))


LONG_DEPS = [
    '"alpha>=1"',
    '"beta>=2"',
    '"gamma>=3"',
    '"delta>=4"',
    '"epsilon>=5"',
    '"zeta>=6"',
    '"requests>=2.0"',
    '"theta>=8"',
]


def test_a_multiline_downgrade_without_the_table_header_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    changed = list(LONG_DEPS)
    changed[6] = '"requests"'
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": deps_pyproject(LONG_DEPS)},
            {"pyproject.toml": deps_pyproject(changed)},
        ],
    )
    assert "dependencies = [" not in changed_section(patch)
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch removes a version bound: requests" in capsys.readouterr().err
    assert_no_row(root)


def test_a_multiline_added_unpinned_entry_without_the_table_header_is_refused(
    cli, project, tmp_path, capsys
):
    root = prepare(cli, project)
    changed = [*LONG_DEPS, '"requests"']
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": deps_pyproject(LONG_DEPS)},
            {"pyproject.toml": deps_pyproject(changed)},
        ],
    )
    assert "dependencies = [" not in changed_section(patch)
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch adds an unpinned dependency: requests" in capsys.readouterr().err
    assert_no_row(root)


def test_a_pinned_multiline_change_without_the_table_header_is_allowed(cli, project, tmp_path):
    root = prepare(cli, project)
    changed = list(LONG_DEPS)
    changed[6] = '"requests>=2.1"'
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": deps_pyproject(LONG_DEPS)},
            {"pyproject.toml": deps_pyproject(changed)},
        ],
    )
    bundle = make_bundle(root, patch)

    assert intake(cli, project, bundle, "--authorize", "Owner: dependency bump") == 0
    assert intake_row(root).is_file()


def test_the_repo_pyproject_multiline_shape_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    entries = [
        '"psycopg[binary]>=3"',
        '"redis>=5"',
        '"pyyaml>=6"',
        '"requests>=2.0"',
        '"httpx>=0.27"',
        '"pydantic>=2"',
        '"rich>=13"',
        '"typer>=0.12"',
    ]
    changed = list(entries)
    changed[3] = '"requests"'
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": deps_pyproject(entries, indent="  ")},
            {"pyproject.toml": deps_pyproject(changed, indent="  ")},
        ],
    )
    assert "dependencies = [" not in changed_section(patch)
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle)

    assert code == 1
    assert "the patch removes a version bound: requests" in capsys.readouterr().err
    assert_no_row(root)


LINT_CODES = [
    '"E501"',
    '"F401"',
    '"UP035"',
    '"B008"',
    '"SIM108"',
    '"I001"',
    '"E701"',
    '"C901"',
]


def lint_pyproject(entries: list) -> str:
    lines = ["[tool.ruff.lint]", "ignore = ["]
    lines.extend(f"    {entry}," for entry in entries)
    lines.append("]")
    return "\n".join(lines) + "\n"


def test_a_headerless_ruff_ignore_hunk_is_not_a_dependency(cli, project, tmp_path):
    root = prepare(cli, project)
    changed = list(LINT_CODES)
    changed[6] = '"F841"'
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": lint_pyproject(LINT_CODES)},
            {"pyproject.toml": lint_pyproject(changed)},
        ],
    )
    assert "ignore = [" not in changed_section(patch)
    bundle = make_bundle(root, patch)

    assert intake(cli, project, bundle, "--authorize", "Owner: lint config") == 0
    assert intake_row(root).is_file()


def test_a_headerless_ruff_hunk_with_a_package_is_still_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    changed = list(LINT_CODES)
    changed[6] = '"requests"'
    patch = make_patch(
        tmp_path,
        [
            {"pyproject.toml": lint_pyproject(LINT_CODES)},
            {"pyproject.toml": lint_pyproject(changed)},
        ],
    )
    assert "ignore = [" not in changed_section(patch)
    bundle = make_bundle(root, patch)

    code = intake(cli, project, bundle, "--authorize", "Owner: lint config")

    assert code == 1
    assert "the patch adds an unpinned dependency: requests" in capsys.readouterr().err
    assert_no_row(root)


def test_a_crlf_patch_is_refused_with_the_normal_message(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [
            {
                "tests/test_x.py": (
                    "def test_keep():\n    assert True\n\n\ndef test_gone():\n    assert True\n"
                )
            },
            {"tests/test_x.py": "def test_keep():\n    assert True\n"},
        ],
    )
    bundle = make_bundle(root, patch.replace("\n", "\r\n"))

    code = intake(cli, project, bundle)

    err = capsys.readouterr().err
    assert code == 1
    assert "deletes a test function without a replacement: test_gone" in err
    assert "corrupt patch" not in err
    assert_no_row(root)


def no_signature(patch: str) -> str:
    """``format-patch --no-signature``: the patch ends on a hunk line, not ``2.40.0``."""
    return patch.rstrip("\n").rsplit("\n-- \n", 1)[0] + "\n"


PATCH_SHAPES = {
    "lf": lambda patch: patch,
    "crlf": lambda patch: patch.replace("\n", "\r\n"),
    "lf-no-final-newline": lambda patch: patch.rstrip("\n"),
    "crlf-no-final-newline": lambda patch: patch.replace("\n", "\r\n").rstrip("\r\n"),
}


@pytest.mark.parametrize("shape", PATCH_SHAPES)
def test_a_dependency_rule_survives_every_patch_shape(cli, project, tmp_path, capsys, shape):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [{"pyproject.toml": '[project]\nname = "x"\ndependencies = ["requests"]\n'}],
    )
    bundle = make_bundle(root, PATCH_SHAPES[shape](no_signature(patch)))

    code = intake(cli, project, bundle)

    err = capsys.readouterr().err
    assert code == 1
    assert "the patch adds an unpinned dependency: requests" in err
    assert "corrupt patch" not in err
    assert_no_row(root)


@pytest.mark.parametrize("shape", PATCH_SHAPES)
def test_a_deleted_file_is_read_from_the_diff_in_every_patch_shape(
    cli, project, tmp_path, capsys, shape
):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/old.py": "x = 1\n"}, {"src/old.py": None}])
    bundle = make_bundle(root, PATCH_SHAPES[shape](no_signature(patch)))

    code = intake(cli, project, bundle)

    err = capsys.readouterr().err
    assert code == 1
    assert "the patch deletes a file: src/old.py" in err
    assert "corrupt patch" not in err
    assert_no_row(root)


def test_a_crlf_patch_author_is_judged_by_the_headers(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(
        tmp_path,
        [{"src/mechanism_guard.py": "def check():\n    return True\n"}],
        identity=("Operator", "operator@example.com"),
    )
    bundle = make_bundle(root, PATCH_SHAPES["crlf-no-final-newline"](no_signature(patch)))

    code = intake(cli, project, bundle)

    err = capsys.readouterr().err
    assert code == 1
    assert "E8: the patch author or committer is not a role mailbox" in err
    assert "corrupt patch" not in err
    assert_no_row(root)


def test_changed_rows_are_counted_from_the_diff_not_git(tmp_path):
    patch = make_patch(
        tmp_path,
        [
            {"src/keep.py": "a = 1\nb = 2\n"},
            {"src/keep.py": "a = 1\nc = 3\n"},
        ],
    )
    shape = PATCH_SHAPES["crlf-no-final-newline"](no_signature(patch))

    gone = contribute_intake.deleted_files(shape)
    rows = contribute_intake.changed_rows(shape, gone)

    assert gone == []
    assert rows == [("src/keep.py", 2, 0, False), ("src/keep.py", 1, 1, False)]


def test_check_patch_text_reads_a_crlf_patch_without_git(tmp_path):
    patch = make_patch(
        tmp_path,
        [
            {
                "tests/test_x.py": (
                    "def test_keep():\n    assert True\n\n\ndef test_gone():\n    assert True\n"
                )
            },
            {"tests/test_x.py": "def test_keep():\n    assert True\n"},
        ],
    )

    for shape in ("crlf", "crlf-no-final-newline"):
        with pytest.raises(contribute_intake.Refused) as caught:
            contribute_intake.check_patch_text(PATCH_SHAPES[shape](patch), "")

        assert "deletes a test function without a replacement: test_gone" in str(caught.value)
        assert "corrupt patch" not in str(caught.value)


def test_manifest_missing_mechanism_yaml_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    write_manifest(
        bundle,
        names=("consent.json", "contribution.patch", "contribution.patch.sig", "public_key.pub"),
    )

    assert intake(cli, project, bundle) == 1
    assert "does not hash mechanism.yaml" in capsys.readouterr().err
    assert_no_row(root)


def test_forged_signature_with_rehashed_manifest_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    (bundle / "contribution.patch.sig").write_text("forged-signature\n", encoding="utf-8")
    write_manifest(bundle)

    assert intake(cli, project, bundle) == 1
    assert "signature verification failed" in capsys.readouterr().err
    assert_no_row(root)


def test_tampered_patch_with_rehashed_manifest_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    (bundle / "contribution.patch").write_text(patch + "\n", encoding="utf-8")
    write_manifest(bundle)

    assert intake(cli, project, bundle) == 1
    assert "signature verification failed" in capsys.readouterr().err
    assert_no_row(root)


def test_mismatched_public_key_hash_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    (bundle / "consent.json").write_text(
        json.dumps({"mechanism_id": MECHANISM, "deployment_public_key": "0" * 64}),
        encoding="utf-8",
    )
    write_manifest(bundle)

    assert intake(cli, project, bundle) == 1
    assert "does not match consent deployment_public_key" in capsys.readouterr().err
    assert_no_row(root)


def test_invalid_mechanism_yaml_schema_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    (bundle / "mechanism.yaml").write_text(
        f'mechanism_id: "{MECHANISM}"\nexportable: true\n', encoding="utf-8"
    )
    write_manifest(bundle)

    assert intake(cli, project, bundle) == 1
    assert "schema validation" in capsys.readouterr().err
    assert_no_row(root)


def test_non_exportable_mechanism_yaml_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    (bundle / "mechanism.yaml").write_text(contribute.render(CLEAN_RECORD, False), encoding="utf-8")
    write_manifest(bundle)

    assert intake(cli, project, bundle) == 1
    assert "not marked exportable" in capsys.readouterr().err
    assert_no_row(root)


def test_mismatched_consent_mechanism_id_is_refused(cli, project, tmp_path, capsys):
    root = prepare(cli, project)
    patch = make_patch(tmp_path, [{"src/mechanism_guard.py": "def check():\n    return True\n"}])
    bundle = make_bundle(root, patch)
    key_hash = hashlib.sha256((bundle / "public_key.pub").read_bytes()).hexdigest()
    (bundle / "consent.json").write_text(
        json.dumps({"mechanism_id": "tw-m-000000000000", "deployment_public_key": key_hash}),
        encoding="utf-8",
    )
    write_manifest(bundle)

    assert intake(cli, project, bundle) == 1
    assert "consent.json names another mechanism" in capsys.readouterr().err
    assert_no_row(root)
