"""Integration: ``engine.__all__`` tracks the command-family re-exports.

Owner: tester. Layer: integration. Area: imports.

``docs/Team/Architecture.md`` 22 and ADR D-20261102-Architect-ADR freeze the
command-family re-exports at the bottom of ``engine.py``. The public name list
is a separate declaration, so a moved family can silently disappear from both
the import path and ``__all__``. This gate reads the ``from .commands...``
statements by AST, follows parenthesised imports and aliases, and refuses both
a newly missing export and a stale command name left behind in ``__all__``.

At this revision ``engine.__all__`` predates the command-family extraction and
omits all 103 re-exported names. That gap is recorded here as a frozen set, not
suppressed: a name outside it fails the gate, and the exact-gap test fails when
the owning lane closes the gap so the exception cannot rot silently.

The engine is imported normally at module scope. A bare import that fails is a
finding, not a case for a fallback import.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from teamwork import engine

ENGINE_SOURCE = Path(engine.__file__).resolve()
DOCUMENTED_MISSING_EXPORTS = frozenset(
    {
        "ARCHIVED_TASK_FIELDS",
        "ARCHIVE_DIR_NAME",
        "ARCHIVE_SEGMENT_RE",
        "BOARD_ANCHORS",
        "MERGE_RECORD_NAMES",
        "PREFLIGHT_BOARD_PATH",
        "PREFLIGHT_DIGEST_CHECKS",
        "PREFLIGHT_FAIL",
        "PREFLIGHT_GATE_TIMEOUT",
        "PREFLIGHT_OK",
        "PREFLIGHT_ORDER",
        "PREFLIGHT_SETTINGS_KEY",
        "PREFLIGHT_UNVERIFIED",
        "PREFLIGHT_WARN",
        "PreflightCheck",
        "PreflightResult",
        "RECALL_LAYERS",
        "SLICE_BUDGETS",
        "TASK_ARCHIVE_DIR",
        "TASK_ARCHIVE_INDEX_HEAD",
        "TASK_ARCHIVE_MAX_BYTES",
        "TASK_ARCHIVE_MAX_ENTRIES",
        "TASK_ARCHIVE_SEGMENT_RE",
        "_RE_EVIDENCE_REV",
        "_RE_PREFLIGHT_DIGEST",
        "_RE_SUPERSEDED_REV",
        "_actor_is_dispute_party",
        "_archived_evidence",
        "_archived_section",
        "_dispute_party_instance",
        "_dispute_party_instances",
        "_dispute_tribunal_notice",
        "_find_entry",
        "_handle_is_ambiguous",
        "_handle_matches",
        "_lift_staged_entries",
        "_merge_args",
        "_merge_base_branch",
        "_merge_branch_hint",
        "_merge_commit_env",
        "_merge_owned_paths",
        "_merge_pr_index",
        "_merge_touched_paths",
        "_merge_work_repo",
        "_neutral_signer",
        "_pr_is_live",
        "_pr_merge",
        "_pr_open",
        "_pr_set",
        "_print_task",
        "_producer_commit_identity",
        "_recall_lessons_and_knowledge",
        "_recall_transcripts",
        "_require_landed_revision",
        "_return_staged_entries",
        "_review_claim",
        "_review_next",
        "_review_pass_detail",
        "_review_queue",
        "_role_has_neutral_instance",
        "_role_is_party_role",
        "_sign_args",
        "_signing_hint",
        "_staged_paths",
        "_sync_task_after_repair",
        "_tags_text",
        "_task_archive_header",
        "_task_archive_index_rows",
        "_task_archive_month",
        "_task_archive_target",
        "_task_drop_blockers",
        "_uncommitted_paths",
        "_write_task_archive_index",
        "archive_segment_for_task",
        "cmd_criteria",
        "cmd_tests",
        "cmd_decision",
        "cmd_decision_list",
        "cmd_lesson",
        "cmd_knowledge",
        "cmd_context",
        "cmd_index",
        "cmd_agents_md",
        "cmd_archive",
        "cmd_ask",
        "cmd_attention",
        "cmd_board",
        "cmd_branch",
        "cmd_code_scanning",
        "cmd_commit",
        "cmd_consolidate",
        "cmd_coordination",
        "cmd_feature",
        "cmd_init",
        "cmd_instance",
        "cmd_ledger",
        "cmd_ledger_cut",
        "cmd_ledger_repair",
        "cmd_ledger_resign",
        "cmd_links",
        "cmd_load",
        "cmd_loop",
        "cmd_map",
        "cmd_model",
        "cmd_model_auto",
        "cmd_parallel",
        "cmd_preflight",
        "cmd_prompt",
        "cmd_pulse",
        "cmd_redline",
        "cmd_selfcheck",
        "cmd_selftest",
        "cmd_slot",
        "cmd_stage",
        "cmd_status",
        "cmd_throughput",
        "cmd_trace",
        "cmd_ui",
        "cmd_version",
        "cmd_agents",
        "cmd_audit",
        "cmd_clean",
        "cmd_dispute_escalate",
        "cmd_identity",
        "cmd_dispute_list",
        "cmd_dispute_open",
        "cmd_dispute_resolve",
        "cmd_dispute_round",
        "cmd_dispute_sign",
        "cmd_forget",
        "cmd_global",
        "cmd_memory",
        "cmd_repo",
        "cmd_star",
        "cmd_stats",
        "cmd_pr",
        "cmd_recall",
        "cmd_remember",
        "cmd_review",
        "cmd_skill",
        "cmd_task_add",
        "cmd_task_authorize",
        "cmd_task_archive",
        "cmd_task_check",
        "cmd_task_list",
        "cmd_task_next",
        "cmd_task_reclaim",
        "cmd_task_rm",
        "cmd_task_set",
        "cmd_touch",
        "merge_after_pass",
        "merge_record_paths",
        "merge_tree_blockers",
        "required_tribunal",
        "review_claim_clear",
    }
)


def command_exports(source: str) -> set:
    found = set()
    for node in ast.parse(source).body:
        if not isinstance(node, ast.ImportFrom) or not node.level:
            continue
        if not (node.module or "").startswith("commands"):
            continue
        for alias in node.names:
            found.add(alias.asname or alias.name)
    return found


def declared_all(source: str) -> set:
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
        ):
            return {
                element.value
                for element in node.value.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            }
    raise AssertionError("engine.py declares no __all__")


def bound_names(source: str) -> set:
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.ImportFrom):
            names.update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def assert_no_new_missing_exports(source: str) -> None:
    missing = command_exports(source) - declared_all(source)
    new = missing - DOCUMENTED_MISSING_EXPORTS
    assert not new, f"command exports absent from engine.__all__: {sorted(new)}"


def assert_no_stale_command_names(source: str) -> None:
    bound = bound_names(source)
    stale = sorted(
        name for name in declared_all(source) if name.startswith("cmd_") and name not in bound
    )
    assert not stale, f"stale command names in engine.__all__: {stale}"


def test_the_engine_imports_normally() -> None:
    assert engine.__all__
    assert set(engine.__all__) == declared_all(ENGINE_SOURCE.read_text(encoding="utf-8"))


def test_no_new_command_export_is_missing_from_all() -> None:
    assert_no_new_missing_exports(ENGINE_SOURCE.read_text(encoding="utf-8"))


def test_the_documented_missing_set_is_exact() -> None:
    source = ENGINE_SOURCE.read_text(encoding="utf-8")
    missing = command_exports(source) - declared_all(source)
    assert missing == DOCUMENTED_MISSING_EXPORTS


def test_no_stale_command_name_remains_in_all() -> None:
    assert_no_stale_command_names(ENGINE_SOURCE.read_text(encoding="utf-8"))


def test_command_exports_follow_parenthesised_imports_and_aliases() -> None:
    source = (
        "from .commands.task import (\n"
        "    cmd_task_add,\n"
        "    cmd_task_set as set_task,\n"
        ")\n"
        "from .commands.audit import cmd_audit\n"
    )
    assert command_exports(source) == {"cmd_task_add", "set_task", "cmd_audit"}


def test_a_lazy_command_import_is_not_a_reexport() -> None:
    source = "def build():\n    from .commands import enterprise as _enterprise_cmd\n"
    assert command_exports(source) == set()


def test_the_completeness_gate_fails_on_a_synthetic_missing_export() -> None:
    source = "from .commands.newfamily import cmd_new_family\n__all__ = []\n"
    with pytest.raises(AssertionError, match="absent from engine.__all__"):
        assert_no_new_missing_exports(source)


def test_a_documented_gap_does_not_fail_the_gate() -> None:
    source = "from .commands.task import cmd_task_add\n__all__ = []\n"
    assert_no_new_missing_exports(source)


def test_the_stale_gate_fails_on_a_synthetic_stale_name() -> None:
    source = 'from .imaging import cmd_imaging\n__all__ = ["cmd_gone"]\n'
    with pytest.raises(AssertionError, match="stale command names"):
        assert_no_stale_command_names(source)
