"""CLI surface for the offline contribution gate."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..config import DIR_RUNTIME


def cmd_contribute(args: argparse.Namespace) -> int:
    from .. import contribute_consent, contribute_export, contribute_gate, engine
    from ..contribute import render

    root = engine.project_root(args)
    verb = str(getattr(args, "contribute_command", "") or "")
    if verb == "export":
        return contribute_export.run_export(root, str(args.mechanism))
    if verb == "keygen":
        return contribute_consent.keygen(root)
    if verb == "approve":
        return contribute_consent.approve(root, str(args.mechanism), str(args.by), str(args.reason))
    if verb == "revoke":
        return contribute_consent.revoke(root, str(args.mechanism), str(args.reason))
    if verb == "audit":
        return contribute_consent.audit(root)

    project = engine.project_of(root)

    try:
        outcome = contribute_gate.evaluate(
            Path(args.draft),
            Path(args.vocab),
            Path(args.upstream_corpus),
            root,
            project,
        )
    except contribute_gate.GateFailure as exc:
        for line in exc.report:
            print(line)
        print(f"teamwork: contribute: {exc}", file=sys.stderr)
        return 1
    for line in outcome["report"]:
        print(line)
    target = root / DIR_RUNTIME / "Contributions" / f"{outcome['record']['mechanism_id']}.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(outcome["record"], outcome["exportable"]), encoding="utf-8")
    marker = "true" if outcome["exportable"] else "false"
    print(f"contribute: wrote {outcome['path']} (exportable: {marker})")
    return 0


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    c = sub.add_parser(
        "contribute",
        parents=[common],
        help="draft a mechanism and gate it before it may leave the host",
    )
    leaves = c.add_subparsers(dest="contribute_command", required=True)
    p = leaves.add_parser(
        "propose",
        help="validate a mechanism draft (JSON) and write it when E1, E2, E4, E5 pass",
    )
    p.add_argument("--draft", required=True, help="JSON draft of the mechanism record")
    p.add_argument("--vocab", required=True, help="private vocabulary, one token per line")
    p.add_argument(
        "--upstream-corpus",
        required=True,
        help="upstream token corpus, one token per line (empty -> E3 unverified)",
    )
    p.set_defaults(func=cmd_contribute)
    e = leaves.add_parser(
        "export",
        help="package an exportable mechanism inside a no-network namespace",
    )
    e.add_argument("--mechanism", required=True, help="mechanism id written by propose")
    e.set_defaults(func=cmd_contribute)

    leaves.add_parser(
        "keygen", help="create the Ed25519 contribution keypair under Runtime/Contributions/key"
    ).set_defaults(func=cmd_contribute)

    a = leaves.add_parser("approve", help="record the owner's approval of one mechanism")
    a.add_argument("mechanism", help="mechanism id written by propose")
    a.add_argument("--by", required=True, help="who approves")
    a.add_argument("--reason", required=True, help="why the export is approved")
    a.set_defaults(func=cmd_contribute)

    r = leaves.add_parser("revoke", help="withdraw an exported mechanism")
    r.add_argument("mechanism", help="mechanism id to withdraw")
    r.add_argument("--reason", required=True, help="why the contribution is withdrawn")
    r.set_defaults(func=cmd_contribute)

    leaves.add_parser("audit", help="list drafts and exports with a hash and date").set_defaults(
        func=cmd_contribute
    )
