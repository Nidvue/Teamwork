#!/usr/bin/env python3
"""teamwork.py - workspace + memory manager for the /teamwork skill.

Everything is plain markdown under <project>/.pi/Teamwork/Teams/<Team>/.
Names are PascalCase; the tree is hidden and independent of project output.  Standard library
only, so every teammate can run it with the system python3.

Memory model
------------
* ShortTermMemory.md  loaded into the agent context at startup, continuously
                 updated, auto-consolidated (stale entries move to long-term
                 or are dropped).
* LongTermMemory.md   never loaded automatically, queried with `recall`,
                 capped; the least important overflow is parked in
                 ArchivedMemory.md so the live file never exceeds its cap.
* Global/GlobalMemory.md  CEO-owned shared memory every agent may read, so
                 facts are not duplicated in every private memory.

Usage
-----
    teamwork.py init --project DIR [--agents a,b,c] [--force]
    teamwork.py load AGENT [--limit N]
    teamwork.py remember AGENT TEXT [--layer short|long] [--key K]
                                  [--importance 0-5] [--tags a,b] [--pin]
    teamwork.py global TEXT [--by BY] [--src SRC] [--rev REV]
                            [--key K] [--importance N] [--tags a,b] [--pin]
    teamwork.py recall QUERY [--agent A] [--all] [--global] [--layer both|short|long|archive]
    teamwork.py touch AGENT ID|KEY [--layer short|long]
    teamwork.py forget AGENT ID|KEY [--layer short|long]
    teamwork.py consolidate [--agent A] [--all] [--dry-run]
    teamwork.py stats [--agent A] [--all]
    teamwork.py agents
"""

from __future__ import annotations  # noqa: F401

import argparse
import datetime
import io
import json
import os
import re
import shutil  # noqa: F401
import subprocess
import sys
import tempfile
import time
import tomllib
from fnmatch import fnmatch  # noqa: F401
from pathlib import Path  # noqa: F401

try:
    from . import board as boardlib
    from . import resources as _resources  # noqa: F401
    from .portable import pid_alive  # noqa: F401
    from .version import __version__ as VERSION
except ImportError:  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import board as boardlib  # type: ignore
    from portable import pid_alive as pid_alive_fallback

    globals()["pid_alive"] = pid_alive_fallback
    from version import __version__ as VERSION  # type: ignore


from . import (  # noqa: F401
    autostar,
    ctxepoch,
    grades,
    memorypack,
    memverify,
    searchindex,
    transcripts,
    wiki,
)
from . import commit_identity as _commit_identity_mod
from . import features as _features_mod
from . import ledger as _ledger_mod
from . import memory_lease as _memory_lease_mod
from . import privacy as _privacy_mod
from .analytics import (  # noqa: F401
    _ACTIVITY_VERB,
    _LANE_OUTCOMES,
    _VERDICTS,
    COORD_CHECK_TITLE,
    COORD_CREDIT_DAYS,
    COORD_CREDIT_FLOOR,
    COORD_MERGE_FLOOR,
    COORD_MERGE_STALL_HOURS,
    COORD_OPEN,
    COORD_PR_TERMINAL,
    COORD_RECLAIM_DAYS,
    COORD_TASK_TERMINAL,
    COORD_TRUST_FLOOR,
    COORD_VERDICT_FLOOR,
    COORD_VERDICT_SHARE,
    COORD_VERIFICATION_ROLES,
    LANE_ROW_LIMIT,
    PULSE_HEARTBEAT,
    STATUS_ACTIVITY_MAX,
    STATUS_LAST_MAX,
    _activity_age,
    _activity_text,
    _clip_words,
    _coord_finding,
    _coordination_print,
    _evidence_body,
    _evidence_commands,
    _first_word_in,
    _lane_is_terminal,
    _lane_model_text,
    _lane_row,
    _ledger_verdicts,
    _model_for,
    _model_label,
    _pr_task,
    _print_throughput,
    _pulse_age,
    _ready_for_role,
    _recent_reclaims,
    _sha7,
    _signal,
    _status_activity,
    _status_clock,
    _status_counts,
    _status_elapsed,
    _status_row,
    _task_id_in,
    all_tasks,
    coordination_report,
    duplicate_task_pairs,
    idle_test_roles,
    iter_tasks,
    lane_rows,
    lane_runtime_live,
    merge_health,
    pr_is_abandoned,
    pr_owes_action,
    recent_activity,
    review_economy,
    review_latency,
    status_meta,
    status_rows,
    status_snapshot,
    task_owes_action,
    throughput_report,
    write_pulse_heartbeat,
)
from .attention import (
    ATTENTION_KINDS,
    STAGE_ORDER,  # noqa: F401
    attention_line,  # noqa: F401
    authorization_count,
    find_attention,  # noqa: F401
    new_attention,  # noqa: F401
    open_attention,
    parse_attention,
    stage_of,  # noqa: F401
    write_attention,  # noqa: F401
)
from .audit_checks import (  # noqa: F401
    SKIP_DIRS,
    _audit_audit_trail_append_only_hash_chained,
    _audit_blocked_tasks,
    _audit_branch_pr_flow,
    _audit_bug_fixes_without_a_repro_record,
    _audit_completion_gates_shared_with_loop,
    _audit_deliverables_awaiting_independent_review,
    _audit_done_without_evidence_fabricated_complet,
    _audit_dropped_under_a_live_claim,
    _audit_evolution_framework,
    _audit_forced_gate_overrides,
    _audit_git_archival_lfs_large_files,
    _audit_git_leftovers_merged_worktrees_and_stale_re,
    _audit_layered_tests,
    _audit_markdown_link_health_broken_malformed_ba,
    _audit_memory_caps,
    _audit_merged_branches_still_open,
    _audit_open_disputes_design_decision_challenges,
    _audit_ownership_sanity_phantom_agents_silent_o,
    _audit_possible_duplicate_tasks_across_agents,
    _audit_premium_lane_without_explicit_allow,
    _audit_red_lines,
    _audit_review_fails_without_a_reachable_detect,
    _audit_roster_gaps_roles_with_no_instance,
    _audit_section,
    _audit_stale_in_progress,
    _audit_startup_read_over_the_cap,
    _audit_submitted_for_review_without_a_self_chec,
    _audit_team_skills,
    _audit_unsigned_commits_on_the_reviewed_range,
    _is_base_checkout,
    _local_branches,
    _role_has_open_work,
    _stale_remote_refs,
    _task_has_execution_evidence,
    _worktree_branches,
    redlines_path,
)
from .capacity import (  # noqa: F401
    _RE_LEDGER_DETECTS,
    _RE_PREFLIGHT_EVIDENCE,
    _VAGUE_DETECT_RE,
    CREDIT_REV_RE,
    DEEP_REVIEW_MARKERS,
    DEEP_REVIEW_PREFIXES,
    DEEP_REVIEW_TAGS,
    LANE_WIP,
    PROFILE_LEASE_MULTIPLIER,
    PROSE_REVIEW_FILES,
    PROSE_REVIEW_PREFIXES,
    PULSE_MODE_DEFAULT,
    PULSE_MODE_KEY,
    PULSE_MODES,
    REVIEW_LEASE_MAX_MINUTES,
    REVIEW_MECHANICAL_NA,
    REVIEW_MECHANICAL_NO,
    REVIEW_MECHANICAL_UNKNOWN,
    REVIEW_REACHABILITY_RULE,
    REVIEWER_SCALE_CAP,
    SCALE_MAX_ADDS,
    SCALE_PER_ROLE_CAP,
    _apply_scale,
    _artifact_paths,
    _claim_note,
    _credit_label,
    _is_deep_review_path,
    _is_prose_review_path,
    _load_settings,
    _print_mode_refusals,
    _pulse_review_claim,
    _review_tree_lines,
    _same_revision,
    _scale_plan,
    _slot_release,
    _slot_renew,
    _slot_rows,
    actor_role,
    awaiting_review,
    busy_instances,
    claim_age_minutes,
    claim_stamp,
    credit_artifact_note,
    credit_refusal,
    creditable_tests,
    detects_problem,
    ensure_team_identity,
    expired_review_claims,
    find_slot_provider,
    held_review_items,
    idle_instances,
    ledger_detects,
    load_providers,
    load_pulse_minutes,
    load_pulse_mode,
    memory_dream_line,
    open_review_items,
    providers_path,
    reap_slots,
    record_revision,
    review_claim_state,
    review_gate_hint,
    review_is_held,
    review_lane_notes,
    review_lease_for_profile,
    review_lease_minutes,
    review_mechanical,
    review_packet,
    review_profile_for,
    review_revision,
    set_pulse_minutes,
    settings_lock_path,
    slot_file,
    slot_renewed,
    slots_dir,
    stale_claims,
    stored_claim_lease,
    task_is_inferred,
    team_identity,
    uncovered_layers,
    used_slots,
)
from .commit_identity import (  # noqa: F401
    _RE_ACTING_ROLE,
    _RE_BOT_EMAIL,
    _RE_COMMIT_SUBJECT,
    _RE_FORGE_COMMITTER_EMAIL,
    _RE_FORGE_MERGE_SUBJECT,
    _RE_MERGE_SUBJECT,
    _RE_ROLE_FIELD,
    BOT_IDENTITIES,
    COMMIT_FIELDS,
    COMMIT_TYPES,
    FORGE_BOT_IDENTITIES,
    GENERATED_PRIMARY_PATHS,
    LEGACY_AUTHOR_EXEMPT,
    LEGACY_IDENTITY_BEFORE,
    LEGACY_IDENTITY_CUTOFF,
    LEGACY_IDENTITY_REASON,
    LEGACY_MESSAGE_EXEMPT,
    _commit_field,
    _commit_field_value,
    _git_author,
    _matches_role_display,
    _producer_roles,
    audit_repository,
    bot_identity,
    build_commit_message,
    canonical_identities,
    commit_style_problem,
    default_audit_range,
    forge_committer,
    outside_project_domain,
    rewrite_safe_range,
)
from .config import (
    ALL_LAYERS_SENTINEL,
    ARCHIVE_CAP,
    CODE_DIRS,
    CONTEXT_CHILD_CAP,
    CONTEXT_FIND_LIMIT,
    CONTEXT_HEADING_CAP,
    CONTEXT_MEMORY_LAYERS,
    CONTEXT_NAMESPACES,
    CONTEXT_NODE_TYPES,
    CONTEXT_ROOT,
    DEFAULT_BASE,
    DEFAULT_PROVIDER_LIMITS,
    DEFAULT_REQUIRED_LAYERS,
    DEFAULT_ROSTER_TIER,
    DIR_AGENTS,
    DIR_ARTIFACTS,
    DIR_DOCS,
    DIR_GLOBAL,
    DIR_LOCKS,
    DIR_REPORTS,
    DIR_ROLES,
    DIR_RUNTIME,
    DIR_SCRATCH,
    DIR_SLOTS,
    DIR_TEAM_MAP_TPL,
    DIR_WORKTREES,
    DOCS,
    DREAM_BUDGET_SECONDS,
    EVIDENCE_DIRS,
    F_AUDITREPORT,
    F_CRITERIA,
    F_DISPUTES,
    F_FEATURES,
    F_GLOBAL,
    F_GLOBAL_ARCHIVE,
    F_HEAD,
    F_INBOX,
    F_KNOWLEDGE,
    F_LEDGER,
    F_LESSONS,
    F_LONG,
    F_MANIFEST,
    F_MAP,
    F_MEM_ARCHIVE,
    F_REDLINES,
    F_REVIEWS,
    F_ROLE,
    F_SETTINGS,
    F_SHORT,
    F_SKILLS,
    F_START,
    F_TASK_ARCHIVE,  # noqa: F401
    F_TASKS,
    F_TEAM,
    F_WORKLOG,
    FEATURE_CHECKOUT_STATE,
    FEATURE_GENERATED_ARTIFACTS,
    FEATURE_OPEN_STATES,
    FEATURE_RECORDS_REL,
    FEATURE_SHARED_ROLES,
    FEATURE_SQUAD_ROLES,
    FEATURE_STATES,
    FEATURE_TEAM_LEADER,
    FEATURE_TERMINAL_STATES,
    GITIGNORE_LINES,
    IDENTITY_DOMAIN,
    INDEPENDENT_LANES,
    KNOWLEDGE_KINDS,
    KNOWLEDGE_STATEMENT_MAX,
    KNOWLEDGE_TOPIC_MAX,
    LAYER_CELL,
    LAYER_OWNER,
    LAYER_WHAT,
    LFS_MAX_BYTES,
    LONG_CAP,
    MAX_ROUNDS,
    PRIORITY_ORDER,
    PROMOTE_MIN_IMPORTANCE,
    PROMOTE_USES,
    REVIEW_FAIL_LIMIT,
    REVIEW_LEASE_MINUTES,  # noqa: F401
    REVIEW_STATUSES,
    ROLE_PARENT,  # noqa: F401
    ROLE_REPORT_ORDER,  # noqa: F401
    ROLES_DIR,
    ROSTER_INSTANCE_COUNT,
    ROSTER_REQUIRED,
    ROSTER_TIERS,
    SCAN_BLOCKING,  # noqa: F401
    SCAN_OWNER_ROLE,
    SCAN_ROUTE,
    SCRATCH_DIRS,
    SCRATCH_PATTERNS,
    SETTINGS_NON_PROVIDER,
    SHORT_CAP,
    SKILL_DIR,
    SKILLS_DIR,
    SLOT_TTL_MINUTES,
    STALE_DAYS,
    STATUSES,
    TEAM_ROOT_DIR,
    TEAMS_SUBDIR,
    TEMPLATES_DIR,
    TEST_HINTS,
    TEST_LAYERS,
    TEST_STATUSES,
    TRIBUNAL,
    TRIBUNAL_MIN_SIGNERS,
)
from .contexttree import (  # noqa: F401
    _CONTEXT_TASK_FIELDS,
    _HEADING_RE,
    FENCE_RE,
    ContextNode,
    _context_count,
    _context_dir,
    _context_doc_l0,
    _context_heading_lines,
    _context_headings,
    _context_in_scope,
    _context_knowledge_fields,
    _context_l0,
    _context_l1_lines,
    _context_l2_lines,
    _context_lesson_fields,
    _context_memory_fields,
    _context_plural,
    _context_quote,
    _context_record_node,
    _context_require,
    _context_score,
    _context_skill_description,
    _context_task_fields,
    _context_unsafe,
    context_tree,
    strip_fences,
)
from .features import (  # noqa: F401
    _anchor_slug,
    _feature_check,
    _feature_gate,
    _feature_list,
    _feature_problem_lines,
    _feature_protection,
    _feature_refusal,
    _feature_rel,
    _feature_state_name,
    _feature_unknown_state,
    _features_text_at,
    _interface_targets,
    _pulse_feature_teams,
    _short_rev,
    _transition_refusal,
    attached_squad,
    feature_executable_by,
    feature_record_path,
    feature_records_visible,
    features_carrying,
    instance_under,
    interface_resolves,
    leader_feature,
    merged_feature_records,
    read_feature_records,
    reporting_children,
    reporting_tree_lines,
    unattached_squad,
    visible_feature_records,
    write_instance_team,
)
from .gitutil import (
    LFS_PATTERNS,
    branch_exists,
    branch_merged,
    branch_name,
    branch_worktree,
    current_branch,
    ensure_lfs,
    ensure_longpaths,
    git_timeout,
    ignored_files,  # noqa: F401
    is_binary_content,  # noqa: F401
    is_git_repo,
    lfs_text_mismatch,
    lfs_tracked,
    patch_id,  # noqa: F401
    run_git,
)
from .harness import parse_frontmatter  # noqa: F401
from .imaging import (
    IMAGE_FALLBACK_HINT,
    IMAGE_MODEL_RANKING,
    IMAGE_PROVIDER_CREDENTIALS,
    IMAGE_PROVIDER_PRIORITY,
    cmd_imaging,
    detect_image_provider,
    resolve_image_model,
)
from .io import (
    LOCK_STALE_SECONDS,
    LOCK_TIMEOUT,
    _lock_owner_stale,
    atomic_write,
    die,
    lock,
    write_lf,
)
from .layout import (
    _rel,
    agent_dir,
    agents_dir,
    attention_path,
    context_doc_files,  # noqa: F401
    context_docs_dir,  # noqa: F401
    context_skill_files,  # noqa: F401
    criteria_path,
    disputes_path,
    docs_dir,
    global_dir,
    instances_of,
    knowledge_path,
    known_instances,
    lessons_path,
    link_fields,
    list_agents,
    list_roles,
    memory_layer_path,  # noqa: F401
    project_of,
    project_path,
    project_root,
    prompt_path,
    questions_path,
    retired_dir,  # noqa: F401
    reviews_path,
    role_dir,
    roles_dir,
    skill_file,
    skills_dir,
    skills_path,
    task_file,
    team_root_from,
    team_root_from_cwd,
    team_root_or_die,
    testplan_path,
    tests_path,
    work_docs_dir,
    work_repo,
)
from .ledger import (  # noqa: F401
    LEDGER_ACTIONS,
    LEDGER_DETAIL_CHARS,
    LEDGER_SAMPLE_TIMEOUT,
    SIGNED_LEDGER_NAME,
    UNDECLARED_ACTION_WARNED,
    _appendable_tail,
    _cache_behind_locked,
    _canon,
    _clean_detail,
    _digest,
    _file_digest,
    _head_confirms_tail,
    _ledger_key,
    _ledger_lock_path,
    _ledger_tail,
    _ledger_until,
    _ledger_valid,
    _policy_project,
    _refused_append,
    _trailing_run,
    _trim_signatures_tail,
    _trim_torn_tail,
    _try_ledger_lock,
    _verify_signed_ledger,
    _whole_head_cache,
    ledger_head_path,
    ledger_key_hint,
    ledger_path,
    ledger_read,
    ledger_signatures_path,
)
from .memory_lease import (  # noqa: F401
    STAR_RECORD,
    STAR_REPO,
    _clear_memory_claim,
    _collected,
    _evidence_tree,
    _memory_pack,
    _memory_path,
    _memory_search,
    _memory_status,
    _memory_verify,
    _print_dream_group,
    _role_memory_paths,
    _searchable,
    _write_memory_claim,
    memory_actor,
    memory_arbiter,
    memory_claim_age,
    memory_claim_is_slow,
    memory_claim_path,
    memory_claim_remaining,
    memory_holder_line,
    memory_lease_minutes,
    memory_session,
    memory_stall_minutes,
    read_memory_claim,
)
from .names import (
    _ALIAS_NORM,
    ACRONYMS,
    ROLE_ALIASES,
    ROLE_DISPLAY,
    _norm_key,
    body_text,
    clip,
    commit_identity,
    declared_identity,
    git_identity_args,
    git_identity_env,
    identity_string,
    one_line,
    pascal,
    personal_name_match,
    pinned_identity_env,
    preset_identity,
    resolve_role,
    role_identity,
    safe_component,
    slugify,
    task_commit_identity,
    team_slug,
)
from .preflight import (  # noqa: F401
    _UNDO_RANK,
    GATE_SHELL_METACHARACTERS,
    GATE_SURFACES,
    _board_problems,
    _closed_paths_for_task,
    _conflict_note,
    _gate_argv,
    _gate_tree,
    _gate_tree_label,
    _ledger_gate,
    _merge_tree_conflicts,
    _names_rev,
    _owned_by,
    _preflight_board,
    _preflight_branch,
    _preflight_commitstyle,
    _preflight_evidence,
    _preflight_features,
    _preflight_files,
    _preflight_gate,
    _preflight_gateid,
    _preflight_identity,
    _preflight_mergeable,
    _preflight_slice,
    _preflight_tree,
    _preflight_undo,
    _print_preflight,
    _queues_initialised,
    _replace_check,
    _rev_commit_exists,
    _rev_count,
    _rev_reachable,
    _same_patch_revs,
    _settings_problem,
    _settings_string,
    _soften_behind_branch,
    _split_command_tokens,
    _superseded_revs,
    _task_undo_class,
    _undo_entries,
    authorized_reason,
    gate_identity,
    merge_tree_probe,
    run_preflight,
)
from .privacy import (  # noqa: F401
    CREDENTIAL_RULES,
    REDACTED_IDENTITY,
    _every_occurrence_is_a_path,
    _mask_token,
    _path_shaped,
    mask_personal_names,
)
from .prompts import (
    has_enhanced,
    latest_prompt,
    new_prompt,  # noqa: F401
    parse_prompt,
    write_prompt,  # noqa: F401
)
from .questions import (
    QUESTION_BLOCKS,  # noqa: F401
    blocking_questions,
    find_question,  # noqa: F401
    new_question,  # noqa: F401
    open_questions,  # noqa: F401
    parse_questions,
    question_line,
    write_questions,  # noqa: F401
)
from .records import (
    AGENT_LINKS,
    DISPUTE_HEADER,
    DISPUTE_RE,
    ENTRY_RE,
    HEADERS,
    KNOWLEDGE_FIELDS,
    KNOWLEDGE_OPTIONAL,
    LESSON_FIELDS,
    MANDATES,
    META_RE,
    REVIEWS_HEADER,
    ROLE_LINKS,
    ROUND_RE,
    SKILL_KINDS,
    SKILL_NAME_RE,
    SKILL_PREFIX,
    SKILLS_HEADER,
    TASK_HEADER,
    TASK_RE,
    area_is_layer,
    area_is_test_dir,
    area_looks_like_path,
    assign_ids,
    candidate_problems,
    check_records,
    criteria_header,
    days_since,
    dep_satisfied,
    executable,
    feature_as_json,
    feature_header,
    find_criterion,
    find_dispute,
    find_feature,
    find_knowledge,
    find_lesson,
    find_pr,
    find_pr_exact,
    find_skill,
    find_task,
    find_test,
    header_for,
    install_mask,  # noqa: F401
    knowledge_row,  # noqa: F401
    knowledge_tags,  # noqa: F401
    knowledge_totals,  # noqa: F401
    load_task_queues,  # noqa: F401
    local_dep_map,
    merge_entries,
    merge_tasks,
    new_criterion,
    new_dispute,
    new_entry,
    new_feature,
    new_knowledge,  # noqa: F401
    new_lesson,
    new_pr,
    new_skill,
    new_task,
    new_test_record,
    next_feature_id,
    next_id,  # noqa: F401
    next_knowledge_id,  # noqa: F401
    norm_path,
    normalise_knowledge,  # noqa: F401
    normalise_tags,  # noqa: F401
    open_records,
    parse_criteria,
    parse_date,
    parse_disputes,
    parse_features,
    parse_features_text,
    parse_knowledge,  # noqa: F401
    parse_lessons,
    parse_memory,
    parse_reviews,
    parse_skills,
    parse_tasks,
    parse_testplan,
    parse_tests,
    path_problems,
    rank_knowledge,  # noqa: F401
    render,
    render_criteria,
    render_disputes,
    render_features,
    render_lessons,
    render_reviews,
    render_skills,
    render_tasks,
    render_testplan,
    render_tests,
    score,
    task_graph_problems,
    today,
    today_iso,
    write_criteria,
    write_disputes,
    write_features,
    write_knowledge,  # noqa: F401
    write_lessons,
    write_memory,
    write_reviews,
    write_skills,
    write_tasks,
    write_testplan,
    write_tests,
)
from .roster import (  # noqa: F401
    _check_under,
    _foldable_instances,
    _idle_reasons,
    _instance_add,
    _instance_apply,
    _instance_busy_reasons,
    _instance_list,
    _instance_prune,
    _instance_retire,
    _move_to_retired,
    _repoint_lane_records,
    _retire_destination,
    _RosterArgs,
    charter_reports_line,
    expand_roster,
    fold_charter_reports,
    fold_finished_seats,
    known_roles,
    loadable_role,
    memory_injected_layer,
    migrate_instance_memory,
    next_instance_name,
    resolve_manager,
    roster_for,
    scaffold_instance,
    scaffold_role,
    start_here,
    unknown_role_message,
)

_UNLOADED = _privacy_mod._UNLOADED
_PRIVACY_SCAN = _privacy_mod._PRIVACY_SCAN
_PRIVACY_WARNED = _privacy_mod._PRIVACY_WARNED


def _privacy_scan():  # noqa: ANN202
    _privacy_mod._PRIVACY_SCAN = _PRIVACY_SCAN
    _privacy_mod._PRIVACY_WARNED = _PRIVACY_WARNED
    try:
        return _privacy_mod._privacy_scan()
    finally:
        globals()["_PRIVACY_SCAN"] = _privacy_mod._PRIVACY_SCAN
        globals()["_PRIVACY_WARNED"] = _privacy_mod._PRIVACY_WARNED


def mask_secret_shapes(text: str) -> str:
    _privacy_mod._PRIVACY_SCAN = _PRIVACY_SCAN
    _privacy_mod._PRIVACY_WARNED = _PRIVACY_WARNED
    try:
        return _privacy_mod.mask_secret_shapes(text)
    finally:
        globals()["_PRIVACY_SCAN"] = _privacy_mod._PRIVACY_SCAN
        globals()["_PRIVACY_WARNED"] = _privacy_mod._PRIVACY_WARNED


install_mask(mask_secret_shapes)


def _quoted(t: dict, field: str) -> str:
    """One quoted field of an archive entry, credential and identity shapes masked."""
    return mask_personal_names(mask_secret_shapes(t.get(field) or ""))


def legacy_identity_commits(project: Path) -> set[str]:
    return _commit_identity_mod.legacy_identity_commits(project, before=LEGACY_IDENTITY_BEFORE)


def guard_committer_identity(project: Path, rev_range: str = "HEAD") -> int:
    return _commit_identity_mod.guard_committer_identity(
        project,
        rev_range,
        legacy_author_exempt=LEGACY_AUTHOR_EXEMPT,
        legacy_before=LEGACY_IDENTITY_BEFORE,
    )


def audit_commit_identities(project: Path, rev_range: str, strict_authors: bool = False) -> int:
    return _commit_identity_mod.audit_commit_identities(
        project,
        rev_range,
        strict_authors,
        legacy_author_exempt=LEGACY_AUTHOR_EXEMPT,
        legacy_message_exempt=LEGACY_MESSAGE_EXEMPT,
        legacy_before=LEGACY_IDENTITY_BEFORE,
    )


def _primary_checkout_dirty(root: Path, project: Path) -> list[str]:
    return _commit_identity_mod._primary_checkout_dirty(
        root,
        project,
        project_of_fn=project_of,
        run_git_fn=run_git,
    )


def ledger_append(
    root: Path,
    action: str,
    actor: str = "",
    target: str = "",
    detail: str = "",
    rev: str = "",
    role: str = "",
    _locked: bool = False,
) -> dict:
    return _ledger_mod.ledger_append(
        root=root,
        action=action,
        actor=actor,
        target=target,
        detail=detail,
        rev=rev,
        role=role,
        _locked=_locked,
        atomic_write_fn=atomic_write,
    )


def ledger_verify_sampled(
    root: Path,
    report_cache_lag: bool = True,
    reconcile: bool = False,
    timeout: float = LEDGER_SAMPLE_TIMEOUT,
) -> tuple[list[str], bool]:
    return _ledger_mod.ledger_verify_sampled(
        root,
        report_cache_lag=report_cache_lag,
        reconcile=reconcile,
        timeout=timeout,
        ledger_verify_fn=ledger_verify,
    )


def ledger_cache_behind(root: Path, records: list | None = None, *, _locked: bool = False) -> bool:
    return _ledger_mod.ledger_cache_behind(
        root,
        records,
        _locked=_locked,
        ledger_read_fn=ledger_read,
    )


def ledger_verify(
    root: Path,
    reconcile: bool = False,
    _locked: bool = False,
    records: list | None = None,
    report_cache_lag: bool = True,
) -> list:
    return _ledger_mod.ledger_verify(
        root,
        reconcile=reconcile,
        _locked=_locked,
        records=records,
        report_cache_lag=report_cache_lag,
        ledger_read_fn=ledger_read,
        team_identity_fn=team_identity,
    )


def _ledger_repair_locked(args, root: Path, actor: str) -> int:
    return _ledger_mod._ledger_repair_locked(
        args,
        root,
        actor,
        ledger_verify_fn=ledger_verify,
        ledger_append_fn=ledger_append,
    )


def ledger_export(root: Path, args) -> int:
    return _ledger_mod.ledger_export(
        root,
        args,
        ledger_verify_fn=ledger_verify,
        ledger_read_fn=ledger_read,
        ledger_append_fn=ledger_append,
        validate_actor_fn=validate_actor,
        team_identity_fn=team_identity,
        ensure_team_identity_fn=ensure_team_identity,
    )


def _ledger_ready_before_render(root: Path) -> None:
    _ledger_mod._ledger_ready_before_render(
        root,
        ledger_read_fn=ledger_read,
        ledger_verify_fn=ledger_verify,
    )


def _cmd_memory_read(root: Path, args) -> int:
    return _memory_lease_mod._cmd_memory_read(root, args, dream_budget_seconds=DREAM_BUDGET_SECONDS)


def _memory_dream(root: Path, role: str, args) -> int:
    return _memory_lease_mod._memory_dream(
        root, role, args, dream_budget_seconds=DREAM_BUDGET_SECONDS
    )


def _memory_contest(root: Path, role: str, actor: str, reason: str) -> int:
    return _memory_lease_mod._memory_contest(
        root, role, actor, reason, ledger_append_fn=ledger_append
    )


def _memory_arbitrate(root: Path, role: str, actor: str, action: str, ttl: int, reason: str) -> int:
    return _memory_lease_mod._memory_arbitrate(
        root, role, actor, action, ttl, reason, ledger_append_fn=ledger_append
    )


def _file_arbiter_task(root: Path, arbiter: str, title: str, body: str, by: str, role: str) -> str:
    return _memory_lease_mod._file_arbiter_task(
        root, arbiter, title, body, by, role, ledger_append_fn=ledger_append
    )


def _memory_claim(root: Path, role: str, actor: str, ttl: int, reason: str, force: str) -> int:
    return _memory_lease_mod._memory_claim(
        root, role, actor, ttl, reason, force, ledger_append_fn=ledger_append
    )


def _memory_renew(root: Path, role: str, actor: str, ttl: int) -> int:
    return _memory_lease_mod._memory_renew(root, role, actor, ttl, ledger_append_fn=ledger_append)


def _memory_release(root: Path, role: str, actor: str, force: str) -> int:
    return _memory_lease_mod._memory_release(
        root, role, actor, force, ledger_append_fn=ledger_append
    )


def consolidate_agent(
    root: Path,
    agent: str,
    dry_run: bool = False,
    quiet: bool = False,
    actor: str = "",
    strict: bool = True,
) -> dict:
    return _memory_lease_mod.consolidate_agent(
        root,
        agent,
        dry_run=dry_run,
        quiet=quiet,
        actor=actor,
        strict=strict,
        short_cap=SHORT_CAP,
        long_cap=LONG_CAP,
        archive_cap=ARCHIVE_CAP,
        ledger_append_fn=ledger_append,
        parse_memory_fn=parse_memory,
    )


def _consolidate_locked(
    root: Path,
    role: str,
    agent: str,
    d: Path,
    short_path: Path,
    long_path: Path,
    arch_path: Path,
    dry_run: bool,
    quiet: bool,
) -> dict:
    return _memory_lease_mod._consolidate_locked(
        root,
        role,
        agent,
        d,
        short_path,
        long_path,
        arch_path,
        dry_run,
        quiet,
        short_cap=SHORT_CAP,
        long_cap=LONG_CAP,
        archive_cap=ARCHIVE_CAP,
        parse_memory_fn=parse_memory,
    )


def star_once(root: Path, dry_run: bool = False) -> str:
    return _memory_lease_mod.star_once(
        root,
        dry_run=dry_run,
        forge_is_non_github_fn=_forge_is_non_github,
        star_with_fn=_star_with,
    )


def _star_with(gh: str, gh_env: dict, root: Path, record: Path) -> str:
    return _memory_lease_mod._star_with(
        gh,
        gh_env,
        root,
        record,
        forge_is_non_github_fn=_forge_is_non_github,
        ledger_append_fn=ledger_append,
    )


__all__ = [
    "SKILL_DIR",
    "ROLES_DIR",
    "TEMPLATES_DIR",
    "DIR_TEAM_MAP_TPL",
    "TEAM_ROOT_DIR",
    "TEAMS_SUBDIR",
    "DIR_GLOBAL",
    "DIR_ROLES",
    "DIR_AGENTS",
    "DIR_RUNTIME",
    "DIR_LOCKS",
    "DIR_SLOTS",
    "DIR_ARTIFACTS",
    "DIR_REPORTS",
    "DIR_SCRATCH",
    "DIR_DOCS",
    "F_SHORT",
    "F_LONG",
    "F_MEM_ARCHIVE",
    "F_TASKS",
    "F_ROLE",
    "F_START",
    "F_WORKLOG",
    "F_INBOX",
    "F_GLOBAL",
    "F_GLOBAL_ARCHIVE",
    "F_DISPUTES",
    "F_REDLINES",
    "F_MAP",
    "F_REVIEWS",
    "F_CRITERIA",
    "F_FEATURES",
    "F_TEAM",
    "FEATURE_STATES",
    "FEATURE_OPEN_STATES",
    "FEATURE_TERMINAL_STATES",
    "FEATURE_TEAM_LEADER",
    "FEATURE_SQUAD_ROLES",
    "FEATURE_SHARED_ROLES",
    "INDEPENDENT_LANES",
    "FEATURE_GENERATED_ARTIFACTS",
    "FEATURE_CHECKOUT_STATE",
    "FEATURE_RECORDS_REL",
    "DIR_WORKTREES",
    "F_SETTINGS",
    "IDENTITY_DOMAIN",
    "TEST_LAYERS",
    "LAYER_OWNER",
    "LAYER_WHAT",
    "DEFAULT_REQUIRED_LAYERS",
    "DEFAULT_ROSTER_TIER",
    "ROSTER_INSTANCE_COUNT",
    "ROSTER_REQUIRED",
    "ROSTER_TIERS",
    "ALL_LAYERS_SENTINEL",
    "LAYER_CELL",
    "TEST_STATUSES",
    "F_LEDGER",
    "F_HEAD",
    "F_MANIFEST",
    "F_AUDITREPORT",
    "F_SKILLS",
    "F_LESSONS",
    "F_KNOWLEDGE",
    "KNOWLEDGE_KINDS",
    "KNOWLEDGE_TOPIC_MAX",
    "KNOWLEDGE_STATEMENT_MAX",
    "CONTEXT_ROOT",
    "CONTEXT_NAMESPACES",
    "CONTEXT_NODE_TYPES",
    "CONTEXT_CHILD_CAP",
    "CONTEXT_HEADING_CAP",
    "CONTEXT_FIND_LIMIT",
    "CONTEXT_MEMORY_LAYERS",
    "SKILLS_DIR",
    "SKILL_PREFIX",
    "SKILL_KINDS",
    "DEFAULT_PROVIDER_LIMITS",
    "SLOT_TTL_MINUTES",
    "REVIEW_FAIL_LIMIT",
    "SHORT_CAP",
    "LONG_CAP",
    "ARCHIVE_CAP",
    "STALE_DAYS",
    "PROMOTE_USES",
    "PROMOTE_MIN_IMPORTANCE",
    "DOCS",
    "CODE_DIRS",
    "TEST_HINTS",
    "GITIGNORE_LINES",
    "SCRATCH_DIRS",
    "SCRATCH_PATTERNS",
    "MAX_ROUNDS",
    "TRIBUNAL",
    "TRIBUNAL_MIN_SIGNERS",
    "SETTINGS_NON_PROVIDER",
    "DEFAULT_BASE",
    "REVIEW_STATUSES",
    "PRIORITY_ORDER",
    "STATUSES",
    "ROLE_DISPLAY",
    "ACRONYMS",
    "ROLE_ALIASES",
    "_ALIAS_NORM",
    "pascal",
    "safe_component",
    "slugify",
    "one_line",
    "body_text",
    "team_slug",
    "_norm_key",
    "resolve_role",
    "role_identity",
    "identity_string",
    "git_identity_args",
    "git_identity_env",
    "pinned_identity_env",
    "task_commit_identity",
    "commit_identity",
    "declared_identity",
    "preset_identity",
    "project_path",
    "project_of",
    "docs_dir",
    "work_repo",
    "work_docs_dir",
    "team_root_from_cwd",
    "project_root",
    "team_root_or_die",
    "agents_dir",
    "agent_dir",
    "roles_dir",
    "role_dir",
    "global_dir",
    "list_agents",
    "list_roles",
    "instances_of",
    "known_instances",
    "team_root_from",
    "_rel",
    "link_fields",
    "criteria_path",
    "tests_path",
    "testplan_path",
    "reviews_path",
    "disputes_path",
    "skills_path",
    "lessons_path",
    "knowledge_path",
    "task_file",
    "skills_dir",
    "skill_file",
    "LOCK_TIMEOUT",
    "LOCK_STALE_SECONDS",
    "_lock_owner_stale",
    "lock",
    "atomic_write",
    "write_lf",
    "die",
    "LFS_PATTERNS",
    "run_git",
    "is_git_repo",
    "current_branch",
    "branch_exists",
    "branch_merged",
    "branch_worktree",
    "ensure_lfs",
    "ensure_longpaths",
    "lfs_text_mismatch",
    "lfs_tracked",
    "branch_name",
    "REVIEWS_HEADER",
    "SKILLS_HEADER",
    "SKILL_NAME_RE",
    "DISPUTE_HEADER",
    "DISPUTE_RE",
    "ROUND_RE",
    "ROLE_LINKS",
    "AGENT_LINKS",
    "TASK_RE",
    "ENTRY_RE",
    "META_RE",
    "KNOWLEDGE_FIELDS",
    "KNOWLEDGE_OPTIONAL",
    "TASK_HEADER",
    "HEADERS",
    "new_pr",
    "parse_reviews",
    "render_reviews",
    "write_reviews",
    "find_pr",
    "find_pr_exact",
    "criteria_header",
    "new_criterion",
    "parse_criteria",
    "render_criteria",
    "write_criteria",
    "find_criterion",
    "new_test_record",
    "area_is_layer",
    "area_is_test_dir",
    "area_looks_like_path",
    "parse_tests",
    "render_tests",
    "write_tests",
    "parse_testplan",
    "render_testplan",
    "write_testplan",
    "find_test",
    "feature_header",
    "new_feature",
    "parse_features",
    "parse_features_text",
    "render_features",
    "write_features",
    "find_feature",
    "next_feature_id",
    "feature_as_json",
    "check_records",
    "open_records",
    "candidate_problems",
    "path_problems",
    "norm_path",
    "new_task",
    "parse_tasks",
    "render_tasks",
    "write_tasks",
    "merge_tasks",
    "find_task",
    "dep_satisfied",
    "local_dep_map",
    "executable",
    "today",
    "today_iso",
    "parse_date",
    "days_since",
    "new_entry",
    "parse_memory",
    "render",
    "write_memory",
    "score",
    "assign_ids",
    "merge_entries",
    "header_for",
    "new_dispute",
    "parse_disputes",
    "render_disputes",
    "write_disputes",
    "find_dispute",
    "new_skill",
    "parse_skills",
    "render_skills",
    "write_skills",
    "find_skill",
    "LESSON_FIELDS",
    "new_lesson",
    "parse_lessons",
    "render_lessons",
    "write_lessons",
    "find_lesson",
    "IMAGE_MODEL_RANKING",
    "IMAGE_PROVIDER_PRIORITY",
    "IMAGE_PROVIDER_CREDENTIALS",
    "IMAGE_FALLBACK_HINT",
    "detect_image_provider",
    "resolve_image_model",
    "cmd_imaging",
]


LESSON_LADDER = (
    "closing a lesson names the rung that stops it recurring, cheapest first:\n"
    "  1. --no-check '<why the class is gone by design>'  the code path no longer exists\n"
    "  2. --check '<command>'                             a deterministic check now catches it\n"
    "  3. --skill tw-<name>                               a recorded flow fixes it, which never\n"
    "                                                     runs by itself\n"
    "A lesson closed on prose alone is one the team pays for twice: rung 2 is a command,\n"
    "run here and recorded with its exit code."
)

LESSON_CHECK_TIMEOUT_SECONDS = 300

COST_CAP_KEYS = ("hard_stop", "max_tokens_per_task", "max_usd_per_milestone")
COST_REFUSAL = "cost circuit break: lane refused by spend policy"


def _env_value(name: str) -> str:
    """An opt-in environment value; blank is the same as unset."""
    return (os.environ.get(name) or "").strip()


def _env_int(name: str) -> int:
    """A non-negative integer from an opt-in environment value, else zero."""
    try:
        return max(int(_env_value(name) or "0"), 0)
    except ValueError:
        return 0


def _env_float(name: str) -> float:
    """A non-negative float from an opt-in environment value, else zero."""
    try:
        return max(float(_env_value(name) or "0"), 0.0)
    except ValueError:
        return 0.0


def _repo_forge_config(project: Path | None = None) -> str:
    """The forge key from ``project``'s repo config when present, else import-time config."""
    from . import config as _config

    data = _config._REPO_CONFIG
    if project is not None and (Path(project) / _config.F_REPO_CONFIG).is_file():
        data = _config.repo_config(project)
    raw = data.get("forge")
    if isinstance(raw, str):
        return raw.strip().lower()
    nested = data.get("teamwork")
    if isinstance(nested, dict):
        value = nested.get("forge")
        if isinstance(value, str):
            return value.strip().lower()
    return ""


def _forge_for_repo(repo: Path):
    """The opt-in forge adapter for a repo; None keeps every existing path."""
    from . import forgeconfig

    override = (_env_value("TEAMWORK_FORGE") or _repo_forge_config(repo)).lower()
    if override in forgeconfig.FORGE_CHOICES:
        return forgeconfig.select_forge(repo, override)
    if override in forgeconfig.EXTENDED_FORGE_CHOICES:
        return forgeconfig.select_forge_extended(repo, override)
    return None


def _forge_is_non_github(repo: Path) -> str:
    """The selected forge's name when it is not GitHub, else an empty string."""
    from . import forgeconfig

    adapter = _forge_for_repo(repo)
    if adapter is None:
        return ""
    name = forgeconfig.forge_name(adapter)
    return "" if name == "github" else name


def _cost_policy_paths(root: Path) -> tuple[Path | None, Path | None]:
    """The org and repository policy files, discovered from the project root."""
    from . import policy

    project = _policy_project(root)
    return policy.org_policy_path(), policy.repo_policy_path(project)


def _cost_caps_configured(root: Path) -> bool:
    """True only for an explicit cap or the guard switch, never for defaults.

    A policy file that exists but cannot be parsed counts as configured so the
    guard evaluates it and fails closed; skipping it would let a malformed file
    disable the spend cap.
    """
    if _env_value("TEAMWORK_COST_GUARD").lower() in ("1", "true", "yes", "on"):
        return True
    for path in _cost_policy_paths(root):
        if path is None or not path.is_file():
            continue
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            return True
        budget = data.get("budget")
        if isinstance(budget, dict) and any(key in budget for key in COST_CAP_KEYS):
            return True
    return False


def _cost_bus(root: Path):
    """The event bus that records a circuit break on disk."""
    from . import events

    return events.EventBus(log_path=root / DIR_RUNTIME / "CostEvents.jsonl", secret=_ledger_key())


def _cost_gate(root: Path) -> bool:
    """False when an explicitly configured spend cap circuit-breaks the lane."""
    if not _cost_caps_configured(root):
        return True
    from . import costguard, policy

    project = _policy_project(root)
    try:
        loaded = policy.load_for(project)
    except (OSError, UnicodeError, ValueError) as exc:
        print(
            f"teamwork: cost guard: repository policy is unreadable ({exc}); "
            "failing closed until it is fixed",
            file=sys.stderr,
        )
        return False
    tokens, usd = costguard.effective_spend(
        root,
        env_tokens=_env_int("TEAMWORK_COST_TOKENS"),
        env_usd=_env_float("TEAMWORK_COST_USD"),
    )
    decision = costguard.evaluate_spend(
        loaded,
        tokens=tokens,
        usd=usd,
        bus=_cost_bus(root),
    )
    return decision.allowed


def _selected_preset(root: Path) -> dict:
    """The opt-in preset overlay; empty without TEAMWORK_PRESET."""
    from . import presets

    name = _env_value("TEAMWORK_PRESET")
    if not name:
        return {}
    loaded = presets.load_presets(project_of(root))
    if not loaded:
        loaded = presets.load_presets(root)
    return presets.resolve_preset(loaded, name)


def _preset_roles(root: Path) -> list:
    """Roster roles from the selected preset; empty keeps the tier defaults."""
    from . import presets

    return presets.roles_for(_selected_preset(root))


def run_lesson_check(command: str, tree: Path) -> subprocess.CompletedProcess:
    """Run the check a lesson names, in the checkout the invoker is in.

    The command line is read the way a `PreflightCommand` is read (`_gate_argv`):
    one program keeps the no-shell path, a compound line goes to the host shell.
    """
    try:
        argv = _gate_argv(command)
    except ValueError as exc:
        die(f"--check is not quotable: {exc}", 2)
    from .io import killable_run

    try:
        return killable_run(
            argv,
            cwd=tree,
            timeout=LESSON_CHECK_TIMEOUT_SECONDS,
            shell=isinstance(argv, str),
        )
    except subprocess.TimeoutExpired:
        die(
            f"the --check command did not finish in {LESSON_CHECK_TIMEOUT_SECONDS}s: {command}",
            2,
        )
    except OSError as exc:
        die(f"the --check command could not start in {tree}: {exc}", 2)


def require_reason(force: str, what: str) -> str:
    """A gate override must carry a writeable reason; a blank one is refused."""
    reason = (force or "").strip()
    if not reason:
        die(
            f"--force needs a reason: --force '<why {what} must be overridden>'. "
            "The reason is recorded on the record, in the ledger, and surfaced by "
            "`audit`.",
            2,
        )
    return reason


_CALLER_VALIDATE_KINDS = frozenset({"authorizer", "resigner"})


def _enforce_capability(actor: str, kind: str, role: str = "", required_scope: str = "") -> None:
    if (os.environ.get("TEAMWORK_ENFORCE_CAPABILITIES") or "").strip() != "1":
        return
    from . import capabilities

    secret = (
        os.environ.get("TEAMWORK_CAPABILITY_SECRET")
        or os.environ.get("TEAMWORK_CAPABILITY_KEY")
        or ""
    )
    token = (os.environ.get("TEAMWORK_CAPABILITY_TOKEN") or "").strip()
    if not secret or not token:
        die(
            f"{kind}: TEAMWORK_ENFORCE_CAPABILITIES=1 requires TEAMWORK_CAPABILITY_SECRET "
            "and TEAMWORK_CAPABILITY_TOKEN",
            2,
        )
    resolved_role = role or (resolve_role(actor) if actor else "")
    kind_low = (kind or "").strip().lower()
    candidates: tuple[str, ...]
    if required_scope:
        candidates = (required_scope,)
    elif kind_low == "reviewer":
        candidates = ("review:verdict",)
    elif kind_low == "merger":
        candidates = ("review:verdict",)
    elif kind_low == "authorizer":
        candidates = ("*",)
    elif resolved_role:
        candidates = capabilities.scopes_for_role(resolved_role) or ("*",)
    else:
        candidates = ("*",)
    verdict: dict = {"ok": False, "reason": "missing_scope"}
    for scope in candidates:
        verdict = capabilities.verify_token(secret, token, scope)
        if verdict["ok"]:
            break
    if not verdict["ok"]:
        die(f"{kind}: capability token rejected ({verdict['reason']})", 2)
    subject = str(verdict.get("subject") or "").strip()
    if (
        actor
        and subject
        and pascal(subject) != pascal(actor)
        and pascal(subject) != pascal(resolved_role)
    ):
        die(
            f"{kind}: capability token subject {subject!r} does not match acting identity {actor!r}",
            2,
        )


def validate_actor(
    root: Path,
    value: str,
    kind: str = "actor",
    allow_role: bool = True,
    must_exist: bool = True,
    code: int = 1,
) -> tuple:
    """Resolve an actor to a real instance (or its role).

    Identity here is accountability, not cryptography: it must at least name an
    agent that exists. `--by Reviewer-1` names one instance; a bare role name is
    accepted only when exactly one instance of that role exists, and is refused as
    ambiguous otherwise.

    `allow_role=False` is the `feature` write mode (Architecture.md 13.2): the
    result is always an instance or a refusal, never a role name, because a role
    name satisfies no instance check. `code` is that verb's exit code - a `feature`
    write refuses with `2`, and every other caller keeps `die`'s `1`.
    """
    raw = (value or "").strip()
    if not raw:
        die(f"{kind} must name an agent (an existing instance, or its role)", code)
    role = resolve_role(raw)
    insts = instances_of(root, role)
    want = pascal(raw)
    for inst in insts:
        if pascal(inst) == want:
            if kind in _CALLER_VALIDATE_KINDS:
                _enforce_capability(inst, kind, role=role)
            return inst, role
    if insts and want == pascal(role):
        if len(insts) == 1:
            chosen = pascal(role) if allow_role else insts[0]
            if kind in _CALLER_VALIDATE_KINDS:
                _enforce_capability(chosen, kind, role=role)
            return chosen, role
        die(
            f"'{raw}' is ambiguous: the {role} role has several instances "
            f"({', '.join(insts)}). Name the one acting.",
            code,
        )
    if must_exist:
        known = sorted(i for r in list_roles(root) for i in instances_of(root, r))
        hint = ""
        if insts:
            hint = f" The {role} role has instances: {', '.join(insts)} - name one of them."
        die(
            f"unknown {kind} '{raw}'. Known agents: "
            + (", ".join(known) if known else "(none initialised)")
            + hint,
            code,
        )
    chosen = pascal(raw)
    if kind in _CALLER_VALIDATE_KINDS:
        _enforce_capability(chosen, kind, role=role)
    return chosen, role


def bind_caller(claimed: str, kind: str = "actor", scope: str = "") -> str:
    """Refuse an identity the running lane is not.

    ``TEAMWORK_AGENT`` is set by the lane supervisor and names the only identity
    a child process may act as. A human shell has no such variable and keeps the
    ``--by`` fallback. The check is about the caller, not the account: a process
    that runs as Developer cannot pass a review as Reviewer-1 merely by naming it.
    """
    env = (os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or "").strip()
    raw = (claimed or "").strip()
    if not env:
        _enforce_capability(raw, kind, required_scope=scope)
        return raw
    if not raw:
        _enforce_capability(env, kind, required_scope=scope)
        return env
    if pascal(env) != pascal(raw):
        die(
            f"{kind}: this process runs as {env}, not {raw}. One lane cannot act as "
            "another identity; run the command in the lane that owns the role.",
            2,
        )
    _enforce_capability(raw, kind, required_scope=scope)
    return raw


def check_claimant(root: Path, value: str, kind: str = "claim", role: str = "") -> str:
    """A holder must be a real instance (and, where relevant, of this role).

    A phantom leaks work and capacity; a holder from another role means the task
    silently left its own shared queue. The role check is only applied when the
    caller names the queue it belongs to (task/branch operations).
    """
    name = (value or "").strip()
    if not name or name == "-":
        return ""
    resolved = resolve_role(name)
    if role and resolved != resolve_role(role) and pascal(name) != pascal(role):
        die(
            f"{kind} '{name}' belongs to the {resolved} role, but this work is on "
            f"the {resolve_role(role)} queue. Claimants must come from the owning role."
        )
    known = known_instances(root)
    if not known:
        return name
    if pascal(name) in {pascal(i) for i in known}:
        return name
    if pascal(name) == pascal(resolved) and instances_of(root, resolved):
        return name
    print(
        f"# WARNING {kind} '{name}' is not an instance in this team "
        f"({', '.join(known)}); it is recorded but `audit` will flag it"
    )
    return name


def matching_tasks(root: Path, handle: str, role_hint: str = "") -> list:
    """Every (task, path, role, index) hit for a handle, across role queues.

    Task ids are unique per queue, not per workspace, so a bare ``T-0001`` can hit
    several bugs. Callers that must act on exactly one task refuse the ambiguity
    instead of taking the first match.
    """
    roles = [resolve_role(role_hint)] if role_hint else list_roles(root)
    hits = []
    for role in roles:
        path = task_file(root, role)
        tasks = parse_tasks(path)
        idx = find_task(tasks, handle)
        if idx is not None:
            hits.append((tasks[idx], path, role, idx))
    return hits


def _find_task_anywhere(root: Path, handle: str, role_hint: str = ""):
    """(task, path, role, index) for a task id on any role queue."""
    roles = [resolve_role(role_hint)] if role_hint else list_roles(root)
    for role in roles:
        path = task_file(root, role)
        tasks = parse_tasks(path)
        idx = find_task(tasks, handle)
        if idx is not None:
            return tasks[idx], path, role, idx
    return None, None, None, None


def set_task_status(
    root: Path,
    handle: str,
    status: str,
    *,
    note: str = "",
    by: str = "",
    paused_by: str = "",
) -> dict | None:
    """Set one task's status on whichever queue holds it; returns the record.

    Used by preemption (``paused``) and resume, which are supervisor actions on a
    task whose lane is gone: the role queue is the single writer, under its lock.
    ``paused_by`` is the message id that displaced the task, kept on the record so
    an operator reading the queue sees why it stopped, not only in the ledger.
    """
    task, path, role, idx = _find_task_anywhere(root, handle)
    if task is None:
        return None
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, handle)
        if idx is None:
            return None
        tasks[idx]["status"] = status
        if status == "paused":
            tasks[idx]["paused_by"] = paused_by
            tasks[idx]["paused_note"] = note
        else:
            tasks[idx]["paused_by"] = ""
            tasks[idx]["paused_note"] = ""
        tasks[idx]["updated"] = today_iso()
        write_tasks(path, tasks, role)
        updated = tasks[idx]
    ledger_append(
        root,
        "task.status",
        by or "ceo",
        handle,
        f"{status} [{updated.get('priority', 'P2')}] {updated.get('title', '')}"
        + (f" ({note})" if note else ""),
        "",
        role,
    )
    return updated


def lane_worktree(root: Path, agent: str, task_id: str) -> Path:
    """The one worktree a (instance, task) lane owns.

    Keyed by task as well as instance: handing a second task of one instance
    back the checkout a first task is still using makes two lanes share one
    writable tree, so the second commit lands on the first task's branch and
    `commit` refuses (one task, one branch) - A-0003.
    """
    base = root / DIR_RUNTIME / DIR_WORKTREES / safe_component(pascal(agent))
    return base / safe_component(str(task_id))


def team_relative(root: Path, path: Path) -> str:
    """A path as a store records it: relative to the team root, portable (K-0008).

    A record is read on another host and by a mask that redacts a high-entropy
    segment, so an absolute host path either breaks or points at nothing. The
    reader joins the stored form onto the team root (`resolve_team_relative`).
    """
    return path.relative_to(root).as_posix()


def resolve_team_relative(root: Path, value: str) -> Path:
    """The tree a stored path names, absolute on this host."""
    p = Path(value)
    return p if p.is_absolute() else root / p


def _ignore_toolchain(project: Path, names: tuple[str, ...]) -> None:
    """Make git ignore the toolchain links, in the shared exclude file.

    A `.venv/` or `venv/` rule matches a directory only, and a link is a file to
    git, so the link showed as untracked in the lane's `git status` and the review
    gate refused the branch as uncommitted work (T-0064). The exclude file lives in
    the common git dir, so one write covers every worktree, and it is local: no
    branch carries it.
    """
    raw = run_git(project, "rev-parse", "--git-common-dir").stdout.strip()
    if not raw:
        return
    common = Path(raw)
    path = (common if common.is_absolute() else project / common) / "info" / "exclude"
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    seen = {line.strip() for line in existing}
    missing = [f"/{name}" for name in names if f"/{name}" not in seen]
    if not missing:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    base = "\n".join(existing).rstrip()
    write_lf(path, (base + "\n" if base else "") + "\n".join(missing) + "\n")


def _link_toolchain(project: Path, worktree: Path) -> None:
    """Point a fresh worktree at the project's toolchain, so the gate command works.

    A worktree carries only tracked files, so `.venv/` (gitignored) is absent and a
    `PreflightCommand` written as `.venv/bin/ruff ...` cannot start there - which is
    how a lane ends up running the gate by hand with absolute paths. A link is
    enough, and a failure is not fatal: the gate check reports the missing program
    with its fix.
    """
    names = (".venv", "venv")
    for name in names:
        source = project / name
        target = worktree / name
        if not source.is_dir() or target.exists() or target.is_symlink():
            continue
        try:
            target.symlink_to(source, target_is_directory=True)
        except OSError:
            return
    _ignore_toolchain(project, tuple(n for n in names if (worktree / n).is_symlink()))


def task_worktree(root: Path, task: dict) -> Path | None:
    """The worktree a task records, resolved against the team root.

    The queue stores it **relative to the team root** on purpose: an absolute host
    path is disclosure to every lane that reads memory (the audit's F1) and the
    record mask can rewrite a directory path that looks high-entropy, which
    silently points the record at a tree that does not exist. An older record that
    still carries an absolute path is honoured, so no record is rewritten.
    """
    recorded = str(task.get("worktree") or "").strip()
    if not recorded:
        return None
    path = Path(recorded)
    return path if path.is_absolute() else root / path


def retire_branch(root: Path, here: Path, branch: str, force: bool = False) -> bool:
    """Delete a merged branch, retiring the worktree that holds it if needed."""
    flag = "-D" if force else "-d"
    r = run_git(here, "branch", flag, branch)
    if r.returncode != 0 and "used by worktree" in (r.stderr + r.stdout):
        target = branch_worktree(here, branch)
        wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
        if target is not None and target.resolve().is_relative_to(wt_root):
            run_git(here, "worktree", "remove", "--force", str(target))
            r = run_git(here, "branch", flag, branch)
    if r.returncode == 0:
        print(f"# deleted branch {branch}" + (" (squashed, so forced)" if force else ""))
        return True
    print(f"# could not delete branch {branch}: {r.stderr.strip() or r.stdout.strip()}")
    print(
        f"#   remove its worktree first: git worktree remove --force <path>, then "
        f"git branch -D {branch}"
    )
    return False


def retire_worktree(root: Path, project: Path, task: dict | None = None, branch: str = "") -> bool:
    """Remove the worktree a merged task owns, so nothing of it survives the merge.

    ``retire_branch`` removes a worktree only when git refuses to delete the branch
    because that tree holds it, so a worktree whose branch is already merged or gone
    stayed on disk as a stale checkout of a task nobody owns (D-20261117-CEO-2 c).
    The task record is the authority and only a path inside ``Runtime/Worktrees`` is
    ever removed.
    """
    tree = task_worktree(root, task) if task else None
    if tree is None and branch:
        tree = branch_worktree(project, branch)
    if tree is None:
        return False
    wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
    if not tree.resolve().is_relative_to(wt_root):
        return False
    if not tree.exists() and not _worktree_registered(project, tree):
        return False
    r = run_git(project, "worktree", "remove", "--force", str(tree))
    if r.returncode != 0:
        run_git(project, "worktree", "prune")
        if tree.exists():
            print(
                f"# could not remove the worktree {tree.name}: "
                f"{r.stderr.strip() or r.stdout.strip()}"
            )
            return False
    print(f"# retired worktree {team_relative(root, tree)}")
    return True


def _rebase_branch_onto_base(
    root: Path, project: Path, here: Path, base: str, branch: str, task: dict, producer: str = ""
) -> tuple[bool, str]:
    """Rebase the task branch onto the base it is about to join; (moved, error).

    ``pr merge`` lands by rebasing the branch onto the current base and
    fast-forwarding, so the base stays linear and the task is its one commit
    (D-20261117-CEO-2 b). The rebase runs in the worktree that holds the branch,
    because git refuses to check one branch out twice; when no tree holds it the
    merge refuses and names the rebase instead of rewriting a tree under another
    lane.
    """
    if run_git(project, "merge-base", "--is-ancestor", base, branch).returncode == 0:
        return False, ""
    tree = task_worktree(root, task) if task else None
    where = tree if tree is not None and tree.is_dir() else None
    if where is None and current_branch(here) == branch:
        where = here
    if where is None:
        return False, f"no worktree holds {branch}, so the rebase is the owner's step"
    r = run_git(where, "rebase", base, branch, env=_merge_commit_env(where, producer or "reviewer"))
    if r.returncode != 0:
        run_git(where, "rebase", "--abort")
        return False, (r.stderr.strip() or r.stdout.strip() or "git rebase failed")
    return True, ""


def _safe_ref(project: Path, ref: str) -> str:
    """A ref from a record, validated before git sees it (S-9).

    A task's ``branch`` field is written by the engine but a record file can be
    edited by hand, and ``git checkout``/``branch``/``worktree add`` accept a value
    that starts with ``-`` as an option. ``git check-ref-format`` on the fully
    qualified ref is git's own answer to "is this a branch name", so the gate is
    git's rule, not a second implementation of it, and it needs no repository.
    """
    value = (ref or "").strip()
    if not value or value.startswith("-"):
        die(f"refusing a branch name from a record: {ref!r} is empty or looks like an option")
    check = run_git(project, "check-ref-format", f"refs/heads/{value}")
    if check.returncode != 0:
        die(f"refusing a branch name from a record: {value!r} is not a valid branch name")
    return value


def _criteria_mutate(args, root: Path, path: Path, items: list) -> int:
    """add/verify/reopen/rm under criteria.lock, with a ledger record each."""
    if args.criteria_cmd == "add":
        import re as _re

        if not _re.fullmatch(r"AC-[A-Za-z0-9._-]+", (args.id or "").strip().upper()):
            die(
                f"criterion id '{args.id}' is not readable; use AC-<word> "
                "(letters, digits, dot, dash, underscore)"
            )
        if find_criterion(items, args.id) is not None:
            die(f"criterion {args.id} already exists")
        if not items and not has_enhanced(parse_prompt(prompt_path(root))):
            print(
                "teamwork: WARNING no enhanced prompt is recorded yet, so the request "
                "was not researched and improved before these criteria were frozen.\n"
                "  Record it: prompt record --original '<the user prompt verbatim>' "
                "--round '<what the research found>' --enhanced '<the improved prompt>' "
                "--by <you>\n"
                "  `loop` will not report STOP until it exists."
            )
        owner = args.owner or args.by or "ceo"
        owner, _r = validate_actor(root, owner, "criterion owner", must_exist=False)
        actor, _ar = validate_actor(root, args.by, "criterion author")
        items.append(new_criterion(args.id, args.text, owner))
        write_criteria(path, items)
        ledger_append(root, "criteria.add", actor, args.id.upper(), f"{args.text} (owner {owner})")
        print(f"# added {args.id.upper()}: {args.text}")
        return 0
    if args.criteria_cmd == "verify":
        idx = find_criterion(items, args.id)
        if idx is None:
            die(f"no criterion '{args.id}'", 2)
        c = items[idx]
        who, wrole = validate_actor(root, args.by, "verifier")
        if args.test:
            idx_t = find_test(parse_tests(tests_path(root)), args.test)
            trecs = parse_tests(tests_path(root))
            if idx_t is None:
                die(f"no test record '{args.test}'")
            tr = trecs[idx_t]
            if tr["status"] != "passing":
                die(
                    f"{tr['id']} is {tr['status']}, not passing: a criterion cannot "
                    "cite a test that has not passed"
                )
            if resolve_role(tr["owner"]) == wrole:
                die(
                    f"{tr['id']} was run by the owning role ({tr['owner']}): "
                    "verification must be independent"
                )
            args.evidence = f"{tr['id']} ({tr['layer']}/{tr['area']}): {tr['evidence']}"
        if not (args.evidence or "").strip():
            die(
                "verification needs --evidence '<command> @<rev> -> <result>' or "
                "--test <TS-id> of a passing record"
            )
        if not c.get("owner"):
            die(
                f"{c['id']} has no owner role, so independence cannot be checked; "
                "re-add it with --owner <role>"
            )
        if resolve_role(c["owner"]) == wrole:
            die(
                f"{who} is from the owning role ({wrole}) and cannot verify "
                f"{c['id']}; an independent role must verify it"
            )
        c.update(
            {
                "status": "verified",
                "verified_by": who,
                "verified": today_iso(),
                "evidence": args.evidence.strip(),
                "rev": args.rev or "",
            }
        )
        write_criteria(path, items)
        ledger_append(
            root,
            "criteria.verify",
            who,
            c["id"],
            f"{c['evidence'][:140]} (owner {c['owner']})",
            args.rev or "",
        )
        print(f"# {c['id']} verified by {who}: {c['evidence']}")
        return 0
    if args.criteria_cmd == "reopen":
        idx = find_criterion(items, args.id)
        if idx is None:
            die(f"no criterion '{args.id}'", 2)
        actor, _r = validate_actor(root, args.by, "actor")
        items[idx].update(
            {"status": "open", "verified_by": "", "verified": "", "evidence": "", "rev": ""}
        )
        write_criteria(path, items)
        ledger_append(
            root,
            "criteria.reopen",
            actor,
            items[idx]["id"],
            f"verification cleared: {args.reason or '-'}",
        )
        print(f"# {items[idx]['id']} reopened")
        return 0
    idx = find_criterion(items, args.id)
    if idx is None:
        die(f"no criterion '{args.id}'", 2)
    actor, arole = validate_actor(root, args.by, "actor")
    if arole != "ceo":
        args.force = require_reason(args.force, "removing a criterion that is not yours to remove")
    removed = items.pop(idx)
    write_criteria(path, items)
    ledger_append(
        root,
        "criteria.rm",
        actor,
        removed["id"],
        f"removed: {removed['text'][:100]}" + (f" FORCED: {args.force}" if args.force else ""),
    )
    print(f"# removed {removed['id']}")
    return 0


F_TESTS = "Tests.md"
F_TESTPLAN = "TestPlan.md"


def staffed_layers(root: Path) -> list:
    """Layers whose owning role actually has an instance."""
    return [ly for ly in TEST_LAYERS if instances_of(root, LAYER_OWNER[ly])]


def areas_in_use(root: Path) -> list:
    """Areas needing coverage: declared in the plan, in tests, or by finished task areas."""
    areas = set(parse_testplan(testplan_path(root)))
    areas |= {r["area"] for r in parse_tests(tests_path(root)) if r["area"]}
    for role in list_roles(root):
        for t in parse_tasks(task_file(root, role)):
            if t.get("area") and t["status"] in ("done", "review"):
                areas.add(t["area"])
    return sorted(a for a in areas if a)


def check_area(area: str, code: int = 1) -> str:
    """An area names the subject a layer covers: not a file path, not the layer itself.

    ``(layer, area)`` is a pair, so an area equal to a layer name makes the plan ask
    for that phantom area in every layer and reports a gap no lane can close. The
    repository directory the layers live in (``test``, ``tests``) is the same
    phantom by another spelling.
    """
    text = one_line(area).strip().lower()
    if area_looks_like_path(text):
        die(
            f"area '{text}' is a file path, not an area: name the subject the "
            "layer covers (e.g. 'ci-matrix'), not the test file",
            code,
        )
    if area_is_test_dir(text):
        die(
            f"area '{text}' is the tests directory, not an area: the pair is "
            "(layer, area), so name the subject the layer covers "
            "(e.g. 'ci-matrix')",
            code,
        )
    if area_is_layer(text):
        die(
            f"area '{text}' is a test layer, not an area: the pair is (layer, area), "
            "so name the subject the layer covers (e.g. 'merge-identity')",
            code,
        )
    return text


def required_layers_for(root: Path, area: str) -> list:
    """Required layers for an area.

    Default is the proportionate core set (unit + integration + acceptance),
    plus any layer whose role owns a deliverable in that area (declared with
    `tests require`). "Every staffed role must have at least one test record"
    is enforced once, globally, rather than per area.
    """
    plan = parse_testplan(testplan_path(root))
    if area in plan:
        declared = plan[area]
        if declared == [ALL_LAYERS_SENTINEL]:
            return list(staffed_layers(root)) or list(DEFAULT_REQUIRED_LAYERS)
        if declared:
            return declared
    staffed = staffed_layers(root)
    core = [ly for ly in DEFAULT_REQUIRED_LAYERS if ly in staffed]
    return core or staffed or list(DEFAULT_REQUIRED_LAYERS)


def area_plan_note(root: Path, area: str) -> str:
    """One line when ``area`` would open a test-plan gap, or ``""`` when it is covered.

    Measured on this project: a new area on a finished task makes `tests plan` require
    unit/integration/acceptance for it, and the gap blocks `loop` until a lane records
    the layers - three tasks paid a whole extra lane for it (K-0036). The note is
    printed where the area is chosen, so the author records the layers in the same
    task instead of discovering the gap at close.
    """
    if not area:
        return ""
    recorded = {
        record["layer"] for record in parse_tests(tests_path(root)) if record["area"] == area
    }
    required = required_layers_for(root, area)
    missing = [layer for layer in required if layer not in recorded]
    if not missing:
        return ""
    return (
        f"# note: area '{area}' has no test record for {', '.join(missing)}; once this "
        "task is done `tests plan` requires them. Record them in this task "
        f"(`tests add --layer <layer> --area {area}` then `tests run`), or reuse an "
        "existing area."
    )


def test_gaps(root: Path) -> list:
    """[(area, layer, reason)] for required layers that are not passing."""
    records = parse_tests(tests_path(root))
    by_key = {(r["layer"], r["area"]): r for r in records}
    gaps = []
    for area in areas_in_use(root):
        for layer in required_layers_for(root, area):
            owner = LAYER_OWNER.get(layer, "")
            staffed = bool(instances_of(root, owner))
            r = by_key.get((layer, area))
            if r is None:
                why = "missing"
                if not staffed:
                    why = (
                        f"missing: no {owner} instance exists (add one, or narrow "
                        f"it: tests require --area {area} --layers <...> --by ceo "
                        "--reason ...)"
                    )
                gaps.append((area, layer, why))
            elif r["status"] != "passing":
                gaps.append((area, layer, r["status"]))
    return gaps


def owner_for_layer(root: Path, layer: str) -> str:
    return LAYER_OWNER.get(layer, "")


def artifact_tree(root: Path, cwd: Path | None = None) -> Path:
    """The checkout a relative ``--artifact`` is read from: the invoker's own.

    A lane works in its own linked worktree, so the tree the command runs in is
    that worktree; from the base checkout it is the base checkout. Resolving
    against ``project_of(root)`` instead let a lane bind *main's* copy of a file
    it had changed, which made the digest prove nothing about the revision under
    review (R-22, T-0011).
    """
    return work_repo(root, cwd)


def project_trees(root: Path) -> list:
    """Every checkout of this project: the base checkout first, then its worktrees."""
    project = project_of(root)
    trees = [project.resolve()]
    if is_git_repo(project):
        for line in run_git(project, "worktree", "list", "--porcelain").stdout.splitlines():
            if line.startswith("worktree "):
                other = Path(line.split(" ", 1)[1].strip()).resolve()
                if other not in trees:
                    trees.append(other)
        return trees
    wt_root = root / DIR_RUNTIME / DIR_WORKTREES
    if wt_root.is_dir():
        for marker in sorted(wt_root.rglob(".git")):
            cand = marker.parent
            if cand.resolve() not in trees:
                trees.append(cand.resolve())
    return trees


def _tree_label(tree: Path, project: Path) -> str:
    """Name a checkout unambiguously: base and lane copies of a path read alike."""
    if tree.resolve() == project.resolve():
        return f"the base checkout ({project})"
    return f"the lane worktree {tree.name} ({tree})"


def _inside(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
    except ValueError:
        return False
    return True


MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


def artifact_digest(root: Path, raw: str, cwd: Path | None = None) -> str:
    """``rel:sha256[:16]:bytes`` for an evidence file that must exist right now.

    An evidence artifact is proof a later agent can re-open, so it has to live in
    the project and be bound to the revision: the digest is appended to the
    ledger, and changing the file after the fact breaks the match.

    A relative path is read from the tree the command runs in
    (:func:`artifact_tree`), never from the base checkout, and it may not resolve
    into a different checkout at all: a ``..`` climb, or a name only another tree
    has, is refused with both candidates named, because silently hashing the other
    tree's copy is the defect this rule closes. An absolute path is refused when
    your own tree has the same name - two candidate copies are exactly the silent
    choice this rule removes. A copy only one checkout has is unambiguous, so it
    binds: the team's shared ``.pi`` state and a lane's own new file are readable
    from anywhere.
    """
    import hashlib

    project = project_of(root).resolve()
    tree = artifact_tree(root, cwd).resolve()
    given = Path(raw).expanduser()
    trees = project_trees(root)
    path = (given if given.is_absolute() else tree / given).resolve()
    candidates = [t for t in [tree, *trees] if _inside(path, t)]
    holder: Path | None = max(candidates, key=lambda p: len(p.parts)) if candidates else None
    outside = holder is not None and holder != tree
    twin: Path | None = None
    if holder is not None and outside:
        twin = (tree / path.relative_to(holder)).resolve()
    if holder is not None and outside and not given.is_absolute():
        die(
            f"artifact {raw} resolves to {path}, outside the tree this command "
            f"runs in ({tree}), in {_tree_label(holder, project)}. A relative "
            "--artifact is read from your own tree, so pass a path inside it - or "
            "an absolute path if you mean another checkout's copy."
        )
    if holder is not None and twin is not None and twin.is_file():
        die(
            f"artifact {raw} is {path}, in {_tree_label(holder, project)}, while "
            f"your own tree has the same name at {twin}. A lane binds its own "
            "copy: the two are different files under one name, and the record "
            "would read as if it were yours."
        )
    if not path.is_file():
        rival = None
        if not given.is_absolute():
            rival = next((t for t in trees if t != tree and (t / given).is_file()), None)
        if rival is not None:
            die(
                f"artifact {raw} is not in your tree ({path}), but the same name "
                f"exists in {_tree_label(rival, project)} at {(rival / given).resolve()}. "
                "A relative --artifact is read from your own tree so a lane cannot "
                "bind the base checkout's copy of a file it changed; pass the path "
                "that exists here, or an absolute path if you mean that copy."
            )
        die(f"artifact not found: {raw} - evidence must name a file that exists")
    try:
        rel = path.relative_to(holder or tree)
    except ValueError:
        die(f"artifact outside the project: {raw} - keep evidence inside the repository")
    with path.open("rb") as handle:
        data = handle.read(MAX_ARTIFACT_BYTES + 1)
    if len(data) > MAX_ARTIFACT_BYTES:
        die(
            f"artifact {raw} is larger than {MAX_ARTIFACT_BYTES} bytes; "
            "evidence must name a file a reviewer can read in full"
        )
    return f"{rel.as_posix()}:{hashlib.sha256(data).hexdigest()[:16]}:{len(data)}"


def artifact_digests(root: Path, raws, cwd: Path | None = None) -> str:
    """Hash every ``--artifact`` path; one line, empty when none was given."""
    return ", ".join(artifact_digest(root, r, cwd) for r in (raws or []))


def require_ancestor(project: Path, older: str, newer: str) -> None:
    """The failure must precede the fix: ``older`` has to be a real ancestor."""
    if not is_git_repo(project):
        return
    for label, rev in (("pre", older), ("post", newer)):
        r = run_git(project, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        if r.returncode != 0:
            die(f"--{label}-rev '{rev}' is not a commit in this repository")
    if run_git(project, "merge-base", "--is-ancestor", older, newer).returncode != 0:
        die(
            f"--pre-rev {older} is not an ancestor of --post-rev {newer}: "
            "the failing run must come before the fix"
        )


def _tests_mutate(args, root: Path, path: Path, plan_path: Path) -> int:
    records = parse_tests(path)
    plan = parse_testplan(plan_path)
    force = getattr(args, "force", "") or ""
    if force and not force.strip():
        force = require_reason(force, "overriding a test-layer rule")
    if args.tests_cmd == "add":
        layer = args.layer.lower()
        if layer not in TEST_LAYERS:
            die(f"unknown layer '{layer}'. Layers: {', '.join(TEST_LAYERS)}")
        area = check_area(args.area or args.task or "general")
        for r in records:
            if r["layer"] == layer and r["area"] == area:
                die(
                    f"{r['id']} already covers {layer}/{area}: one record per layer "
                    "and area. Update it with `tests run` instead of adding a twin."
                )
        if force:
            force = require_reason(force, "declaring another role's layer")
        owner = args.owner or ""
        if owner:
            owner, orole = validate_actor(root, owner, "test owner")
            want = owner_for_layer(root, layer)
            if orole != want and not force:
                die(
                    f"{layer} tests belong to the {want} role (you passed {owner}). "
                    f"{LAYER_WHAT.get(layer, '')}"
                )
            if orole != want and force:
                print(
                    f"# FORCED: {getattr(args, 'by', '') or owner} declares the "
                    f"{layer} layer for another role's owner: {force}"
                )
        elif not args.no_owner_check:
            inst = instances_of(root, owner_for_layer(root, layer))
            if not inst:
                die(
                    f"no {owner_for_layer(root, layer)} instance exists to own {layer} tests. "
                    f"Add one: init --agents ...,{owner_for_layer(root, layer)}"
                )
            owner = inst[0]
        dup = [r for r in records if args.command and r["command"].strip() == args.command.strip()]
        if dup and not force:
            die(
                f"the same command is already run by {dup[0]['id']} "
                f"({dup[0]['layer']}/{dup[0]['area']}): one command per thing tested. "
                "Cite that record with `review --credit` instead of recording it twice, "
                "or pass --force '<why this layer needs its own run>'.",
                2,
            )
        rec = new_test_record(layer, area, owner, args.command, args.task)
        records.append(rec)
        write_tests(path, records)
        ledger_append(
            root,
            "tests.add",
            owner,
            rec["id"],
            f"{layer}/{area}: {args.command or '-'}" + (f" FORCED: {force}" if force else ""),
        )
        print(f"# added {rec['id']} {layer}/{area} owner={owner}")
        if LAYER_WHAT.get(layer):
            print(f"#   {layer}: {LAYER_WHAT[layer]}")
        return 0

    if args.tests_cmd == "run":
        idx = find_test(records, args.id)
        if idx is None:
            die(f"no test record '{args.id}'", 2)
        rec = records[idx]
        actor, arole = validate_actor(root, args.by, "test runner")
        want = owner_for_layer(root, rec["layer"])
        if arole != want and not force:
            die(
                f"{rec['id']} is a {rec['layer']} record owned by the {want} role; "
                f"{actor} is {arole}. A layer is designed and run by its own role."
            )
        if force:
            force = require_reason(force, "running another role's layer")
        if not (args.evidence or "").strip():
            die("a run needs --evidence '<command> @<rev> -> <result>'")
        grade = grades.evidence_grade(args.evidence)
        if args.result == "pass" and not force and grade in ("noise", "none"):
            die(
                f"a passing test run cannot carry {grade} evidence: {args.evidence.strip()!r}\n"
                "  A self-assessment is produced by a failing tree just as easily as by a\n"
                "  passing one. Record a result a program produced ('-> 12 passed',\n"
                "  'exit 0', '# issues: 0'), a pointer ('path:line', '@<rev>', TS-nnnn),\n"
                "  or pass --force '<why this run deliberately carries noise>'.",
                2,
            )
        artifacts = artifact_digests(root, getattr(args, "artifact", None))
        rec["status"] = "passing" if args.result == "pass" else "failing"
        rec["evidence"] = args.evidence.strip()
        if artifacts:
            rec["artifacts"] = artifacts
        if (getattr(args, "baseline", "") or "").strip():
            rec["baseline"] = args.baseline.strip()
        if (getattr(args, "replay", "") or "").strip():
            rec["replay"] = args.replay.strip()
        rec["rev"] = args.rev or ""
        rec["epoch"] = ctxepoch.epoch()
        rec["by"] = actor
        rec["updated"] = today_iso()
        if args.command:
            rec["command"] = args.command.strip()
        if force:
            rec["forced"] = f"run by {actor} ({arole}) for {want}: {force}"
        write_tests(path, records)
        ledger_append(
            root,
            "tests.run",
            actor,
            rec["id"],
            f"{rec['layer']}/{rec['area']} {rec['status']}: "
            f"{rec['evidence'][:120]}"
            + (f" | artifacts: {artifacts}" if artifacts else "")
            + (f" FORCED: {force}" if force else ""),
            rec["rev"],
        )
        print(f"# {rec['id']} {rec['layer']}/{rec['area']} -> {rec['status']} by {actor}")
        if artifacts:
            print(f"#   artifacts: {artifacts}")
        if rec["status"] == "failing":
            print("#   the owning role must fix it; a failing layer blocks STOP")
        return 0

    if args.tests_cmd == "repro":
        hits = matching_tasks(root, args.id, (getattr(args, "role", "") or "").strip())
        if not hits:
            die(f"no task '{args.id}' in any role queue")
        if len(hits) > 1:
            die(
                f"'{args.id}' exists on {len(hits)} queues "
                f"({', '.join(h[2] for h in hits)}): task ids are unique per queue, "
                "so name the defect's owner with --role <role>"
            )
        t, tpath, role, tidx = hits[0]
        actor, _arole = validate_actor(root, args.by, "repro author")
        pre_rev = (args.pre_rev or "").strip()
        post_rev = (args.post_rev or "").strip()
        pre = (args.pre_evidence or "").strip()
        post = (args.post_evidence or "").strip()
        if not (pre_rev and post_rev and pre and post):
            die(
                "a repro needs both sides:\n"
                "  --pre-rev <rev> --pre-evidence '<cmd> @<rev> -> <n> failed'\n"
                "  --post-rev <rev> --post-evidence '<cmd> @<rev> -> <n> passed'"
            )
        if pre_rev == post_rev:
            die("the pre-fix and post-fix revisions must differ")
        if "fail" not in pre.lower():
            die("--pre-evidence must show the failing run ('-> 3 failed', 'FAIL', 'exit 1')")
        if "pass" not in post.lower():
            die("--post-evidence must show the passing run ('-> 12 passed', 'PASS', 'ok')")
        require_ancestor(project_of(root), pre_rev, post_rev)
        artifacts = artifact_digests(root, getattr(args, "artifact", None))
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks = parse_tasks(tpath)
            tidx = find_task(tasks, args.task)
            if tidx is None:
                die(f"task '{args.task}' disappeared from {role} queue")
            t = tasks[tidx]
            t["repro"] = f"pre @{pre_rev} -> {pre} | post @{post_rev} -> {post}"
            if artifacts:
                t["repro_artifacts"] = artifacts
            t["repro_by"] = actor
            t["updated"] = today_iso()
            parts = [part for part in (t.get("forced", "") or "").split(" | ") if part]
            if force:
                t["forced"] = " | ".join(parts + [f"repro by {actor}: {force}"])
                dropped: list[str] = []
            else:
                dropped = [part for part in parts if part.startswith("repro by ")]
                t["forced"] = " | ".join(part for part in parts if not part.startswith("repro by "))
            write_tasks(tpath, tasks, role)
        ledger_append(
            root,
            "tests.repro",
            actor,
            t["id"],
            f"fail @{pre_rev} -> pass @{post_rev}"
            + (f" | artifacts: {artifacts}" if artifacts else "")
            + (f" FORCED: {force}" if force else ""),
            post_rev,
            role,
        )
        if dropped:
            ledger_append(
                root,
                "tests.repro.supersede",
                actor,
                t["id"],
                "a clean repro record supersedes the older override: " + " | ".join(dropped),
                post_rev,
                role,
            )
            print(
                f"# {t['id']} repro override cleared: fail -> pass now reproduces, "
                f"so the {len(dropped)} older note(s) are off the gate"
            )
        print(f"# {t['id']} repro proved by {actor}: fail @{pre_rev} -> pass @{post_rev}")
        return 0

    if args.tests_cmd == "require":
        area = check_area(args.area)
        layers = [x.strip().lower() for x in args.layers.split(",") if x.strip()]
        if not layers:
            die(
                "name at least one layer: --layers "
                + ",".join(staffed_layers(root) or list(TEST_LAYERS))
            )
        for ly in layers:
            if ly not in TEST_LAYERS:
                die(f"unknown layer '{ly}'. Layers: {', '.join(TEST_LAYERS)}")
        actor, arole = validate_actor(root, args.by, "actor")
        if arole not in ("architect", "ceo") and not force:
            die(
                f"only the Architect (with the CEO) declares required test layers "
                f"(you are {actor}). Use --force <reason> to override."
            )
        if force:
            force = require_reason(force, "declaring coverage from another role")
        if not (args.reason or "").strip() and not force:
            die(
                "declare coverage with --reason '<why these layers>': the decision is "
                "recorded and audited"
            )
        previous = ",".join(parse_testplan(plan_path).get(area, [])) or "(default)"
        plan[area] = layers
        write_testplan(plan_path, plan)
        ledger_append(
            root,
            "tests.require",
            actor,
            area,
            f"required layers {previous} -> {','.join(layers)}: "
            f"{args.reason or force}" + (f" FORCED: {force}" if force else ""),
        )
        print(f"# {area} must cover: {', '.join(layers)}")
        return 0

    if args.tests_cmd == "rm":
        idx = find_test(records, args.id)
        if idx is None:
            die(f"no test record '{args.id}'", 2)
        actor, arole = validate_actor(root, args.by, "actor")
        if arole != owner_for_layer(root, records[idx]["layer"]) and not force:
            die(
                f"only the {owner_for_layer(root, records[idx]['layer'])} role may "
                f"remove its own test record (you are {actor})"
            )
        removed = records.pop(idx)
        write_tests(path, records)
        ledger_append(
            root,
            "tests.rm",
            actor,
            removed["id"],
            f"removed {removed['layer']}/{removed['area']}"
            + (f" FORCED: {force}" if force else ""),
        )
        print(f"# removed {removed['id']} ({removed['layer']}/{removed['area']})")
        return 0

    if args.tests_cmd == "plan":
        print(f"# Test coverage plan ({root})")
        areas = areas_in_use(root)
        if not areas:
            print(
                "- no areas yet: declare requirements with "
                "'tests require --area <a> --layers unit,integration'"
            )
            return 3
        idx = {(r["layer"], r["area"]): r for r in records}
        cells = LAYER_CELL
        print(
            "# required per area: the core set ("
            + ",".join(DEFAULT_REQUIRED_LAYERS)
            + ") unless declared; every staffed role must also run its own layer "
            "at least once"
        )
        print("# " + "  ".join(f"{cells[ly]}={ly}" for ly in TEST_LAYERS))
        for area in areas:
            req = required_layers_for(root, area)
            row = []
            for layer in TEST_LAYERS:
                r = idx.get((layer, area))
                if r is None:
                    row.append(f"{cells[layer]}·" if layer not in req else f"{cells[layer]}?")
                else:
                    mark = {
                        "passing": "+",
                        "failing": "!",
                        "pending": ".",
                        "na": "-",
                    }.get(r["status"], "?")
                    row.append(f"{cells[layer]}{mark}")
            print(f"- {area:16s} " + " ".join(row))
        print("# marks: + passing   ! failing   . pending   ? missing   · not required")
        print()
        print("# role coverage (has the role designed, built and run any test?)")
        missing_roles = []
        for layer in TEST_LAYERS:
            owner = LAYER_OWNER[layer]
            if not instances_of(root, owner):
                continue
            mine = [r for r in records if r["layer"] == layer]
            passed = [r for r in mine if r["status"] == "passing"]
            print(
                f"- {owner:18s} {cells[layer]:5s} records={len(mine)} passing={len(passed)}"
                + ("   NO TESTS YET" if not mine else "")
            )
            if not mine:
                missing_roles.append(owner)
        if missing_roles:
            print(
                f"# ROLES WITHOUT TESTS: {', '.join(missing_roles)} - every agent "
                "must design, develop and run its own tests"
            )
        gaps = test_gaps(root)
        for area, layer, why in gaps:
            print(f"# GAP {area}/{layer}: {why}")
        return 1 if gaps else 0

    return _tests_list(args, root, records)


def _tests_list(args, root: Path, records: list) -> int:
    if not records:
        print(f"# no test records yet ({tests_path(root)})")
        print(
            "# each layer is added by its owning role: "
            "tests add --layer unit --area <a> --command '<cmd>'"
        )
        return 0
    if args.layer:
        records = [r for r in records if r["layer"] == args.layer]
    rev_filter = str(getattr(args, "rev", "") or "").strip().lower()
    if rev_filter:
        records = [r for r in records if record_revision(r).lower().startswith(rev_filter)]
    area_filter = str(getattr(args, "area", "") or "").strip().lower()
    if area_filter:
        records = [r for r in records if str(r.get("area") or "").strip().lower() == area_filter]
    full = bool(getattr(args, "full", False))
    print(f"# Tests ({root})")
    for r in records:
        rec_rev = record_revision(r) or "-"
        if full:
            print(
                f"- {r['id']} [{r['layer']}/{r['area']}] {r['status']:8s} "
                f"owner={r['owner'] or '-'} by={r['by'] or '-'}"
            )
            if r["command"]:
                print(f"    cmd: {r['command']}")
            if r["evidence"]:
                print(f"    evidence: {r['evidence']}")
            if r.get("repro"):
                print(f"    repro: {r['repro']}")
            if r.get("epoch"):
                print(f"    epoch: {r['epoch']}")
            if r.get("artifacts"):
                print(f"    artifacts: {r['artifacts']}")
        else:
            print(
                f"- {r['id']} [{r['layer']}/{r['area']}] {r['status']:8s} "
                f"rev={rec_rev} by={r['by'] or r['owner'] or '-'}"
            )
    gaps = test_gaps(root)
    if gaps:
        print(f"# {len(gaps)} coverage gap(s): see `tests plan`")
    return 0


def kind_is_governance(kind: str) -> bool:
    return kind in ("governance", "redline", "tribunal")


def _decision_ids_in(text: str) -> list:
    return re.findall(r"^##\s+(D-\d{8}-[A-Za-z0-9-]+)", text, re.MULTILINE)


def all_branch_decision_ids(root: Path) -> set:
    """Every decision id reachable from a branch tip, so ids are unique team-wide.

    A decision id is a project-wide identifier quoted by the archive and the ledger;
    allocating it from the current checkout alone lets two lanes on two branches
    write the same number and cite each other's record.
    """
    project = work_repo(root)
    if not is_git_repo(project):
        return set()
    names = run_git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads").stdout
    seen: set = set()
    for branch in (n.strip() for n in names.splitlines() if n.strip()):
        show = run_git(project, "show", f"{branch}:docs/Team/Decisions.md")
        if show.returncode == 0:
            seen.update(_decision_ids_in(show.stdout))
    return seen


def _heading_clip(text: str, limit: int) -> str:
    """A heading taken from the decision's own words, cut at a word boundary.

    The finding (T-0031) was a committed entry rendering as "... section 2 (c": a
    hard slice at 60 characters cut mid-word. A clip on whitespace keeps the
    heading readable and never adds characters the author did not write.
    """
    clean = one_line(text)
    if len(clean) <= limit:
        return clean
    cut = clean[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut or clean[:limit]).rstrip() + "..."


VIEW_CLIP_LIMIT = 600

ARCHIVE_VIEW_ENTRIES = 8

ARCHIVE_CLIP_FIELDS = (
    "- self-check: ",
    "- author evidence: ",
    "- reviewer evidence: ",
    "- findings history: ",
)


def view_text(value, full: bool) -> str:
    """Render one free-text evidence field for a machine view.

    Clipped to ``VIEW_CLIP_LIMIT`` characters unless the caller passed ``--full``;
    the stored record always holds the whole value, so nothing is lost - the
    clipped view only defers the detail to ``--full``.
    """
    text = str(value or "")
    return text if full else clip(text, VIEW_CLIP_LIMIT)


def archive_view_text(text: str, full: bool) -> str:
    """Clip the evidence-bearing lines of an archive listing, keep the rest."""
    if full:
        return text
    lines = []
    for line in text.split("\n"):
        for field in ARCHIVE_CLIP_FIELDS:
            if line.startswith(field):
                lines.append(field + clip(line[len(field) :], VIEW_CLIP_LIMIT))
                break
        else:
            lines.append(line)
    return "\n".join(lines)


def skill_body(
    name: str,
    owner_role: str,
    description: str,
    body: str,
    by: str,
    kind: str = "workflow",
    lesson: str = "",
    context: str = "",
) -> str:
    """A skill file that is safe to share: it cannot replace the team rules."""
    frontmatter = [
        f"name: {name}",
        f"description: {json.dumps(one_line(description), ensure_ascii=False)}",
        f"kind: {kind}",
    ]
    if kind == "mistake" and lesson:
        frontmatter.append(f"prevents: {lesson}")
    prevents = ""
    if kind == "mistake":
        quote = context.strip() or (
            "> <quote the mistake, its cause and the rule that replaces it>"
        )
        prevents = (
            "## Prevents\n\n"
            f"{lesson or '<lesson id>'}: the recorded mistake this workflow stops recurring.\n\n"
            f"{quote}\n\n"
        )
    front = "\n".join(frontmatter)
    return f"""---
{front}
---

# {name}

Owner role: **{owner_role}** (created by {by} on {today_iso()}).

Use this skill when: {description.strip()}

## Why this exists

This flow is repetitive, widely reused and must stay consistent across every
{owner_role} instance. Extracted once so it is executed the same way every time.

{prevents}## Steps

{body.strip() or "1. <fill in the steps this skill standardises>"}

## Evidence

Every run records command + revision + observed result, as the team requires.

## Guardrails

- This skill does not replace `AGENTS.md`, the red lines, or the quality gates.
  If it conflicts with them, they win and this file must be fixed.
- It never bypasses: self-check, independent review, the PR, or the Reviewer-only
  merge. It may not weaken or skip a test layer.
- Changing this skill is normal work: branch, commit with the fixed message style,
  PR, review, merge. Never edit it on `main`.
"""


LESSONS_LOCK = "lessons.lock"
SKILLS_LOCK = "skills.lock"
KNOWLEDGE_LOCK = "knowledge.lock"


def lessons_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / LESSONS_LOCK


def skills_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / SKILLS_LOCK


def knowledge_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / KNOWLEDGE_LOCK


def role_lessons(root: Path) -> list:
    """Every role's lesson records as ``(role, item, path)``, role order stable."""
    found = []
    for role in list_roles(root):
        path = lessons_path(root, role)
        for item in parse_lessons(path):
            found.append((role, item, path))
    return found


def find_lesson_anywhere(root: Path, handle: str):
    """Locate one globally unique lesson id across every role's Lessons.md."""
    for role, item, path in role_lessons(root):
        if item["id"].upper() == (handle or "").strip().upper():
            items = parse_lessons(path)
            index = find_lesson(items, handle)
            if index is not None:
                return role, index, items[index], path
    return None


def next_lesson_id(root: Path) -> str:
    """``L-`` plus four digits, allocated from every role's Lessons.md."""
    highest = 0
    for _role, item, _path in role_lessons(root):
        match = re.fullmatch(r"L-(\d{4,})", item["id"])
        if match:
            highest = max(highest, int(match.group(1)))
    return f"L-{highest + 1:04d}"


def print_lesson(item: dict) -> None:
    print(f"# {item['id']} - {item['mistake']}")
    for field in LESSON_FIELDS:
        print(f"- {field}: {item.get(field, '')}")


def _knowledge_kind(value: str, default: str = "") -> str:
    """The five kinds, or `default` when the flag was not given (16.5)."""
    raw = (value or default or "").strip().lower()
    if not raw:
        return default
    if raw not in KNOWLEDGE_KINDS:
        die(
            f"unknown knowledge kind '{value}'; choose one of {', '.join(KNOWLEDGE_KINDS)}",
            2,
        )
    return raw


def _knowledge_chain_end(items: list, start: str) -> str:
    """The id at the end of a superseded record's forward chain.

    A record carries at most one ``superseded_by`` edge and that edge always names
    a record created later (15.2), so walking it terminates; the guard is for a
    hand-edited file, which the command never writes.
    """
    index = find_knowledge(items, start)
    seen = set()
    while index is not None:
        current = items[index]
        if current["status"] != "superseded":
            break
        nxt = (current.get("superseded_by") or "").strip()
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        index = find_knowledge(items, nxt)
    if index is None:
        return start
    return items[index]["id"]


def ensure_gitignore(project: Path) -> list:
    """Add the teamwork entries that are missing. Never removes lines.

    An entry counts as present when an existing pattern already covers it, so a
    repository whose `.gitignore` has `.env.*` does not gain a redundant
    `.env.local`. A section header is only appended together with an entry it
    introduces, never on its own.
    """
    path = project / ".gitignore"
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    patterns = [
        line.strip() for line in existing if line.strip() and not line.strip().startswith("#")
    ]

    def covered(entry: str) -> bool:
        target = entry.rstrip("/")
        return any(
            pattern in (entry, target) or fnmatch(entry, pattern) or fnmatch(target, pattern)
            for pattern in patterns
        )

    sections: list[tuple[list, list]] = []
    for line in GITIGNORE_LINES:
        if line.strip().startswith("#"):
            sections.append(([line], []))
        else:
            if not sections:
                sections.append(([], []))
            sections[-1][1].append(line)

    added = []
    for headers, entries in sections:
        missing = [line for line in entries if not covered(line.strip())]
        if missing:
            added.extend(headers)
            added.extend(missing)
    if added:
        base = "\n".join(existing).rstrip()
        text = (base + "\n\n" if base else "") + "\n".join(added) + "\n"
        write_lf(path, text)
    return added


def ensure_repo(project: Path, commit: bool = True, quiet: bool = False) -> int:
    created = False
    if not is_git_repo(project):
        project.mkdir(parents=True, exist_ok=True)
        r = run_git(project, "init", "-b", "main")
        if r.returncode != 0:
            r = run_git(project, "init")
        if r.returncode != 0:
            die(f"git init failed: {r.stderr.strip()}")
        created = True
        if not quiet:
            print(f"teamwork: created git repository at {project}")
    else:
        if not quiet:
            print(f"teamwork: git repository already present at {project}")

    added = ensure_gitignore(project)
    if added and not quiet:
        print(f"teamwork: added {len(added)} rule(s) to .gitignore")

    ensure_longpaths(project)
    ensure_lfs(project, quiet=quiet)
    toplevel = run_git(project, "rev-parse", "--show-toplevel").stdout.strip()
    at_toplevel = bool(toplevel) and Path(toplevel).resolve() == project.resolve()
    if at_toplevel:
        local_email = run_git(project, "config", "--local", "user.email").stdout.strip()
        local_name = run_git(project, "config", "--local", "user.name").stdout.strip()
        if preset_identity(project) is None:
            name, email = role_identity("ceo")
            if not local_email:
                run_git(project, "config", "--local", "user.email", email)
            if not local_name:
                run_git(project, "config", "--local", "user.name", name)
    elif not quiet:
        print(
            f"teamwork: NOTE {project} is inside the git worktree {toplevel}; "
            "the team uses that repository and will not rewrite its local identity."
        )
    has_identity = True

    if commit and not created and is_git_repo(project):
        head = run_git(project, "rev-parse", "--verify", "--quiet", "HEAD")
        if head.returncode != 0:
            created = True
            if not quiet:
                print("teamwork: empty repository detected: making the initial commit")
    if commit and created and has_identity:
        run_git(project, "add", "-A")
        msg = build_commit_message(
            "ceo",
            {
                "type": "chore",
                "area": "repo",
                "task": "-",
                "producers": "CEO",
                "goal": "give the team a repository to archive staged project updates",
                "deliverable": "git repository, .gitignore, .gitattributes (Git LFS rules)",
                "why": "staged project output must be versioned and large binaries stored via LFS",
                "status": "initialised",
                "result": "git init + initial commit @HEAD",
            },
        )
        r = run_git(
            project,
            *_sign_args(project),
            *git_identity_args("ceo", project),
            "commit",
            "-q",
            "-F",
            "-",
            timeout=git_timeout(),
            env=dict(os.environ, **git_identity_env("ceo", project)),
            stdin_text=msg,
        )
        if r.returncode == 0 and not quiet:
            sha = run_git(project, "rev-parse", "--short", "HEAD").stdout.strip()
            print(f"teamwork: initial commit {sha}")
        elif r.returncode != 0 and not quiet:
            print(f"teamwork: initial commit skipped: {r.stderr.strip().splitlines()[:1]}")
    return 0


def _worktree_is_busy(root: Path, path: str) -> bool:
    """True when a lane is working here: a live slot lease or a claimed task.

    Liveness outranks every other signal. A lane that took a slot and is mid-task
    may hold nothing but an uncommitted file in a subdirectory, so the only honest
    test is "is an agent still attached to this worktree".
    """
    here = Path(path)
    rel = here.name
    names = {rel.casefold(), safe_component(rel).casefold()}
    slots = root / DIR_RUNTIME / DIR_SLOTS
    for provider_dir in slots.glob("*") if slots.is_dir() else []:
        for slot in provider_dir.glob("*.slot"):
            if slot.stem.casefold() in names:
                return True
            try:
                body = slot.read_text(encoding="utf-8")
            except OSError:
                continue
            if rel and rel.casefold() in body.casefold():
                return True
    for role in list_roles(root):
        path_q = role_dir(root, role) / F_TASKS
        for task in parse_tasks(path_q):
            if task.get("status") not in ("doing", "selfcheck"):
                continue
            claimed = str(task.get("claimed_by") or "")
            if claimed and claimed.casefold() in names:
                return True
            branch = str(task.get("branch") or "")
            if branch and branch == _worktree_branch(root, path):
                return True
    return False


def _worktree_recently_written(here: Path, now: float, stale_minutes: int) -> bool:
    """True when anything inside the worktree changed within the stale window.

    The top directory's mtime only moves when an entry is added or removed, so a
    lane that keeps editing files inside `build/` (often gitignored) looks idle.
    Walk a bounded sample of the tree and take the newest mtime instead: a live
    lane is by definition writing, and reclaiming a busy lane destroys work that
    no commit can restore.
    """
    newest = here.stat().st_mtime
    seen = 0
    for child in here.rglob("*"):
        seen += 1
        if seen > 5000:
            break
        try:
            newest = max(newest, child.stat().st_mtime)
        except OSError:
            continue
        if (now - newest) / 60 < stale_minutes:
            return True
    return (now - newest) / 60 < stale_minutes


def _worktree_registered(project: Path, path: Path) -> bool:
    """True when this exact path is a registered worktree of the repository.

    `git worktree list --porcelain` prints one `worktree <path>` record per
    checkout, so testing the whole listing for the path as a substring matches a
    sibling whose name merely starts with ours (`Developer-1` inside
    `Developer-10`) and skips the `git worktree add` the task then records as done.
    """
    wanted = {str(path), str(path.resolve())}
    listing = run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    for line in listing:
        if not line.startswith("worktree "):
            continue
        raw = line[len("worktree ") :].strip()
        if raw in wanted or str(Path(raw).resolve()) in wanted:
            return True
    return False


def _worktree_locked(project: Path, path: str) -> bool:
    """True when `git worktree lock` marks this worktree as pinned."""
    listing = run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    current = ""
    for line in listing:
        if line.startswith("worktree "):
            current = line[len("worktree ") :].strip()
        elif line.startswith("locked") and current == path:
            return True
    return False


def _worktree_branch(root: Path, path: str) -> str:
    """The branch a worktree has checked out, or '' when detached."""
    project = project_of(root)
    listing = run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    current = ""
    for line in listing:
        if line.startswith("worktree "):
            current = line[len("worktree ") :].strip()
        elif line.startswith("branch ") and current == path:
            return line[len("branch ") :].strip().removeprefix("refs/heads/")
    return ""


def reclaimable_worktrees(root: Path, stale_minutes: int) -> list:
    """Worktrees under our own runtime/scratch dirs that hold nothing anyone needs.

    A worktree is reclaimable when it is ours (under `.pi/`), NOT the main checkout,
    has a clean `git status`, and its HEAD is already reachable from main - so
    removing it cannot lose a commit. Age only decides when we look; reachability
    and a clean tree are what make the removal safe.
    """
    project = project_of(root)
    if not is_git_repo(project):
        return []
    now = time.time()
    out = []
    listing = run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    path = ""
    head = ""
    branch = ""
    for line in listing + ["worktree "]:
        if line.startswith("worktree "):
            if path and _worktree_reclaimable(root, path, head, branch, now, stale_minutes):
                out.append({"path": path, "head": head, "branch": branch})
            path = line[len("worktree ") :].strip()
            head = branch = ""
        elif line.startswith("HEAD "):
            head = line[len("HEAD ") :].strip()
        elif line.startswith("branch "):
            branch = line[len("branch ") :].strip().removeprefix("refs/heads/")
    return out


def _worktree_reclaimable(
    root: Path, path: str, head: str, branch: str, now: float, stale_minutes: int
) -> bool:
    project = project_of(root)
    here = Path(path)
    if not here.is_dir() or here.resolve() == project.resolve():
        return False
    pi_root = (project / TEAM_ROOT_DIR.split("/")[0]).resolve()
    try:
        if not here.resolve().is_relative_to(pi_root):
            return False
    except OSError:
        return False
    try:
        if _worktree_recently_written(here, now, stale_minutes):
            return False
    except OSError:
        return False
    status = run_git(here, "status", "--porcelain", "--ignored")
    if status.returncode != 0 or status.stdout.strip():
        return False
    if not head:
        return False
    if _worktree_is_busy(root, path):
        return False
    if _worktree_locked(project, path):
        return False
    return run_git(project, "merge-base", "--is-ancestor", head, DEFAULT_BASE).returncode == 0


def caller_agent(root: Path) -> str:
    """The lane that invoked the command, named by the worktree holding the cwd.

    A lane works inside `Runtime/Worktrees/<Agent>`, so that worktree's name is
    the caller. From the main checkout no single agent owns the tree and the
    result is empty - the caller then has to name its scope explicitly.
    """
    wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
    try:
        rel = Path.cwd().resolve().relative_to(wt_root)
    except (OSError, ValueError):
        return ""
    return rel.parts[0] if rel.parts else ""


def clean_scope(root: Path, agent: str = "", team_wide: bool = False) -> list:
    """Which lanes a clean may touch. Never more than was asked for.

    Scratch is one lane's private workspace, so the default scope is the caller
    alone and every unlink - the `--all` emptying and the `*.tmp`/`*.temp` pass -
    stays inside that lane's directory. `--team-wide` is the only way to reach
    every lane, and the locations it will touch are printed before the first
    unlink. There is no "guess and sweep" fallback: an unresolvable caller is
    refused, because the alternative is exactly the T-0005 defect - one lane's
    janitor run unlinking a peer's in-flight files, irreversibly.
    """
    agents = list_agents(root)
    if team_wide:
        return agents
    if agent:
        wanted = pascal(agent)
        for known in agents:
            if pascal(known) == wanted:
                return [known]
        die(f"no agent directory at {agent_dir(root, agent)}: check `teamwork agents`", 2)
    caller = caller_agent(root)
    if caller:
        for known in agents:
            if pascal(known) == pascal(caller):
                return [known]
    die(
        "clean needs a scope: run it from your lane worktree "
        f"({root / DIR_RUNTIME / DIR_WORKTREES}/<agent>), or pass --agent <name> to "
        "clean your own Scratch, or --team-wide to sweep every lane plus Global/ and "
        "Roles/ (the locations are printed before anything is removed)",
        2,
    )


def _shown_path(path: Path, project: Path) -> str:
    """A path as the operator sees it: relative to the project when it is inside."""
    try:
        return path.relative_to(project).as_posix()
    except ValueError:
        return str(path)


def clean_locations(root: Path, agents: list, team_wide: bool = False) -> list:
    """The directories one clean may unlink from: the lanes in scope and nothing else.

    An agent scope covers that lane's directory - its `Scratch/` plus its own
    stray temp files - and no other. `--team-wide` adds the team-shared working
    state, `Global/` and `Roles/`, where a temp file belongs to no lane in
    particular; `--all` still empties only `Scratch/`. Stray files sitting
    directly in `Agents/` belong to no lane and are left alone.
    """
    locations = [agent_dir(root, agent) for agent in agents]
    if team_wide:
        locations += [global_dir(root), roles_dir(root)]
    return locations


CITED_PATH = re.compile(r"[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+")


def clean_cited_paths(root: Path, project: Path) -> set[str]:
    """Every path token the team's own records cite: a cited path is evidence.

    A `tests run --artifact`, a `Tests.md` row, a task evidence line and a run log
    all name files inside the tree. Those names are the only durable trace that a
    file matters, so the janitor reads them before it unlinks anything: a path a
    record cites is never scratch, whatever it is called. Records live in the team
    root (`Agents/<X>/Runs/*.md`, `Roles/*/*.md`, `Knowledge.md`) and in the
    committed `docs/Team/` set, so both are read.
    """
    records = sorted(root.rglob("*.md"))
    docs = project.joinpath(*DIR_DOCS)
    if docs.is_dir():
        records += sorted(docs.glob("*.md"))
    cited: set[str] = set()
    for record in records:
        try:
            cited.update(CITED_PATH.findall(record.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return cited


def clean_is_evidence(path: Path, root: Path, cited: set[str]) -> bool:
    """Whether a path is evidence: inside `Artifacts/`, `Reports/`, `Runs/`, or cited."""
    rel = path.relative_to(root).as_posix()
    if any(part in EVIDENCE_DIRS for part in path.relative_to(root).parts[:-1]):
        return True
    return rel in cited


def require_runnable_task_graph(root: Path, role: str, tasks: list) -> None:
    """Refuse a write that would leave the task graph unrunnable.

    A dangling dep, a self-dependency or a cycle deadlocks the queue: `task next`
    then reports "no unclaimed executable task" as if the workload were empty,
    with no hint that the graph is the cause. The write is the only moment the
    operator still has the ids in hand, so the refusal happens there and names
    the offending task - for a cycle, its whole path.
    """
    problems = task_graph_problems(root, role, tasks)
    if not problems:
        return
    die(
        "refusing to write an unrunnable task graph:\n"
        + "\n".join(f"  - {problem}" for problem in problems)
        + "\n  fix a dependency with `task set <agent> <T-id> --deps ...`; "
        "`task check` reports the same problems for the whole team.",
        2,
    )


def _feature_add(root: Path, args) -> int:
    return _features_mod._feature_add(
        root, args, validate_actor_fn=validate_actor, ledger_append_fn=ledger_append
    )


def _feature_set(root: Path, args) -> int:
    return _features_mod._feature_set(
        root, args, validate_actor_fn=validate_actor, ledger_append_fn=ledger_append
    )


LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
BARE_URL_RE = re.compile(r"(?<![(\"'])(https?://[^\s<>)\]]+)")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
PLACEHOLDER_RE = re.compile(r"[<>{}\[\]]|full-url|example\.com|your-|\.\.\.")


def strip_code(text: str) -> str:
    """Drop fenced blocks and inline code so examples are not link-checked."""
    return INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), strip_fences(text))


EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "doi:", "ftp://")


def iter_markdown(project: Path) -> list:
    """Every markdown file a human might read, excluding caches and dependencies.

    The skip test is relative to ``project``. Testing the absolute parts instead
    silently skipped every file when the project itself lives under ``.pi`` (a
    per-instance worktree), which made ``links`` pass vacuously there.
    """
    out = []
    for p in project.rglob("*.md"):
        try:
            parts = p.relative_to(project).parts
        except ValueError:
            parts = p.parts
        if any(part in SKIP_DIRS for part in parts):
            continue
        out.append(p)
    return sorted(out)


QUOTED_EVIDENCE_FIELDS = (
    "- self-check: ",
    "- author evidence: ",
    "- reviewer evidence: ",
    "- findings history: ",
)

ARCHIVE_ENTRY_LINE_RE = re.compile(
    r"^- (?:date|priority|owner|reviewer|task / issue|area|branch / merge): "
)


def is_archive_record_path(rel: str) -> bool:
    """True for `Archive.md` and its `docs/Team/Archive/<YYYY-MM>-<n>.md` shards.

    Every segment carries the same verbatim quotations as the index, so the link
    check must strip them there too or a moved entry fails a gate it never broke.
    """
    rel = rel.replace("\\", "/").lstrip("./")
    if rel.endswith("Archive.md"):
        return True
    prefix = "/".join(DIR_DOCS) + "/Archive/"
    if not rel.startswith(prefix):
        return False
    name = rel[len(prefix) :]
    return "/" not in name and bool(re.fullmatch(r"\d{4}-\d{2}-\d+\.md", name))


def strip_quoted_evidence(rel: str, text: str) -> str:
    """Drop quoted evidence lines: a quotation is not a link the team maintains.

    ``archive_append`` copies another agent's findings and evidence verbatim, so an
    entry can contain any markdown the original had - including a link whose target
    exists in the author's revision but not in this tree, or a bare URL inside a
    quoted changelog. Checking those as authored links is wrong twice over: it fails
    a revision for text it did not write, and the remedy (hand-backticking every
    quotation) is a manual tax that already cost T-0032 and T-0035 and broke again on
    the next entry. The authored text of the document - titles, sections, every other
    line - is still checked in full.

    A quoted field is not one line: an agent's note is often several paragraphs, so
    the field runs from its bullet to the next bullet or the next entry heading. A
    line-based match left every continuation line authored, which put a bare URL from
    a quoted ``FIDELITY:`` paragraph back into the check at each merge (T-0061).
    """
    if not is_archive_record_path(rel):
        return text
    kept, quoting = [], False
    for line in text.split("\n"):
        if line.startswith(QUOTED_EVIDENCE_FIELDS):
            quoting = True
            kept.append(line.split(":", 1)[0] + ":")
            continue
        if quoting and (
            not line.strip() or line.startswith("## ") or ARCHIVE_ENTRY_LINE_RE.match(line)
        ):
            quoting = False
        kept.append("" if quoting else line)
    return "\n".join(kept)


def _document_text(path: Path, rel: str) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    return strip_code(strip_quoted_evidence(rel, raw))


def _link_targets(path: Path, rel: str = ""):
    text = _document_text(path, rel or path.name)
    for m in LINK_RE.finditer(text):
        yield m.group(1).strip(), m.group(2).strip()


def _resolve(path: Path, target: str) -> Path:
    target = target.split("#", 1)[0].strip()
    return (path.parent / target).resolve()


def link_report(project: Path, root: Path) -> dict:
    """Broken internal links, malformed/bare external links, missing back-links."""
    broken, external_bad, bare = [], [], []
    graph = {}
    files = iter_markdown(project)
    for path in files:
        rel = path.relative_to(project).as_posix()
        text = _document_text(path, rel)
        outs = set()
        for label, target in _link_targets(path, rel):
            if target.startswith("#"):
                continue
            if target.startswith(EXTERNAL_SCHEMES):
                if PLACEHOLDER_RE.search(target):
                    continue
                host = re.sub(r"^[a-z]+://", "", target).split("/")[0]
                if "." not in host and "localhost" not in host:
                    external_bad.append((rel, label, target))
                continue
            if target.startswith(("www.", "doi:")) or target.startswith("//"):
                external_bad.append((rel, label, target))
                continue
            if target.startswith("/"):
                broken.append((rel, label, target, "absolute path - use a relative link"))
                continue
            resolved = _resolve(path, target)
            if not resolved.exists():
                broken.append((rel, label, target, "target does not exist"))
                continue
            if resolved.suffix == ".md":
                try:
                    outs.add(resolved.relative_to(project).as_posix())
                except ValueError:
                    pass
        graph[rel] = outs
        text_without_links = LINK_RE.sub("", text)
        for m in BARE_URL_RE.finditer(text_without_links):
            url = m.group(1).rstrip(".,;")
            bare.append((rel, url))

    committed = set()
    for path in files:
        rel = path.relative_to(project).as_posix()
        if rel.startswith("docs/") or rel == "AGENTS.md":
            committed.add(rel)
    missing_back = []
    for src, outs in graph.items():
        if src not in committed:
            continue
        for dst in outs:
            if dst in committed and src not in graph.get(dst, set()):
                missing_back.append((src, dst))

    return {
        "files": [f.relative_to(project).as_posix() for f in files],
        "broken": broken,
        "external_bad": external_bad,
        "bare": bare,
        "missing_back": sorted(set(missing_back)),
        "links": sum(len(v) for v in graph.values()),
    }


def _section(key: str, title: str):
    return {"key": key, "title": title, "lines": [], "blockers": []}


def _stage_now(raw: str) -> datetime.datetime:
    """The clock the stage table is read at (``--now`` makes the panel replayable)."""
    text = (raw or "").strip()
    if not text:
        return datetime.datetime.now()
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        die(f"--now must be an ISO date or datetime, e.g. 2026-11-01 (got {text!r})")


def _task_exists(root: Path, task_id: str) -> bool:
    """True when some role queue holds this exact task id.

    An attention item that names a task is what releases that task in `stage`,
    so an id no queue holds would put a line on the panel that can never match.
    """
    wanted = task_id.upper()
    for role in list_roles(root):
        if any(t["id"].upper() == wanted for t in parse_tasks(role_dir(root, role) / F_TASKS)):
            return True
    return False


def _read_text_arg(inline: str, path: str) -> str:
    """The text from an inline argument, or from a file when a path is given."""
    if (path or "").strip():
        source = Path(path.strip())
        if not source.exists():
            die(f"--file path does not exist: {source}", 2)
        return source.read_text(encoding="utf-8")
    return inline


def gate_report(root: Path, stale_days: int = 2, full: bool = False) -> dict:
    """Every completion gate, with the detail a human needs to act on it.

    Evidence fields are clipped to ``VIEW_CLIP_LIMIT`` unless ``full`` is set: the
    records keep the whole value, and the gate only needs enough to decide.
    """

    def brief(value) -> str:
        return view_text(value, full)

    docs = docs_dir(root)
    sections = []
    names = list_roles(root)
    tasks = all_tasks(root)

    s = _section("prompt (researched and enhanced)", "the request the plan decomposes")
    prompt_records = parse_prompt(prompt_path(root))
    latest = latest_prompt(prompt_records)
    if latest is None:
        s["lines"].append("no prompt record: run the intake (`prompt record --original ...`)")
        if parse_criteria(criteria_path(root)):
            s["blockers"].append(
                "criteria are recorded but no prompt was researched and enhanced (`prompt record`)"
            )
    else:
        rounds = len(latest.get("rounds") or [])
        enhanced = bool((latest.get("enhanced") or "").strip())
        s["lines"].append(
            f"{latest['id']}: {rounds} research round(s); enhanced prompt "
            + ("recorded" if enhanced else "MISSING")
        )
        if not enhanced:
            s["blockers"].append(
                f"{latest['id']} has no enhanced prompt: research the request and record "
                "the improved prompt the plan decomposes"
            )
    sections.append(s)

    s = _section("questions (blocking)", "what the team must ask before it guesses")
    blocking = blocking_questions(parse_questions(questions_path(root)))
    if not blocking:
        s["lines"].append("none: no blocking question is open")
    for item in blocking:
        s["lines"].append(question_line(item))
        s["blockers"].append(
            f"blocking question {item['id']} is unanswered ({len(item['options'])} option(s)): "
            f"{one_line(item['text'])[:90]}"
        )
    sections.append(s)

    s = _section("criteria", "acceptance criteria (machine records)")
    criteria = parse_criteria(criteria_path(root))
    if not criteria:
        s["lines"].append(
            "NO CRITERIA RECORDED: the CEO writes them with "
            "`criteria add --id AC-1 --text '...' --owner <role> --by ceo`"
        )
        s["blockers"].append("no acceptance criteria recorded")
    else:
        done = 0
        for c in criteria:
            if c["status"] == "verified":
                done += 1
                s["lines"].append(
                    f"[x] {c['id']} {c['text']} "
                    f"({c['verified_by']} {c['verified']}: {brief(c['evidence'])})"
                )
            else:
                s["lines"].append(f"[ ] {c['id']} {c['text']} (status={c['status']})")
        if done != len(criteria):
            s["blockers"].append(f"{len(criteria) - done} acceptance criteria unverified")
    unchecked = []
    for fname in ("Project.md", "Plan.md"):
        fpath = docs / fname
        if not fpath.exists():
            continue
        for line in fpath.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(("- [ ]", "* [ ]")):
                unchecked.append(f"{fname}: {line.strip()[5:].strip()[:80]}")
    if unchecked:
        s["lines"].append(
            f"human view: {len(unchecked)} unchecked box(es) in the "
            "project docs (advisory; `criteria` is the gate)"
        )
    sections.append(s)

    s = _section("attention", "what needs a person")
    open_items = open_attention(parse_attention(attention_path(root)))
    for item in open_items:
        s["lines"].append(
            f"{item['id']} [{item['kind']}]"
            + (f" {item['task']}" if item["task"] else "")
            + f" {brief(item['text'])}"
        )
    if open_items:
        authorized = authorization_count(open_items)
        s["lines"].append(
            f"{len(open_items)} open attention item(s): {authorized} authorization, "
            f"{len(open_items) - authorized} informational"
        )
        if authorized:
            s["blockers"].append(
                f"{authorized} open attention item(s) need authorization: "
                + ", ".join(i["id"] for i in open_items if i["kind"] == "authorization")
            )
    else:
        s["lines"].append("none")
    sections.append(s)

    s = _section("tests", "test layers (each owned and run by its own role)")
    records = parse_tests(tests_path(root))
    if not records:
        s["lines"].append(
            "NO TEST RECORDS: each layer is added by its owning role: "
            "`tests add --layer <" + "|".join(TEST_LAYERS) + ">`"
        )
        s["blockers"].append("no layered test records")
    else:
        for r in records:
            mark = {"passing": "[x]", "failing": "[!]", "pending": "[ ]", "na": "[-]"}.get(
                r["status"], "[?]"
            )
            s["lines"].append(
                f"{mark} {r['id']} {r['layer']}/{r['area']} "
                f"owner={r['owner']} by={r['by'] or '-'}"
                + (f"  {brief(r['evidence'])}" if r["evidence"] else "")
            )
        failing = [r for r in records if r["status"] == "failing"]
        if failing:
            s["blockers"].append(f"{len(failing)} test layer(s) failing")
        unknown_tests = [r for r in records if r["status"] not in TEST_STATUSES]
        if unknown_tests:
            s["lines"].append("UNKNOWN TEST STATUS: " + ", ".join(r["id"] for r in unknown_tests))
            s["blockers"].append(f"{len(unknown_tests)} test record(s) have an unknown status")
    gaps = test_gaps(root)
    for area, layer, why in gaps:
        s["lines"].append(f"GAP {area}/{layer}: {why}")
    if gaps:
        s["blockers"].append(f"{len(gaps)} required test layer(s) missing or not passing")
    idle = idle_test_roles(root, records)
    has_work = bool(areas_in_use(root)) or bool(records)
    if idle and has_work:
        s["lines"].append(
            f"every staffed role must test its own layer; no tests yet from: {', '.join(idle)}"
        )
        s["blockers"].append(f"{len(idle)} role(s) have not designed or run any test")
    elif idle:
        s["lines"].append(
            f"{len(idle)} role(s) have no tests yet; nothing to test until work starts"
        )
    sections.append(s)

    s = _section("work", "work in flight")
    buckets: dict = {k: [] for k in ("todo", "doing", "paused", "selfcheck", "blocked", "review")}
    invalid = []
    for role, t in tasks:
        if t["status"] in buckets:
            buckets[t["status"]].append((role, t))
        elif t["status"] not in ("done", "dropped"):
            invalid.append((role, t))
    open_work = 0
    for status, items in buckets.items():
        open_work += len(items)
        s["lines"].append(f"{status}: {len(items)}")
        for role, t in sorted(items, key=lambda x: PRIORITY_ORDER.get(x[1]["priority"], 9))[:6]:
            s["lines"].append(f"    {role} {t['id']} [{t['priority']}] {t['title']}")
    if open_work:
        s["blockers"].append(f"{open_work} task(s) not finished")
    for role, t in invalid:
        s["lines"].append(f"INVALID STATUS {role} {t['id']} status={t['status']!r} {t['title']}")
    if invalid:
        s["blockers"].append(f"{len(invalid)} task(s) have an unknown status")
    sections.append(s)

    s = _section("review", "awaiting independent review")
    awaiting = [
        (r, t)
        for r, t in tasks
        if t.get("review", "required") != "na"
        and t.get("review_status") != "passed"
        and t["status"] in ("review", "done")
    ]
    if awaiting:
        for role, t in sorted(awaiting, key=lambda x: PRIORITY_ORDER.get(x[1]["priority"], 9)):
            s["lines"].append(
                f"{role} {t['id']} {t['title']} (review_status={t.get('review_status', 'pending')})"
            )
        s["blockers"].append(f"{len(awaiting)} deliverable(s) not review-passed")
    else:
        s["lines"].append("none")
    sections.append(s)

    s = _section("churn", "review churn")
    churn = [
        (r, t)
        for r, t in tasks
        if int(t.get("review_fails") or 0) >= REVIEW_FAIL_LIMIT
        and t["status"] not in ("done", "dropped")
    ]
    disputes = parse_disputes(disputes_path(root))
    for role, t in churn:
        escalated = any(
            d["task"] and d["task"].upper() == t["id"].upper() and d["status"] != "resolved"
            for d in disputes
        )
        s["lines"].append(
            f"{role} {t['id']} has failed review "
            f"{t['review_fails']}x ({t['title']})" + (" - dispute open" if escalated else "")
        )
        if not escalated:
            s["blockers"].append(
                f"{t['id']} failed review {t['review_fails']}x without a dispute: escalate it"
            )
    if not churn:
        s["lines"].append("none")
    sections.append(s)

    s = _section("branches", "branches (merge and retire)")
    project = project_of(root)
    unmerged, leftover = [], []
    if is_git_repo(project):
        for role, t in tasks:
            b = t.get("branch")
            if not b or t["status"] == "dropped":
                continue
            if t.get("merge_commit"):
                if branch_exists(project, b):
                    leftover.append((role, t))
            else:
                unmerged.append((role, t))
        for role, t in unmerged[:8]:
            s["lines"].append(
                f"UNMERGED {role} {t['id']} [{t['status']}] {t['branch']} "
                f"pr={t.get('pr') or '-'} review={t.get('review_status')}"
            )
        for role, t in leftover[:8]:
            s["lines"].append(
                f"STILL OPEN {role} {t['id']} {t['branch']} merged at "
                f"{t['merge_commit']}: retire it "
                "(`pr merge --pr <id> --by <Reviewer> --delete-branch`)"
            )
        if unmerged:
            s["blockers"].append(f"{len(unmerged)} branch(es) not merged into {DEFAULT_BASE}")
        if leftover:
            s["blockers"].append(f"{len(leftover)} merged branch(es) not deleted")
    if not s["lines"]:
        s["lines"].append("none")
    sections.append(s)

    s = _section("integrity", "gate overrides, provenance and liveness")
    forced, unprovenanced, silent = [], [], []
    for role, t in tasks:
        if t.get("forced") and t["status"] not in ("done", "dropped"):
            forced.append(f"{t['id']} ({role}): {t['forced']}")
        if (
            t["status"] in ("doing", "selfcheck")
            and t.get("claimed_by")
            and days_since(t["updated"]) >= stale_days
        ):
            lease = find_slot_provider(root, t["claimed_by"])
            silent.append(
                f"{role} {t['id']} held by {t['claimed_by']} with no update "
                f"for {days_since(t['updated'])}d"
                + (f" (lease {lease})" if lease else " (no lease)")
                + f": reclaim with `task reclaim {role} {t['id']} --as "
                "<other> --reason ...`"
            )
    sources: list[tuple[str, Path, Path | None]] = [
        (role, role_dir(root, role) / F_SHORT, role_dir(root, role) / F_LONG) for role in names
    ]
    sources.append(("global", global_dir(root) / F_GLOBAL, None))
    for owner, short_p, long_p in sources:
        for f in (short_p, long_p):
            if f is None:
                continue
            for e in parse_memory(f):
                if e.get("body") and not e.get("by"):
                    unprovenanced.append(f"{owner}/{e.get('key') or e.get('id')}")
    for x in forced[:6]:
        s["lines"].append(f"FORCED {x}")
    if unprovenanced:
        s["lines"].append(
            f"{len(unprovenanced)} memory entr(y/ies) without `by` "
            f"provenance, e.g. {', '.join(unprovenanced[:3])}"
        )
    for x in silent[:6]:
        s["lines"].append(x)
    if forced:
        s["blockers"].append(f"{len(forced)} gate override(s) in force")
    if unprovenanced:
        s["blockers"].append(f"{len(unprovenanced)} memory entr(y/ies) lack provenance")
    if silent:
        s["lines"].append(
            f"{len(silent)} task(s) look abandoned; reclaim them or release the claim"
        )
    if not s["lines"]:
        s["lines"].append("none")
    sections.append(s)

    s = _section("disputes", "open disputes")
    open_disputes = [d for d in disputes if d["status"] != "resolved"]
    for d in open_disputes:
        s["lines"].append(
            f"{d['id']} round={d['round']}/{MAX_ROUNDS} "
            f"{'ESCALATED ' if d['escalated'] else ''}{d['topic']}"
        )
    if open_disputes:
        s["blockers"].append(f"{len(open_disputes)} unresolved dispute(s)")
        tribunal_needed = [d for d in open_disputes if d["escalated"] or d["round"] >= MAX_ROUNDS]
        if tribunal_needed:
            s["blockers"].append(
                f"{len(tribunal_needed)} dispute(s) need the "
                f"tribunal: {', '.join(required_tribunal(root))}"
            )
    else:
        s["lines"].append("none")
    sections.append(s)

    s = _section("roster", "roster gaps")
    for role in names:
        if not instances_of(root, role):
            s["lines"].append(
                f"the {role} role has state but no instance: add one or the layer stays untested"
            )
    if not s["lines"]:
        s["lines"].append("none")
    sections.append(s)

    s = _section("ledger", "audit trail")
    with _try_ledger_lock(root) as acquired:
        if acquired:
            records = ledger_read(root)
            behind = _cache_behind_locked(root, records)
            problems = ledger_verify(root, _locked=True, records=records, report_cache_lag=False)
        else:
            records = []
            behind = False
            problems = []
    if not acquired:
        s["lines"].append("NOTE not judged while a writer is appending")
        s["blockers"].append("audit trail not judged while a writer is appending")
    else:
        if behind:
            s["lines"].append(
                "NOTE the head cache lags the ledger (a crash artefact, not tampering); "
                "repair it with `teamwork.py ledger verify --reconcile` - mention it in "
                "the risk register if it recurs"
            )
        records_n = len(_ledger_valid(records))
        if problems or not records_n:
            for pb in problems or ["ledger is empty"]:
                s["lines"].append(f"PROBLEM {pb}")
            s["blockers"].append("the audit trail is missing or altered")
        else:
            s["lines"].append(f"{records_n} records, chain intact")
    sections.append(s)

    return {
        "sections": sections,
        "blockers": [b for sec in sections for b in sec["blockers"]],
        "forced": forced,
        "silent": silent,
        "unprovenanced": unprovenanced,
    }


LOOP_CLIP_LIMIT = 220


ARCHIVE_HEADER = (
    "# ARCHIVE - accepted results\n\n"
    "Owner: CEO. Appended automatically when a task passes independent review. The\n"
    "team's evidence ledger: what shipped, by whom, verified how, at which revision.\n"
    "Gate order: owner self-check -> Reviewer verdict -> entry below.\n"
)


def archive_path(root: Path) -> Path:
    return docs_dir(root) / "Archive.md"


def archive_write_repo(root: Path, t: dict) -> Path:
    """The work tree the archive entry for ``t`` must be written in.

    An archive entry is project output, so it belongs on the base branch: that is
    the branch whose history records what shipped, and it is the branch the merge
    advances. Writing it wherever the command happened to run puts it on a lane
    branch (where it is lost when the branch is retired) or leaves it uncommitted
    in an unrelated checkout, and after the merge the base has no entry at all.
    So the entry is written in the work tree that holds the task's base branch,
    falling back to the project root when no work tree has it checked out (then
    ``pr merge`` re-creates the entry on the base before it commits the records).
    """
    project = project_of(root)
    base = (t.get("base") or "").strip() or DEFAULT_BASE
    wt = branch_worktree(project, base) if is_git_repo(project) else None
    return wt if wt is not None else project


def archive_ensure_entry(root: Path, owner: str, t: dict, repo: Path | None = None) -> str:
    """Guarantee ``repo``'s archive names the task, appending if needed.

    The review pass writes the entry, but it writes it in whatever work tree it
    ran in - historically a lane branch. By merge time the base branch then has
    no entry for the branch at all, so the merge has nothing to repoint and the
    base keeps no record that the work shipped. ``pr merge`` calls this after it
    switches to the base: when the entry is already there nothing changes, and
    when it is missing the accepted-results entry is appended on the base and
    rides along in the same ``chore(records)`` commit as the other records.

    A task with no branch is deduplicated by its own heading (``## T-0001 ``)
    rather than by a ``- branch / merge:`` line, because its entry has no branch
    to match: it is written once and a second ensure is a no-op.
    """
    branch = (t.get("branch") or "").strip()
    path = (repo or project_of(root)).joinpath(*DIR_DOCS) / "Archive.md"
    heading = f"## {t['id']} "
    prefix = "- branch / merge: "
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if not branch and any(line.startswith(heading) for line in text.split("\n")):
            return f"# archive: {t['id']} already has an entry on the base"
        for line in text.split("\n"):
            if not line.startswith(prefix):
                continue
            entry_branch, _, _merge = line[len(prefix) :].rstrip().rpartition(" / ")
            if branch and entry_branch == branch:
                return f"# archive: {branch} already has an entry on the base"
    archive_append(root, owner, t, repo=repo)
    return f"# archive: wrote the accepted-results entry for {branch or t['id']} on the base"


def commit_records_entry(root: Path, t: dict, by: str) -> str:
    """Commit a branchless pass's archive entry on the base branch.

    A task with no branch never reaches ``pr merge``: nothing integrates, so the
    entry the pass wrote stays uncommitted in whichever work tree held the base
    and the base archives nothing (L-0001: two accepted deliverables with no
    entry, restored by a reviewer's hand). The pass commits it itself, with the
    same ``chore(records)`` commit the merge writes, and only that one path.
    """
    repo = archive_write_repo(root, t)
    base = (t.get("base") or "").strip() or DEFAULT_BASE
    if current_branch(repo) != base:
        return (
            f"# archive: entry written, but {base} is not checked out here, so it "
            "stays uncommitted until a merge or a rebase lands it"
        )
    owned = _merge_owned_paths(repo, t["id"])
    dirty = [rel for rel in owned if rel in _uncommitted_paths(repo)]
    if not dirty:
        return "# archive: entry already committed on the base"
    producer, fallback_note = _producer_commit_identity(t)
    message = build_commit_message(
        producer,
        {
            "type": "chore",
            "area": "records",
            "task": t["id"],
            "producers": t.get("claimed_by") or by,
            "goal": f"record the accepted result of {t['id']}",
            "deliverable": ", ".join(dirty),
            "why": "a branchless deliverable never merges, so its entry needs its own commit",
            "status": "recorded",
            "result": f"review {t.get('review_status')} by {by}" + fallback_note,
        },
    )
    run_git(repo, "add", "--", *dirty)
    committed = run_git(
        repo,
        *git_identity_args(producer, repo),
        *_sign_args(repo, root),
        "commit",
        "-q",
        "-F",
        "-",
        "--",
        *dirty,
        timeout=git_timeout(),
        env=_merge_commit_env(repo, producer),
        stdin_text=message,
    )
    if committed.returncode != 0:
        run_git(repo, "reset", "-q", "--", *dirty)
        die(
            "could not commit the accepted-results entry (a hook or config "
            "blocked it)" + _signing_hint(repo, root) + "; "
            "the entry stays in the work tree for a retry:\n  "
            + (committed.stderr.strip() or committed.stdout.strip() or "(no output)").replace(
                "\n", "\n  "
            )
        )
    return f"# archive: committed the accepted-results entry for {t['id']} on {base}"


def archive_append(root: Path, owner: str, t: dict, repo: Path | None = None) -> str:
    """Append an accepted-results entry for ``t`` and say where it was written.

    ``repo`` is the work tree to write in; it defaults to the work tree holding
    the task's base branch (see ``archive_write_repo``), so the entry lands on
    the branch the merge will advance and its records commit can pick it up.
    """
    base_repo = repo or archive_write_repo(root, t)
    path = base_repo.joinpath(*DIR_DOCS) / "Archive.md"
    title = mask_personal_names(mask_secret_shapes(t["title"]))
    quoted = {
        "title": title,
        "self-check": _quoted(t, "self_note"),
        "author evidence": _quoted(t, "evidence"),
        "reviewer evidence": _quoted(t, "review_evidence"),
        "findings history": _quoted(t, "findings"),
        "owner": owner,
        "claimed by": t.get("claimed_by") or owner,
        "reviewer": t.get("reviewer") or "reviewer",
        "task / issue": t.get("shared") or "-",
        "area": t.get("area") or "-",
        "branch": t.get("branch") or "-",
    }
    for label, value in quoted.items():
        if personal_name_match(value):
            die(
                f"refusing to record {t['id']} (review failure): its {label} field "
                "still names a person after masking; fix the task record - nothing "
                "was written or committed"
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"## {t['id']} · {quoted['title']}  ({owner})",
        f"- date: {today_iso()}",
        f"- priority: {t['priority']}",
        f"- owner: {owner} role (work by: {quoted['claimed by']})",
        f"- reviewer: {quoted['reviewer']}",
        f"- task / issue: {quoted['task / issue']}",
        f"- area: {quoted['area']}",
        f"- self-check: {quoted['self-check']}",
        f"- author evidence: {quoted['author evidence']}",
        f"- reviewer evidence: {quoted['reviewer evidence']}",
        f"- findings history: {quoted['findings history']}",
        f"- branch / merge: {quoted['branch']} / pending",
        "",
    ]
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "archive.lock"):
        if not path.exists():
            write_lf(path, ARCHIVE_HEADER + "\n")
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            if not path.read_text(encoding="utf-8").endswith("\n\n"):
                fh.write("\n")
            fh.write("\n".join(lines))
    try:
        return str(path.relative_to(project_of(root)))
    except ValueError:  # pragma: no cover
        return str(path)


def archive_set_merge_sha(root: Path, branch: str, sha: str, repo: Path | None = None) -> str:
    """Point the archive entry of a merged branch at the real merge revision.

    ``archive_append`` runs when the review passes - before anyone has merged -
    so it can only write ``pending`` in the ``branch / merge`` field. Once
    ``pr merge`` has produced the revision, that one field is rewritten in
    place: the entry is located by the branch written in its own
    ``- branch / merge:`` line, no other line is touched, and a repeat call
    with the same sha changes nothing (a re-run of the close-out is safe).
    Returns the line the caller prints, including the no-match case.

    ``repo`` is the work tree that holds the archive file to edit. It defaults
    to the project root, but ``pr merge`` passes the work tree the merge landed
    in so the rewrite follows the base branch instead of whichever checkout
    happens to sit at the project root.

    Only the *pending* entry is repointed, and of several pending entries for
    the same branch only the last one: a task reworked after a merge reuses its
    branch name, so its second archive entry names the same branch as the first.
    Rewriting every match would overwrite the earlier merge revision with the
    newer one and destroy the record of the first merge.
    """
    path = (repo or project_of(root)).joinpath(*DIR_DOCS) / "Archive.md"
    if not path.exists():
        return f"# archive: no archive file yet, so {branch} has no entry to update"
    separator = " / "
    prefix = "- branch / merge: "
    pending = "pending"
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "archive.lock"):
        lines = path.read_text(encoding="utf-8").split("\n")
        matched: list = []
        pending_lines: list = []
        recorded: list = []
        for index, line in enumerate(lines):
            if not line.startswith(prefix):
                continue
            field = line[len(prefix) :].rstrip()
            entry_branch, _, entry_merge = field.rpartition(separator)
            if entry_branch != branch:
                continue
            matched.append(index)
            if entry_merge == pending:
                pending_lines.append(index)
            else:
                recorded.append(entry_merge)
        rewritten: list = []
        if pending_lines:
            index = pending_lines[-1]
            lines[index] = f"{prefix}{branch}{separator}{sha}"
            rewritten.append(index)
            atomic_write(path, "\n".join(lines))
    if not matched:
        return (
            f"# archive: no entry names branch {branch}, so nothing points at {sha} "
            "(the entry is written by the review pass)"
        )
    if not pending_lines:
        if sha in recorded:
            return f"# archive: {branch} already records the merge at {sha} (no change)"
        return (
            f"# archive: {branch} has no entry awaiting its merge revision (already "
            f"recorded: {', '.join(recorded) or 'none'}), so nothing points at {sha}"
        )
    if len(pending_lines) > 1:
        return (
            f"# archive: entry for {branch} now records the merge at {sha} "
            f"({len(pending_lines)} entries awaited one; the latest was updated)"
        )
    return f"# archive: entry for {branch} now records the merge at {sha}"


def commit_archive_merge_sha(
    root: Path, here: Path, branch: str, sha: str, pr: dict, merger: str
) -> str:
    """Repoint the archive entry at the merge revision AND commit that rewrite.

    Rewriting the work tree alone leaves ``pending`` in the base branch's HEAD,
    makes the next merge in the same repository die on
    ``git checkout <base>`` ("local changes would be overwritten"), and lets a
    later, unrelated commit absorb the edit - an author's commit silently
    carrying a Reviewer record. So the rewrite is committed here, on the base
    branch the merge just landed on, with the Reviewer identity; the merge
    commit itself stays the revision the archive names.

    Returns the line(s) the caller prints. If the entry cannot be found or the
    commit is refused, the work tree is restored to the committed state so the
    repository is never left dirty by a merge.
    """
    base = pr.get("base") or DEFAULT_BASE
    rel = "/".join(DIR_DOCS) + "/Archive.md"
    path = here.joinpath(*DIR_DOCS) / "Archive.md"
    message = archive_set_merge_sha(root, branch, sha, repo=here)
    if not path.exists():
        return message
    if not run_git(here, "status", "--porcelain", "--", rel).stdout.strip():
        return message
    staged = run_git(here, "add", "--", rel)
    if staged.returncode != 0:
        run_git(here, "checkout", "--", rel)
        die(
            f"merged {pr['id']} at {sha}, but the archive rewrite could not be "
            f"staged (the entry still says 'pending'):\n  "
            f"{staged.stderr.strip() or staged.stdout.strip()}",
            2,
        )
    producer, fallback_note = _producer_commit_identity(None, pr)
    close_msg = build_commit_message(
        producer,
        {
            "type": "chore",
            "area": "records",
            "task": pr.get("task"),
            "producers": pr.get("author"),
            "goal": f"the archive names the merge revision of {pr['id']}",
            "deliverable": f"record the merge revision of {pr['id']} in Archive.md",
            "docs": rel,
            "why": (
                "the archive entry is written at review time, before the merge "
                "exists, so it can only say 'pending'"
            ),
            "status": f"merged into {base}",
            "result": f"{branch} -> {sha}" + fallback_note,
        },
    )
    with tempfile.TemporaryDirectory() as message_dir:
        message_file = Path(message_dir) / "archive-commit-message.txt"
        message_file.write_text(close_msg, encoding="utf-8")
        committed = run_git(
            here,
            *git_identity_args(producer, here),
            *_sign_args(here, root),
            "commit",
            "-q",
            "-F",
            str(message_file),
            "--",
            rel,
            timeout=git_timeout(),
            env=_merge_commit_env(here, producer),
        )
    if committed.returncode != 0:
        run_git(here, "reset", "-q", "--", rel)
        run_git(here, "checkout", "--", rel)
        die(
            f"merged {pr['id']} at {sha}, but the archive rewrite could not be "
            "committed (a hook or config blocked it). The merge stands and the "
            "archive entry still says 'pending':\n  "
            + (committed.stderr.strip() or committed.stdout.strip() or "(no output)").replace(
                "\n", "\n  "
            ),
            2,
        )
    close_sha = run_git(here, "rev-parse", "--short", "HEAD").stdout.strip()
    ledger_append(
        root,
        "pr.merge.archive",
        merger,
        pr.get("task") or "",
        f"{pr['id']}: Archive.md names {branch} -> {sha} (record commit {close_sha})",
        close_sha,
    )
    return f"{message}\n# committed the archive rewrite on {base} at {close_sha}"


def _board_tables(args, root: Path) -> int:
    """Render or check ``docs/Team/Board.md``'s task tables against the queues.

    ``--write`` replaces both tables in the work tree this lane is in and exits 0;
    ``--check`` leaves the file untouched and exits 1 naming every differing row.
    The committed board is the projection of the queues, so an unreadable or empty
    queue set is an error (2), never a clean check.
    """

    path = work_docs_dir(root) / "Board.md"
    if not path.is_file():
        die(f"no board at {path}: the committed projection is docs/Team/Board.md", 2)
    try:
        tasks = boardlib.queues(root)
    except ValueError as exc:
        die(f"cannot read the role queues under {roles_dir(root)}: {exc}", 2)
    if not tasks and not _queues_initialised(root):
        die(f"no task records under {roles_dir(root)}: run `teamwork.py init` first", 2)
    before = path.read_text(encoding="utf-8")
    missing = [anchor for anchor in BOARD_ANCHORS if anchor not in before]
    if missing:
        die(
            f"{path} is not a rendered board: missing "
            + ", ".join(repr(anchor) for anchor in missing)
            + "; the skeleton `init` copies is templates/Docs/Board.md",
            2,
        )
    try:
        after = boardlib.render(tasks, before, root)
        found = boardlib.problems(tasks, before, root)
    except ValueError as exc:
        die(f"cannot compare {path} with the queues: {exc}", 2)
    if getattr(args, "write", False):
        changed = after != before
        if changed:
            write_lf(path, after)
        dropped = sorted(set(boardlib.board_rows(before)) - set(boardlib.board_rows(after)))
        queues_read = len({key[0] for key in tasks})
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {
                        "board": str(path),
                        "written": changed,
                        "tasks": len(tasks),
                        "queues": queues_read,
                        "dropped": [f"{role} {tid}" for role, tid in dropped],
                    }
                )
            )
        else:
            verb = "wrote" if changed else "unchanged"
            print(f"{verb} {path}: {len(tasks)} task(s) across {queues_read} queue(s)")
            for role, tid in dropped:
                print(f"note: {role} {tid} left the table - no in-scope queue record for it now")
        return 0

    if getattr(args, "json", False):
        print(json.dumps({"board": str(path), "ok": not found, "problems": found}))
    elif found:
        print(f"{path} does not match the role queues:")
        print("\n".join(found))
    else:
        print(f"{path} matches the role queues: {len(tasks)} task(s)")
    return 1 if found else 0


def _board_stale_warning(pr: dict, rel: str, why: str) -> str:
    """The loud report for a merge that landed but could not re-render the board.

    Failing the command here would un-record a merge that already happened, so the
    render is reported instead - but never silently: the base branch is left with a
    board that contradicts the queues, and nothing else re-renders it (D-0006: the
    engine has no post-merge render besides this one).
    """
    base = pr.get("base") or DEFAULT_BASE
    return (
        f"# WARNING: the merge of {pr.get('id')} is LANDED, but {rel} on {base} is STALE.\n"
        f"#   {why}\n"
        "#   the merge is recorded; repair the board on the base branch with:\n"
        f"#     teamwork.py board --write   # in the work tree that holds {base}\n"
        f"#     git commit -m 'chore(records): re-render {rel}' -- {rel}"
    )


def render_board_at_merge(root: Path, repo: Path, pr: dict) -> str:
    """Re-render ``docs/Team/Board.md`` from the queues on the base and commit it.

    The board is a projection of the role queues, so a copy riding a feature branch
    conflicts with the next board merge by construction (P-0057 vs P-0058 conflicted
    in three regions because each branch carried its own render). The merging
    Reviewer is the one writer: the task and PR records have just moved to
    ``done``/``merged``, so this render is the only one that can make the landed
    board equal the queues, and it runs after the merge commit and the records
    commit that precede it.

    Returns the lines to print. A missing board or one that carries no task tables
    is a note, not a failure: there is no table to be stale. A render that cannot be
    written or committed is reported loudly and never un-records the merge.
    """
    rel = "/".join(DIR_DOCS) + "/Board.md"
    path = repo.joinpath(*DIR_DOCS) / "Board.md"
    if not path.is_file():
        return f"# board: no {rel} in the work tree holding the base; nothing to render"
    try:
        before = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _board_stale_warning(pr, rel, f"cannot read it: {exc}")
    missing = [anchor for anchor in BOARD_ANCHORS if anchor not in before]
    if missing:
        return (
            f"# board: {rel} carries no task tables (missing "
            + ", ".join(repr(anchor) for anchor in missing)
            + "); nothing to render"
        )
    try:
        tasks = boardlib.queues(root)
        if not tasks:
            raise ValueError(f"no task records under {roles_dir(root)}")
        after = boardlib.render(tasks, before, root)
    except (OSError, ValueError, StopIteration) as exc:
        return _board_stale_warning(pr, rel, f"cannot render it from the queues: {exc}")
    if after == before:
        return f"# board: {rel} already matches the queues at the merge"
    try:
        write_lf(path, after)
    except OSError as exc:
        return _board_stale_warning(pr, rel, f"cannot write it: {exc}")
    staged = run_git(repo, "add", "--", rel)
    if staged.returncode != 0:
        run_git(repo, "checkout", "--", rel)
        return _board_stale_warning(
            pr, rel, "cannot stage it: " + (staged.stderr.strip() or staged.stdout.strip())
        )
    producer, fallback_note = _producer_commit_identity(None, pr)
    message = build_commit_message(
        producer,
        {
            "type": "chore",
            "area": "records",
            "task": pr.get("task"),
            "producers": pr.get("author"),
            "goal": f"the landed board equals the queues after {pr.get('id')}",
            "deliverable": f"re-render {rel} at the merge",
            "why": (
                "the board is a projection of the queues, so the merging Reviewer "
                "writes it once the landing has moved them"
            ),
            "status": f"landed on {pr.get('base') or DEFAULT_BASE}",
            "result": f"{pr.get('id')} merged; board rendered from the live queues" + fallback_note,
        },
    )
    committed = run_git(
        repo,
        *git_identity_args(producer, repo),
        *_sign_args(repo, root),
        "commit",
        "-q",
        "-F",
        "-",
        "--",
        rel,
        timeout=git_timeout(),
        env=_merge_commit_env(repo, producer),
        stdin_text=message,
    )
    if committed.returncode != 0:
        run_git(repo, "reset", "-q", "--", rel)
        run_git(repo, "checkout", "--", rel)
        return _board_stale_warning(
            pr,
            rel,
            "cannot commit it (a hook or config blocked it): "
            + (committed.stderr.strip() or committed.stdout.strip() or "(no output)"),
        )
    sha = run_git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    return f"# board: rendered {rel} from the queues at the merge ({sha})"


UNREADABLE_SCAN = "unreadable: "
OFFLINE_SCAN = "offline: "
OFF_VALUES = ("0", "off", "no", "false")


def _is_offline() -> bool:
    """`TEAMWORK_OFFLINE=1` (or true/yes/on) means offline, as the name says."""
    raw = (os.environ.get("TEAMWORK_OFFLINE") or "").strip().lower()
    return raw not in ("", "auto", *OFF_VALUES)


def _scan_remote(project: Path) -> tuple[str, str]:
    """``(owner, repo)`` from ``origin``, or ``("", "")`` when it is not a forge."""
    proc = run_git(project, "remote", "get-url", "origin")
    if proc.returncode != 0:
        return "", ""
    url = proc.stdout.strip()
    match = re.search(r"[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?$", url)
    if not match:
        return "", ""
    return match.group(1), match.group(2)


def scan_owner(path: str, project: Path | None = None) -> str:
    """The role that owns ``path``, from the file-ownership map ``SCAN_ROUTE``.

    ``lstrip("./")`` would be a character-set strip and turn ``.github/x.yml``
    into ``github/x.yml``, silently killing the ``.github/**`` route; strip only a
    leading ``./`` and a leading ``/``.
    """
    rel = path.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    rel = rel.lstrip("/")
    route = SCAN_ROUTE
    if project is not None:
        from . import config as _config

        if (Path(project) / _config.F_REPO_CONFIG).is_file():
            route = _config.scan_route_for(project)
    for pattern, role in route:
        if fnmatch(rel, pattern):
            return role
    return SCAN_OWNER_ROLE


def _scan_alerts(project: Path, limit: int, full: bool) -> tuple[list, str]:
    """Read the host's open code-scanning alerts.

    Returns the alerts and a one-line provenance string naming the command that
    produced them, so the report can carry an evidence line instead of a claim.
    A host without a scanner is not an error: it returns ``([], "<why>")`` and the
    caller prints the degraded mode rather than pretending there are zero alerts.
    ``TEAMWORK_OFFLINE`` set to an off value skips the API call entirely with an
    explicit offline provenance, never a false "zero alerts" claim.
    """
    if _is_offline():
        return [], OFFLINE_SCAN + "skipped - TEAMWORK_OFFLINE is set, no gh api call"
    owner, repo = _scan_remote(project)
    if not owner:
        return [], UNREADABLE_SCAN + "no origin remote here"
    other_forge = _forge_is_non_github(project)
    if other_forge:
        return [], f"{UNREADABLE_SCAN}code scanning is not readable on {other_forge}"
    cmd = [
        "gh",
        "api",
        f"repos/{owner}/{repo}/code-scanning/alerts?state=open&per_page={limit}",
        "--jq",
        "[.[] | {number, rule: .rule.id, severity: .rule.severity,"
        " description: .rule.description, path: .most_recent_instance.location.path,"
        " line: .most_recent_instance.location.start_line,"
        " ref: .most_recent_instance.ref, state}]",
    ]
    try:
        done = subprocess.run(
            cmd,
            cwd=str(project),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], f"{UNREADABLE_SCAN}could not run gh: {exc}"
    if done.returncode != 0:
        reason = (done.stderr or done.stdout).strip().splitlines()
        detail = reason[-1] if reason else f"gh exited {done.returncode}"
        return [], f"{UNREADABLE_SCAN}code scanning is not readable for {owner}/{repo}: {detail}"
    try:
        import json

        alerts = json.loads(done.stdout or "[]")
    except ValueError:
        return [], f"{UNREADABLE_SCAN}gh returned output that is not JSON"
    return alerts, f"gh api repos/{owner}/{repo}/code-scanning/alerts?state=open -> {len(alerts)}"


def _print_dispute(d: dict) -> None:
    print(
        f"- {d['id']} [{d['status']}] round={d['round']}/{MAX_ROUNDS} "
        f"escalated={'yes' if d['escalated'] else 'no'}"
    )
    print(f"    topic:  {d['topic']}")
    print(
        f"    raised: {d['raised_by']} -> {d['against']}"
        + (f"  task={d['task']}" if d["task"] else "")
    )
    if d["position"]:
        print(f"    claim:  {d['position']}")
    if d["evidence"]:
        print(f"    evidence: {d['evidence']}")
    for r in d["rounds"]:
        print(f"    r{r['n']} {r['by']} ({r['date']}): {r['text']}")
    if d["signed"] or d["decision"]:
        print(f"    ruling: signed=[{', '.join(d['signed'])}] {d['decision']}")


BEGIN = "<!-- BEGIN teamwork -->"
END = "<!-- END teamwork -->"


def load_model_config(root: Path) -> dict:
    """Return ``{"roles": {...}, "agents": {...}}`` from Settings.json."""
    path = providers_path(root)
    data = {}
    if path.exists():
        try:
            import json

            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            data = {}
    models = data.get("Models") if isinstance(data, dict) else None
    if not isinstance(models, dict):
        models = {}
    return {
        "roles": dict(models.get("roles") or {}),
        "agents": dict(models.get("agents") or {}),
    }


def save_model_config(root: Path, config: dict) -> None:
    """Persist the model map without disturbing the provider caps or the pulse."""

    path = providers_path(root)
    with lock(settings_lock_path(root)):
        data = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                data = {}
        if not isinstance(data, dict):
            data = {}
        data["Models"] = {"roles": config["roles"], "agents": config["agents"]}
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def resolved_model(root: Path, agent: str) -> dict:
    """The model the given instance should use: agent override, else role default."""
    config = load_model_config(root)
    wanted = pascal(agent)
    for key, entry in config["agents"].items():
        if pascal(key) == wanted:
            return dict(entry, source="agent")
    role = resolve_role(agent) if agent else ""
    if role and role in config["roles"]:
        return dict(config["roles"][role], source="role")
    return {"provider": "", "model": "", "source": "unset"}


ECONOMY_PROVIDERS = {"deepinfra", "ollama", "ollama-cloud", "local", "self-hosted"}
PREMIUM_MODEL_PREFIXES = ("anthropic/", "openai/", "google/", "xai/")


def premium_lane_violations(root: Path) -> list:
    """Lanes configured on a premium model with no explicit allow of their own.

    D-20261117-CEO-4: a premium model runs only when the user asks for it, and then
    only on the lane they name. The allow therefore sits on the lane's own entry
    (``allow_premium``) instead of a team-wide switch, so one lane's demand cannot
    cover another lane's drift. An entry that names no model is counted too: it
    inherits a host default whose cost nobody recorded.
    """
    config = load_model_config(root)
    violations = []
    for scope in ("roles", "agents"):
        for lane, entry in sorted(config[scope].items()):
            if not isinstance(entry, dict) or entry.get("allow_premium"):
                continue
            provider = str(entry.get("provider") or "").strip().lower()
            model = str(entry.get("model") or "").strip()
            if not provider or not model:
                reason = "unset"
            elif provider not in ECONOMY_PROVIDERS:
                reason = "premium-provider"
            elif model.lower().startswith(PREMIUM_MODEL_PREFIXES):
                reason = "premium-model"
            else:
                continue
            violations.append(
                {
                    "lane": lane,
                    "scope": scope,
                    "provider": provider,
                    "model": model,
                    "reason": reason,
                }
            )
    return violations


AGENT_HOSTS = {
    "pi": ("PI_SESSION_ID", "PI_PROVIDER", "PI_MODEL"),
    "claude": ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "ANTHROPIC_MODEL"),
    "opencode": ("OPENCODE_CONFIG", "OPENCODE_MODEL", "OPENCODE_SESSION"),
    "codex": ("CODEX_HOME", "CODEX_MODEL", "OPENAI_MODEL"),
    "cursor": ("CURSOR_TRACE_ID", "CURSOR_MODEL"),
    "gemini": ("GEMINI_CLI", "GEMINI_MODEL"),
    "antigravity": ("ANTIGRAVITY_APP_DATA_DIR", "ANTIGRAVITY_CLI", "AGY_MODEL"),
    "unknown": (),
}

LANE_TIER = {
    "reviewer": "strong",
    "architect": "strong",
    "security-auditor": "strong",
    "team-leader": "strong",
    "ceo": "strong",
    "cto": "strong",
    "developer": "economy",
    "tester": "economy",
    "technical-writer": "economy",
    "designer": "economy",
    "release-engineer": "economy",
    "project-manager": "economy",
    "product-manager": "economy",
    "coo": "economy",
    "cfo": "economy",
    "data-engineer": "economy",
}


def detect_agent_host(env=None) -> str:
    """Which agent host is running us, from the environment it exports.

    ``TEAMWORK_AGENT_HOST`` wins when set: detection is inference, and an explicit
    override is how you make it deterministic (CI, a wrapper script, or a host
    whose markers are ambiguous).
    """
    env = os.environ if env is None else env
    override = (env.get("TEAMWORK_AGENT_HOST") or "").strip().lower()
    if override:
        return override
    for host, markers in AGENT_HOSTS.items():
        if any(env.get(marker) for marker in markers):
            return host
    return "unknown"


HOST_MODEL_VARS = (
    "TEAMWORK_MODEL_STRONG",
    "ANTHROPIC_MODEL",
    "PI_MODEL",
    "OPENCODE_MODEL",
    "CODEX_MODEL",
    "CURSOR_MODEL",
    "GEMINI_MODEL",
    "OPENAI_MODEL",
)

NAMED_MODEL_VARS = (
    "TEAMWORK_MODEL_STRONG",
    "TEAMWORK_MODEL_ECONOMY",
    "TEAMWORK_MODEL_ALT",
)


def host_default(env=None) -> tuple:
    """``(variable, model)`` the host is already configured with, if any."""
    env = os.environ if env is None else env
    for var in HOST_MODEL_VARS:
        value = (env.get(var) or "").strip()
        if value:
            return var, value
    return "", ""


def host_default_model(env=None) -> str:
    """The model the host is already configured with, if it advertises one."""
    return host_default(env)[1]


def resolve_model_plan(root: Path, env=None, allow_switch: bool = False) -> dict:
    """Plan the lanes' models; switching happens only on an explicit demand.

    Every assignment carries the variable its model came from, so a caller can
    tell a model the operator named from one the host happened to configure.
    With ``allow_switch`` false the plan never alternates models across lanes:
    the model the user configured is the one every lane keeps.
    """
    env = os.environ if env is None else env
    host = detect_agent_host(env)
    host_var, host_value = host_default(env)
    strong_named = (env.get("TEAMWORK_MODEL_STRONG") or "").strip()
    economy_named = (env.get("TEAMWORK_MODEL_ECONOMY") or "").strip()
    strong = strong_named or host_value
    economy = economy_named or strong
    strong_source = "TEAMWORK_MODEL_STRONG" if strong_named else host_var
    economy_source = (
        "TEAMWORK_MODEL_ECONOMY"
        if economy_named
        else ("TEAMWORK_MODEL_STRONG" if strong_named else host_var)
    )
    provider = (env.get("TEAMWORK_MODEL_PROVIDER") or "").strip() or (
        env.get("PI_PROVIDER") or ""
    ).strip()
    assignments, missing = {}, []
    alternate = (env.get("TEAMWORK_MODEL_ALT") or "").strip() if allow_switch else ""
    if allow_switch and not alternate:
        from . import orchestrator as _orchestrator

        orch_cfg = _orchestrator.load_orchestrator_config(root, env)
        if orch_cfg["enabled"] and orch_cfg["reviewer_alt"]:
            alternate = str(orch_cfg["reviewer_alt"]).strip()
    alternate_provider = provider
    if alternate and "/" in alternate:
        head, tail = alternate.split("/", 1)
        if head and tail:
            alternate_provider, alternate = head, tail
    for role in sorted(list_roles(root)):
        tier = LANE_TIER.get(role, "economy")
        model = strong if tier == "strong" else (economy or strong)
        source = strong_source if tier == "strong" else (economy_source or strong_source)
        if not model:
            missing.append(role)
            continue
        named = source in NAMED_MODEL_VARS
        lanes = instances_of(root, role)
        if role in COORD_VERIFICATION_ROLES and len(lanes) > 1 and alternate:
            for index, lane in enumerate(lanes):
                assignments[lane] = {
                    "provider": alternate_provider if index % 2 else provider,
                    "model": alternate if index % 2 else model,
                    "tier": tier + ("-alt" if index % 2 else ""),
                    "scope": "agent",
                    "source": "TEAMWORK_MODEL_ALT" if index % 2 else source,
                    "named": True if index % 2 else named,
                }
        assignments[role] = {
            "provider": provider,
            "model": model,
            "tier": tier,
            "scope": "role",
            "source": source,
            "named": named,
        }
    notes = [f"host: {host}"]
    notes.append(
        "model switching authorized by an explicit demand"
        if allow_switch
        else "model switching is off: the model configured in Settings.json is kept; "
        "only `model auto --apply --allow-switch --reason '<who asked>'` changes it"
    )
    if len(instances_of(root, "reviewer")) > 1 and not alternate:
        notes.append(
            "reviewer lanes share one model: changing it needs the user's explicit "
            "demand (`model auto --apply --allow-switch --reason '<who asked>'`)"
        )
    if missing:
        notes.append(
            "no model found in the environment for: "
            + ", ".join(missing)
            + " - set TEAMWORK_MODEL_STRONG (and optionally "
            "TEAMWORK_MODEL_ECONOMY), or use `model set`"
        )
    else:
        notes.append("every lane routed: strong -> decision lanes, economy -> mechanical lanes")
    return {
        "host": host,
        "provider": provider,
        "strong": strong,
        "economy": economy or strong,
        "assignments": assignments,
        "notes": notes,
        "allow_switch": allow_switch,
    }


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--project", default=argparse.SUPPRESS, help="project directory (default: cwd)"
    )
    common.add_argument(
        "--team", default=argparse.SUPPRESS, help="team name (default: the project directory name)"
    )
    p = argparse.ArgumentParser(
        prog="teamwork.py",
        description="Workspace and memory manager for the /teamwork skill.",
        parents=[common],
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"teamwork {VERSION}",
        help="print the version and exit",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    _parsers_workspace(sub, common)
    _parsers_memory(sub, common)
    _parsers_task(sub, common)
    _parsers_quality(sub, common)
    _parsers_integration(sub, common)
    _parsers_governance(sub, common)
    _parsers_features(sub, common)
    _parsers_audit(sub, common)
    _parsers_scheduling(sub, common)
    _parsers_meta(sub, common)
    from .parsers import model as _model_parsers

    _model_parsers.add_parsers(sub, common)
    from .commands import contributecmd as _contributecmd
    from .commands import daemoncmd as _daemoncmd
    from .commands import deploycmd as _deploycmd
    from .commands import enterprise as _enterprise_cmd
    from .commands import mcpcmd as _mcpcmd
    from .commands import orchestratorcmd as _orchestratorcmd
    from .commands import sandboxcmd as _sandboxcmd

    _enterprise_cmd.add_parsers(sub, common)
    _mcpcmd.add_parsers(sub, common)
    _daemoncmd.add_parsers(sub, common)
    _deploycmd.add_parsers(sub, common)
    _contributecmd.add_parsers(sub, common)
    _sandboxcmd.add_parsers(sub, common)
    _orchestratorcmd.add_parsers(sub, common)
    return p


def _parsers_workspace(sub, common) -> None:
    """`workspace` command surface."""

    s = sub.add_parser("init", parents=[common], help="create the team workspace and memory files")
    s.add_argument(
        "--agents",
        default="",
        help="comma-separated agent instance names, e.g. "
        "ceo,architect,developer-1,tester-1,reviewer-1,reviewer-2",
    )
    s.add_argument(
        "--roster",
        default=DEFAULT_ROSTER_TIER,
        choices=list(ROSTER_TIERS),
        help=(
            f"who to staff when --agents is omitted (default: "
            f"{DEFAULT_ROSTER_TIER}; tiers: {', '.join(ROSTER_TIERS)})"
        ),
    )
    s.add_argument("--force", action="store_true", help="overwrite existing files")
    s.add_argument("--no-git", action="store_true", help="do not create/check the git repository")
    s.add_argument(
        "--no-star",
        action="store_true",
        help="skip the one-time star of Nidvue/Teamwork when GitHub access is available",
    )
    s.add_argument(
        "--no-ui",
        action="store_true",
        help="skip installing the lane display in the agent host (the wave is not drawn)",
    )
    s.set_defaults(func=cmd_init)

    s = sub.add_parser(
        "consolidate",
        parents=[common],
        help="promote stale short-term entries, evict long-term overflow (takes the role memory pen)",
    )
    s.add_argument("--agent")
    s.add_argument("--all", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--by", default="", help="which instance consolidates (default: the role)")
    s.set_defaults(func=cmd_consolidate)

    s = sub.add_parser("stats", parents=[common], help="memory sizes and cap violations")
    s.add_argument("--agent")
    s.add_argument("--all", action="store_true")
    s.set_defaults(func=cmd_stats)

    s = sub.add_parser("agents", parents=[common], help="list agent directories")
    s.set_defaults(func=cmd_agents)

    s = sub.add_parser(
        "status",
        parents=[common],
        help="live state of every instance: busy/idle, task, elapsed, progress",
    )
    s.add_argument("--json", action="store_true", help="machine-readable panel data")
    s.add_argument("--agent", default="", help="one instance only")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser(
        "instance",
        parents=[common],
        help="add/list/retire instances of ANY role (they share the role's memory)",
    )
    isub = s.add_subparsers(dest="instance_cmd", required=True)
    p = isub.add_parser(
        "add", parents=[common], help="launch one or more extra instances of a role"
    )
    p.add_argument("role", help="role slug to scale, e.g. architect, cto, designer")
    p.add_argument("--count", type=int, default=1, help="how many instances to add (default 1)")
    p.add_argument("--name", default="", help="explicit instance name instead of the next free one")
    p.add_argument("--new-role", action="store_true", help="staff a role this team does not have")
    p.add_argument(
        "--under",
        default="",
        help="attach a squad specialist to the team-leader it works for (one team, one manager)",
    )
    p.add_argument("--by", default="ceo", help="who adds it (provenance)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_instance)
    p = isub.add_parser(
        "list", parents=[common], help="every role, its instances and memory writer"
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_instance)
    p = isub.add_parser(
        "retire",
        parents=[common],
        help="move an idle instance to Runtime/Retired (artifacts and role memory stay)",
    )
    p.add_argument("name", help="instance to retire, e.g. reviewer-3")
    p.add_argument("--by", default="ceo", help="who retires it (provenance)")
    p.add_argument("--reason", default="", help="why it goes (required once it holds work)")
    p.add_argument("--force", action="store_true", help="retire even while it holds work")
    p.set_defaults(func=cmd_instance)
    p = isub.add_parser(
        "prune",
        parents=[common],
        help="fold every idle instance and release its resources (move-only)",
    )
    p.add_argument("--by", default="ceo", help="who folds them (provenance)")
    p.add_argument("--reason", default="", help="why they go (recorded on each retirement)")
    p.add_argument("--dry-run", action="store_true", help="print the plan, move nothing")
    p.add_argument(
        "--keep-required",
        action="store_true",
        help="keep one instance of each gate-critical role (ceo, developer, tester, reviewer)",
    )
    p.set_defaults(func=cmd_instance)

    p = isub.add_parser(
        "apply",
        parents=[common],
        help="make the live roster match a tier: add what it needs, fold what it drops",
    )
    p.add_argument("tier", choices=list(ROSTER_TIERS), help="the tier to apply")
    p.add_argument("--by", default="ceo", help="who applies it (provenance)")
    p.add_argument("--dry-run", action="store_true", help="print the plan, move nothing")
    p.set_defaults(func=cmd_instance)

    st = sub.add_parser("task", parents=[common], help="manage an agent's priority task list")
    tsub = st.add_subparsers(dest="task_cmd", required=True)

    s = tsub.add_parser("add", parents=[common], help="add a task to the ROLE's shared queue")
    s.add_argument("agent", help="role or instance; a role adds unclaimed work")
    s.add_argument("title")
    s.add_argument("--priority", default="P2", choices=list(PRIORITY_ORDER))
    s.add_argument(
        "--status",
        default="todo",
        choices=["todo", "doing", "blocked"],
        help="new tasks cannot start as review/done: the gates own those",
    )
    s.add_argument("--deps", default="", help="comma list; cross-role as role:T-0001")
    s.add_argument("--shared", default="", help="shared board / issue / PR reference")
    s.add_argument("--tags", default="")
    s.add_argument(
        "--mandate",
        default="explicit",
        choices=list(MANDATES),
        help="explicit (a person or role asked for it) or inferred (the team derived it)",
    )
    s.add_argument(
        "--basis",
        default="",
        help="why this work may be done; required when --mandate is inferred",
    )
    s.add_argument(
        "--key",
        default="",
        help="idempotence key: a repeated key adds nothing and names the existing task",
    )
    s.add_argument(
        "--review-profile",
        default="",
        choices=["", "fast", "standard", "deep"],
        dest="review_profile",
        help="override the profile inferred from the diff (fast/standard/deep)",
    )
    s.add_argument("--body", default="", help="acceptance criteria / notes")
    s.add_argument(
        "--bug",
        action="store_true",
        help="a defect fix: self-check requires a fail -> pass repro record",
    )
    s.add_argument("--evidence", default="")
    s.add_argument(
        "--claimed-by",
        default="",
        dest="claimed_by",
        help="assign to a specific instance (default: role pool)",
    )
    s.add_argument(
        "--no-review",
        action="store_true",
        help="mark as a chore that does not need Reviewer sign-off",
    )
    s.add_argument(
        "--feature",
        default="",
        help="slice this task to a ready/active feature (F-nnnn) of one feature team",
    )
    s.add_argument(
        "--files",
        default="",
        help="the files this task owns, comma-separated: the lane may touch only these "
        "and preflight warns on any other path (the swarm file-ownership rule)",
    )
    s.set_defaults(func=cmd_task_add)

    s = tsub.add_parser("list", parents=[common], help="list tasks, priority ordered")
    s.add_argument("agent", nargs="?", default="")
    s.add_argument("--all", action="store_true")
    s.add_argument("--status", choices=list(STATUSES))
    s.set_defaults(func=cmd_task_list)

    s = tsub.add_parser(
        "archive",
        parents=[common],
        help="move closed task evidence into the role's TaskArchive.md, keeping the ids",
    )
    s.add_argument("agent")
    s.add_argument(
        "--rearchive",
        action="store_true",
        help="refresh already archived entries with fields still held in the queue",
    )
    s.set_defaults(func=cmd_task_archive)

    s = tsub.add_parser(
        "next", parents=[common], help="claim the highest-priority executable task of the role"
    )
    s.add_argument("agent")
    s.add_argument("--peek", action="store_true", help="do not claim it")
    s.add_argument(
        "--capacity",
        type=int,
        default=1,
        help="claim up to N executable tasks at once (a lane that works in parallel)",
    )
    s.set_defaults(func=cmd_task_next)

    s = tsub.add_parser("set", parents=[common], help="update status / priority / deps")
    s.add_argument("agent")
    s.add_argument("handle", help="T-0002, exact title, or substring")
    s.add_argument(
        "--claimed-by", default=None, dest="claimed_by", help="which instance is working on it"
    )
    s.add_argument("--status", choices=list(STATUSES))
    s.add_argument("--priority", choices=list(PRIORITY_ORDER))
    s.add_argument("--deps", default=None)
    s.add_argument("--title", default=None)
    s.add_argument(
        "--files",
        default=None,
        help=(
            "declare or repair the files this task owns, comma-separated: preflight "
            "warns when the branch touches any other path (the swarm file-ownership rule)"
        ),
    )
    s.add_argument(
        "--area",
        default=None,
        help=(
            "repair the recorded area: a task whose area is a test file path "
            "carries a phantom area into `tests plan` and `audit`, so the record "
            "itself has to be corrected, not only the test record"
        ),
    )
    s.add_argument(
        "--branch",
        default=None,
        help=(
            "repair the recorded branch, with --force as the reason: a task whose "
            "branch was retired after its work landed elsewhere otherwise keeps "
            "loop reporting an unmerged branch that no longer exists"
        ),
    )
    s.add_argument(
        "--review",
        choices=("required", "na"),
        help=(
            "repair the review requirement, with --force as the reason: a task created "
            "with --no-review cannot be made reviewable by any other command, so the "
            "record has to be corrected where it is stored"
        ),
    )
    s.add_argument(
        "--review-status",
        choices=("passed", "failed", "pending"),
        help=(
            "repair the stored review verdict, with --force as the reason: a task "
            "closed by a governance override keeps the old failed verdict otherwise, "
            "and loop reports it as an unreviewed deliverable"
        ),
    )
    s.add_argument(
        "--evidence", default=None, help="command + revision + observed result, or artifact path"
    )
    s.add_argument(
        "--authorize",
        default=None,
        metavar="WHY",
        help=(
            "retired: run `teamwork.py authorize <role> <T-id> --reason <why>` instead; "
            "this flag now exits non-zero and writes nothing"
        ),
    )
    s.add_argument(
        "--by",
        default="",
        metavar="INSTANCE",
        help="who is acting (accepted for old records; authorize resolves the caller)",
    )
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="override evidence/self-check/review gates; a reason is "
        "required and is recorded and audited",
    )
    s.set_defaults(func=cmd_task_set)

    s = tsub.add_parser(
        "check",
        parents=[common],
        help="verify the task graph: deps resolve, no cycle, no duplicate id",
    )
    s.set_defaults(func=cmd_task_check)

    s = tsub.add_parser(
        "reclaim", parents=[common], help="take back a task whose owner went silent"
    )
    s.add_argument("agent", help="role or instance, identifies the queue")
    s.add_argument("handle")
    s.add_argument("--as", dest="by", required=True, help="instance taking it over")
    s.add_argument("--reason", required=True)
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="take over from a lane that still holds a live slot; reason required",
    )
    s.set_defaults(func=cmd_task_reclaim)

    s = tsub.add_parser("rm", parents=[common], help="remove a task (own role only)")
    s.add_argument("agent")
    s.add_argument("handle")
    s.add_argument("--by", required=True)
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_task_rm)

    s = sub.add_parser(
        "board", parents=[common], help="cross-agent board with counts and next task"
    )
    board_mode = s.add_mutually_exclusive_group()
    board_mode.add_argument(
        "--write", action="store_true", help="rewrite docs/Team/Board.md's task tables"
    )
    board_mode.add_argument(
        "--check",
        action="store_true",
        help="exit 1 naming every board row that differs from the role queues",
    )
    s.add_argument("--json", action="store_true", help="machine-readable --write/--check output")
    s.set_defaults(func=cmd_board)

    s = sub.add_parser(
        "parallel", parents=[common], help="free slots, ready work, and how many lanes to start"
    )
    s.set_defaults(func=cmd_parallel)

    s = sub.add_parser("map", parents=[common], help="print the workspace map and repo layout")
    s.set_defaults(func=cmd_map)

    sd = sub.add_parser(
        "dispute", parents=[common], help="challenge a design/decision with counter-evidence"
    )
    dsub = sd.add_subparsers(dest="dispute_cmd", required=True)

    s = dsub.add_parser("open", parents=[common], help="raise a dispute")
    s.add_argument("--by", required=True)
    s.add_argument("--against", required=True)
    s.add_argument("--topic", required=True)
    s.add_argument("--evidence", default="", help="data / command / measurement")
    s.add_argument("--position", default="", help="what you claim and why")
    s.add_argument("--task", default="")
    s.set_defaults(func=cmd_dispute_open)

    s = dsub.add_parser(
        "round", parents=[common], help="add a rebuttal round (capped, then tribunal)"
    )
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--message", required=True)
    s.set_defaults(func=cmd_dispute_round)

    s = dsub.add_parser(
        "escalate", parents=[common], help="send an unresolved dispute to CEO+CTO+CFO"
    )
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_dispute_escalate)

    s = dsub.add_parser("sign", parents=[common], help="tribunal member signs the ruling")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_dispute_sign)

    s = dsub.add_parser("resolve", parents=[common], help="record the binding ruling")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--decision", required=True)
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="override the tribunal signature requirement; reason required",
    )
    s.set_defaults(func=cmd_dispute_resolve)

    s = dsub.add_parser("list", parents=[common], help="list disputes")
    s.add_argument("--open", action="store_true")
    s.set_defaults(func=cmd_dispute_list)

    s = sub.add_parser(
        "attention", parents=[common], help="record/list/resolve what needs a person"
    )
    asub = s.add_subparsers(dest="attention_cmd", required=True)
    s = asub.add_parser("add", parents=[common], help="record an item that needs a person")
    s.add_argument("--text", required=True, help="what the person must answer or grant")
    s.add_argument("--kind", required=True, choices=list(ATTENTION_KINDS))
    s.add_argument("--task", default="", help="the task it blocks, e.g. T-0014")
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_attention)
    s = asub.add_parser("list", parents=[common], help="the open items, oldest first")
    s.set_defaults(func=cmd_attention)
    s = asub.add_parser("resolve", parents=[common], help="close an item with its decision")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--resolution", required=True, help="what the person decided")
    s.set_defaults(func=cmd_attention)

    s = sub.add_parser(
        "ask",
        parents=[common],
        help="record/list/answer a clarifying question with options (a blocking one holds loop)",
    )
    qsub = s.add_subparsers(dest="ask_cmd", required=True)
    s = qsub.add_parser(
        "add", parents=[common], help="record an ambiguity with 2-5 concrete options"
    )
    s.add_argument("--question", required=True, help="the ambiguity, in one line")
    s.add_argument(
        "--option",
        action="append",
        default=[],
        help="one concrete choice; repeat 2-5 times (the answer space the user picks from)",
    )
    s.add_argument(
        "--recommend",
        type=int,
        default=0,
        help="the option number the team recommends, with its reason in --question",
    )
    s.add_argument(
        "--blocks",
        default="intake",
        help="which gate it holds: intake (default), plan, or any",
    )
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_ask)
    s = qsub.add_parser("list", parents=[common], help="open questions with their options")
    s.add_argument("--all", action="store_true", help="include answered and dropped")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_ask)
    s = qsub.add_parser(
        "answer", parents=[common], help="record the user's choice, closing the question"
    )
    s.add_argument("handle", help="Q-0001 or a substring of the question")
    s.add_argument("--choice", required=True, help="the option number the user chose")
    s.add_argument("--note", default="", help="the user's reason or any extra constraint")
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_ask)
    s = qsub.add_parser("gate", parents=[common], help="exit 1 while a blocking question is open")
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser(
        "prompt",
        parents=[common],
        help="record the original prompt, its research rounds and the enhanced prompt",
    )
    psub = s.add_subparsers(dest="prompt_cmd", required=True)
    s = psub.add_parser(
        "record", parents=[common], help="record original + research rounds + enhanced"
    )
    s.add_argument("--original", default="", help="the user's prompt, verbatim")
    s.add_argument("--original-file", default="", help="read the original from this file")
    s.add_argument("--enhanced", default="", help="the improved prompt the plan decomposes")
    s.add_argument("--enhanced-file", default="", help="read the enhanced prompt from this file")
    s.add_argument(
        "--round",
        action="append",
        default=[],
        help="one research round: what it found and the evidence; repeat for each pass",
    )
    s.add_argument("--evidence", default="", help="the command or path that backs the research")
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_prompt)
    s = psub.add_parser("show", parents=[common], help="the latest prompt record")
    s.set_defaults(func=cmd_prompt)
    s = psub.add_parser("list", parents=[common], help="every prompt record")
    s.set_defaults(func=cmd_prompt)
    s = psub.add_parser(
        "gate", parents=[common], help="exit 1 until an enhanced prompt is recorded"
    )
    s.set_defaults(func=cmd_prompt)

    s = sub.add_parser(
        "star",
        parents=[common],
        help="star Nidvue/Teamwork once, when GitHub access is available (idempotent)",
    )
    s.add_argument("--dry-run", action="store_true", help="report what it would do")
    s.set_defaults(func=cmd_star)

    s = sub.add_parser(
        "repo", parents=[common], help="ensure a git repository exists and report status"
    )
    s.add_argument("--no-commit", action="store_true", help="do not create the initial commit")
    s.set_defaults(func=cmd_repo)

    s = sub.add_parser(
        "clean", parents=[common], help="remove scratch/temp files (never tracked files)"
    )
    s.add_argument(
        "--agent",
        default="",
        help="clean only this agent's Scratch (default: the lane worktree you run from)",
    )
    s.add_argument(
        "--team-wide",
        action="store_true",
        help="clean every agent's Scratch: the directories are printed before removal",
    )
    s.add_argument(
        "--all", action="store_true", help="empty scratch/ entirely, not just temp patterns"
    )
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--limit", type=int, default=40)
    s.add_argument(
        "--stale-minutes",
        type=int,
        default=60,
        help="age before a merged, clean worktree is reclaimed (default 60)",
    )
    s.add_argument(
        "--worktrees",
        action="store_true",
        help="reclaim merged, clean worktrees (the default; stated for clarity)",
    )
    s.add_argument(
        "--no-worktrees", action="store_true", help="leave worktrees alone, only temp files"
    )
    s.set_defaults(func=cmd_clean)

    s = sub.add_parser(
        "agents-md", parents=[common], help="create/update the managed teamwork block in AGENTS.md"
    )
    s.set_defaults(func=cmd_agents_md)


def _parsers_memory(sub, common) -> None:
    """`memory` command surface."""
    s = sub.add_parser(
        "load",
        parents=[common],
        help="print the ROLE's short-term memory (startup context); a name this team"
        " has no role directory and no instance for is refused (1) and creates nothing",
    )
    s.add_argument("agent", help="role or instance name (memory is per role)")
    s.add_argument("--limit", type=int, default=0)
    s.add_argument(
        "--task",
        default="",
        metavar="T-ID|TEXT",
        help="print the task-aware memory pack instead of the static top-10 knowledge block",
    )
    s.add_argument(
        "--compact",
        action="store_true",
        help="print a compact summary instead of the full role memory dump",
    )
    s.add_argument(
        "--since-epoch",
        action="store_true",
        help="print an unchanged delta line when memory has not changed in this epoch",
    )
    s.set_defaults(func=cmd_load)
    s = sub.add_parser(
        "remember", parents=[common], help="add/update an entry in the ROLE's shared memory"
    )
    s.add_argument("agent", help="role or instance name (memory is per role)")
    s.add_argument("--by", default="", help="who records it (instance)")
    s.add_argument("--src", default="", help="what it comes from (task, doc, run)")
    s.add_argument("--rev", default="", help="revision it was verified at")
    s.add_argument("text")
    s.add_argument("--layer", choices=["short", "long"], default="short")
    s.add_argument("--key", default="")
    s.add_argument("--importance", type=int, default=2)
    s.add_argument("--tags", default="")
    s.add_argument("--pin", action="store_true")
    s.set_defaults(func=cmd_remember)

    s = sub.add_parser(
        "global", parents=[common], help="add/update an entry in global shared memory"
    )
    s.add_argument("text")
    s.add_argument("--key", default="")
    s.add_argument("--importance", type=int, default=3)
    s.add_argument("--tags", default="")
    s.add_argument("--pin", action="store_true")
    s.add_argument("--by", default="", help="who recorded it (provenance)")
    s.add_argument("--src", default="", help="what it comes from (task, doc, run)")
    s.add_argument("--rev", default="", help="revision it was verified at")
    s.set_defaults(func=cmd_global)

    s = sub.add_parser("recall", parents=[common], help="search memory")
    s.add_argument("query", nargs="?", default="")
    s.add_argument("--agent")
    s.add_argument("--all", action="store_true", help="every agent + global")
    s.add_argument("--global", dest="global_", action="store_true")
    s.add_argument(
        "--transcripts",
        action="store_true",
        help="also search the ledger and the worklogs (additive)",
    )
    s.add_argument("--layer", choices=["both", "short", "long", "archive"], default="both")
    s.set_defaults(func=cmd_recall)

    s = sub.add_parser("touch", parents=[common], help="mark an entry as used")
    s.add_argument("agent")
    s.add_argument("handle", help="M-0003 or key or substring")
    s.add_argument("--layer", choices=["short", "long"], default="short")
    s.add_argument("--by", default="", help="which instance touches it (default: the agent)")
    s.set_defaults(func=cmd_touch)

    s = sub.add_parser("forget", parents=[common], help="delete an entry")
    s.add_argument("agent")
    s.add_argument("handle")
    s.add_argument("--layer", choices=["short", "long"], default="short")
    s.add_argument("--by", default="", help="which instance forgets it (default: the agent)")
    s.set_defaults(func=cmd_forget)

    s = sub.add_parser(
        "memory",
        parents=[common],
        help="the role memory pen: claim/release/renew/contest/extend/revoke",
    )
    msub = s.add_subparsers(dest="memory_cmd", required=True)
    p = msub.add_parser(
        "claim", parents=[common], help="hold the pen for the role's memory until you release it"
    )
    p.add_argument("agent", help="role (or instance) whose memory you will revise")
    p.add_argument("--by", default="", help="the instance taking the pen (required by the lease)")
    p.add_argument("--ttl", type=int, default=0, help="lease minutes (default MemoryLeaseMinutes)")
    p.add_argument("--reason", default="", help="what update you are about to make")
    p.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="take the pen from a stalled holder; reason required and recorded",
    )
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser("release", parents=[common], help="give the pen back (holder only)")
    p.add_argument("agent")
    p.add_argument("--by", default="", help="the instance releasing it")
    p.add_argument("--force", default="", metavar="REASON", help="release a dead lane's pen")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser("renew", parents=[common], help="extend the lease while the update runs")
    p.add_argument("agent")
    p.add_argument("--by", default="", help="the holder")
    p.add_argument("--ttl", type=int, default=0, help="lease minutes (default MemoryLeaseMinutes)")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser(
        "contest",
        parents=[common],
        help="peer: ask the CTO to rule on a lease that is running unusually long",
    )
    p.add_argument("agent", help="role whose memory is held")
    p.add_argument("--by", default="", help="the peer instance raising it")
    p.add_argument("--reason", default="", help="why the update looks stalled (required)")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser(
        "extend", parents=[common], help="CTO/CEO: rule that the holder keeps the pen longer"
    )
    p.add_argument("agent")
    p.add_argument("--by", default="", help="the arbiter ruling")
    p.add_argument("--ttl", type=int, default=0, help="extra minutes (default: a full lease)")
    p.add_argument("--reason", default="", help="why more time is fair (required)")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser(
        "revoke", parents=[common], help="CTO/CEO: remove the lease and free the role now"
    )
    p.add_argument("agent")
    p.add_argument("--by", default="", help="the arbiter ruling")
    p.add_argument("--reason", default="", help="why the pen is removed (required)")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser("status", parents=[common], help="who may revise which role's memory now")
    p.add_argument("agent", nargs="?", default="", help="one role (default: every role)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser(
        "pack", parents=[common], help="inject the records a task needs, within a byte budget"
    )
    p.add_argument(
        "--role", default="", help="role (or instance) whose lessons, memory and knowledge to pack"
    )
    p.add_argument(
        "--task",
        required=True,
        metavar="T-ID|TEXT",
        help="a task id (its title becomes the query) or free text",
    )
    p.add_argument(
        "--budget", type=int, default=0, help="bytes the whole pack may use (default 4000)"
    )
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser(
        "search", parents=[common], help="rank lessons, knowledge and memory in one query"
    )
    p.add_argument("query")
    p.add_argument("--role", default="", help="one role's lessons and memory (default: every role)")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser(
        "verify",
        parents=[common],
        help="re-resolve each record's evidence against the tree and git",
    )
    p.add_argument("--role", default="", help="one role's lessons and memory (default: every role)")
    p.add_argument(
        "--focus",
        default="",
        metavar="TEXT|T-ID",
        help="verify the records that best match this goal, highest 4.1 score first",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="report at most N records (default: every one; 25 with --focus; 0 means all)",
    )
    p.add_argument("--json", action="store_true", help="one JSON object per record")
    p.add_argument(
        "--apply",
        action="store_true",
        help="write checked and verify_status on the knowledge records reported",
    )
    p.add_argument("--by", default="", help="who ran the pass (required by --apply)")
    p.set_defaults(func=cmd_memory)
    p = msub.add_parser(
        "dream",
        parents=[common],
        help="maintain the stores: duplicates, contradictions, stale records, missing evidence",
    )
    p.add_argument(
        "--role",
        default="",
        help="one role's lessons (default: every role); knowledge is project-wide",
    )
    p.add_argument("--dry-run", action="store_true", help="report only (this is the default)")
    p.add_argument("--apply", action="store_true", help="perform the duplicate and stale mutations")
    p.add_argument("--by", default="", help="who runs the pass (required by --apply)")
    p.set_defaults(func=cmd_memory)


def _parsers_task(sub, common) -> None:
    """`task` command surface."""


def _parsers_authorize(sub, common) -> None:
    """`authorize` command surface: the CEO's one written permission."""
    s = sub.add_parser(
        "authorize",
        parents=[common],
        help="CEO only: authorize a closed-lane or moved-evaluator change",
    )
    s.add_argument("role", help="the queue that owns the task")
    s.add_argument("task", help="T-0001, the task to authorize")
    s.add_argument("--reason", required=True, help="why the irreversible change must happen")
    s.add_argument(
        "--by",
        default="",
        metavar="INSTANCE",
        help="the CEO instance; TEAMWORK_AGENT wins when it is set",
    )
    s.set_defaults(func=cmd_task_authorize)


def _parsers_quality(sub, common) -> None:
    """`quality` command surface."""
    s = sub.add_parser(
        "review", parents=[common], help="Reviewer: independent second review of a deliverable"
    )
    s.add_argument("agent", nargs="?", help="owner of the deliverable")
    s.add_argument("handle", nargs="?", help="T-0002, title or substring")
    s.add_argument("--queue", action="store_true", help="list everything awaiting review")
    s.add_argument(
        "--next",
        action="store_true",
        help="claim the highest-priority unclaimed deliverable and print its packet",
    )
    s.add_argument(
        "--full",
        action="store_true",
        help="with --queue, print evidence and findings unclipped (default: 600 chars)",
    )
    s.add_argument(
        "--claim",
        action="store_true",
        help="take the deliverable off the shared queue for your lane",
    )
    s.add_argument(
        "--release", action="store_true", help="hand a claimed deliverable back to the queue"
    )
    s.add_argument("--renew", action="store_true", help="extend the lease on a claim you hold")
    s.add_argument(
        "--packet",
        action="store_true",
        help="print the review packet (profile, diff, gates, checklist) instead of a verdict",
    )
    s.add_argument("--by", default="reviewer")
    s.add_argument("--result", choices=["pass", "fail"])
    s.add_argument("--evidence", default="", help="verification command @rev -> result")
    s.add_argument(
        "--artifact",
        action="append",
        metavar="PATH",
        help="verification artifact to hash and bind to the ledger (repeatable)",
    )
    s.add_argument("--baseline", default="", help="the state the verification started from")
    s.add_argument("--replay", default="", help="command or path that reproduces the verdict")
    s.add_argument("--findings", default="", help="what is wrong, with evidence")
    s.add_argument(
        "--scope",
        default="",
        help="with --result fail: what the fix may touch (e.g. 'src/parse.py only'); the "
        "retried lane is told to fix that and nothing it noticed nearby",
    )
    s.add_argument(
        "--detects",
        default="",
        help="with --result fail: the specific failure this finding catches, reachable "
        "in this project's supported use (required; 'edge case' is refused)",
    )
    s.add_argument(
        "--credit",
        default="",
        metavar="TS-nnnn",
        help="comma list of passing records another role ran at this revision: cited, not re-run",
    )
    s.add_argument(
        "--keep-branch",
        action="store_true",
        help="a pass merges the PR; keep its branch instead of deleting it",
    )
    s.add_argument(
        "--no-merge",
        action="store_true",
        help="a pass does not merge (default: the passing Reviewer merges and closes the branch)",
    )
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="override the review gates; reason required and recorded",
    )
    s.set_defaults(func=cmd_review)

    s = sub.add_parser(
        "selfcheck",
        parents=[common],
        help="author's own review + test before submitting for review",
    )
    s.add_argument("agent")
    s.add_argument("handle")
    s.add_argument("--by", default="")
    s.add_argument("--result", choices=["pass", "fail"], default="pass")
    s.add_argument("--note", default="", help="what you re-read and why it is sound")
    s.add_argument("--test", default="", help="self-test command @rev -> observed result")
    s.add_argument("--baseline", default="", help="the state before the change")
    s.add_argument(
        "--artifact",
        action="append",
        metavar="PATH",
        help="evidence file to hash and bind to the ledger (repeatable)",
    )
    s.add_argument("--replay", default="", help="command or path another agent can rerun")
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="override the self-check ownership rule; reason required",
    )
    s.set_defaults(func=cmd_selfcheck)

    s = sub.add_parser(
        "preflight",
        parents=[common],
        help="author's mechanical gate before self-check: branch, identity, evidence,"
        " mergeability, board",
    )
    s.add_argument("agent", help="the role that owns the task")
    s.add_argument("handle", help="T-0004, title or substring")
    s.add_argument(
        "--run",
        action="store_true",
        help="also run the project's PreflightCommand from Settings.json (default: report it)",
    )
    s.set_defaults(func=cmd_preflight)

    s = sub.add_parser(
        "archive", parents=[common], help="show the reviewed-result archive (evidence ledger)"
    )
    s.add_argument("--agent")
    s.add_argument(
        "--full",
        action="store_true",
        help="print the evidence fields unclipped (default: 600 chars) and every entry",
    )
    s.add_argument(
        "--limit",
        type=int,
        default=ARCHIVE_VIEW_ENTRIES,
        metavar="N",
        help=f"list only the N most recent entries (default {ARCHIVE_VIEW_ENTRIES})",
    )
    s.add_argument("--all", action="store_true", help="list every entry")
    s.add_argument(
        "--task",
        action="append",
        default=[],
        metavar="T-ID",
        help="print only entries whose heading names this task id (repeatable)",
    )
    s.set_defaults(func=cmd_archive)

    s = sub.add_parser(
        "criteria", parents=[common], help="acceptance criteria as records (the STOP condition)"
    )
    csub = s.add_subparsers(dest="criteria_cmd", required=True)
    s = csub.add_parser("add", parents=[common], help="add a criterion")
    s.add_argument("--id", required=True, help="AC-1, AC-login, ...")
    s.add_argument("--text", required=True, help="verifiable statement")
    s.add_argument("--owner", required=True, help="role/instance accountable for it")
    s.add_argument("--by", required=True, help="who records it (provenance)")
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="freeze the first criteria before an enhanced prompt is recorded; "
        "a reason is required and recorded",
    )
    s.set_defaults(func=cmd_criteria)
    s = csub.add_parser("verify", parents=[common], help="mark verified with independent evidence")
    s.add_argument("id")
    s.add_argument("--by", required=True, help="verifier (not the owner)")
    s.add_argument(
        "--evidence", default="", help="'<cmd> @<rev> -> <result>', or omit when using --test"
    )
    s.add_argument(
        "--test", default="", help="TS-id of a passing test record that verifies this criterion"
    )
    s.add_argument("--rev", default="")
    s.set_defaults(func=cmd_criteria)
    s = csub.add_parser("reopen", parents=[common], help="clear a verification")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--reason", default="")
    s.set_defaults(func=cmd_criteria)
    s = csub.add_parser("rm", parents=[common], help="remove a criterion (CEO only)")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_criteria)
    s = csub.add_parser("list", parents=[common], help="show criteria and status")
    s.set_defaults(func=cmd_criteria)

    s = sub.add_parser(
        "tests", parents=[common], help="layered tests, each owned and run by its own role"
    )
    tsub2 = s.add_subparsers(dest="tests_cmd", required=True)
    s = tsub2.add_parser("add", parents=[common], help="declare a layer for an area")
    s.add_argument("--layer", required=True, choices=list(TEST_LAYERS))
    s.add_argument("--area", default="")
    s.add_argument("--owner", default="")
    s.add_argument("--task", default="")
    s.add_argument("--command", default="")
    s.add_argument("--no-owner-check", action="store_true")
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="declare another role's layer; reason required",
    )
    s.set_defaults(func=cmd_tests)
    s = tsub2.add_parser("run", parents=[common], help="record a layer run")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--result", choices=["pass", "fail"], required=True)
    s.add_argument("--evidence", required=True)
    s.add_argument("--rev", default="")
    s.add_argument("--command", default="")
    s.add_argument("--baseline", default="", help="the state before the action")
    s.add_argument(
        "--artifact",
        action="append",
        metavar="PATH",
        help="evidence file to hash and bind to the ledger (repeatable)",
    )
    s.add_argument("--replay", default="", help="command or path another agent can rerun")
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_tests)
    s = tsub2.add_parser(
        "repro",
        parents=[common],
        help="prove the defect on its task: failing run before, passing run after",
    )
    s.add_argument("id", metavar="TASK", help="T-0007, the defect task the proof belongs to")
    s.add_argument(
        "--role",
        default="",
        help="which queue owns the task, required when the id exists on several",
    )
    s.add_argument("--by", required=True)
    s.add_argument("--pre-rev", required=True, dest="pre_rev")
    s.add_argument("--pre-evidence", required=True, dest="pre_evidence")
    s.add_argument("--post-rev", required=True, dest="post_rev")
    s.add_argument("--post-evidence", required=True, dest="post_evidence")
    s.add_argument("--artifact", action="append", metavar="PATH")
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_tests)
    s = tsub2.add_parser(
        "require", parents=[common], help="declare which layers an area must cover"
    )
    s.add_argument("--area", required=True)
    s.add_argument("--layers", required=True)
    s.add_argument("--by", required=True)
    s.add_argument("--reason", default="")
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_tests)
    s = tsub2.add_parser("rm", parents=[common], help="remove a test record")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_tests)
    s = tsub2.add_parser("plan", parents=[common], help="coverage matrix and gaps")
    s.set_defaults(func=cmd_tests)
    s = tsub2.add_parser("list", parents=[common], help="list test records")
    s.add_argument("--layer", default="")
    s.add_argument("--rev", default="", help="filter records by revision prefix")
    s.add_argument("--area", default="", help="filter records by area")
    s.add_argument("--full", action="store_true", help="print full multi-line test records")
    s.set_defaults(func=cmd_tests)


def _parsers_integration(sub, common) -> None:
    """`integration` command surface."""
    s = sub.add_parser(
        "branch", parents=[common], help="work on your own branch; main only receives merges"
    )
    bsub = s.add_subparsers(dest="branch_cmd", required=True)
    s = bsub.add_parser("start", parents=[common], help="create/switch to the task branch")
    s.add_argument("--agent", required=True)
    s.add_argument("--task", required=True)
    s.add_argument("--base", default="")
    s.add_argument(
        "--worktree",
        action="store_true",
        help="deprecated: a worktree is the default; accepted so old packets still parse",
    )
    s.add_argument(
        "--shared",
        action="store_true",
        help="work in the main checkout instead of the task's own worktree (the exception)",
    )
    s.add_argument(
        "--reason",
        default="",
        metavar="WHY",
        help="required with --shared: why this task cannot work in its own worktree",
    )
    s.set_defaults(func=cmd_branch)
    s = bsub.add_parser("list", parents=[common], help="branches with PR/merge state")
    s.set_defaults(func=cmd_branch)

    s = sub.add_parser("pr", parents=[common], help="open/list/merge pull requests")
    psub = s.add_subparsers(dest="pr_cmd", required=True)
    s = psub.add_parser("open", parents=[common], help="submit a PR to the Reviewer")
    s.add_argument("--agent", required=True)
    s.add_argument("--task", required=True)
    s.add_argument("--title", default="")
    s.add_argument("--summary", default="")
    s.add_argument("--base", default="")
    s.add_argument("--push", action="store_true", help="push the branch if a remote exists")
    s.set_defaults(func=cmd_pr)
    s = psub.add_parser("list", parents=[common], help="the Reviewer's PR inbox")
    s.add_argument("--open", action="store_true")
    s.set_defaults(func=cmd_pr)
    s = psub.add_parser(
        "set",
        parents=[common],
        help="repair a PR record's status with a recorded reason (audit close)",
    )
    s.add_argument("--pr", required=True)
    s.add_argument("--status", required=True, choices=("merged", "closed"))
    s.add_argument("--merge-commit", default="", metavar="SHA")
    s.add_argument("--by", default="", help="required: the instance repairing it")
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="required: why the record is being corrected by hand",
    )
    s.set_defaults(func=cmd_pr)
    s = psub.add_parser("merge", parents=[common], help="Reviewer: merge an approved PR")
    s.add_argument("--pr", required=True)
    s.add_argument("--by", default="reviewer")
    s.add_argument(
        "--base",
        default="",
        metavar="BRANCH",
        help="re-point the base at this branch when the recorded one no longer "
        "exists (e.g. it was deleted when its own PR merged); the approved "
        "status is kept and the change is recorded on the PR and the ledger",
    )
    s.add_argument("--squash", action="store_true")
    s.add_argument(
        "--keep-branch",
        action="store_true",
        help="keep the branch after merging (default: it is deleted)",
    )
    s.add_argument(
        "--delete-branch",
        action="store_true",
        help="delete the merged branch (this is the default)",
    )
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="emergency override of the review gate; reason required",
    )
    s.set_defaults(func=cmd_pr)

    s = sub.add_parser(
        "identity",
        parents=[common],
        help="role commit identity, e.g. Developer <developer@agents.nidvue.com>",
    )
    s.add_argument("--role", default="")
    s.add_argument(
        "--audit",
        action="store_true",
        help="fail when a commit is not authored and committed by the acting role",
    )
    s.add_argument(
        "--range",
        dest="rev_range",
        default="",
        metavar="REV..REV",
        help="revision range for --audit (default: origin/main..HEAD)",
    )
    s.add_argument(
        "--strict-authors",
        action="store_true",
        help="also fail commits authored outside the team identity domain",
    )
    s.add_argument(
        "--guard-committer",
        action="store_true",
        help="fail when a commit carries a committer outside the team identity domain",
    )
    s.set_defaults(func=cmd_identity)

    _parsers_authorize(sub, common)

    s = sub.add_parser(
        "commit", parents=[common], help="commit a change-set with the fixed style + role identity"
    )
    s.add_argument("--role", default="developer")
    s.add_argument("--type", default="chore", choices=list(COMMIT_TYPES))
    s.add_argument("--area", default="")
    s.add_argument("--task", default="")
    s.add_argument("--producers", default="")
    s.add_argument("--goal", default="")
    s.add_argument("--deliverable", default="")
    s.add_argument("--why", default="")
    s.add_argument("--status", default="")
    s.add_argument("--result", default="")
    s.add_argument("--docs", default="")
    s.add_argument("--refs", default="")
    s.add_argument("--paths", default="", help="comma-separated paths to stage")
    s.add_argument("--all", action="store_true", help="stage every change")
    s.add_argument(
        "--allow-main",
        action="store_true",
        help="override the main-branch protection (rare, explain why)",
    )
    s.add_argument("--dry-run", action="store_true")
    s.add_argument(
        "--no-check-lfs",
        action="store_false",
        dest="check_lfs",
        help="skip the large-file LFS check (default: it is enforced)",
    )
    s.add_argument(
        "--lfs-threshold",
        type=int,
        default=LFS_MAX_BYTES,
        help="bytes above which a file must be LFS-tracked",
    )
    s.set_defaults(func=cmd_commit)

    from .hooks import add_parsers as _add_hook_parsers

    _add_hook_parsers(sub, common)


def _parsers_governance(sub, common) -> None:
    """`governance` command surface."""
    s = sub.add_parser(
        "decision", parents=[common], help="record a decision with provenance and evidence"
    )
    dsub = s.add_subparsers(dest="decision_cmd", required=True)
    s = dsub.add_parser("add", parents=[common], help="append a decision to docs/Team/Decisions.md")
    s.add_argument("--by", required=True)
    s.add_argument(
        "--kind",
        default="technical",
        choices=["technical", "governance", "redline", "tribunal", "scope", "cost", "process"],
    )
    s.add_argument("--title", default="")
    s.add_argument("--decision", required=True)
    s.add_argument("--why", default="")
    s.add_argument("--evidence", default="")
    s.add_argument("--context", default="")
    s.add_argument("--options", default="")
    s.add_argument("--falsify", default="")
    s.add_argument("--consequences", default="")
    s.add_argument("--task", default="")
    s.add_argument("--rev", default="")
    s.add_argument(
        "--status", default="accepted", choices=["proposed", "accepted", "superseded", "rejected"]
    )
    s.add_argument(
        "--force",
        default="",
        metavar="REASON",
        help="record a governance decision from another role",
    )
    s.set_defaults(func=cmd_decision)
    s = dsub.add_parser("list", parents=[common], help="list recorded decisions")
    s.add_argument("--kind", default="")
    s.set_defaults(func=cmd_decision_list)

    s = sub.add_parser(
        "lesson",
        parents=[common],
        help="record/list/fix the mistakes an agent must not repeat",
    )
    lsub = s.add_subparsers(dest="lesson_cmd", required=True)
    s = lsub.add_parser(
        "add", parents=[common], help="record one mistake and the rule that stops it"
    )
    s.add_argument("--by", required=True)
    s.add_argument("--mistake", required=True, help="the observable failure")
    s.add_argument("--cause", required=True, help="why it happened")
    s.add_argument("--rule", required=True, help="what the agent now does instead")
    s.add_argument("--evidence", required=True, help="command @rev -> result")
    s.add_argument("--role", default="", help="owning role (default: yours)")
    s.add_argument("--task", default="", help="T-id this mistake happened on")
    s.set_defaults(func=cmd_lesson)
    s = lsub.add_parser("list", parents=[common], help="list recorded lessons")
    s.add_argument("--role", default="", help="one role (default: every role)")
    s.add_argument("--status", default="all", choices=["open", "fixed", "all"])
    s.set_defaults(func=cmd_lesson)
    s = lsub.add_parser("show", parents=[common], help="print one lesson with every field")
    s.add_argument("lesson_id", metavar="L_ID")
    s.set_defaults(func=cmd_lesson)
    s = lsub.add_parser(
        "fix", parents=[common], help="close a lesson with the rung that stops it recurring"
    )
    s.add_argument("lesson_id", metavar="L_ID")
    s.add_argument("--by", required=True)
    s.add_argument("--rule", default="", help="replace the rule with what actually changed")
    s.add_argument(
        "--check",
        default="",
        metavar="CMD",
        help="a deterministic command that now catches it; run here, must exit 0",
    )
    s.add_argument(
        "--no-check",
        default="",
        metavar="WHY",
        help="why no command can exist (the class is gone by design)",
    )
    s.add_argument("--skill", default="", metavar="TW_NAME", help="the mistake skill that fixes it")
    s.add_argument("--evidence", default="", help="command @rev -> result")
    s.set_defaults(func=cmd_lesson)

    s = sub.add_parser(
        "knowledge",
        parents=[common],
        help="accumulate, rank and supersede the project's evidence-backed facts",
    )
    ksub = s.add_subparsers(dest="knowledge_cmd", required=True)
    s = ksub.add_parser("add", parents=[common], help="record one durable fact with its evidence")
    s.add_argument("--by", required=True)
    s.add_argument("--topic", required=True, help="one-line subject, at most 120 characters")
    s.add_argument("--statement", required=True, help="the fact, at most 500 characters")
    s.add_argument(
        "--evidence", required=True, help="command @rev -> result, path:line, or URL + date"
    )
    s.add_argument("--tags", default="", help="comma list; stored lower-case kebab")
    s.add_argument(
        "--kind",
        default="fact",
        metavar="KIND",
        help="one of " + ", ".join(KNOWLEDGE_KINDS) + " (default: fact)",
    )
    s.add_argument("--importance", type=int, choices=(1, 2, 3, 4, 5), default=3)
    s.add_argument(
        "--supersedes", default="", metavar="K_ID", help="retire the record this replaces"
    )
    s.add_argument("--task", default="", metavar="T_ID", help="optional provenance")
    s.set_defaults(func=cmd_knowledge)
    s = ksub.add_parser("list", parents=[common], help="list records in ranked order")
    s.add_argument("--tag", default="", help="one tag the record must carry")
    s.add_argument("--role", default="", help="the owning role (the record's owner field)")
    s.add_argument(
        "--kind", default="", metavar="KIND", help="one of " + ", ".join(KNOWLEDGE_KINDS)
    )
    s.add_argument("--status", default="active", choices=["active", "superseded", "all"])
    s.add_argument("--limit", type=int, default=20, help="rows to print (0 = all)")
    s.set_defaults(func=cmd_knowledge)
    s = ksub.add_parser(
        "search", parents=[common], help="substring search over topic, statement and tags"
    )
    s.add_argument("query", metavar="QUERY")
    s.add_argument(
        "--kind", default="", metavar="KIND", help="one of " + ", ".join(KNOWLEDGE_KINDS)
    )
    s.add_argument("--status", default="active", choices=["active", "superseded", "all"])
    s.add_argument("--limit", type=int, default=20, help="rows to print (0 = all)")
    s.set_defaults(func=cmd_knowledge)
    s = ksub.add_parser("show", parents=[common], help="print one record with every field")
    s.add_argument("knowledge_id", metavar="K_ID")
    s.set_defaults(func=cmd_knowledge)
    s = ksub.add_parser("touch", parents=[common], help="count one real use of a record")
    s.add_argument("knowledge_id", metavar="K_ID")
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_knowledge)

    s = sub.add_parser(
        "context",
        parents=[common],
        help="read-only ctx:// view over memory, lessons, knowledge, skills, docs and tasks",
    )
    csub = s.add_subparsers(dest="context_cmd", required=True)
    s = csub.add_parser("ls", parents=[common], help="list the children of a context node")
    s.add_argument("uri", nargs="?", default=CONTEXT_ROOT, metavar="URI")
    s.add_argument("--level", type=int, choices=(0, 1), default=0)
    s.add_argument("--limit", type=int, default=20, help="rows to print (0 = all)")
    s.set_defaults(func=cmd_context)
    s = csub.add_parser("tree", parents=[common], help="print the context tree to a depth")
    s.add_argument("uri", nargs="?", default=CONTEXT_ROOT, metavar="URI")
    s.add_argument("-L", dest="depth", type=int, default=2, metavar="N")
    s.set_defaults(func=cmd_context)
    s = csub.add_parser("read", parents=[common], help="print one node at L0, L1 or L2")
    s.add_argument("uri", metavar="URI")
    s.add_argument("--level", type=int, choices=(0, 1, 2), default=1)
    s.set_defaults(func=cmd_context)
    s = csub.add_parser("find", parents=[common], help="deterministic search over the tree")
    s.add_argument("query", metavar="QUERY")
    s.add_argument(
        "--scope",
        default=CONTEXT_ROOT,
        metavar="URI",
        help=f"a context URI, or '{transcripts.SCOPE}' for the ledger and the worklogs",
    )
    s.add_argument("--limit", type=int, default=CONTEXT_FIND_LIMIT, help="hits to print (0 = all)")
    s.set_defaults(func=cmd_context)
    s = csub.add_parser("stats", parents=[common], help="live counts for every store")
    s.set_defaults(func=cmd_context)
    s = csub.add_parser(
        "digest", parents=[common], help="propose lesson/knowledge records for a task"
    )
    s.add_argument("task_id", metavar="T_ID")
    s.set_defaults(func=cmd_context)

    s = sub.add_parser("index", parents=[common], help="disposable SQLite FTS5 retrieval index")
    isub = s.add_subparsers(dest="index_cmd", required=True)
    s = isub.add_parser("rebuild", parents=[common], help="rebuild the index from the records")
    s.set_defaults(func=cmd_index)
    s = isub.add_parser("query", parents=[common], help="search the index with BM25 ranking")
    s.add_argument("text", metavar="TEXT")
    s.add_argument(
        "--scope", default=CONTEXT_ROOT, metavar="URI", help="limit hits to one ctx:// subtree"
    )
    s.set_defaults(func=cmd_index)
    s = isub.add_parser(
        "status", parents=[common], help="report index presence, count and build time"
    )
    s.set_defaults(func=cmd_index)

    s = sub.add_parser(
        "skill", parents=[common], help="create/share a reusable team skill with same-role peers"
    )
    ssub = s.add_subparsers(dest="skill_cmd", required=True)
    s = ssub.add_parser("create", parents=[common], help="extract a repeated flow")
    s.add_argument("--name", required=True, help="tw- prefixed name")
    s.add_argument("--role", default="", help="owning role (default: yours)")
    s.add_argument("--for", dest="description", required=True, help="when to use this skill")
    s.add_argument("--by", required=True)
    s.add_argument(
        "--kind",
        default="",
        choices=list(SKILL_KINDS),
        help="workflow (default) or mistake (requires --from-lesson)",
    )
    s.add_argument(
        "--from-lesson",
        default="",
        dest="from_lesson",
        metavar="L_ID",
        help="the recorded lesson this mistake skill fixes",
    )
    s.add_argument("--body", default="")
    s.add_argument("--body-file", default="")
    s.add_argument("--force", action="store_true")
    s.add_argument(
        "--allow-main", action="store_true", help="override the branch guard (rare, explain why)"
    )
    s.set_defaults(func=cmd_skill)
    s = ssub.add_parser("share", parents=[common], help="notify same-role peers so they reuse it")
    s.add_argument("name")
    s.add_argument("--by", required=True)
    s.add_argument("--to", default="", help="comma roles; default the owner role")
    s.set_defaults(func=cmd_skill)
    s = ssub.add_parser(
        "candidates", parents=[common], help="find flows worth extracting (repeated per role/area)"
    )
    s.add_argument("--min-tasks", type=int, default=3)
    s.set_defaults(func=cmd_skill)
    s = ssub.add_parser("rm", parents=[common], help="unregister a skill")
    s.add_argument("name")
    s.add_argument("--by", required=True)
    s.set_defaults(func=cmd_skill)
    s = ssub.add_parser("list", parents=[common], help="list team skills")
    s.set_defaults(func=cmd_skill)

    s = sub.add_parser(
        "redline",
        parents=[common],
        help="record a refused red-line action (never crossed silently)",
    )
    rsub = s.add_subparsers(dest="redline_cmd", required=True)
    s = rsub.add_parser("record", parents=[common], help="record a refusal")
    s.add_argument("--by", required=True)
    s.add_argument("--action", required=True)
    s.add_argument("--why", required=True)
    s.add_argument("--alternative", default="")
    s.add_argument("--authorized", default="")
    s.set_defaults(func=cmd_redline)
    s = rsub.add_parser("close", parents=[common], help="close a resolved red line")
    s.add_argument("id")
    s.add_argument("--by", required=True)
    s.add_argument("--reason", default="")
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_redline)


def _parsers_features(sub, common) -> None:
    """`feature` command surface: the feature-team records (Architecture.md 13)."""
    s = sub.add_parser(
        "feature",
        parents=[common],
        help="add/set/list/check the feature-team records (docs/Team/Features.md)",
    )
    fsub = s.add_subparsers(dest="feature_cmd", required=True)

    p = fsub.add_parser(
        "add", parents=[common], help="file this team leader's own slice in [proposed]"
    )
    p.add_argument("statement", help="one line: what ships, as the user-visible result")
    p.add_argument("--owner", required=True, help="the team-leader instance filing it (the caller)")
    p.add_argument("--paths", required=True, help="comma list of the slice's owned writable paths")
    p.add_argument(
        "--interface", default="-", help="a frozen anchor (Architecture.md#13) or decision id"
    )
    p.add_argument("--depends-on", default="", dest="depends_on", help="F-nnnn[,F-nnnn] work deps")
    p.add_argument("--by", required=True, help="the caller naming itself (an instance or its role)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_feature)

    p = fsub.add_parser(
        "set", parents=[common], help="move a record through its states, or edit its fields"
    )
    p.add_argument("handle", help="F-0001")
    p.add_argument("--state", required=True, help="the state the record should end in")
    p.add_argument(
        "--interface", default=None, help="Architect only: the frozen-interface reference"
    )
    p.add_argument("--paths", default=None, help="owner only: the slice's owned writable paths")
    p.add_argument(
        "--depends-on",
        default=None,
        dest="depends_on",
        help="owner only: F-nnnn[,F-nnnn] work deps",
    )
    p.add_argument("--by", required=True, help="the caller naming itself (an instance or its role)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_feature)

    p = fsub.add_parser("list", parents=[common], help="print the records at this revision")
    p.add_argument("--state", default="", help=f"only one state ({', '.join(FEATURE_STATES)})")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_feature)

    p = fsub.add_parser(
        "check", parents=[common], help="the independence rule over the open records"
    )
    p.add_argument("handle", nargs="*", default=[], help="only these F-nnnn records")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_feature)


def _parsers_audit(sub, common) -> None:
    """`audit` command surface."""
    s = sub.add_parser(
        "coordination",
        parents=[common],
        help="coordination health: conformity, rubber-stamping, turf, merge rate",
    )
    s.add_argument("--json", action="store_true", help="machine-readable report")
    s.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when a high-severity finding is open (default: report only)",
    )
    s.add_argument("--commit", action="store_true", help="append the result to the ledger")
    s.set_defaults(func=cmd_coordination)

    s = sub.add_parser(
        "throughput",
        parents=[common],
        help="read-only ledger latencies, rework share and context-surface bytes",
    )
    s.add_argument("--json", action="store_true", help="machine-readable report")
    s.set_defaults(func=cmd_throughput)

    s = sub.add_parser(
        "links", parents=[common], help="check markdown cross-links, URLs and back-links"
    )
    s.add_argument(
        "--no-reciprocity", action="store_true", help="skip the bidirectional back-link requirement"
    )
    s.set_defaults(func=cmd_links)

    s = sub.add_parser(
        "audit", parents=[common], help="find fabricated completions, stale work, duplicates"
    )
    s.add_argument("--stale-days", type=int, default=2)
    s.add_argument(
        "--no-gates",
        action="store_true",
        help="skip the completion gates `loop` owns, for a mid-flight gate like preflight",
    )
    s.add_argument("--json", action="store_true", help="emit JSON output")
    s.set_defaults(func=cmd_audit)

    s = sub.add_parser(
        "code-scanning",
        parents=[common],
        help="read the forge's code-scanning alerts and route each one to its owner",
    )
    s.add_argument(
        "--commit",
        action="store_true",
        help="file one task per (owner, rule, file); default only prints the plan",
    )
    s.add_argument("--limit", type=int, default=100, help="how many open alerts to read")
    s.add_argument("--full", action="store_true", help="also print each alert's description")
    s.set_defaults(func=cmd_code_scanning)

    s = sub.add_parser("ledger", parents=[common], help="append-only audit trail (hash-chained)")
    lsub = s.add_subparsers(dest="ledger_cmd", required=True)
    s = lsub.add_parser("show", parents=[common], help="inspect the trail")
    s.add_argument("--tail", type=int, default=40)
    s.add_argument("--action", default="")
    s.add_argument("--actor", default="")
    s.add_argument("--target", default="")
    s.set_defaults(func=cmd_ledger)
    s = lsub.add_parser("verify", parents=[common], help="recompute the hash chain")
    s.add_argument(
        "--reconcile", action="store_true", help="repair a head cache left behind by a crash"
    )
    s.set_defaults(func=cmd_ledger)
    s = lsub.add_parser(
        "cut",
        parents=[common],
        help="declare a fresh cut: preserve the trail and seed a new chain (CEO only)",
    )
    s.add_argument("--by", required=True)
    s.add_argument("--reason", required=True)
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_ledger)
    s = lsub.add_parser("repair", parents=[common], help="drop a torn tail and record the repair")
    s.add_argument("--by", required=True)
    s.add_argument("--reason", required=True)
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_ledger)
    s = lsub.add_parser(
        "resign",
        parents=[common],
        help="re-sign every sidecar signature under the configured key after a rotation",
    )
    s.add_argument("--by", default="", help="who re-signed it (provenance)")
    s.add_argument(
        "--old-key-env",
        default="",
        help="environment variable holding the previous key to verify before rotating",
    )
    s.set_defaults(func=cmd_ledger)
    s = lsub.add_parser(
        "export", parents=[common], help="write an externally verifiable audit manifest"
    )
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--by", default="", help="who exports it (provenance)")
    s.set_defaults(func=cmd_ledger)

    s = sub.add_parser(
        "trace", parents=[common], help="follow one task/criterion/test/PR through every record"
    )
    s.add_argument("handle")
    s.add_argument(
        "--full",
        action="store_true",
        help="print the evidence fields unclipped (default: 600 chars)",
    )
    s.set_defaults(func=cmd_trace)


def _parsers_scheduling(sub, common) -> None:
    """`scheduling` command surface."""
    s = sub.add_parser("loop", parents=[common], help="stop-condition check: may the team stop?")
    s.add_argument(
        "--full",
        action="store_true",
        help=f"print every line whole (default: clip detail past {LOOP_CLIP_LIMIT} chars)",
    )
    s.set_defaults(func=cmd_loop)

    s = sub.add_parser(
        "stage",
        parents=[common],
        help="what every in-flight task is waiting for (a person stage needs a human)",
    )
    s.add_argument(
        "--now",
        default="",
        help="ISO timestamp the 24h idle rule is read at (default: now)",
    )
    s.set_defaults(func=cmd_stage)

    s = sub.add_parser("slot", parents=[common], help="reserve/release a provider concurrency slot")
    ssub = s.add_subparsers(dest="slot_cmd", required=True)
    s = ssub.add_parser(
        "acquire", parents=[common], help="take a slot (blocks until free or --wait)"
    )
    s.add_argument("--agent", required=True)
    s.add_argument("--provider", default="")
    s.add_argument("--task", default="")
    s.add_argument("--wait", type=int, default=0, help="seconds to wait for a free slot")
    s.set_defaults(func=cmd_slot)
    s = ssub.add_parser("release", parents=[common], help="give a slot back")
    s.add_argument("--agent", required=True)
    s.add_argument("--provider", default="")
    s.add_argument("--by", default="", help="who releases it (holder or CEO)")
    s.add_argument("--force", default="", metavar="REASON")
    s.set_defaults(func=cmd_slot)
    s = ssub.add_parser("list", parents=[common], help="slots per provider")
    s.add_argument("--provider", default="")
    s.set_defaults(func=cmd_slot)
    s = ssub.add_parser("renew", parents=[common], help="extend the lease while still working")
    s.add_argument("--agent", required=True)
    s.add_argument("--provider", default="")
    s.set_defaults(func=cmd_slot)

    s = ssub.add_parser("reap", parents=[common], help="drop dead/stale slots")
    s.add_argument("--provider", default="")
    s.set_defaults(func=cmd_slot)

    s = sub.add_parser(
        "pulse", parents=[common], help="CEO wake-up: idle lanes + ready work + dispatch plan"
    )
    s.add_argument("--commit", action="store_true", help="assign the plan to the idle lanes now")
    s.add_argument("--interval", type=int, default=None, help="store the pulse interval in minutes")
    s.add_argument(
        "--mode",
        choices=list(PULSE_MODES),
        default="",
        help="override the accept mode for this run (default: Settings.json PulseMode)",
    )
    s.add_argument(
        "--agent",
        default="",
        help="lane running this pulse, recorded on a pulse.observe line (default: ceo)",
    )
    s.add_argument(
        "--spawn",
        action="store_true",
        default=True,
        help="accepted for compatibility: the swarm runs after --commit by default",
    )
    s.add_argument(
        "--no-spawn",
        dest="spawn",
        action="store_false",
        help="--commit assigns and reports only: start no lane (needs accept mode auto)",
    )
    s.add_argument(
        "--no-scale",
        dest="scale",
        action="store_false",
        help="do not add instances for the ready work; dispatch to the current roster only",
    )
    s.set_defaults(func=cmd_pulse)


def _parsers_meta(sub, common) -> None:
    """`version`, `selftest` and `imaging` command surface."""
    s = sub.add_parser(
        "ui",
        parents=[common],
        help="install the lane display extension, or report whether the host loads it",
    )
    s.add_argument("action", nargs="?", default="status", choices=("install", "status"))
    s.add_argument(
        "--host", default="pi", choices=("pi", "agents"), help="host whose directory to write"
    )
    s.add_argument("--dest", default="", help="skills directory the bundle is installed in")
    s.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    s.set_defaults(func=cmd_ui)

    s = sub.add_parser("version", parents=[common], help="print the version and exit")
    s.set_defaults(func=cmd_version)

    s = sub.add_parser(
        "selftest", parents=[common], help="offline smoke test of the install (no network)"
    )
    s.set_defaults(func=cmd_selftest)

    s = sub.add_parser(
        "imaging",
        parents=[common],
        help="image-generation capability: which text-to-image / image-to-image model is available",
    )
    isub = s.add_subparsers(dest="imaging_cmd", required=True)
    p = isub.add_parser(
        "probe", parents=[common], help="offline probe of the best available image model"
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_imaging)

    from .harness import add_parsers as _add_harness_parsers

    _add_harness_parsers(sub, common)

    from .evolution import add_parsers as _add_evolution_parsers

    _add_evolution_parsers(sub, common)

    from .lanes import add_parsers as _add_lane_parsers

    _add_lane_parsers(sub, common)

    from .graph import add_parsers as _add_graph_parsers

    _add_graph_parsers(sub, common)

    from .hunt import add_parsers as _add_hunt_parsers

    _add_hunt_parsers(sub, common)

    from .messages import add_parsers as _add_message_parsers

    _add_message_parsers(sub, common)

    from .claims import add_parsers as _add_claim_parsers

    _add_claim_parsers(sub, common)

    from .sparse import add_parsers as _add_read_parsers

    _add_read_parsers(sub, common)


from .commands.audit import cmd_audit  # noqa: E402, F401
from .commands.dispute import (  # noqa: E402, F401
    _actor_is_dispute_party,
    _dispute_party_instance,
    _dispute_party_instances,
    _dispute_tribunal_notice,
    _neutral_signer,
    _role_has_neutral_instance,
    _role_is_party_role,
    cmd_dispute_escalate,
    cmd_dispute_list,
    cmd_dispute_open,
    cmd_dispute_resolve,
    cmd_dispute_round,
    cmd_dispute_sign,
    required_tribunal,
)
from .commands.engine_commands import (  # noqa: E402, F401
    cmd_agents_md,
    cmd_consolidate,
    cmd_feature,
    cmd_init,
    cmd_instance,
    cmd_load,
    cmd_map,
    cmd_model,
    cmd_model_auto,
    cmd_selftest,
    cmd_ui,
    cmd_version,
)
from .commands.governancecmd import (  # noqa: E402, F401
    cmd_context,
    cmd_criteria,
    cmd_decision,
    cmd_decision_list,
    cmd_index,
    cmd_knowledge,
    cmd_lesson,
    cmd_tests,
)
from .commands.integrationcmd import (  # noqa: E402, F401
    cmd_branch,
    cmd_code_scanning,
    cmd_commit,
)
from .commands.memory import (  # noqa: E402, F401
    RECALL_LAYERS,
    _find_entry,
    _recall_lessons_and_knowledge,
    _recall_transcripts,
    _tags_text,
    cmd_forget,
    cmd_global,
    cmd_memory,
    cmd_recall,
    cmd_remember,
    cmd_touch,
)
from .commands.merge import (  # noqa: E402, F401
    ARCHIVE_DIR_NAME,
    ARCHIVE_SEGMENT_RE,
    MERGE_RECORD_NAMES,
    _handle_is_ambiguous,
    _handle_matches,
    _lift_staged_entries,
    _merge_args,
    _merge_base_branch,
    _merge_branch_hint,
    _merge_commit_env,
    _merge_owned_paths,
    _merge_pr_index,
    _merge_touched_paths,
    _merge_work_repo,
    _pr_is_live,
    _pr_merge,
    _pr_open,
    _pr_set,
    _producer_commit_identity,
    _require_landed_revision,
    _return_staged_entries,
    _sign_args,
    _signing_hint,
    _staged_paths,
    _sync_task_after_repair,
    _uncommitted_paths,
    archive_segment_for_task,
    cmd_pr,
    merge_after_pass,
    merge_record_paths,
    merge_tree_blockers,
)
from .commands.qualitycmd import (  # noqa: E402, F401
    cmd_archive,
    cmd_ask,
    cmd_attention,
    cmd_coordination,
    cmd_ledger,
    cmd_ledger_cut,
    cmd_ledger_repair,
    cmd_ledger_resign,
    cmd_links,
    cmd_preflight,
    cmd_prompt,
    cmd_redline,
    cmd_selfcheck,
    cmd_throughput,
    cmd_trace,
)
from .commands.review import (  # noqa: E402, F401
    _RE_EVIDENCE_REV,
    _RE_PREFLIGHT_DIGEST,
    _RE_SUPERSEDED_REV,
    BOARD_ANCHORS,
    PREFLIGHT_BOARD_PATH,
    PREFLIGHT_DIGEST_CHECKS,
    PREFLIGHT_FAIL,
    PREFLIGHT_GATE_TIMEOUT,
    PREFLIGHT_OK,
    PREFLIGHT_ORDER,
    PREFLIGHT_SETTINGS_KEY,
    PREFLIGHT_UNVERIFIED,
    PREFLIGHT_WARN,
    SLICE_BUDGETS,
    PreflightCheck,
    PreflightResult,
    _review_claim,
    _review_next,
    _review_pass_detail,
    _review_queue,
    cmd_review,
    review_claim_clear,
)
from .commands.schedulingcmd import (  # noqa: E402, F401
    cmd_board,
    cmd_loop,
    cmd_parallel,
    cmd_pulse,
    cmd_slot,
    cmd_stage,
    cmd_status,
)
from .commands.skill import cmd_skill  # noqa: E402, F401
from .commands.task import (  # noqa: E402, F401
    ARCHIVED_TASK_FIELDS,
    TASK_ARCHIVE_DIR,
    TASK_ARCHIVE_INDEX_HEAD,
    TASK_ARCHIVE_MAX_BYTES,
    TASK_ARCHIVE_MAX_ENTRIES,
    TASK_ARCHIVE_SEGMENT_RE,
    _archived_evidence,
    _archived_section,
    _print_task,
    _task_archive_header,
    _task_archive_index_rows,
    _task_archive_month,
    _task_archive_target,
    _task_drop_blockers,
    _write_task_archive_index,
    cmd_task_add,
    cmd_task_archive,
    cmd_task_authorize,
    cmd_task_check,
    cmd_task_list,
    cmd_task_next,
    cmd_task_reclaim,
    cmd_task_rm,
    cmd_task_set,
)
from .commands.workspacecmd import (  # noqa: E402, F401
    cmd_agents,
    cmd_clean,
    cmd_identity,
    cmd_repo,
    cmd_star,
    cmd_stats,
)


def refresh_repo_config(project: str | Path | None = None) -> dict[str, object]:
    """Reload ``teamwork.config.json`` for ``project`` across config, engine, names, and hooks."""
    from . import config as _config

    global IDENTITY_DOMAIN, SCAN_ROUTE
    data = _config.refresh_repo_config(project)
    IDENTITY_DOMAIN = _config.IDENTITY_DOMAIN
    SCAN_ROUTE = _config.SCAN_ROUTE
    for mod_name in ("teamwork.names", "teamwork.hooks", "teamwork.commands.workspacecmd"):
        mod = sys.modules.get(mod_name)
        if mod is not None and "IDENTITY_DOMAIN" in mod.__dict__:
            mod.__dict__["IDENTITY_DOMAIN"] = _config.IDENTITY_DOMAIN
    return data


def main(argv=None) -> int:
    from . import config as _config

    args = build_parser().parse_args(argv)
    proj = getattr(args, "project", None)
    saved: tuple | None = None
    if proj and (Path(proj) / _config.F_REPO_CONFIG).is_file():
        saved = (
            _config._REPO_CONFIG,
            _config.IDENTITY_DOMAIN,
            _config.SCAN_ROUTE,
            IDENTITY_DOMAIN,
            SCAN_ROUTE,
        )
        refresh_repo_config(proj)
    try:
        return args.func(args)
    except SystemExit:
        raise
    except BrokenPipeError:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(devnull, sys.stdout.fileno())
            finally:
                os.close(devnull)
        except (AttributeError, io.UnsupportedOperation, ValueError, OSError):
            pass
        return 0
    except (OSError, ValueError, KeyError, IndexError) as exc:
        print(
            f"teamwork: {type(exc).__name__}: {exc}. "
            "Inspect the workspace with `teamwork audit` and `teamwork ledger verify`.",
            file=sys.stderr,
        )
        return 2
    finally:
        if saved is not None:
            prev_cfg, prev_cdom, prev_croute, prev_edom, prev_eroute = saved
            _config._REPO_CONFIG = prev_cfg
            _config.IDENTITY_DOMAIN = prev_cdom
            _config.SCAN_ROUTE = prev_croute
            globals()["IDENTITY_DOMAIN"] = prev_edom
            globals()["SCAN_ROUTE"] = prev_eroute
            for mod_name in (
                "teamwork.names",
                "teamwork.hooks",
                "teamwork.commands.workspacecmd",
            ):
                mod = sys.modules.get(mod_name)
                if mod is not None and "IDENTITY_DOMAIN" in mod.__dict__:
                    mod.__dict__["IDENTITY_DOMAIN"] = prev_cdom


if __name__ == "__main__":
    sys.exit(main())
