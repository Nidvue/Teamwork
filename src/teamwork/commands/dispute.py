"""The dispute command family extracted from the engine."""

from __future__ import annotations

from pathlib import Path

from ..engine import (
    DIR_LOCKS,
    DIR_RUNTIME,
    MAX_ROUNDS,
    TRIBUNAL_MIN_SIGNERS,
    _print_dispute,
    die,
    disputes_path,
    find_dispute,
    instances_of,
    ledger_append,
    lock,
    new_dispute,
    parse_disputes,
    pascal,
    project_root,
    resolve_role,
    today_iso,
    validate_actor,
    write_disputes,
)


def _dispute_party_instances(root: Path, dispute: dict | None = None) -> set:
    """The instances a dispute is between, in their canonical spelling.

    A dispute names agents, not roles: ``raised_by``/``against`` hold the instance
    that opened it and the instance it was opened against. Comparing them at role
    level (the old ``resolve_role`` test) dropped a whole role from the panel as
    soon as one of its instances was a party, which locked the uninvolved
    instances of that same role out of the neutral seat.

    A dispute raised against a bare role name speaks for every instance of that
    role, so the whole role counts as a party here.
    """
    if not dispute:
        return set()
    out = set()
    for field in ("raised_by", "against"):
        name = pascal(dispute.get(field) or "")
        if not name:
            continue
        role = resolve_role(name)
        instances = {pascal(i) for i in instances_of(root, role)}
        if name in instances:
            out.add(name)
        else:
            out.update(instances)
    return out


def _dispute_party_instance(root: Path, dispute: dict, instance: str) -> bool:
    """True when *this instance* is named in ``raised_by``/``against``.

    The guarantee is per agent, not per role: Reviewer-2 may be a party to a
    dispute while Reviewer-1 is not, and only Reviewer-2 is locked out of it.
    """
    if not dispute:
        return False
    return pascal(instance or "") in _dispute_party_instances(root, dispute)


def _actor_is_dispute_party(root: Path, dispute: dict, actor: str, role: str) -> bool:
    """True when the actor may not sign or rule the dispute it is party to.

    A concrete instance is a party when it is named in the dispute. A bare role
    name speaks for the whole role, so it is a party when ANY of its instances
    is - otherwise a party could sign under its role name and slip past the
    instance-level rule.
    """
    instances = instances_of(root, role)
    if pascal(actor or "") in {pascal(i) for i in instances}:
        return _dispute_party_instance(root, dispute, actor)
    return any(_dispute_party_instance(root, dispute, inst) for inst in instances)


def _role_has_neutral_instance(root: Path, role: str, dispute: dict | None) -> bool:
    """True when the role has an instance that is not a party to the dispute.

    A role leaves the panel only when EVERY one of its instances is a party:
    then no agent of that role can sit, so the role cannot be staffed neutrally.
    """
    instances = instances_of(root, role)
    if not instances:
        return False
    if not dispute:
        return True
    return any(not _dispute_party_instance(root, dispute, inst) for inst in instances)


def _role_is_party_role(root: Path, role: str, dispute: dict | None) -> bool:
    """True when at least one instance of the role is a party to the dispute."""
    if not dispute:
        return False
    return any(_dispute_party_instance(root, dispute, inst) for inst in instances_of(root, role))


def required_tribunal(root: Path, dispute: dict | None = None) -> list:
    """The roles that must sign a ruling: at least two, and never only a party.

    The CEO always sits. CTO and CFO join when staffed. The Reviewer takes the
    remaining neutral seat, because a slim roster staffs neither CTO nor CFO and a
    panel of one would let the CEO sign and resolve their own case. A role is
    excluded only when EVERY one of its instances is a party, so an uninvolved
    instance of a party role can still take the neutral seat - the case that
    locked the third Reviewer out of a Reviewer-vs-Reviewer dispute. Only roles
    that really have an instance are returned - an invented signer cannot sign and
    would deadlock every escalated dispute.
    """
    members = [r for r in ("ceo", "cto", "cfo") if _role_has_neutral_instance(root, r, dispute)]
    if _role_has_neutral_instance(root, "reviewer", dispute) and (
        len(members) < TRIBUNAL_MIN_SIGNERS or _role_is_party_role(root, "reviewer", dispute)
    ):
        members.append("reviewer")
    return members


def _neutral_signer(root: Path, dispute: dict, members: list) -> str:
    """A concrete instance that may sign and rule: on the panel, not a party.

    The panel lists roles, but the party rule is per instance, so a role on the
    panel can still be the party - and the notice must not name it as the signer.
    """
    for role in members:
        instances = instances_of(root, role)
        if not any(_dispute_party_instance(root, dispute, inst) for inst in instances):
            return role
        for inst in instances:
            if not _dispute_party_instance(root, dispute, inst):
                return inst
    return ""


def _dispute_tribunal_notice(root: Path, d: dict) -> None:
    members = required_tribunal(root, d)
    print("teamwork: this dispute needs the tribunal - escalate it now.")
    print(f"  {d['id']}: {d['topic']}")
    print(f"  1) python3 teamwork.py dispute escalate {d['id']} --by {d['raised_by']}")
    print(f"  2) the tribunal ({', '.join(members)}) discusses and each signs:")
    print(f"     dispute sign {d['id']} --by {'|'.join(members)}")
    signer = _neutral_signer(root, d, members)
    if signer:
        print(f"  3) dispute resolve {d['id']} --by {signer} --decision '<binding ruling>'")
    else:
        print("  3) nobody independent is staffed: add a reviewer, then resolve")
    print("  4) record the ruling in docs/Team/Decisions.md")
    print("  The ruling is final: the losing side implements it and says so in its report.")


def cmd_dispute_open(args) -> int:
    root = project_root(args)
    raw_against = (args.against or "").strip()
    by, r1 = validate_actor(root, args.by, "raiser")
    against, r2 = validate_actor(root, raw_against, "opponent")
    args.by, args.against = by, against
    path = disputes_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "disputes.lock"):
        disputes = parse_disputes(path)
        bare_self = r1 == r2 and pascal(raw_against) == pascal(r1)
        if args.against == args.by or bare_self:
            die("a dispute must be raised against another agent")
        d = new_dispute(args.topic, args.by, args.against, args.evidence, args.position, args.task)
        if args.evidence:
            d["rounds"].append({"n": 1, "by": args.by, "date": today_iso(), "text": args.evidence})
            d["round"] = 1
        disputes.append(d)
        write_disputes(path, disputes)
    ledger_append(
        root,
        "dispute.open",
        args.by,
        d["id"],
        f"-> {args.against}: {args.topic} | {args.evidence[:90]}",
    )
    print(f"teamwork: opened {d['id']} {args.by} -> {args.against}: {d['topic']}")
    if not args.evidence:
        print(
            "teamwork: WARNING no evidence recorded. A challenge without"
            " counter-evidence is an opinion, not a dispute."
        )
    return 0


def cmd_dispute_round(args) -> int:
    root = project_root(args)
    actor, _r = validate_actor(root, args.by, "respondent")
    args.by = actor
    path = disputes_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "disputes.lock"):
        disputes = parse_disputes(path)
        idx = find_dispute(disputes, args.id)
        if idx is None:
            die(f"no dispute '{args.id}'")
        d = disputes[idx]
        if d["status"] == "resolved":
            die(f"{d['id']} is resolved; open a new dispute if you disagree")
        next_round = d["round"] + 1
        if next_round > MAX_ROUNDS:
            d["escalated"] = True
            d["status"] = "escalated"
            d["updated"] = today_iso()
            write_disputes(path, disputes)
            ledger_append(
                root,
                "dispute.escalate",
                args.by,
                d["id"],
                f"auto-escalated after {MAX_ROUNDS} rounds: {d.get('topic') or d.get('title') or d['id']}",
            )
            _dispute_tribunal_notice(root, d)
            return 2
        d["rounds"].append(
            {"n": next_round, "by": args.by, "date": today_iso(), "text": args.message}
        )
        d["round"] = next_round
        d["updated"] = today_iso()
        write_disputes(path, disputes)
    ledger_append(
        root, "dispute.round", args.by, d["id"], f"r{next_round}/{MAX_ROUNDS}: {args.message[:120]}"
    )
    print(f"teamwork: {d['id']} round {next_round}/{MAX_ROUNDS} by {args.by}")
    if next_round >= MAX_ROUNDS:
        print("teamwork: this was the final round. If the two of you still disagree, escalate now.")
        _dispute_tribunal_notice(root, d)
    return 0


def cmd_dispute_escalate(args) -> int:
    root = project_root(args)
    actor, _r = validate_actor(root, args.by, "escalator")
    args.by = actor
    path = disputes_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "disputes.lock"):
        disputes = parse_disputes(path)
        idx = find_dispute(disputes, args.id)
        if idx is None:
            die(f"no dispute '{args.id}'")
        d = disputes[idx]
        if d["status"] == "resolved":
            die(f"{d['id']} is resolved; open a new dispute if you disagree")
        d["escalated"] = True
        d["status"] = "escalated"
        d["updated"] = today_iso()
        write_disputes(path, disputes)
    ledger_append(root, "dispute.escalate", args.by, d["id"], f"to the tribunal: {d['topic']}")
    print(f"teamwork: {d['id']} escalated by {args.by} to the CEO+CTO+CFO tribunal")
    _dispute_tribunal_notice(root, d)
    return 0


def cmd_dispute_sign(args) -> int:
    root = project_root(args)
    actor, arole = validate_actor(root, args.by, "tribunal signer")
    args.by = actor
    path = disputes_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "disputes.lock"):
        disputes = parse_disputes(path)
        idx = find_dispute(disputes, args.id)
        if idx is None:
            die(f"no dispute '{args.id}'")
        d = disputes[idx]
        if d["status"] == "resolved":
            die(f"{d['id']} is resolved; open a new dispute if you disagree")
        if not d["escalated"] and d["status"] != "escalated":
            die(f"{d['id']} is not escalated; the two agents resolve it themselves")
        who = arole
        members = required_tribunal(root, d)
        if who not in members:
            die(f"only the tribunal may sign: {', '.join(members)}")
        if _actor_is_dispute_party(root, d, actor, arole):
            die(
                f"{d['id']}: {actor} is a party to this dispute and cannot sign it. "
                f"Escalate it and let {', '.join(members)} decide",
                2,
            )
        if who not in d["signed"]:
            d["signed"].append(who)
        d["updated"] = today_iso()
        write_disputes(path, disputes)
    missing = [r for r in required_tribunal(root, d) if r not in d["signed"]]
    ledger_append(root, "dispute.sign", who, d["id"], f"signed: {d['signed']}")
    print(
        f"teamwork: {d['id']} signed by {who}; signed={d['signed']}"
        + (f"; still missing {missing}" if missing else "; tribunal complete")
    )
    return 0


def cmd_dispute_resolve(args) -> int:
    root = project_root(args)
    actor, arole = validate_actor(root, args.by, "tribunal member")
    args.by = actor
    path = disputes_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "disputes.lock"):
        disputes = parse_disputes(path)
        idx = find_dispute(disputes, args.id)
        if idx is None:
            die(f"no dispute '{args.id}'")
        d = disputes[idx]
        if d["status"] == "resolved":
            die(f"{d['id']} is already resolved; open a new dispute if you disagree")
        who = resolve_role(args.by)
        panel = required_tribunal(root, d)
        party_refusal = (
            f"{d['id']}: {actor} is a party to this dispute and cannot rule it. "
            f"Escalate it and let {', '.join(panel)} decide"
        )
        if not d["escalated"]:
            if who != "ceo":
                die(
                    f"{d['id']} is not escalated: only the CEO resolves it (you are "
                    f"{who}). Escalate it first if it needs the tribunal."
                )
            if _actor_is_dispute_party(root, d, actor, arole):
                die(party_refusal, 2)
        else:
            if arole not in panel:
                die(f"only the tribunal may resolve: {', '.join(panel)}")
            if _actor_is_dispute_party(root, d, actor, arole):
                die(party_refusal, 2)
            members = panel
            missing = [r for r in members if r not in d["signed"]]
            if not members and not (args.force or "").strip():
                die(
                    f"{d['id']}: no independent signer exists (every staffed panel "
                    "role is a party). Staff a reviewer, or pass --force '<why no "
                    "independent ruling is possible>'.",
                    2,
                )
            if len(members) < TRIBUNAL_MIN_SIGNERS:
                print(
                    f"teamwork: WARNING {d['id']}: the ruling comes from a "
                    f"{len(members)}-member panel ({', '.join(members)}); no "
                    "CTO/CFO/Reviewer is staffed as an independent signer.",
                )
            if missing and not args.force:
                die(
                    f"{d['id']} is an escalated dispute: "
                    f"{', '.join(members)} must sign first (missing: "
                    f"{', '.join(missing)})"
                )
        d["status"] = "resolved"
        d["decision"] = args.decision.strip()
        d["updated"] = today_iso()
        write_disputes(path, disputes)
    ledger_append(
        root,
        "dispute.resolve",
        who,
        d["id"],
        f"{d['decision'][:150]}" + (f" FORCED (unsigned): {args.force}" if args.force else ""),
    )
    print(f"teamwork: {d['id']} resolved by {who}: {d['decision']}")
    print(
        "teamwork: record this ruling in docs/Team/Decisions.md"
        " and notify both sides; it is binding."
    )
    return 0


def cmd_dispute_list(args) -> int:
    root = project_root(args)
    disputes = parse_disputes(disputes_path(root))
    if args.open:
        disputes = [d for d in disputes if d["status"] != "resolved"]
    if not disputes:
        print("teamwork: no disputes" + (" open" if args.open else ""))
        return 0
    print(f"# Disputes ({root})  max {MAX_ROUNDS} rounds, then CEO+CTO+CFO tribunal")
    print()
    for d in disputes:
        _print_dispute(d)
    return 0
