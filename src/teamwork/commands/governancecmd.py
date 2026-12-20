"""Governance and knowledge command family extracted from engine.py (R-26).

Owner: developer. The CLI surface is frozen, so the parser keeps the same
command names and flags; only the implementation module changed.
"""

from __future__ import annotations


def cmd_criteria(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _criteria_mutate,
        criteria_path,
        lock,
        parse_criteria,
        project_root,
    )

    root = project_root(args)
    path = criteria_path(root)
    items = parse_criteria(path)

    plan_lock = root / DIR_RUNTIME / DIR_LOCKS / "criteria.lock"
    if args.criteria_cmd in ("add", "verify", "reopen", "rm"):
        with lock(plan_lock):
            items = parse_criteria(path)
            return _criteria_mutate(args, root, path, items)

    if not items:
        print(f"# no criteria yet ({path})")
        print("# the CEO must write them from the user prompt: criteria add --id AC-1 --text '...'")
        return 3
    done = sum(1 for c in items if c["status"] == "verified")
    print(f"# Criteria ({done}/{len(items)} verified)")
    for c in items:
        print(
            f"- {c['id']} [{c['status']}] {c['text']}"
            + (f"  owner={c['owner']}" if c["owner"] else "")
            + (f"  by={c['verified_by']} {c['verified']}" if c["verified_by"] else "")
        )
        if c["evidence"]:
            print(f"    {c['evidence']}")
    return 0 if done == len(items) else 1


def cmd_tests(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _tests_list,
        _tests_mutate,
        lock,
        parse_tests,
        project_root,
        testplan_path,
        tests_path,
    )

    root = project_root(args)
    path = tests_path(root)
    plan_path = testplan_path(root)
    if args.tests_cmd in ("add", "run", "rm", "require", "plan", "repro"):
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "tests.lock"):
            return _tests_mutate(args, root, path, plan_path)
    records = parse_tests(path)

    return _tests_list(args, root, records)


def cmd_decision(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _decision_ids_in,
        _heading_clip,
        all_branch_decision_ids,
        atomic_write,
        die,
        kind_is_governance,
        ledger_append,
        lock,
        mask_secret_shapes,
        one_line,
        pascal,
        project_root,
        required_tribunal,
        today_iso,
        validate_actor,
        work_docs_dir,
    )

    """Record a decision as a first-class, traceable project record."""
    root = project_root(args)
    actor, role = validate_actor(root, args.by, "decider")
    if kind_is_governance(args.kind) and role not in required_tribunal(root) and not args.force:
        die(
            f"a '{args.kind}' decision is a governance record: only "
            f"{', '.join(required_tribunal(root))} may record it (you are {actor}). "
            "Use --force <reason> to override, and it is recorded."
        )
    if not args.decision.strip():
        die("--decision is required: what was decided")
    path = work_docs_dir(root) / "Decisions.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    kind = args.kind
    ev = one_line(args.evidence)
    if not ev:
        die(
            "--evidence is required: a decision without evidence is not auditable "
            "(give a command @rev -> result, or the document that settles it)"
        )
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "decisions.lock"):
        existing = path.read_text(encoding="utf-8") if path.exists() else "# DECISIONS\n"
        base_ident = f"D-{today_iso().replace('-', '')}-{pascal(actor)}"
        taken = set(_decision_ids_in(existing)) | all_branch_decision_ids(root)
        ident = base_ident
        n = 1
        while ident in taken:
            n += 1
            ident = f"{base_ident}-{n}" if n > 1 else base_ident
        block = [
            f"## {ident} - {one_line(args.title or _heading_clip(args.decision, 60))}",
            "",
            f"- date: {today_iso()}",
            f"- kind: {kind}",
            f"- status: {args.status}",
            f"- deciders: {actor} ({role})",
            f"- decided by: {actor}",
            f"- task: {one_line(args.task) or '-'}",
            f"- context: {one_line(args.context) or '-'}",
            f"- options considered: {one_line(args.options) or '-'}",
            f"- decision: {one_line(args.decision)}",
            f"- why: {one_line(args.why) or '-'}",
            f"- evidence: {ev}",
            f"- falsified by: {one_line(args.falsify) or '-'}",
            f"- consequences: {one_line(args.consequences) or '-'}",
            "",
        ]
        atomic_write(path, existing.rstrip() + "\n\n" + mask_secret_shapes("\n".join(block)))
    ledger_append(
        root,
        "decision.add",
        actor,
        args.task or ident,
        f"{kind}: {args.decision}" + (f" FORCED: {args.force}" if args.force else ""),
        args.rev,
    )
    print(f"# {ident} recorded ({kind}) by {actor}")
    print("#   docs/Team/Decisions.md <- committed project record")
    print("#   ledger <- decision.add (tamper-evident)")
    return 0


def cmd_decision_list(args) -> int:
    from ..engine import project_root, re, work_docs_dir

    root = project_root(args)
    docs = work_docs_dir(root)
    path = docs / "Decisions.md"
    shard_dir = docs / "Decisions"
    files: list = []
    if path.exists():
        files.append(path)
    if shard_dir.is_dir():
        files.extend(sorted(shard_dir.glob("*.md")))
    if not files:
        print(f"# no decisions recorded ({path})")
        return 0
    print(f"# Decisions ({path})")
    shown = 0
    seen_heads: set[str] = set()
    for source in files:
        blocks = re.split(r"^## ", source.read_text(encoding="utf-8"), flags=re.M)[1:]
        for b in blocks:
            head = b.splitlines()[0].strip()
            if "<" in head or head.lower().startswith("sources") or head.startswith("Decisions ("):
                continue
            if head in seen_heads:
                continue
            kind = next(
                (ln.split(":", 1)[1].strip() for ln in b.splitlines() if ln.startswith("- kind:")),
                "",
            )
            if args.kind and kind != args.kind:
                continue
            dec = next(
                (
                    ln.split(":", 1)[1].strip()
                    for ln in b.splitlines()
                    if ln.startswith("- decision:")
                ),
                "",
            )
            ev = next(
                (
                    ln.split(":", 1)[1].strip()
                    for ln in b.splitlines()
                    if ln.startswith("- evidence:")
                ),
                "",
            )
            who = next(
                (
                    ln.split(":", 1)[1].strip()
                    for ln in b.splitlines()
                    if ln.startswith("- decided by:")
                ),
                "",
            )
            seen_heads.add(head)
            print(f"- {head}")
            print(f"    kind={kind or '-'} by={who or '-'}")
            print(f"    decision: {dec[:90]}")
            print(f"    evidence: {ev[:90]}")
            shown += 1
    if not shown:
        print("- none")
    return 0


def cmd_lesson(args) -> int:
    from ..engine import (
        LESSON_LADDER,
        SKILL_PREFIX,
        artifact_tree,
        die,
        find_lesson,
        find_lesson_anywhere,
        find_skill,
        instances_of,
        ledger_append,
        lessons_lock_path,
        lessons_path,
        list_roles,
        lock,
        new_lesson,
        next_lesson_id,
        one_line,
        parse_lessons,
        parse_skills,
        print_lesson,
        project_root,
        resolve_role,
        run_lesson_check,
        skills_lock_path,
        skills_path,
        today_iso,
        validate_actor,
        write_lessons,
    )

    root = project_root(args)

    if args.lesson_cmd == "add":
        actor, arole = validate_actor(root, args.by, "author")
        owner = resolve_role(args.role or arole)
        if not instances_of(root, owner):
            die(f"no {owner} instance exists to own this lesson; add one or pick another --role")
        for field, hint in (
            ("mistake", "the observable failure"),
            ("cause", "why it happened"),
            ("rule", "what the agent does instead"),
            ("evidence", "command @rev -> result"),
        ):
            if not (getattr(args, field) or "").strip():
                die(f"--{field} is required: {hint}")
        path = lessons_path(root, owner)
        with lock(lessons_lock_path(root)):
            items = parse_lessons(path)
            item = new_lesson(
                owner,
                args.mistake,
                args.cause,
                args.rule,
                args.evidence,
                actor,
                args.task or "",
            )
            item["id"] = next_lesson_id(root)
            items.append(item)
            write_lessons(path, items)
            ledger_append(root, "lesson.add", actor, item["id"], one_line(item["mistake"]))
        print(f"# {item['id']} recorded for {owner}: {one_line(item['mistake'])}")
        print(f"#   file: {path}")
        return 0

    if args.lesson_cmd == "list":
        roles = [resolve_role(args.role)] if args.role else list_roles(root)
        rows = []
        for role in roles:
            path = lessons_path(root, role)
            for item in parse_lessons(path):
                if args.status != "all" and item["status"] != args.status:
                    continue
                rows.append((role, item))
        print(f"# Lessons ({root})")
        if not rows:
            print("# no lessons recorded")
        for role, item in sorted(rows, key=lambda row: row[1]["id"]):
            print(
                f"- {item['id']} [{item['status']}] {role}: {item['mistake']} -> "
                f"{item['rule']} (skill: {item.get('skill') or 'no skill'})"
            )
        return 0

    if args.lesson_cmd == "show":
        found = find_lesson_anywhere(root, args.lesson_id)
        if found is None:
            die(f"no lesson '{args.lesson_id}'")
        _role, _index, item, path = found
        print_lesson(item)
        print(f"#   file: {path}")
        return 0

    actor, _arole = validate_actor(root, args.by, "author")
    found = find_lesson_anywhere(root, args.lesson_id)
    if found is None:
        die(f"no lesson '{args.lesson_id}'")
    _role, _index, _item, path = found
    skill = (args.skill or "").strip().lower()
    with lock(lessons_lock_path(root)):
        records = parse_lessons(path)
        index = find_lesson(records, args.lesson_id)
        if index is None:
            die(f"no lesson '{args.lesson_id}'")
        changed = records[index]
        if changed["status"] == "fixed" and not (args.evidence or "").strip():
            die(
                f"lesson {changed['id']} is already fixed by "
                f"{changed.get('skill') or 'no skill'}; pass --evidence to re-prove the fix"
            )
        evidence = one_line(args.evidence or changed.get("evidence"))
        if not evidence:
            die("--evidence is required: a fixed lesson carries the proof that it no longer recurs")
        if skill:
            with lock(skills_lock_path(root)):
                registered = parse_skills(skills_path(root))
                index = find_skill(registered, skill)
                if index is None:
                    die(f"no skill '{skill}' in Skills.md")
                record = registered[index]
                if not record["name"].startswith(SKILL_PREFIX):
                    die(f"skill '{record['name']}' must start with {SKILL_PREFIX}")
                if record.get("kind") != "mistake":
                    die(f"skill '{record['name']}' is kind '{record.get('kind')}', not 'mistake'")
        changed["status"] = "fixed"
        check = (getattr(args, "check", "") or "").strip()
        no_check = (getattr(args, "no_check", "") or "").strip()
        already_rung = bool(changed.get("check") or changed.get("no_check"))
        if not already_rung:
            if not check and not no_check:
                die(LESSON_LADDER, 2)
            if check and no_check:
                die(
                    "--check and --no-check are exclusive: run the command that now catches "
                    "this lesson, or say why no command can exist",
                    2,
                )
        if check:
            outcome = run_lesson_check(check, artifact_tree(root))
            if outcome.returncode != 0:
                tail = (outcome.stdout or outcome.stderr or "").strip().splitlines()[-3:]
                die(
                    f"the --check command does not catch this lesson: it exited "
                    f"{outcome.returncode} on the tree the lesson was fixed in.\n"
                    f"  {check}\n"
                    + ("\n".join(f"  | {line}" for line in tail) + "\n" if tail else "")
                    + "A check that cannot fail the tree it was recorded on proves nothing; "
                    "fix the command, or use --no-check '<why none can exist>'.",
                    2,
                )
            changed["check"] = one_line(check)
        if no_check:
            changed["no_check"] = one_line(no_check)
        if skill:
            changed["skill"] = skill
        if (args.rule or "").strip():
            changed["rule"] = one_line(args.rule)
        changed["evidence"] = evidence
        changed["updated"] = today_iso()
        write_lessons(path, records)
        rung = f"check {check}" if check else f"no-check {no_check}" if no_check else ""
        ledger_append(
            root,
            "lesson.fix",
            actor,
            changed["id"],
            " ".join(
                part
                for part in (
                    f"closed by skill {skill}" if skill else "",
                    rung,
                )
                if part
            )
            or f"fixed by {actor}",
        )
    print_lesson(changed)
    print(f"#   file: {path}")
    return 0


def cmd_knowledge(args) -> int:
    from ..engine import (
        KNOWLEDGE_FIELDS,
        KNOWLEDGE_STATEMENT_MAX,
        KNOWLEDGE_TOPIC_MAX,
        _knowledge_chain_end,
        _knowledge_kind,
        die,
        find_knowledge,
        knowledge_lock_path,
        knowledge_path,
        knowledge_row,
        knowledge_tags,
        knowledge_totals,
        ledger_append,
        lock,
        new_knowledge,
        next_knowledge_id,
        normalise_knowledge,
        normalise_tags,
        one_line,
        parse_knowledge,
        project_root,
        rank_knowledge,
        resolve_role,
        today_iso,
        validate_actor,
        write_knowledge,
    )

    root = project_root(args)
    path = knowledge_path(root)
    verb = args.knowledge_cmd

    if verb == "add":
        actor, arole = validate_actor(root, args.by, "author")
        topic = one_line(args.topic)
        statement = one_line(args.statement)
        evidence = one_line(args.evidence)
        if not topic:
            die("--topic is required: the one-line subject of the fact", 2)
        if not statement:
            die("--statement is required: the durable fact, rule or gotcha", 2)
        if not evidence:
            die("--evidence is required: command @rev -> result, path:line, or URL + date", 2)
        if len(topic) > KNOWLEDGE_TOPIC_MAX:
            die(f"--topic is {len(topic)} characters; the cap is {KNOWLEDGE_TOPIC_MAX}", 2)
        if len(statement) > KNOWLEDGE_STATEMENT_MAX:
            die(
                f"--statement is {len(statement)} characters; the cap is {KNOWLEDGE_STATEMENT_MAX}",
                2,
            )
        kind = _knowledge_kind(args.kind, "fact")
        target_id = (args.supersedes or "").strip().upper()

        with lock(knowledge_lock_path(root)):
            items = parse_knowledge(path)
            target = None
            if target_id:
                index = find_knowledge(items, target_id)
                if index is None:
                    if target_id == next_knowledge_id(items):
                        die(f"{target_id} cannot supersede itself", 2)
                    die(f"no knowledge '{target_id}'", 2)
                target = items[index]

            duplicate = next(
                (
                    item
                    for item in items
                    if item["status"] == "active"
                    and normalise_knowledge(item["topic"]) == normalise_knowledge(topic)
                    and normalise_knowledge(item["statement"]) == normalise_knowledge(statement)
                ),
                None,
            )

            if duplicate is not None:
                if target is not None:
                    if target["id"] == duplicate["id"]:
                        die(f"{target['id']} cannot supersede itself", 2)
                    if target["status"] != "active":
                        die(
                            f"{target['id']} is already superseded by "
                            f"{_knowledge_chain_end(items, target['id'])}",
                            2,
                        )
                    target["status"] = "superseded"
                    target["superseded_by"] = duplicate["id"]
                    target["updated"] = today_iso()
                    write_knowledge(path, items)
                    ledger_append(
                        root,
                        "knowledge.supersede",
                        actor,
                        target["id"],
                        f"superseded by {duplicate['id']}",
                    )
                print(f"# {duplicate['id']} already records this: {one_line(duplicate['topic'])}")
                return 0

            holder = next(
                (
                    item
                    for item in items
                    if item["status"] == "active"
                    and normalise_knowledge(item["topic"]) == normalise_knowledge(topic)
                ),
                None,
            )
            if holder is not None:
                if target is None:
                    die(
                        f"topic '{topic}' is already claimed by {holder['id']}; "
                        f"pass --supersedes {holder['id']} to replace it",
                        2,
                    )
                if target["id"] != holder["id"]:
                    die(
                        f"--supersedes {target['id']} does not hold topic '{topic}'; "
                        f"pass --supersedes {holder['id']} to replace it",
                        2,
                    )

            re_instated = False
            if target is not None and target["status"] != "active":
                re_instated = normalise_knowledge(target["topic"]) == normalise_knowledge(
                    topic
                ) and normalise_knowledge(target["statement"]) == normalise_knowledge(statement)
                if not re_instated:
                    die(
                        f"{target['id']} is already superseded by "
                        f"{_knowledge_chain_end(items, target['id'])}",
                        2,
                    )

            item = new_knowledge(
                topic,
                statement,
                evidence,
                actor,
                arole,
                kind=kind,
                tags=args.tags,
                importance=args.importance,
                task=args.task or "",
            )
            item["id"] = next_knowledge_id(items)
            if target is not None:
                item["supersedes"] = target["id"]
                if not re_instated:
                    target["status"] = "superseded"
                    target["superseded_by"] = item["id"]
                    target["updated"] = today_iso()
            items.append(item)
            write_knowledge(path, items)
            ledger_append(root, "knowledge.add", actor, item["id"], one_line(item["topic"]))
            if target is not None:
                ledger_append(
                    root,
                    "knowledge.supersede",
                    actor,
                    target["id"],
                    f"re-instated as {item['id']}"
                    if re_instated
                    else f"superseded by {item['id']}",
                )
        print(f"# {item['id']} recorded: {one_line(item['topic'])}")
        print(f"- path: {path}")
        return 0

    if verb in ("list", "search"):
        kind = _knowledge_kind(getattr(args, "kind", ""))
        if args.limit < 0:
            die("--limit must be 0 (all) or a positive count", 2)
        records = parse_knowledge(path)
        rows = [item for item in records if args.status == "all" or item["status"] == args.status]
        if kind:
            rows = [item for item in rows if item["kind"] == kind]
        if verb == "list":
            wanted_tags = set(normalise_tags(getattr(args, "tag", "")))
            if wanted_tags:
                rows = [item for item in rows if wanted_tags.intersection(item["tags"])]
            role = resolve_role(getattr(args, "role", "") or "")
            if role:
                rows = [item for item in rows if resolve_role(item["owner"]) == role]
        else:
            needle = (args.query or "").casefold()
            rows = [
                item
                for item in rows
                if needle in item["topic"].casefold()
                or needle in item["statement"].casefold()
                or needle in ",".join(item["tags"]).casefold()
            ]
            if not rows:
                print(f'# no knowledge matched "{args.query}"')
                return 0
        rows = rank_knowledge(rows)
        if args.limit:
            rows = rows[: args.limit]
        for item in rows:
            print(knowledge_row(item))
        active, superseded, uses = knowledge_totals(records)
        print(f"# knowledge: {active} active, {superseded} superseded, {uses} use(s)")
        return 0

    if verb == "show":
        items = parse_knowledge(path)
        index = find_knowledge(items, args.knowledge_id)
        if index is None:
            die(f"no knowledge '{args.knowledge_id}'", 2)
        item = items[index]
        print(f"## {item['id']} - {one_line(item['topic'])}")
        for field in KNOWLEDGE_FIELDS:
            if field in ("importance", "uses"):
                value = str(int(item.get(field, 0)))
            elif field == "tags":
                value = knowledge_tags(item)
            else:
                value = one_line(item.get(field, ""))
            if not value and field in ("task", "supersedes", "superseded_by"):
                value = "-"
            print(f"- {field}: {value}")
        print(f"- path: {path}")
        return 0

    actor, _arole = validate_actor(root, args.by, "author")
    with lock(knowledge_lock_path(root)):
        items = parse_knowledge(path)
        index = find_knowledge(items, args.knowledge_id)
        if index is None:
            die(f"no knowledge '{args.knowledge_id}'", 2)
        item = items[index]
        item["uses"] = int(item["uses"]) + 1
        item["updated"] = today_iso()
        write_knowledge(path, items)
        ledger_append(root, "knowledge.touch", actor, item["id"], f"uses={item['uses']}")
    print(f"# {item['id']} uses={item['uses']}")
    return 0


def cmd_context(args) -> int:
    from ..contexttree import resolve_context_node
    from ..engine import (
        CONTEXT_CHILD_CAP,
        CONTEXT_ROOT,
        DIR_GLOBAL,
        KNOWLEDGE_STATEMENT_MAX,
        KNOWLEDGE_TOPIC_MAX,
        ContextNode,
        _context_in_scope,
        _context_l0,
        _context_l1_lines,
        _context_l2_lines,
        _context_plural,
        _context_quote,
        _context_require,
        _context_score,
        context_tree,
        datetime,
        die,
        load_task_queues,
        memorypack,
        one_line,
        project_root,
        searchindex,
        transcripts,
        wiki,
    )

    root = project_root(args)
    verb = args.context_cmd
    nodes: dict | None = None

    def _require_lazy(uri: str) -> ContextNode:
        node = resolve_context_node(root, uri)
        if node is None:
            die(f"unknown context URI '{uri}'", 2)
        return node

    def _all_nodes() -> dict:
        nonlocal nodes
        if nodes is None:
            _root_node, nodes = context_tree(root)
        return nodes

    if verb == "ls":
        node = _require_lazy(args.uri or CONTEXT_ROOT)
        if args.limit < 0:
            die("--limit must be 0 (all) or a positive count", 2)
        if node.children is None:
            return 0
        limit = args.limit or len(node.children)
        for child in node.children[:limit]:
            if args.level == 0:
                print(f"- {child.uri} [{child.type}] {_context_l0(child)}")
            else:
                print(f"- {child.uri} [{child.type}]")
                for line in _context_l1_lines(child):
                    print(f"  {line}")
        return 0

    if verb == "tree":
        node = _context_require(_all_nodes(), args.uri or CONTEXT_ROOT)
        if args.depth < 0:
            die("-L must be a non-negative depth", 2)

        def walk(current: ContextNode, level: int) -> None:
            print(f"{'  ' * level}- {current.name} {_context_l0(current)}".rstrip())
            if current.children is None or level >= args.depth:
                return
            shown = current.children[:CONTEXT_CHILD_CAP]
            for child in shown:
                walk(child, level + 1)
            if len(current.children) > CONTEXT_CHILD_CAP:
                print(f"{'  ' * (level + 1)}... {len(current.children) - CONTEXT_CHILD_CAP} more")

        walk(node, 0)
        return 0

    if verb == "read":
        node = _require_lazy(args.uri)
        if args.level == 0:
            print(_context_l0(node))
        elif args.level == 1:
            lines = _context_l1_lines(node)
            if lines:
                print("\n".join(lines))
        else:
            lines = _context_l2_lines(node)
            if lines:
                print("\n".join(lines))
        return 0

    if verb == "find":
        if args.limit < 0:
            die("--limit must be 0 (all) or a positive count", 2)
        if (args.scope or "") == transcripts.SCOPE:
            limit = min(args.limit or transcripts.SEARCH_LIMIT, transcripts.SEARCH_LIMIT)
            print(transcripts.search(root, args.query, limit=limit), end="")
            return 0
        for fact in wiki.find(
            root, args.query or "", datetime.datetime.now(), memorypack.SEARCH_LIMIT
        ):
            print(f"- {fact['id']} -> {fact['pointer']} {fact['statement']}")
        query_text = args.query or ""
        scope_uri = args.scope or CONTEXT_ROOT
        if searchindex.index_path(root).is_file() and not searchindex._needs_file_scan(query_text):
            try:
                indexed_hits = searchindex.query(root, query_text, scope=scope_uri)
            except ValueError as exc:
                die(str(exc), 2)
            except (searchindex.FTS5Unavailable, searchindex.IndexMissing, OSError):
                indexed_hits = None
            except Exception as exc:
                if type(exc).__module__ == "sqlite3":
                    indexed_hits = None
                else:
                    raise
            if indexed_hits is not None:
                if scope_uri != CONTEXT_ROOT:
                    _require_lazy(scope_uri)
                if args.limit:
                    indexed_hits = indexed_hits[: args.limit]
                if not indexed_hits:
                    print(f'# no context node matched "{args.query}"')
                    return 0
                for hit in indexed_hits:
                    print(f"- {hit['score']} {hit['uri']} [{hit['type']}] {hit['l0']}")
                return 0
        nodes = _all_nodes()
        scope = _context_require(nodes, scope_uri)
        tokens = [token.casefold() for token in (args.query or "").split()]
        normalised = " ".join(tokens)
        hits = []
        for node in nodes.values():
            if not _context_in_scope(node.uri, scope.uri):
                continue
            l0 = _context_l0(node)
            l1 = "\n".join(_context_l1_lines(node))
            score = _context_score(node, tokens, normalised, l0, l1)
            if score > 0:
                hits.append((score, node, l0))
        hits.sort(key=lambda hit: (-hit[0], hit[1].uri))
        if args.limit:
            hits = hits[: args.limit]
        if not hits:
            print(f'# no context node matched "{args.query}"')
            return 0
        for score, node, l0 in hits:
            print(f"- {score} {node.uri} [{node.type}] {l0}")
        return 0

    if verb == "stats":
        nodes = _all_nodes()
        role_memory = sum(
            1
            for node in nodes.values()
            if node.type == "memory"
            and node.record is not None
            and node.path is not None
            and node.path.parent.name != DIR_GLOBAL
        )
        global_memory = sum(
            1
            for node in nodes.values()
            if node.type == "memory"
            and node.record is not None
            and node.path is not None
            and node.path.parent.name == DIR_GLOBAL
        )
        memory = role_memory + global_memory
        lessons = [node.record for node in nodes.values() if node.type == "lesson"]
        knowledge = [node.record for node in nodes.values() if node.type == "knowledge"]
        active = sum(1 for item in knowledge if item["status"] == "active")
        superseded = sum(1 for item in knowledge if item["status"] == "superseded")
        open_lessons = sum(1 for item in lessons if item["status"] == "open")
        fixed_lessons = len(lessons) - open_lessons
        print(
            f"- memory: {memory} {_context_plural(memory, 'entry', 'entries')} "
            f"(roles {role_memory}, global {global_memory})"
        )
        print(f"- lessons: {len(lessons)} ({open_lessons} open, {fixed_lessons} fixed)")
        print(f"- knowledge: {active} active, {superseded} superseded")
        print(f"- skills: {sum(1 for node in nodes.values() if node.type == 'skill')}")
        print(f"- docs: {sum(1 for node in nodes.values() if node.type == 'doc')}")
        print(f"- tasks: {sum(1 for node in nodes.values() if node.type == 'task')}")
        return 0

    tid = (args.task_id or "").strip().upper()
    found = None
    owner = ""
    queues = load_task_queues(root)
    for role in sorted(queues):
        for task in queues[role]:
            if str(task.get("id") or "").upper() == tid:
                found = task
                owner = role
                break
        if found is not None:
            break
    if found is None:
        die(f"no task '{args.task_id}' in any role queue", 2)

    fails = int(found.get("review_fails") or 0)
    findings = one_line(found.get("findings"))
    failed = found.get("review_status") == "failed" or fails > 0 or bool(findings)
    done = found.get("status") == "done"
    if not failed and not done:
        print(f"# {tid}: nothing to digest")
        return 0

    if failed:
        cause = one_line(findings, 300) or "<the review finding>"
        if found.get("review_evidence"):
            evidence = one_line(found["review_evidence"], 300)
        elif found.get("review_fail_rev"):
            evidence = f"review of {tid} @{found['review_fail_rev']} -> failed"
        elif found.get("branch"):
            evidence = f"{tid} branch {found['branch']} -> review failed"
        else:
            evidence = f"{tid} review finding"
        print(
            f"# lesson candidate for {tid} "
            f"({'review failed ' + str(fails) + 'x' if fails else 'findings recorded'})"
        )
        print(
            "teamwork.py lesson add --by <you> "
            f"--role {owner} "
            f"--mistake {_context_quote(one_line(found.get('title'), 120))} "
            f"--cause {_context_quote(cause)} "
            f"--rule {_context_quote('<what rule prevents this>')} "
            f"--evidence {_context_quote(evidence)} "
            f"--task {tid}"
        )

    if done:
        statement = one_line(
            found.get("result") or found.get("title") or "", KNOWLEDGE_STATEMENT_MAX
        )
        if found.get("merge_commit") and found.get("branch"):
            evidence = f"merge {found['merge_commit']} of {found['branch']} -> {tid} done"
        elif found.get("merge_commit"):
            evidence = f"merge {found['merge_commit']} -> {tid} done"
        elif found.get("branch"):
            evidence = f"branch {found['branch']} -> {tid} done"
        else:
            evidence = f"{tid} -> done"
        print(f"# knowledge candidate for {tid} (done)")
        print(
            "teamwork.py knowledge add --by <you> --kind experience "
            f"--topic {_context_quote(one_line(found.get('title'), KNOWLEDGE_TOPIC_MAX))} "
            f"--statement {_context_quote(statement)} "
            f"--evidence {_context_quote(evidence)} "
            f"--task {tid}"
        )
    return 0


def cmd_index(args) -> int:
    from ..engine import die, project_root, searchindex

    root = project_root(args)
    verb = args.index_cmd
    if verb == "rebuild":
        try:
            result = searchindex.rebuild(root)
        except searchindex.FTS5Unavailable as exc:
            die(str(exc), 2)
        print(
            f"- index: {result['path']}\n"
            f"- documents: {result['documents']}\n"
            f"- built: {result['built']}"
        )
        return 0
    if verb == "query":
        try:
            hits = searchindex.query(root, args.text, scope=args.scope)
        except searchindex.FTS5Unavailable as exc:
            die(str(exc), 2)
        except searchindex.IndexMissing as exc:
            die(str(exc), 2)
        except ValueError as exc:
            die(str(exc), 2)
        if not hits:
            print(f'# no context node matched "{args.text}"')
            return 0
        for hit in hits:
            print(f"- {hit['score']} {hit['uri']} [{hit['type']}] {hit['l0']}")
        return 0

    result = searchindex.status(root)
    print(
        f"- index: {result['path']}\n"
        f"- state: {'present' if result['exists'] else 'missing'}\n"
        f"- documents: {result['documents']}\n"
        f"- built: {result['built'] or '-'}"
    )
    return 0
