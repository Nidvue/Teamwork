"""The skill command family."""

from __future__ import annotations

import contextlib
from pathlib import Path

from ..engine import (
    DEFAULT_BASE,
    DIR_LOCKS,
    DIR_RUNTIME,
    F_INBOX,
    SKILL_NAME_RE,
    SKILL_PREFIX,
    SKILLS_DIR,
    agent_dir,
    atomic_write,
    current_branch,
    die,
    find_lesson,
    find_lesson_anywhere,
    find_skill,
    instances_of,
    is_git_repo,
    ledger_append,
    lessons_lock_path,
    lessons_path,
    list_roles,
    lock,
    mask_secret_shapes,
    new_skill,
    one_line,
    parse_lessons,
    parse_skills,
    parse_tasks,
    pascal,
    project_root,
    resolve_role,
    skill_body,
    skill_file,
    skills_dir,
    skills_lock_path,
    skills_path,
    task_file,
    today_iso,
    validate_actor,
    work_repo,
    write_lessons,
    write_skills,
)


def cmd_skill(args) -> int:
    root = project_root(args)
    path = skills_path(root)
    items = parse_skills(path)

    if args.skill_cmd == "create":
        name = (args.name or "").strip().lower()
        if not name.startswith(SKILL_PREFIX):
            die(
                f"skill name '{name}' must start with {SKILL_PREFIX}: every team skill is "
                f"recognisable by the fixed prefix (e.g. {SKILL_PREFIX}<name>)"
            )
        if not SKILL_NAME_RE.match(name):
            die(
                f"skill name '{args.name}' must be kebab-case after the "
                f"'{SKILL_PREFIX}' prefix (a-z, 0-9, dashes)"
            )
        kind = args.kind or "workflow"
        lesson_id = (args.from_lesson or "").strip().upper()
        if args.from_lesson:
            if args.kind == "workflow":
                die(
                    "--from-lesson implies --kind mistake: a mistake skill names the lesson it fixes"
                )
            kind = "mistake"
        elif kind == "mistake":
            die(
                "--kind mistake requires --from-lesson L-nnnn: a mistake skill names the lesson it fixes"
            )
        actor, arole = validate_actor(root, args.by, "author")
        owner = resolve_role(args.role or arole)
        if not instances_of(root, owner):
            die(f"no {owner} instance exists to own this skill; add one or pick another --role")
        if not (args.description or "").strip():
            die("--for '<when to use it>' is required: it is the skill description")
        body = args.body or ""
        if args.body_file:
            try:
                body = Path(args.body_file).read_text(encoding="utf-8")
            except OSError as exc:
                die(f"cannot read --body-file: {exc}")
        prj = work_repo(root)
        if is_git_repo(prj) and current_branch(prj) == DEFAULT_BASE and not args.allow_main:
            die(
                f"refusing to create a team skill on {DEFAULT_BASE}: it is project "
                "output and must be committed on a task branch.\n"
                "  teamwork.py branch start --agent <you> --task <T-id>\n"
                "  ... then create, commit, PR, review, merge.",
                2,
            )
        lesson_item, lesson_file = None, None
        with contextlib.ExitStack() as stack:
            if lesson_id:
                stack.enter_context(lock(lessons_lock_path(root)))
                found = find_lesson_anywhere(root, lesson_id)
                if found is None:
                    die(f"no lesson '{lesson_id}'")
                lesson_role, _index, lesson_item, lesson_file = found
                if lesson_role != owner:
                    die(f"lesson {lesson_item['id']} belongs to {lesson_role}, not {owner}")
                if lesson_item["status"] == "fixed" and lesson_item.get("skill"):
                    die(f"lesson {lesson_item['id']} is already fixed by {lesson_item['skill']}")
            stack.enter_context(lock(skills_lock_path(root)))
            items = parse_skills(path)
            if find_skill(items, name) is not None:
                die(f"skill '{name}' is already registered; update it instead")
            context = ""
            if lesson_item is not None:
                context = (
                    f"> **Mistake:** {one_line(lesson_item['mistake'])}\n"
                    f"> **Cause:** {one_line(lesson_item['cause'])}\n"
                    f"> **Rule:** {one_line(lesson_item['rule'])}"
                )
            target_dir = skills_dir(root) / name
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / "SKILL.md"
            if target.exists() and not args.force:
                die(f"{target} already exists; edit it on a branch instead")
            atomic_write(
                target,
                mask_secret_shapes(
                    skill_body(
                        name,
                        owner,
                        args.description,
                        body,
                        actor,
                        kind=kind,
                        lesson=lesson_id,
                        context=context,
                    )
                ),
            )
            canonical = f"{'/'.join(SKILLS_DIR)}/{name}/SKILL.md"
            rec = new_skill(
                name, owner, args.description, actor, canonical, kind=kind, lesson=lesson_id
            )
            rec["notes"].append(f"created by {actor}")
            if lesson_id:
                rec["notes"].append(f"fixes lesson {lesson_id}")
            items.append(rec)
            write_skills(path, items)
            ledger_append(
                root, "skill.create", actor, name, f"{owner} skill: {args.description[:90]}"
            )
            if lesson_item is not None and lesson_file is not None:
                records = parse_lessons(lesson_file)
                index = find_lesson(records, lesson_id)
                if index is not None:
                    records[index]["status"] = "fixed"
                    records[index]["skill"] = name
                    records[index]["updated"] = today_iso()
                    write_lessons(lesson_file, records)
                ledger_append(root, "lesson.fix", actor, lesson_id, f"closed by skill {name}")
        print(f"# {rec['id']} skill '{name}' for the {owner} role (kind: {kind})")
        if lesson_id:
            print(f"#   fixes lesson: {lesson_id}")
        print(f"#   file: {rec['path']} (project output: commit it on your branch)")
        print(f"#   share it: teamwork.py skill share {name} --by {actor}")
        return 0

    if args.skill_cmd == "share":
        actor, arole = validate_actor(root, args.by, "sharer")
        with lock(skills_lock_path(root)):
            items = parse_skills(path)
            idx = find_skill(items, args.name)
            if idx is None:
                die(f"no skill '{args.name}'")
            s = items[idx]
            roles = [r.strip() for r in (args.to or s["owner_role"]).split(",") if r.strip()]
            told = []
            for r in roles:
                for inst in instances_of(root, r):
                    if pascal(inst) == pascal(actor):
                        continue
                    inbox = agent_dir(root, inst) / F_INBOX
                    note = [
                        "",
                        f"## {today_iso()} skill shared: {s['name']}",
                        f"- from: {actor} ({arole})",
                        f"- owner role: {s['owner_role']}",
                        f"- kind: {s.get('kind', 'workflow')}",
                        f"- lesson: {s.get('lesson') or '-'}",
                        f"- when to use: {s['description']}",
                        f"- path: {s['path']}",
                        f"- read it before doing this kind of {s['owner_role']} work, "
                        "and follow it exactly",
                        "",
                    ]
                    inbox_lock = root / DIR_RUNTIME / DIR_LOCKS / f"inbox-{pascal(inst)}.lock"
                    with lock(inbox_lock):
                        existing_inbox = (
                            inbox.read_text(encoding="utf-8", errors="replace")
                            if inbox.is_file()
                            else ""
                        )
                        from ..privacy import mask_personal_names

                        masked_note = mask_personal_names(mask_secret_shapes("\n".join(note)))
                        atomic_write(inbox, existing_inbox + masked_note)
                    told.append(inst)
            s["status"] = "shared"
            s["shared_with"] = ", ".join(told) if told else s.get("shared_with", "")
            s["updated"] = today_iso()
            s["notes"].append(f"shared by {actor} with: {', '.join(told) or 'nobody'}")
            write_skills(path, items)
            ledger_append(
                root,
                "skill.share",
                actor,
                s["name"],
                f"told: {', '.join(told) or 'nobody'} ({','.join(roles)})",
            )
        print(f"# shared '{s['name']}' with {len(told)} instance(s): {', '.join(told) or 'none'}")
        if s["path"] and not skill_file(root, s["path"]).exists():
            print(f"# WARNING the skill file is missing: {s['path']}")
        return 0

    if args.skill_cmd == "candidates":
        rows = []
        for role in list_roles(root):
            per_area: dict = {}
            for t in parse_tasks(task_file(root, role)):
                if not t.get("area") or t["status"] not in ("done", "review"):
                    continue
                per_area.setdefault(t["area"], []).append(t["title"])
            for area, titles in per_area.items():
                if len(titles) >= args.min_tasks:
                    rows.append((role, area, len(titles), titles[:3]))
        print(f"# Skill candidates ({root})")
        print(
            f"# areas with >= {args.min_tasks} finished task(s) for one role: a flow "
            "worth extracting"
        )
        if not rows:
            print("- none yet: repetition shows up after a few tasks in the same area")
        from ..names import slugify

        for role, area, n, titles in sorted(rows, key=lambda r: -r[2]):
            area_slug = slugify(area, limit=32) or "area"
            print(f"- {role}/{area}: {n} task(s), e.g. {'; '.join(titles)}")
            print(
                f"    teamwork.py skill create --name {SKILL_PREFIX}{role}-{area_slug} "
                f"--role {role} --by <instance> --for '<when to use>' "
                "--body-file <steps.md>"
            )
        print("## mistake candidates (review failures)")
        failed = []
        for role in list_roles(root):
            tasks = [
                task
                for task in parse_tasks(task_file(root, role))
                if int(task.get("review_fails") or 0) > 0
            ]
            if tasks:
                failed.append((role, tasks))
        if not failed:
            print("- none: no task of any role carries a failed review")
        for role, tasks in sorted(failed):
            titles = [one_line(task["title"]) for task in tasks[:3]]
            print(f"- {role}: {len(tasks)} task(s) with failed review(s), e.g. {'; '.join(titles)}")
            first = tasks[0]
            print(
                f"    teamwork.py lesson add --by {role} "
                f"--mistake '{one_line(first['title'])}' "
                f"--cause '{one_line(first.get('findings')) or '<the review finding>'}' "
                f"--rule '<what changes>' "
                f"--evidence '{one_line(first.get('review_evidence')) or '<review record>'}'"
            )
            open_lessons = [
                item for item in parse_lessons(lessons_path(root, role)) if item["status"] == "open"
            ]
            from ..records import id_sort_key

            from_lesson = (
                sorted(open_lessons, key=lambda item: id_sort_key(item["id"]))[-1]["id"]
                if open_lessons
                else "L-nnnn"
            )
            print(
                f"    teamwork.py skill create --name {SKILL_PREFIX}<slug> --role {role} "
                f"--by <you> --kind mistake --from-lesson {from_lesson} "
                "--for '<when to use>'"
            )
        return 0

    if args.skill_cmd == "rm":
        actor, _r = validate_actor(root, args.by, "actor")
        with lock(skills_lock_path(root)):
            items = parse_skills(path)
            idx = find_skill(items, args.name)
            if idx is None:
                die(f"no skill '{args.name}'")
            removed = items.pop(idx)
            write_skills(path, items)
            ledger_append(
                root,
                "skill.rm",
                actor,
                removed["name"],
                f"unregistered ({removed['path']}); delete the file on a branch",
            )
        print(
            f"# unregistered '{removed['name']}'. The file {removed['path']} still "
            "exists: delete it on a branch through the normal review flow."
        )
        return 0

    print(f"# Team skills ({path})")
    if not items:
        print("- none yet. Create one when a flow is repetitive and must stay consistent:")
        print(
            f"  teamwork.py skill create --name {SKILL_PREFIX}<kebab> --role <role> "
            "--by <you> --for '<when to use>'"
        )
        return 0
    for s in items:
        exists = skill_file(root, s["path"]).exists() if s["path"] else False
        print(
            f"- {s['id']} {s['name']:28s} [{s['status']}] "
            f"kind={s.get('kind', 'workflow')} lesson={s.get('lesson') or '-'} "
            f"owner={s['owner_role']:16s} file={'ok' if exists else 'MISSING'}"
        )
        print(f"    when: {s['description'][:90]}")
        if s["shared_with"]:
            print(f"    shared with: {s['shared_with']}")
    return 0
