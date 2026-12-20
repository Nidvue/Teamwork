"""The audit command family."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout

from ..engine import (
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
    die,
    list_roles,
    project_root,
)


def cmd_audit(args) -> int:
    """Anti-hallucination / integrity audit of the whole workspace."""
    root = project_root(args)
    names = list_roles(root)
    if not names:
        die("no agents in this workspace")
    as_json = bool(getattr(args, "json", False) or getattr(args, "as_json", False))
    problems = 0

    def _run_sections() -> int:
        total = 0
        total += _audit_section(root, names, args)
        total += _audit_submitted_for_review_without_a_self_chec(root, names, args)
        total += _audit_done_without_evidence_fabricated_complet(root, names, args)
        total += _audit_possible_duplicate_tasks_across_agents(root, names, args)
        total += _audit_memory_caps(root, names, args)
        total += _audit_premium_lane_without_explicit_allow(root, names, args)
        total += _audit_blocked_tasks(root, names, args)
        total += _audit_stale_in_progress(root, names, args)
        total += _audit_deliverables_awaiting_independent_review(root, names, args)
        total += _audit_open_disputes_design_decision_challenges(root, names, args)
        total += _audit_forced_gate_overrides(root, names, args)
        total += _audit_startup_read_over_the_cap(root, names, args)
        total += _audit_dropped_under_a_live_claim(root, names, args)
        total += _audit_review_fails_without_a_reachable_detect(root, names, args)
        total += _audit_roster_gaps_roles_with_no_instance(root, names, args)
        total += _audit_ownership_sanity_phantom_agents_silent_o(root, names, args)
        total += _audit_branch_pr_flow(root, names, args)
        total += _audit_red_lines(root, names, args)
        total += _audit_team_skills(root, names, args)
        if not getattr(args, "no_gates", False):
            total += _audit_completion_gates_shared_with_loop(root, names, args)
        total += _audit_audit_trail_append_only_hash_chained(root, names, args)
        total += _audit_layered_tests(root, names, args)
        total += _audit_evolution_framework(root, names, args)
        total += _audit_bug_fixes_without_a_repro_record(root, names, args)
        total += _audit_unsigned_commits_on_the_reviewed_range(root, names, args)
        total += _audit_merged_branches_still_open(root, names, args)
        total += _audit_git_leftovers_merged_worktrees_and_stale_re(root, names, args)
        total += _audit_git_archival_lfs_large_files(root, names, args)
        total += _audit_markdown_link_health_broken_malformed_ba(root, names, args)
        return total

    if as_json:
        buf = io.StringIO()
        with redirect_stdout(buf):
            problems = _run_sections()
        lines = [line for line in buf.getvalue().splitlines() if line.strip()]
        print(
            json.dumps({"ok": problems == 0, "problems": problems, "lines": lines}, sort_keys=True)
        )
    else:
        problems = _run_sections()
        print(f"# problems found: {problems}")
    return 1 if problems else 0
