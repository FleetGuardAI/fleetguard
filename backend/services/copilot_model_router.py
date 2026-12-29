"""
FleetGuard — Deterministic Fast / Reasoning Model Router & Mid-Turn Escalation
Zero extra LLM round-trips: pure Python classification into `fast` vs `reasoning`
plus mid-turn escalation (`escalated`) on multi-tool (>2) or severe anomaly outputs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Optional, Sequence

from config import settings
from infrastructure.llm.openai_provider import (
    is_gemini_endpoint,
    resolve_effective_gemini_model,
)

ModelTier = Literal["fast", "reasoning"]
EffectiveModelTier = Literal["fast", "reasoning", "escalated"]

_REASONING_KEYWORDS_RE = re.compile(
    r"\b(?:why|kyun|kyu|kyon|compare|best\s+truck|margin|audit|investigate|dispatch|"
    r"recommend|pnl|khata)\b",
    re.IGNORECASE,
)

_ESCALATION_ANOMALY_RE = re.compile(
    r"\b(?:GHOST_TOLL|STATIONARY_FUEL_DROP)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RouteDecision:
    tier: EffectiveModelTier
    model: str
    reason: str


class CopilotModelRouter:
    """
    100% deterministic Python router selecting `fast` vs `reasoning` LLM tier
    and escalating `fast` turns to `OPENAI_REASONING_MODEL` on multi-tool or
    high-severity anomaly signals.
    """

    def __init__(
        self,
        *,
        fast_model: Optional[str] = None,
        reasoning_model: Optional[str] = None,
        default_model: Optional[str] = None,
    ) -> None:
        self._fast_override = fast_model
        self._reasoning_override = reasoning_model
        self._default_override = default_model

    def resolve_model_for_tier(self, tier: EffectiveModelTier) -> str:
        fallback = self._default_override or settings.OPENAI_MODEL
        if tier == "fast":
            chosen = (
                self._fast_override
                or settings.COPILOT_FAST_MODEL
                or settings.OPENAI_FAST_MODEL
                or fallback
            )
        else:
            chosen = (
                self._reasoning_override
                or settings.COPILOT_REASONING_MODEL
                or settings.OPENAI_REASONING_MODEL
                or fallback
            )

        if is_gemini_endpoint() and str(chosen or "").strip().lower().startswith("gpt-"):
            return resolve_effective_gemini_model()
        return chosen

    @staticmethod
    def select_tier(user_message: str, has_pinned_entity: bool = False) -> ModelTier:
        """
        Route to `reasoning` if:
          - len(user_message) >= 140, OR
          - message contains comparative/root-cause/dispatch keywords
            (why, kyun, compare, best truck, margin, audit, investigate, dispatch, recommend, pnl, khata).
        Otherwise route to `fast`.
        """
        text = str(user_message or "")
        if len(text) >= 140:
            return "reasoning"
        if _REASONING_KEYWORDS_RE.search(text):
            return "reasoning"
        return "fast"

    @staticmethod
    def should_escalate_turn(
        *,
        initial_tier: ModelTier,
        total_tools_executed: int,
        tool_result_payloads: Sequence[str],
    ) -> bool:
        """
        Escalate a `fast`-routed turn to `OPENAI_REASONING_MODEL` when:
          - > 2 tool calls were triggered, OR
          - any tool output flags conflicting/high-severity anomalies (GHOST_TOLL, STATIONARY_FUEL_DROP).
        """
        if initial_tier != "fast":
            return False
        if total_tools_executed > 2:
            return True
        for raw in tool_result_payloads:
            if raw and _ESCALATION_ANOMALY_RE.search(str(raw)):
                return True
        return False

    def select_route(
        self,
        *,
        message: str,
        has_pinned_entity: bool = False,
        tools_used: Optional[Sequence[str]] = None,
        iteration: int = 1,
        tool_result_payloads: Optional[Sequence[str]] = None,
        already_escalated: bool = False,
    ) -> RouteDecision:
        base_tier = self.select_tier(message, has_pinned_entity=has_pinned_entity)
        if already_escalated:
            tier: EffectiveModelTier = "escalated"
            reason = "mid_turn_escalation"
        elif iteration >= 2 and self.should_escalate_turn(
            initial_tier=base_tier,
            total_tools_executed=len(tools_used or ()),
            tool_result_payloads=tool_result_payloads or (),
        ):
            tier = "escalated"
            reason = "mid_turn_escalation"
        else:
            tier = base_tier
            reason = "reasoning_keyword_or_length" if base_tier == "reasoning" else "fast_default"

        return RouteDecision(
            tier=tier,
            model=self.resolve_model_for_tier(tier),
            reason=reason,
        )
