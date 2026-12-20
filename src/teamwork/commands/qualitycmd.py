"""Archive, ask, attention, coordination, ledger, links, preflight, prompt, redline, selfcheck, throughput, and trace CLI handlers."""

from __future__ import annotations


def cmd_archive(args) -> int:
    from ..engine import archive_path, archive_view_text, project_of, project_root, re, resolve_role

    root = project_root(args)
    full = bool(getattr(args, "full", False))
    from ..records_shard import record_paths

    path = archive_path(root)
    paths = record_paths(path.parent, path.name)
    wanted_specs: list[tuple[str, str]] = []
    for raw in getattr(args, "task", None) or []:
        value = raw.strip()
        if not value:
            continue
        if "/" in value:
            head, tail = value.rsplit("/", 1)
            wanted_specs.append((resolve_role(head), tail.strip().upper()))
        else:
            wanted_specs.append(("", value.upper()))
    if not paths:
        if wanted_specs:
            for role_name, task in wanted_specs:
                label = f"{role_name}/{task}" if role_name else task
                print(f"# no archive entry for {label}")
            return 0
        print(f"# no archive yet ({path.relative_to(project_of(root))})")
        print("# entries are appended automatically when a review passes")
        return 0
    chunks: list[str] = []
    for item in paths:
        part = item.read_text(encoding="utf-8")
        if item == path:
            chunks.append(part.rstrip())
        else:
            bodies = part.rstrip().split("\n## ")[1:]
            if bodies:
                chunks.append("\n## " + "\n## ".join(bodies))
    text = "\n".join(c for c in chunks if c)
    if wanted_specs:
        body = text.rstrip().split("\n## ")[1:]

        def _spec_matches(block: str, role_name: str, task_id: str) -> bool:
            heading = block.split("\n", 1)[0].strip()
            if not re.match(rf"^{re.escape(task_id)}(?:\s|$)", heading, re.IGNORECASE):
                return False
            if role_name:
                return f"({role_name})" in heading.lower() or f"({role_name}-" in heading.lower()
            return True

        matches = [
            block
            for block in body
            if any(_spec_matches(block, role_name, task) for role_name, task in wanted_specs)
        ]
        for role_name, task in wanted_specs:
            if not any(_spec_matches(block, role_name, task) for block in body):
                label = f"{role_name}/{task}" if role_name else task
                print(f"# no archive entry for {label}")
        if not matches:
            return 0
        limit = 0 if full or args.all else args.limit
        shown = matches if not limit or len(matches) <= limit else matches[-limit:]
        print(archive_view_text("\n\n".join("## " + b.rstrip() for b in shown), full))
        return 0
    if args.agent:
        role = resolve_role(args.agent)
        blocks = text.split("\n## ")
        hits = [
            b
            for b in blocks[1:]
            if f"({role})" in b.split("\n", 1)[0] or f"({role}-" in b.split("\n", 1)[0]
        ]
        print(f"# Archived results for {role} ({path.relative_to(project_of(root))})")
        for b in hits:
            print(archive_view_text("\n## " + b.rstrip(), full))
        if not hits:
            print("- none")
        return 0
    entries = text.rstrip().split("\n## ")
    header, body = entries[0], entries[1:]
    limit = 0 if full or args.all else args.limit
    shown = body if not limit or len(body) <= limit else body[-limit:]
    out = "\n## ".join([header] + shown) if shown else header
    print(archive_view_text(out.rstrip(), full))
    if len(shown) < len(body):
        print(
            f"\n# {len(shown)} of {len(body)} entries (most recent first): "
            "`archive --all` lists them all, `archive --full` prints evidence whole"
        )
    return 0


def cmd_ask(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        QUESTION_BLOCKS,
        blocking_questions,
        die,
        find_question,
        json,
        ledger_append,
        lock,
        new_question,
        one_line,
        open_questions,
        parse_questions,
        project_root,
        question_line,
        questions_path,
        today_iso,
        validate_actor,
        write_questions,
    )

    """Record, list or answer a clarifying question with options.

    The store exists so an ambiguity becomes a decision a person makes, not a
    guess a model makes. ``ask add`` refuses fewer than two options - a question
    with one answer is a request for permission, and it invites the team to
    answer itself - and a ``blocks`` question holds ``loop`` at CONTINUE until
    ``ask answer`` records a choice.
    """
    root = project_root(args)
    path = questions_path(root)
    if args.ask_cmd == "list":
        items = parse_questions(path)
        if not getattr(args, "all", False):
            items = open_questions(items)
        if getattr(args, "json", False):
            for item in items:
                print(json.dumps(item, sort_keys=True))
            return 0
        if not items:
            print("# no open questions")
            return 0
        for item in items:
            print(question_line(item))
            for index, option in enumerate(item.get("options") or [], start=1):
                mark = " *" if str(index) == str(item.get("recommend")) else ""
                print(f"    {index}. {option}{mark}")
        return 0
    if args.ask_cmd == "gate":
        blocked = blocking_questions(parse_questions(path))
        if not blocked:
            print("# questions gate: no blocking question is open")
            return 0
        print(f"# questions gate: {len(blocked)} blocking question(s) open")
        for item in blocked:
            print(f"- {question_line(item)}")
        return 1
    if args.ask_cmd == "add":
        actor, _role = validate_actor(root, args.by, "question author")
        text = (args.question or "").strip()
        if not text:
            die("ask add needs --question '<the ambiguity in one line>'", 2)
        options = [one_line(value) for value in (args.option or []) if one_line(value)]
        if len(options) < 2:
            die(
                "ask add needs at least two --option values: a question with one "
                "answer is a request for permission, and the team would answer it "
                "itself instead of asking the user",
                2,
            )
        if len(options) > 5:
            die("ask add takes at most five --option values: narrow the choice", 2)
        recommend = int(getattr(args, "recommend", 0) or 0)
        if recommend and not (1 <= recommend <= len(options)):
            die(f"--recommend {recommend} is outside the {len(options)} option(s)", 2)
        blocks = (getattr(args, "blocks", "") or "intake").strip().lower()
        if blocks not in QUESTION_BLOCKS:
            die(f"--blocks must be one of {', '.join(QUESTION_BLOCKS)}", 2)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "questions.lock"):
            items = parse_questions(path)
            item = new_question(text, options, blocks, recommend, actor)
            items.append(item)
            write_questions(path, items)
        ledger_append(
            root,
            "ask.add",
            actor,
            item["id"],
            f"[blocks={item['blocks']}] {one_line(text)[:90]} ({len(options)} options)",
        )
        print(f"teamwork: opened {question_line(item)}")
        print(
            "          answer it with: teamwork.py ask answer "
            + item["id"]
            + " --choice N --by <you>"
        )
        return 0
    if args.ask_cmd == "answer":
        actor, _role = validate_actor(root, args.by, "answerer")
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "questions.lock"):
            items = parse_questions(path)
            index = find_question(items, args.handle)
            if index is None:
                die(f"no question '{args.handle}'", 2)
            item = items[index]
            if item["status"] != "open":
                die(f"{item['id']} is already {item['status']}", 2)
            choice = str(getattr(args, "choice", "") or "").strip()
            if not choice.isdigit() or not (1 <= int(choice) <= len(item["options"])):
                die(
                    f"--choice must be 1..{len(item['options'])}: "
                    + "; ".join(f"{i}. {opt}" for i, opt in enumerate(item["options"], start=1)),
                    2,
                )
            item["status"] = "answered"
            item["answered_by"] = actor
            item["answered"] = today_iso()
            item["choice"] = choice
            item["note"] = one_line(getattr(args, "note", "") or "")
            write_questions(path, items)
        ledger_append(
            root,
            "ask.answer",
            actor,
            item["id"],
            f"choice {item['choice']}: {item['options'][int(item['choice']) - 1][:90]}",
        )
        print(
            f"teamwork: answered {item['id']} by {actor} -> "
            f"{item['choice']}. {item['options'][int(item['choice']) - 1]}"
        )
        return 0
    die(f"unknown ask command '{args.ask_cmd}'")
    return 2


def cmd_attention(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _task_exists,
        attention_line,
        attention_path,
        die,
        find_attention,
        ledger_append,
        lock,
        new_attention,
        one_line,
        open_attention,
        parse_attention,
        project_root,
        today_iso,
        validate_actor,
        write_attention,
    )

    """Record, list or resolve an item that needs a person."""
    root = project_root(args)
    path = attention_path(root)
    if args.attention_cmd == "list":
        for item in open_attention(parse_attention(path)):
            print(attention_line(item))
        return 0
    if args.attention_cmd == "add":
        actor, _role = validate_actor(root, args.by, "attention author")
        text = (args.text or "").strip()
        if not text:
            die("attention add needs --text '<what a person must answer or grant>'")
        named = (args.task or "").strip().upper()
        if named and not _task_exists(root, named):
            die(
                f"no task '{args.task}' in any role queue: the id is what releases that "
                "task in `stage`, so it must exist - drop --task for an item that names "
                "no task"
            )
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "attention.lock"):
            items = parse_attention(path)
            item = new_attention(text, args.kind, actor, named)
            items.append(item)
            write_attention(path, items)
        ledger_append(
            root,
            "attention.add",
            actor,
            item["id"],
            f"[{item['kind']}]"
            + (f" {item['task']}" if item["task"] else "")
            + f" {one_line(text)[:90]}",
        )
        print(f"teamwork: opened {attention_line(item)}")
        return 0
    actor, _role = validate_actor(root, args.by, "resolver")
    if args.attention_cmd != "resolve":
        die(f"unknown attention command '{args.attention_cmd}'")
    resolution = (getattr(args, "resolution", "") or "").strip()
    if not resolution:
        die("attention resolve needs --resolution '<what the person decided>'")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "attention.lock"):
        items = parse_attention(path)
        index = find_attention(items, args.id)
        if index is None:
            die(f"no attention item '{args.id}'")
        item = items[index]
        if item["status"] != "open":
            die(f"{item['id']} is already {item['status']} (by {item['resolved_by'] or '-'})")
        item["status"] = "resolved"
        item["resolved_by"] = actor
        item["resolved"] = today_iso()
        item["resolution"] = one_line(resolution)
        write_attention(path, items)
    ledger_append(root, "attention.resolve", actor, item["id"], one_line(resolution)[:120])
    print(f"teamwork: resolved {item['id']} by {actor}: {item['resolution']}")
    return 0


def cmd_coordination(args) -> int:
    from ..engine import _coordination_print, coordination_report, json, ledger_append, project_root

    """`teamwork coordination [--strict] [--json] [--commit]` - health, not ceremony."""

    root = project_root(args)
    report = coordination_report(root)
    if getattr(args, "json", False):
        print(json.dumps({"command": "coordination", **report}, indent=2, sort_keys=True))
    else:
        _coordination_print(report, root)
    counts = {key: 0 for key in ("high", "medium", "low")}
    for finding in report["findings"]:
        counts[finding["severity"]] += 1
    if getattr(args, "commit", False):
        ledger_append(
            root,
            "coordination.check",
            "ceo",
            "",
            f"{counts['high']} high / {counts['medium']} medium / {counts['low']} low finding(s)",
        )
    if getattr(args, "strict", False) and counts["high"]:
        return 1
    return 0


def cmd_ledger(args) -> int:
    from ..engine import (
        _ledger_valid,
        cmd_ledger_cut,
        cmd_ledger_repair,
        ledger_export,
        ledger_path,
        ledger_read,
        ledger_verify,
        pascal,
        project_root,
        team_root_or_die,
    )

    root = project_root(args)
    if args.ledger_cmd == "cut":
        return cmd_ledger_cut(args)
    if args.ledger_cmd == "repair":
        return cmd_ledger_repair(args)
    if args.ledger_cmd == "resign":
        return cmd_ledger_resign(args)

    if args.ledger_cmd == "verify":
        problems = ledger_verify(
            team_root_or_die(root), reconcile=getattr(args, "reconcile", False)
        )
        records = ledger_read(root)
        valid = _ledger_valid(records)
        print(f"# Ledger verify ({ledger_path(root)})")
        print(f"# records: {len(valid)} | head: {valid[-1]['hash'][:16] if valid else '-'}")
        if problems:
            for p in problems:
                print(f"- PROBLEM {p}")
            print("# the trail has been altered or truncated")
            return 1
        print("- chain intact, every digest matches")
        return 0

    if args.ledger_cmd == "export":
        return ledger_export(root, args)

    if args.ledger_cmd == "show":
        records = ledger_read(root)
        if args.action:
            records = [r for r in records if r.get("action", "").startswith(args.action)]
        if args.actor:
            records = [r for r in records if pascal(r.get("actor", "")) == pascal(args.actor)]
        if args.target:
            records = [
                r for r in records if args.target.upper() in str(r.get("target", "")).upper()
            ]
        tail = records[-args.tail :] if args.tail else records
        print(f"# Ledger ({len(records)} match, showing {len(tail)})")
        for r in tail:
            print(
                f"- {r.get('ts', '')} #{int(r.get('n') or 0):04d} "
                f"{r.get('action', '?'):16s} "
                f"{r.get('actor', '-'):16s} {r.get('target', '-'):10s} "
                f"{r.get('detail', '')}"
            )
        return 0

    return 0


def cmd_ledger_cut(args) -> int:
    import os
    import shutil

    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        atomic_write,
        die,
        ledger_append,
        ledger_head_path,
        ledger_path,
        ledger_read,
        ledger_signatures_path,
        lock,
        project_root,
        require_reason,
        validate_actor,
    )

    """Declare a fresh cut: preserve the current trail and seed a new chain."""

    root = project_root(args)
    actor, arole = validate_actor(root, args.by, "cutter")
    if arole != "ceo" and not args.force:
        die(
            f"only the CEO may declare a ledger cut (you are {actor}). A cut changes "
            "the chain every reader and the audit manifest bind to; use --force <reason> "
            "to override deliberately.",
            2,
        )
    if args.force:
        args.force = require_reason(args.force, "declaring a ledger cut")
    path = ledger_path(root)
    if not path.exists():
        die("no ledger to cut")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock"):
        records = ledger_read(root)
        if not records:
            die("the ledger is empty: there is nothing to preserve")
        head = records[-1].get("hash", "")
        suffix = 2
        while (root / f"Ledger.cut{suffix}.jsonl").exists():
            suffix += 1
        preserved = root / f"Ledger.cut{suffix}.jsonl"
        shutil.copy2(path, preserved)
        head_path = ledger_head_path(root)
        if head_path.exists():
            shutil.copy2(head_path, root / DIR_RUNTIME / f"LedgerHead.cut{suffix}.json")
        sig_path = ledger_signatures_path(root)
        if sig_path.exists():
            shutil.copy2(sig_path, root / f"Ledger.signatures.cut{suffix}.jsonl")
            atomic_write(sig_path, "")
            try:
                os.chmod(sig_path, 0o600)
            except OSError:
                pass
        atomic_write(path, "")
        head_path.unlink(missing_ok=True)
        ledger_append(
            root,
            "ledger.cut",
            actor,
            preserved.name,
            f"cut {suffix + 1} declared: {len(records)} record(s) preserved at "
            f"{preserved.name} with head {head[:12]}; {args.reason}"
            + (f" FORCED: {args.force}" if args.force else ""),
            _locked=True,
        )
    print(f"# preserved {len(records)} record(s) at {preserved} (head {head[:12]})")
    print(f"# new chain seeded at {path} with the ledger.cut record by {actor}")
    return 0


def cmd_ledger_repair(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _ledger_repair_locked,
        die,
        ledger_path,
        lock,
        project_root,
        require_reason,
        validate_actor,
    )

    """Repair a torn tail: drop unreadable/partial trailing lines and log it."""
    root = project_root(args)
    actor, arole = validate_actor(root, args.by, "repairer")
    if arole not in ("ceo", "reviewer") and not args.force:
        die(
            f"only the CEO or a Reviewer may repair the audit trail (you are "
            f"{actor}). Use --force <reason> to override."
        )
    if args.force:
        args.force = require_reason(args.force, "repairing the audit trail")
    if not ledger_path(root).exists():
        die("no ledger to repair")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock"):
        return _ledger_repair_locked(args, root, actor)


def _resign_entries(path) -> list[dict]:
    import json

    from ..engine import die

    if not path.is_file():
        die(f"no signature sidecar at {path}: there is nothing to re-sign", 2)
    entries = []
    for number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
    ):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            die(f"signed ledger sidecar line {number} is unreadable; nothing was re-signed", 2)
        if not isinstance(entry, dict) or not isinstance(entry.get("payload"), str):
            die(f"signed ledger sidecar line {number} has no payload; nothing was re-signed", 2)
        entries.append(entry)
    return entries


def cmd_ledger_resign(args) -> int:
    """Re-sign every signature in the sidecar under the configured key."""
    import collections
    import json
    import os

    from .. import ledgersign
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _ledger_key,
        atomic_write,
        bind_caller,
        caller_agent,
        die,
        ledger_append,
        ledger_path,
        ledger_signatures_path,
        ledger_verify,
        lock,
        project_root,
        validate_actor,
    )

    root = project_root(args)
    env_actor = (
        os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
    ).strip()
    wt_actor = caller_agent(root)
    claimed_by = env_actor or wt_actor or (getattr(args, "by", "") or "").strip()
    if claimed_by:
        bound = bind_caller(claimed_by, "resigner")
        actor_chk, role_chk = validate_actor(root, bound, "resigner")
        if role_chk != "ceo":
            die(f"only the CEO may re-sign the ledger (you are {actor_chk}, {role_chk})", 2)
    key = _ledger_key()
    if key is None:
        die(
            "teamwork.py ledger resign needs a signing key: export the variable named by "
            "TEAMWORK_LEDGER_KEY_ENV in the shell; never commit it",
            2,
        )
    old_key_env = (getattr(args, "old_key_env", "") or "").strip()
    old_key: bytes | None = None
    if old_key_env:
        old_raw = os.environ.get(old_key_env) or ""
        if not old_raw:
            die(
                f"teamwork.py ledger resign: --old-key-env {old_key_env} is unset or empty; "
                "nothing was re-signed",
                2,
            )
        old_key = old_raw.encode("utf-8")
    actor = "system"
    if getattr(args, "by", ""):
        actor, arole = validate_actor(root, args.by, "resigner")
        if arole != "ceo":
            die(
                f"only the CEO may re-sign the ledger sidecar (you are {actor}, {arole}); "
                "nothing was re-signed",
                2,
            )
    path = ledger_signatures_path(root)
    ledger_file = ledger_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock"):
        entries = _resign_entries(path)
        ledger_lines = (
            [
                ln
                for ln in ledger_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if ln.strip()
            ]
            if ledger_file.exists()
            else []
        )
        available = collections.Counter(ledger_lines)
        for number, entry in enumerate(entries, 1):
            payload = entry["payload"]
            if available.get(payload, 0) <= 0:
                die(
                    f"signed ledger sidecar line {number} payload does not match "
                    "Ledger.jsonl 1-to-1; nothing was re-signed",
                    2,
                )
            available[payload] -= 1
        if old_key is not None:
            for number, entry in enumerate(entries, 1):
                if not ledgersign.verify_line(entry, old_key):
                    die(
                        f"signed ledger sidecar line {number} failed verification under "
                        f"{old_key_env}; nothing was re-signed",
                        2,
                    )
        text = "".join(
            json.dumps(
                ledgersign.sign_line(entry["payload"], key), ensure_ascii=False, sort_keys=True
            )
            + "\n"
            for entry in entries
        )
        atomic_write(path, text)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        ledger_append(
            root,
            "ledger.resign",
            actor,
            "",
            f"re-signed {len(entries)} signature(s)",
            _locked=True,
        )
        problems = ledger_verify(root, _locked=True)
    if problems:
        for problem in problems:
            print(f"- PROBLEM {problem}")
        print("# the trail has been altered or truncated")
        return 1
    print(f"# ledger resign: re-signed {len(entries)} signature(s); verification passed")
    return 0


def cmd_links(args) -> int:
    from ..engine import link_report, project_root, work_repo

    root = project_root(args)
    project = work_repo(root)
    rep = link_report(project, root)
    issues = len(rep["broken"]) + len(rep["external_bad"]) + len(rep["bare"])
    if not args.no_reciprocity:
        issues += len(rep["missing_back"])
    print(f"# Link check ({project})")
    print(f"# {len(rep['files'])} markdown file(s), {rep['links']} internal link(s)")
    print()
    print("## broken internal links")
    for rel, label, target, why in rep["broken"]:
        print(f"- {rel}: [{label}]({target}) - {why}")
    if not rep["broken"]:
        print("- none")
    print()
    print("## external links that are not valid direct URLs")
    for rel, label, target in rep["external_bad"]:
        print(f"- {rel}: [{label}]({target}) - use a full https:// URL")
    if not rep["external_bad"]:
        print("- none")
    print()
    print("## bare URLs (wrap them as [title](url))")
    for rel, url in rep["bare"]:
        print(f"- {rel}: {url}")
    if not rep["bare"]:
        print("- none")
    print()
    if not args.no_reciprocity:
        print("## missing back-links (docs must reference each other both ways)")
        for src, dst in rep["missing_back"]:
            print(f"- {src} links to {dst} but {dst} does not link back")
        if not rep["missing_back"]:
            print("- none")
        print()
    print(f"# issues: {issues}")
    return 1 if issues else 0


def cmd_preflight(args) -> int:
    from ..engine import (
        _print_preflight,
        die,
        find_task,
        parse_tasks,
        project_root,
        resolve_role,
        run_preflight,
        task_file,
    )

    """The author's whole mechanical gate, offline, before `selfcheck`.

    Every check is local: no network, no forge, no Reviewer. It exits 1 on one
    failing check so it can be a shell `&&` gate, and prints the exact command that
    clears each finding - a report an author has to translate is a report they skip.
    """
    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    tasks = parse_tasks(path)
    idx = find_task(tasks, args.handle)
    if idx is None:
        die(f"no task '{args.handle}' for {role}")
    result = run_preflight(root, role, tasks[idx], run_gate=getattr(args, "run", False))
    _print_preflight(result)
    return 1 if result.failed else 0


def cmd_prompt(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _read_text_arg,
        die,
        has_enhanced,
        ledger_append,
        lock,
        new_prompt,
        one_line,
        parse_prompt,
        project_root,
        prompt_path,
        validate_actor,
        write_prompt,
    )

    """Record the original prompt, its research rounds and the enhanced prompt.

    The enhanced prompt is what the plan decomposes, and it exists so the team
    improves the request from evidence instead of restating it. ``record``
    refuses an empty original (the ground truth), fewer than one research round
    (an unread prompt) and an empty enhanced text (no improvement to decompose).
    """
    root = project_root(args)
    path = prompt_path(root)
    if args.prompt_cmd in ("show", "list"):
        items = parse_prompt(path)
        if not items:
            print("# no prompt recorded yet")
            return 0
        item = items[-1] if args.prompt_cmd == "show" else None
        for entry in [item] if item else items:
            print(f"## {entry['id']} · {entry.get('title') or 'prompt'}")
            print(f"- recorded_by: {entry.get('recorded_by') or '-'}")
            print(f"- rounds: {len(entry.get('rounds') or [])}")
            print(f"- evidence: {entry.get('evidence') or '-'}")
            print("")
            print("### Original prompt (verbatim)")
            print(entry.get("original") or "")
            print("")
            print("### Research rounds")
            for index, round_text in enumerate(entry.get("rounds") or [], start=1):
                print(f"{index}. {round_text}")
            print("")
            print("### Enhanced prompt")
            print(entry.get("enhanced") or "")
            print("")
        return 0
    if args.prompt_cmd == "gate":
        if has_enhanced(parse_prompt(path)):
            print("# prompt gate: an enhanced prompt is recorded")
            return 0
        print(
            "# prompt gate: no enhanced prompt yet - research the request, then "
            "record it with `prompt record`"
        )
        return 1
    if args.prompt_cmd != "record":
        die(f"unknown prompt command '{args.prompt_cmd}'", 2)
    actor, _role = validate_actor(root, args.by, "prompt author")
    original = _read_text_arg(
        getattr(args, "original", "") or "", getattr(args, "original_file", "")
    )
    enhanced = _read_text_arg(
        getattr(args, "enhanced", "") or "", getattr(args, "enhanced_file", "")
    )
    if not original.strip():
        die(
            "prompt record needs the user's prompt verbatim: --original '<text>' or "
            "--original-file <path>. The original is the ground truth and is never "
            "edited.",
            2,
        )
    if not enhanced.strip():
        die(
            "prompt record needs --enhanced '<text>' or --enhanced-file <path>: the "
            "enhanced prompt is what the plan decomposes, and an empty one means the "
            "request was restated rather than improved.",
            2,
        )
    rounds = [one_line(item) for item in (getattr(args, "round", None) or []) if one_line(item)]
    if len(rounds) < 1:
        die(
            "prompt record needs at least one --round '<what the pass found, with its "
            "evidence>': one unread prompt is the failure this gate exists to stop. "
            "Run a second round when the first leaves a fact unresolved.",
            2,
        )
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "prompt.lock"):
        items = parse_prompt(path)
        item = new_prompt(
            original,
            enhanced,
            rounds,
            actor,
            one_line(getattr(args, "evidence", "") or ""),
        )
        items.append(item)
        write_prompt(path, items)
    ledger_append(
        root,
        "prompt.record",
        actor,
        item["id"],
        f"{len(rounds)} research round(s); enhanced prompt {len(enhanced)} chars",
    )
    print(f"teamwork: recorded {item['id']} ({len(rounds)} research round(s))")
    print("          the plan decomposes the enhanced prompt; the original stays verbatim")
    return 0


def cmd_redline(args) -> int:
    import re

    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        atomic_write,
        die,
        ledger_append,
        lock,
        mask_secret_shapes,
        project_root,
        redlines_path,
        require_reason,
        today_iso,
        validate_actor,
    )

    """Record a refused red-line action, or close a resolved one."""
    root = project_root(args)
    path = redlines_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    actor, arole = validate_actor(root, args.by, "reporter")
    if args.redline_cmd == "close" and arole != "ceo" and not args.force:
        die(
            f"only the CEO closes a red line: it records that the user authorized "
            f"the action (you are {actor}). Use --force <reason> to override."
        )
    if args.redline_cmd == "close" and args.force:
        args.force = require_reason(args.force, "closing a red line")
    redline_lock = root / DIR_RUNTIME / DIR_LOCKS / "redlines.lock"
    if args.redline_cmd == "record":
        if not args.action.strip() or not args.why.strip():
            die("--action and --why are required: what was refused and why it is a red line")
        header = (
            "# Red lines - attempted and refused actions\n\n"
            "> A red line is never crossed silently: the refusal is\n"
            "> recorded here, escalated to the CEO, and audited.\n\n"
            "Related: [team map](../TeamMap.md) | "
            "[disputes](../Disputes.md)\n"
        )
        day = today_iso()
        with lock(redline_lock):
            existing = path.read_text(encoding="utf-8") if path.exists() else header
            seq = 0
            for match in re.finditer(r"^## RL-\d{4}-\d{2}-\d{2}-(\d+)\b", existing, re.MULTILINE):
                seq = max(seq, int(match.group(1)))
            entry_id = f"RL-{day}-{seq + 1:04d}"
            block = [
                f"## {entry_id} · {args.by}",
                f"- date: {day}",
                f"- status: {args.authorized if args.authorized else 'refused'}",
                f"- reported by: {actor} ({arole})",
                f"- attempted action: {args.action}",
                f"- why it is a red line: {args.why}",
                f"- safe alternative: {args.alternative or '-'}",
                f"- user authorization: {args.authorized or 'none (the action stays refused)'}",
                "",
            ]
            rendered = mask_secret_shapes("\n".join(block))
            updated = existing.rstrip("\n") + "\n\n" + rendered
            atomic_write(path, updated)
        ledger_append(
            root,
            "redline.record",
            actor,
            entry_id,
            f"{args.why[:80]} | authorized: {args.authorized or 'no'}",
        )
        print(f"# red line {entry_id} recorded by {actor}")
        print(f"#   {args.action[:80]}")
        print(f"#   status: {args.authorized or 'refused'} (escalate to the CEO)")
        return 0
    with lock(redline_lock):
        if not path.exists():
            print("# no red lines recorded")
            return 0
        text = path.read_text(encoding="utf-8")
        pattern = re.compile(rf"^(## {re.escape(args.id)})(?=\s|$)(.*)$", re.MULTILINE)
        heading_match = pattern.search(text)
        if heading_match is None:
            die(f"no red line '{args.id}'")
        line_tail = heading_match.group(2)
        if "[closed by " in line_tail:
            die(f"red line '{args.id}' is already closed")
        updated = (
            text[: heading_match.start()]
            + f"{heading_match.group(1)} [closed by {actor}]{line_tail}"
            + text[heading_match.end() :]
        )
        atomic_write(path, updated)
    ledger_append(
        root,
        "redline.close",
        actor,
        args.id,
        (args.reason or "resolved") + (f" FORCED: {args.force}" if args.force else ""),
    )
    print(f"# {args.id} closed by {actor}")
    return 0


def cmd_selfcheck(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        PREFLIGHT_SETTINGS_KEY,
        _settings_string,
        _task_undo_class,
        artifact_digests,
        die,
        find_task,
        grades,
        ledger_append,
        lock,
        parse_tasks,
        pascal,
        project_of,
        project_root,
        require_reason,
        resolve_role,
        run_preflight,
        task_file,
        today_iso,
        validate_actor,
        write_tasks,
    )

    """Author's own review + test, mandatory before submitting for review."""
    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    actor, arole = validate_actor(root, args.by or args.agent, "self-check actor")
    if arole != role and not args.force:
        die(
            f"{actor} is {arole}; only the owning {role} role may self-check a "
            f"{role} task. Use --force <reason> only to hand the work over deliberately.",
            2,
        )
    if args.result not in ("pass", "fail"):
        die("--result must be pass or fail")
    if not args.note.strip():
        die("a self-check needs --note '<what you re-read and why it is sound>'")
    if args.force:
        args.force = require_reason(args.force, "the self-check ownership rule")
    if args.result == "pass" and not args.test.strip():
        die(
            "a passing self-check needs --test '<command @rev -> observed result>'\n"
            "  Reading your own diff is not a test. Run something."
        )
    grade = grades.evidence_grade(args.test) if args.test.strip() else "none"
    if args.result == "pass" and not args.force and grade in ("noise", "none"):
        die(
            f"a passing self-check cannot carry {grade} evidence: {args.test.strip()!r}\n"
            "  An empty error log means nothing was reported, not that nothing went wrong,\n"
            "  and a tree that fails produces 'looks good' as easily as one that passes.\n"
            "  Rank what you accept: an exit code or a count ('-> 12 passed', 'exit 0',\n"
            "  '# issues: 0') is strong; a path:line or a @rev is medium; a command with\n"
            "  no result is weak. Record the command and its output.",
            2,
        )
    if args.result == "pass" and not args.force:
        supports, why = grades.evidence_supports_pass(args.test)
        if not supports:
            die(
                f"a passing self-check cannot carry a failing result: {args.test.strip()!r}\n"
                f"  {why}. A run that reports failures is evidence for --result fail, not "
                "for a pass.\n"
                "  Record the green run after the fix, or use --force <reason> only when the "
                "failure is expected and the note explains why.",
                2,
            )
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {role}")
        t = tasks[idx]
        claimant = t.get("claimed_by") or ""
        if not claimant:
            t["claimed_by"] = actor
        elif pascal(claimant) != pascal(actor) and not args.force:
            die(
                f"{t['id']} is claimed by {claimant}; the instance doing the work "
                f"self-checks it (you passed {actor}). Use --force <reason> only to "
                "hand the work over deliberately.",
                2,
            )
        if t.get("review", "required") == "na":
            print(f"teamwork: {t['id']} is review=na; self-check not required")
            return 0
        if t["status"] in ("done", "dropped") and not args.force:
            die(
                f"refusing to self-check the closed task {t['id']} (status {t['status']}): "
                "reopen it through the review-fail path, or pass --force <reason> to "
                "reopen it deliberately",
                2,
            )
        if args.result == "pass" and t.get("kind") == "bug" and not args.force:
            if not t.get("repro"):
                die(
                    f"refusing to pass the self-check of {t['id']}: it is a bug task "
                    "and no repro proves the defect existed. Record the "
                    "fail -> pass transition first:\n"
                    f"  teamwork.py tests repro {t['id']} --by {actor} "
                    "--pre-rev <rev-before> --pre-evidence '<cmd> @<rev> -> 3 failed' "
                    "--post-rev <rev-after> --post-evidence '<cmd> @<rev> -> 12 passed'\n"
                    "  (--force <reason> only when the defect cannot be reproduced)",
                    2,
                )
        artifacts = artifact_digests(root, getattr(args, "artifact", None))
        undo_cls, undo_why = _task_undo_class(root, project_of(root), t)
        if undo_cls:
            t["undo"] = undo_cls
            t["undo_reason"] = undo_why
        if grade != "none":
            t["self_grade"] = grade
        note = f"[{args.result}] {args.note.strip()}"
        if args.test.strip():
            note += f" | test: {args.test.strip()}"
        if artifacts:
            note += f" | artifacts: {artifacts}"
        if (getattr(args, "baseline", "") or "").strip():
            note += f" | baseline: {args.baseline.strip()}"
        if (getattr(args, "replay", "") or "").strip():
            note += f" | replay: {args.replay.strip()}"
        preflight = run_preflight(
            root,
            role,
            t,
            run_gate=bool(_settings_string(root, PREFLIGHT_SETTINGS_KEY)),
            extra_text=note,
        )
        if args.result == "pass" and preflight.failed and not args.force:
            missing = "\n".join(
                f"  - {check.name}: {check.detail}"
                + (f"\n    fix: {check.fix}" if check.fix else "")
                for check in preflight.failed
            )
            die(
                f"refusing to submit {t['id']}: preflight is red at "
                f"@{preflight.short_revision}.\n{missing}\n"
                f"  run `teamwork.py preflight {role} {t['id']}` for the whole report, then\n"
                "  fix each line. --force <reason> records an honest exception on the\n"
                "  task and in the ledger when the miss is deliberate.",
                2,
            )
        note += (
            f" | preflight: PF-{preflight.digest} @{preflight.short_revision}"
            f" ({len(preflight.checks)} checks, {len(preflight.failed)} failed)"
        )
        prev = t.get("self_note", "")
        t["self_note"] = (prev + " || " + note).strip(" |") if prev else note
        if artifacts:
            t["self_artifacts"] = artifacts
        t["updated"] = today_iso()
        if args.result == "pass":
            t["self_check"] = "passed"
            t["status"] = "review"
        else:
            t["self_check"] = "failed"
            t["status"] = "doing"
        write_tasks(path, tasks, role)
    if args.force:
        notice = f"self-check by {actor}: {args.force}"
        if preflight.failed:
            notice = (
                "preflight red ("
                + ", ".join(check.name for check in preflight.failed)
                + f"): {args.force}"
            )
        t_forced = (t.get("forced", "") + f" | {notice}").strip(" |")
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks2 = parse_tasks(path)
            i2 = find_task(tasks2, args.handle)
            if i2 is not None:
                tasks2[i2]["forced"] = t_forced
                write_tasks(path, tasks2, role)
    ledger_append(
        root,
        "selfcheck",
        actor,
        t["id"],
        f"{args.result}: {t.get('self_note', '')[:120]}"
        + f" | preflight PF-{preflight.digest} @{preflight.short_revision}"
        + (f" FORCED: {args.force}" if args.force else ""),
        "",
        role,
    )
    if args.result == "pass":
        print(f"teamwork: SELF-CHECK PASS {role} {t['id']} by {actor}: {t['title']}")
        print(f"          note: {t['self_note']}")
        print(
            "          -> submitted for independent review; the Reviewer will "
            "verify it and may still fail it."
        )
    else:
        print(f"teamwork: SELF-CHECK FAIL {role} {t['id']} by {actor}: {t['title']}")
        print(f"          note: {t['self_note']}")
        print("          -> task returned to doing; fix it and self-check again.")
    return 0


def cmd_throughput(args) -> int:
    from ..engine import _print_throughput, json, project_root, throughput_report

    """`teamwork throughput [--json]` - the report's own reproducible reader."""

    root = project_root(args)
    report = throughput_report(root)
    if getattr(args, "json", False):
        print(json.dumps({"command": "throughput", **report}, indent=2, sort_keys=True))
    else:
        _print_throughput(report)
    return 0


def cmd_trace(args) -> int:
    from ..engine import (
        DEFAULT_BASE,
        branch_exists,
        criteria_path,
        disputes_path,
        is_git_repo,
        ledger_read,
        list_roles,
        parse_criteria,
        parse_disputes,
        parse_reviews,
        parse_tasks,
        parse_tests,
        project_root,
        reviews_path,
        run_git,
        task_file,
        tests_path,
        view_text,
        work_repo,
    )

    """Follow one handle through every record: the internal audit view."""
    root = project_root(args)
    full = bool(getattr(args, "full", False))
    handle = args.handle.strip()
    role_filter = ""
    match_handle = handle
    if "/" in handle:
        head, tail = handle.split("/", 1)
        if head.strip() and tail.strip():
            role_filter = head.strip().lower()
            match_handle = tail.strip()
    up = match_handle.upper()
    print(f"# Trace {handle} ({root})")
    found = False

    for role in list_roles(root):
        if role_filter and role.lower() != role_filter:
            continue
        for t in parse_tasks(task_file(root, role)):
            if up not in (t["id"].upper(), t["pr"].upper()):
                continue
            found = True
            print(f"\n## task {t['id']} [{t['status']}] {t['title']}  ({role})")
            for field in (
                "claimed_by",
                "area",
                "branch",
                "worktree",
                "pr",
                "review",
                "self_check",
                "review_status",
                "reviewer",
                "merge_commit",
                "evidence",
                "review_evidence",
                "forced",
            ):
                if t.get(field):
                    print(f"- {field}: {view_text(t[field], full)}")
            if t.get("findings"):
                print(f"- findings: {view_text(t['findings'], full)}")
            if t.get("branch"):
                prj = work_repo(root)
                base = t.get("base") or DEFAULT_BASE
                if is_git_repo(prj) and branch_exists(prj, t["branch"]):
                    r = run_git(prj, "log", "--format=%h %an %s", f"{base}..{t['branch']}")
                    print("- commits on the branch:")
                    for line in (r.stdout.strip() or "(none)").splitlines():
                        print(f"    {line}")
    for c in parse_criteria(criteria_path(root)):
        if up == c["id"].upper():
            found = True
            print(f"\n## criterion {c['id']} [{c['status']}] {c['text']}")
            print(f"- owner: {c['owner']} | verified by: {c['verified_by']} {c['verified']}")
            print(f"- evidence: {view_text(c['evidence'], full)}")
    for r in parse_tests(tests_path(root)):
        if up == r["id"].upper() or up == r["area"].upper():
            found = True
            print(f"\n## test {r['id']} [{r['layer']}/{r['area']}] {r['status']}")
            print(f"- owner: {r['owner']} | run by: {r['by']} | cmd: {r['command']}")
            print(f"- evidence: {view_text(r['evidence'] or '-', full)}")
    for r in parse_reviews(reviews_path(root)):
        if up in (r["id"].upper(), r["task"].upper()):
            found = True
            print(f"\n## PR {r['id']} [{r['status']}] {r['title']}")
            print(
                f"- author: {r['author']} | branch: {r['branch']} -> {r['base']}"
                f" | reviewer: {r['reviewer'] or '-'} | merge: {r['merge_commit'] or '-'}"
            )
            for n in r["notes"]:
                print(f"    note: {view_text(n, full)}")
    for d in parse_disputes(disputes_path(root)):
        if up in (d["id"].upper(), (d["task"] or "").upper()):
            found = True
            print(f"\n## dispute {d['id']} [{d['status']}] {d['topic']}")
            print(
                f"- {d['raised_by']} -> {d['against']} | round {d['round']} | "
                f"escalated: {'yes' if d['escalated'] else 'no'}"
            )
            for r in d["rounds"]:
                print(f"    r{r['n']} {r['by']} {r['date']}: {view_text(r['text'], full)}")
            if d["decision"]:
                print(
                    f"- ruling: signed[{', '.join(d['signed'])}] {view_text(d['decision'], full)}"
                )

    events = [
        r
        for r in ledger_read(root)
        if up in str(r.get("target", "")).upper() or up in str(r.get("detail", "")).upper()
    ]
    if events:
        found = True
        print(f"\n## ledger events ({len(events)})")
        for r in events:
            print(
                f"- #{int(r.get('n') or 0):04d} {r.get('ts', '')} "
                f"{r.get('action', '?'):16s} {r.get('actor', '-'):16s} "
                f"{r.get('detail', '')}"
            )
    if not found:
        print(f"- nothing references {handle}")
        return 3
    print("\n# every record above is append-only; `ledger verify` proves the chain")
    return 0
