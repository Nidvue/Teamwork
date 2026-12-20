# All-roles rules

Owner: every role (single home).
Related: [Roles.md](Roles.md), [Engineering.md](Engineering.md)

## 1. Working clean (all roles)

- **No comments:** code is the comment; only toolchain directives (`# noqa`, `# type: ignore`, `# pragma: no cover`, `# fmt:`, shebang) pass `scripts/check_comments.py`.
- **Working tree:** remove temp files, scratch copies, superseded drafts and empty dirs. Empty `Scratch/` before close. Never commit build output, caches or local state.

## 2. Code standards (all roles)

- Run the **canonical formatter and linter** ([Engineering.md](Engineering.md)) and type-checker; CI enforces both.
- Never hand-format or weaken rules (no blanket `noqa`).
- **Naming:** PascalCase team dirs; ecosystem filenames (`lower_snake_case` Python).
- **Commit hygiene:** one commit per task; never rebase shared branches.
- **Warnings are errors:** fix causes (`ruff`/`mypy`, `pytest -W error`); CI deprecation notices count as warnings.

## 3. Your model (all roles)

- `teamwork.py model get <you>` shows your host-API model. Static `model auto --apply` stays off by default for pinned models; only the CEO switches on user demand (`--allow-switch --reason '<who asked>'`). Live two-tier orchestrator mode defaults to `two-phase` (`balanced` planner, `economy` executor, `expensive` guarded).
