"""Cost circuit breaker: turn a FinOps budget verdict into an actionable decision."""

from __future__ import annotations

import math
from dataclasses import dataclass, is_dataclass, replace
from types import SimpleNamespace
from typing import Any

from . import events, policy


@dataclass(frozen=True)
class CostDecision:
    """Decision on whether a spend may proceed and what action it demands."""

    allowed: bool
    reasons: tuple[str, ...]
    action: str
    downgrade_tier: str = ""


def _non_negative(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if not math.isfinite(number) or number < 0:
        return 0.0
    return number


def _cap(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _with_caps(pol: Any, token_cap: float | None, usd_cap: float | None) -> Any:
    token_cap = float("inf") if token_cap is None else token_cap
    usd_cap = float("inf") if usd_cap is None else usd_cap
    if is_dataclass(pol) and not isinstance(pol, type):
        try:
            return replace(
                pol,
                max_tokens_per_task=token_cap,
                max_usd_per_milestone=usd_cap,
            )
        except (TypeError, ValueError):
            pass
    return SimpleNamespace(
        max_tokens_per_task=token_cap,
        max_usd_per_milestone=usd_cap,
        hard_stop=getattr(pol, "hard_stop", True),
    )


def _emit(bus: events.EventBus | None, tokens: int, usd: float, reasons: tuple[str, ...]) -> None:
    if bus is None:
        return
    try:
        bus.emit(
            "cost.circuit_break",
            {"tokens": tokens, "usd": usd, "reasons": list(reasons)},
        )
    except Exception:
        return


def evaluate_spend(
    pol: Any,
    *,
    tokens: int = 0,
    usd: float = 0.0,
    bus: events.EventBus | None = None,
) -> CostDecision:
    """Evaluate ``tokens`` and ``usd`` against ``pol`` and emit a breaker event on a hard stop."""
    safe_tokens = int(_non_negative(tokens))
    safe_usd = _non_negative(usd)

    token_cap = _cap(getattr(pol, "max_tokens_per_task", None))
    usd_cap = _cap(getattr(pol, "max_usd_per_milestone", None))
    if token_cap is None and usd_cap is None:
        return CostDecision(allowed=True, reasons=(), action="none")

    eval_pol = (
        pol
        if token_cap is not None and usd_cap is not None
        else _with_caps(pol, token_cap, usd_cap)
    )
    try:
        verdict = policy.evaluate_budget(eval_pol, tokens=safe_tokens, usd=safe_usd)
    except Exception:
        reasons: tuple[str, ...] = ("budget evaluation unavailable",)
        _emit(bus, safe_tokens, safe_usd, reasons)
        return CostDecision(allowed=False, reasons=reasons, action="circuit_break")

    reasons = tuple(str(reason) for reason in verdict.reasons)
    if verdict.allowed:
        return CostDecision(allowed=True, reasons=reasons, action="none")
    if getattr(verdict, "hard_stop", False):
        _emit(bus, safe_tokens, safe_usd, reasons)
        return CostDecision(allowed=False, reasons=reasons, action="circuit_break")
    return CostDecision(allowed=False, reasons=reasons, action="deny")


def effective_spend(
    root: Any,
    *,
    env_tokens: int = 0,
    env_usd: float = 0.0,
    task_id: str = "",
) -> tuple[int, float]:
    """Return effective ``(tokens, usd)``, scoping tokens per task when ``task_id`` is set."""
    from pathlib import Path

    from . import orchestrator

    totals = orchestrator.aggregate_lane_spend(Path(root))
    if env_tokens:
        tokens = int(_non_negative(env_tokens))
    elif task_id:
        by_task = totals.get("by_task") or {}
        entry = by_task.get(task_id.strip().upper()) or {}
        tokens = int(_non_negative(entry.get("total_tokens")))
    else:
        tokens = int(_non_negative(totals.get("total_tokens")))
    actual_usd = _non_negative(totals.get("cost_usd"))
    est_usd = _non_negative(totals.get("estimated_cost_usd"))
    milestone_usd = max(actual_usd, est_usd)
    usd = _non_negative(env_usd) if env_usd else milestone_usd
    return tokens, usd


def evaluate_tier_guard(
    root: Any,
    tier: str,
    model: str,
    *,
    max_expensive_runs: int = 0,
    max_planner_share: float = 0.0,
) -> CostDecision:
    """Return a downgrade decision when expensive runs or planner share exceed configured caps."""
    from pathlib import Path

    from . import orchestrator

    totals = orchestrator.aggregate_lane_spend(Path(root))
    norm_tier = (tier or "").strip().lower()
    cost_tier = orchestrator.classify_model_cost(model) if model else ""
    if not cost_tier:
        cost_tier = "balanced" if norm_tier == "planner" else "economy"

    exp_cap = max(int(_non_negative(max_expensive_runs)), 0)
    exp_runs = int(_non_negative(totals.get("expensive_runs")))
    if exp_cap > 0 and cost_tier == "expensive" and exp_runs >= exp_cap:
        return CostDecision(
            allowed=False,
            reasons=(f"expensive runs {exp_runs} reached cap {exp_cap}",),
            action="downgrade",
            downgrade_tier="balanced",
        )

    share_cap = _non_negative(max_planner_share)
    total_tokens = int(_non_negative(totals.get("total_tokens")))
    planner_tokens = int(_non_negative(totals.get("planner_tokens")))
    if share_cap > 0.0 and norm_tier == "planner" and total_tokens > 0:
        share = planner_tokens / total_tokens
        if share >= share_cap:
            return CostDecision(
                allowed=False,
                reasons=(f"planner token share {share:.2f} reached cap {share_cap:.2f}",),
                action="downgrade",
                downgrade_tier="economy",
            )
    return CostDecision(allowed=True, reasons=(), action="none")
