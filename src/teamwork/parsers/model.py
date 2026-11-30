"""The ``model`` parser family, extracted from ``engine`` (ADR D-20261102-Architect-ADR)."""

from __future__ import annotations


def add_parsers(sub, common) -> None:
    """`model` command surface - the LLM each agent runs on."""
    from ..engine import cmd_model

    s = sub.add_parser(
        "model",
        parents=[common],
        help="configure the LLM model of each agent (per role or instance)",
    )
    msub = s.add_subparsers(dest="model_cmd", required=True)
    p = msub.add_parser("set", parents=[common], help="set a role or instance model")
    p.add_argument("agent")
    p.add_argument("--provider", default="")
    p.add_argument("--model", default="")
    p.set_defaults(func=cmd_model)
    p = msub.add_parser("get", parents=[common], help="show the effective model")
    p.add_argument("agent")
    p.set_defaults(func=cmd_model)
    p = msub.add_parser("list", parents=[common], help="every agent and its model")
    p.set_defaults(func=cmd_model)
    p = msub.add_parser(
        "auto", parents=[common], help="plan lane models; switching needs an explicit demand"
    )
    p.add_argument(
        "--apply", action="store_true", help="write the plan into Settings.json (default: dry run)"
    )
    p.add_argument(
        "--allow-switch",
        action="store_true",
        help="explicitly authorize a model change (requires --reason)",
    )
    p.add_argument(
        "--reason",
        default="",
        help="who demanded the switch (required with --allow-switch; recorded in the ledger)",
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_model)
