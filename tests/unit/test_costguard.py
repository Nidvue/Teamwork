"""Unit: cost circuit breaker decisions and breaker events."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from teamwork import costguard
from teamwork.events import EventBus
from teamwork.policy import load_policy


def _capturing_bus() -> tuple[EventBus, list[dict[str, Any]]]:
    bus = EventBus()
    seen: list[dict[str, Any]] = []
    bus.subscribe("*", lambda event: seen.append(event))
    return bus, seen


def test_default_policy_under_cap_is_allowed() -> None:
    decision = costguard.evaluate_spend(load_policy(), tokens=200000, usd=20.0)
    assert decision.allowed is True
    assert decision.reasons == ()
    assert decision.action == "none"


def test_exceeded_cap_denies_and_emits_one_breaker_event() -> None:
    bus, seen = _capturing_bus()
    pol = load_policy()
    decision = costguard.evaluate_spend(pol, tokens=300000, usd=30.0, bus=bus)
    assert decision.allowed is False
    assert len(decision.reasons) == 2
    assert decision.action == "circuit_break"
    assert [event["event_type"] for event in seen] == ["cost.circuit_break"]
    payload = seen[0]["payload"]
    assert payload["tokens"] == 300000
    assert payload["usd"] == 30.0
    assert payload["reasons"] == list(decision.reasons)


def test_no_bus_returns_decision_without_raising() -> None:
    decision = costguard.evaluate_spend(load_policy(), tokens=300000, usd=30.0)
    assert decision.allowed is False
    assert decision.action == "circuit_break"


def test_negative_inputs_are_clamped_to_zero() -> None:
    bus, seen = _capturing_bus()
    pol = SimpleNamespace(max_tokens_per_task=-5, max_usd_per_milestone=-1.0, hard_stop=True)
    decision = costguard.evaluate_spend(pol, tokens=-100, usd=-3.5, bus=bus)
    assert decision.allowed is True
    assert decision.reasons == ()
    assert decision.action == "none"
    assert seen == []


def test_clamped_values_reach_the_budget_evaluator(monkeypatch: Any) -> None:
    seen: dict[str, Any] = {}

    def capture(pol: Any, *, tokens: int, usd: float) -> Any:
        seen.update(tokens=tokens, usd=usd)
        return SimpleNamespace(allowed=True, reasons=(), hard_stop=False)

    monkeypatch.setattr(costguard.policy, "evaluate_budget", capture)
    pol = load_policy()
    costguard.evaluate_spend(pol, tokens=-100, usd=-2.5)
    assert seen == {"tokens": 0, "usd": 0.0}


def test_no_cap_policy_always_allows_large_spend() -> None:
    uncapped = [
        SimpleNamespace(max_tokens_per_task=None, max_usd_per_milestone=None, hard_stop=True),
        SimpleNamespace(max_tokens_per_task=0, max_usd_per_milestone=0.0, hard_stop=True),
        object(),
    ]
    bus, seen = _capturing_bus()
    for pol in uncapped:
        decision = costguard.evaluate_spend(pol, tokens=10**12, usd=10**9, bus=bus)
        assert decision == costguard.CostDecision(True, (), "none")
    assert seen == []


def test_partial_cap_is_evaluated() -> None:
    pol = SimpleNamespace(max_tokens_per_task=100, max_usd_per_milestone=None, hard_stop=True)
    decision = costguard.evaluate_spend(pol, tokens=101, usd=1000.0)
    assert decision.allowed is False
    assert decision.action == "circuit_break"
    assert any("tokens" in reason for reason in decision.reasons)


def test_malformed_policy_never_raises() -> None:
    malformed = [
        SimpleNamespace(max_tokens_per_task=object(), max_usd_per_milestone="bad"),
        SimpleNamespace(max_tokens_per_task="12", max_usd_per_milestone=1.0, hard_stop="yes"),
    ]
    for pol in malformed:
        decision = costguard.evaluate_spend(pol, tokens=13, usd=2.0)
        assert isinstance(decision, costguard.CostDecision)
        assert isinstance(decision.allowed, bool)
        assert isinstance(decision.reasons, tuple)
        assert decision.action in {"none", "circuit_break", "deny"}


def test_budget_evaluation_failure_fails_closed_and_emits(
    monkeypatch: Any,
) -> None:
    def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("broken policy")

    monkeypatch.setattr(costguard.policy, "evaluate_budget", explode)
    bus, seen = _capturing_bus()
    pol = load_policy()
    decision = costguard.evaluate_spend(pol, tokens=1, usd=1.0, bus=bus)
    assert decision.allowed is False
    assert decision.reasons == ("budget evaluation unavailable",)
    assert decision.action == "circuit_break"
    assert [event["event_type"] for event in seen] == ["cost.circuit_break"]


def test_soft_budget_reports_reasons_without_circuit_break() -> None:
    pol = load_policy()
    object.__setattr__(pol, "hard_stop", False)
    decision = costguard.evaluate_spend(pol, tokens=300000, usd=0.0)
    assert decision.allowed is True
    assert decision.reasons
    assert decision.action == "none"


def test_module_does_not_import_engine() -> None:
    tree = ast.parse(Path(costguard.__file__).read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    assert not any(name == "engine" or name.endswith(".engine") for name in imported)
